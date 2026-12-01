// libmeteor_tap.so -- camera-hub consumer plugin (RGBA ABI 2).
//
// Per borrowed RGBA frame: one CUDA kernel resamples the image to METEOR's
// 768x432 input (optional undistortion through a LUT, 2x2 supersampled
// bilinear ~ area filter), converts to planar RGB uint8 and writes it straight
// into this camera's shm ring (meteor_tap_shm.h). meteor_live reads the rings.
//
// Hub config string = path to a JSON file:
//   { "slot": "CAM_FRONT_WIDE",                   METEOR slot name (required)
//     "shm":  "/meteor_cam_CAM_FRONT_WIDE",       default /meteor_cam_<slot>
//     "source": "video0",                          informational
//     "lut":  "/path/CAM_FRONT_WIDE.lut" }         optional; plain resize if absent
//
// LUT file: "MLUT" u32 version=1, u32 dst_w=768, u32 dst_h=432, u32 src_w, u32 src_h,
// then float32 (src_x, src_y) per destination pixel centre, row-major; source
// coordinates are in pixels with integer values at pixel centres.
#include "camera_hub/consumer.h"
#include "meteor_tap_ring.hpp"

#include <nlohmann/json.hpp>

#include <chrono>
#include <cstdio>
#include <fstream>
#include <memory>
#include <vector>

namespace {

constexpr int W = METEOR_TAP_W, H = METEOR_TAP_H;

struct Source {
  const uint8_t* ptr;  // pitch-linear RGBA, or null
  cudaTextureObject_t tex;
  int w, h, pitch;
  __device__ uchar4 at(int x, int y) const {
    x = min(max(x, 0), w - 1);
    y = min(max(y, 0), h - 1);
    if (ptr) return reinterpret_cast<const uchar4*>(ptr + size_t(y) * pitch)[x];
    return tex2D<uchar4>(tex, x + 0.5f, y + 0.5f);  // point-filtered, unnormalized
  }
  __device__ float3 bilinear(float sx, float sy) const {
    const float fx = floorf(sx), fy = floorf(sy);
    const int x0 = int(fx), y0 = int(fy);
    const float ax = sx - fx, ay = sy - fy;
    const uchar4 a = at(x0, y0), b = at(x0 + 1, y0), c = at(x0, y0 + 1), d = at(x0 + 1, y0 + 1);
    const float w00 = (1 - ax) * (1 - ay), w10 = ax * (1 - ay), w01 = (1 - ax) * ay, w11 = ax * ay;
    return make_float3(a.x * w00 + b.x * w10 + c.x * w01 + d.x * w11,
                       a.y * w00 + b.y * w10 + c.y * w01 + d.y * w11,
                       a.z * w00 + b.z * w10 + c.z * w01 + d.z * w11);
  }
};

struct Map {
  const float2* lut;  // W*H source coordinates, or null for a plain resize
  float sx, sy;       // plain resize scale (src / dst)
  __device__ float2 at(float dx, float dy) const {  // dx, dy: destination pixel coords (centres at ints)
    if (!lut) return make_float2((dx + 0.5f) * sx - 0.5f, (dy + 0.5f) * sy - 0.5f);
    // linear extrapolation over the half-pixel border (supersamples at -0.25 / W-0.75)
    const int x0 = min(max(int(floorf(dx)), 0), W - 2), y0 = min(max(int(floorf(dy)), 0), H - 2);
    const float ax = dx - x0, ay = dy - y0;
    const float2 a = lut[y0 * W + x0], b = lut[y0 * W + x0 + 1];
    const float2 c = lut[(y0 + 1) * W + x0], d = lut[(y0 + 1) * W + x0 + 1];
    return make_float2((a.x * (1 - ax) + b.x * ax) * (1 - ay) + (c.x * (1 - ax) + d.x * ax) * ay,
                       (a.y * (1 - ax) + b.y * ax) * (1 - ay) + (c.y * (1 - ax) + d.y * ax) * ay);
  }
};

// Output CHW planar RGB. Source pixels outside the image (undistortion corners) read as black.
__global__ void TapKernel(Source src, Map map, uint8_t* out) {
  const int x = blockIdx.x * blockDim.x + threadIdx.x, y = blockIdx.y * blockDim.y + threadIdx.y;
  if (x >= W || y >= H) return;
  float3 acc = make_float3(0, 0, 0);
  int n = 0;
#pragma unroll
  for (int j = 0; j < 2; ++j)
#pragma unroll
    for (int i = 0; i < 2; ++i) {
      const float2 s = map.at(x - 0.25f + 0.5f * i, y - 0.25f + 0.5f * j);
      if (s.x < -0.5f || s.y < -0.5f || s.x > src.w - 0.5f || s.y > src.h - 0.5f) continue;
      const float3 v = src.bilinear(s.x, s.y);
      acc.x += v.x; acc.y += v.y; acc.z += v.z;
      ++n;
    }
  const float k = n ? 1.f / n : 0.f;
  const size_t p = size_t(y) * W + x, plane = size_t(W) * H;
  out[p] = uint8_t(fminf(acc.x * k + 0.5f, 255.f));
  out[plane + p] = uint8_t(fminf(acc.y * k + 0.5f, 255.f));
  out[2 * plane + p] = uint8_t(fminf(acc.z * k + 0.5f, 255.f));
}

struct Payload {  // schema meteor.tap.v1
  uint64_t write_count;
  uint32_t ring_index, lut;
  char slot[32];
};

struct Instance {
  std::string slot, shm, source, lut_path;
  std::unique_ptr<meteor_tap::Writer> writer;
  float2* lut_dev = nullptr;
  int lut_src_w = 0, lut_src_h = 0;
  cudaStream_t stream = nullptr;

  ~Instance() {
    if (lut_dev) cudaFree(lut_dev);
    if (stream) cudaStreamDestroy(stream);
  }

  void LoadLut() {
    std::ifstream f(lut_path, std::ios::binary);
    if (!f) throw std::runtime_error("cannot open LUT " + lut_path);
    char magic[4];
    uint32_t hdr[5];
    f.read(magic, 4);
    f.read(reinterpret_cast<char*>(hdr), sizeof(hdr));
    if (!f || std::string(magic, 4) != "MLUT" || hdr[0] != 1 || hdr[1] != W || hdr[2] != H)
      throw std::runtime_error("bad LUT header in " + lut_path + " (expect MLUT v1 768x432)");
    lut_src_w = int(hdr[3]);
    lut_src_h = int(hdr[4]);
    std::vector<float2> host(size_t(W) * H);
    f.read(reinterpret_cast<char*>(host.data()), host.size() * sizeof(float2));
    if (!f) throw std::runtime_error("truncated LUT " + lut_path);
    meteor_tap::CudaCheck(cudaMalloc(&lut_dev, host.size() * sizeof(float2)), "cudaMalloc LUT");
    meteor_tap::CudaCheck(cudaMemcpy(lut_dev, host.data(), host.size() * sizeof(float2),
                                     cudaMemcpyHostToDevice), "upload LUT");
  }
};

void SetError(char* error, size_t bytes, const std::string& msg) {
  if (error && bytes) std::snprintf(error, bytes, "%s", msg.c_str());
}

void* Create(const char* config, char* error, size_t bytes) {
  try {
    if (!config || !*config) throw std::invalid_argument("config must be a JSON file path");
    std::ifstream f(config);
    if (!f) throw std::invalid_argument(std::string("cannot open config ") + config);
    const auto j = nlohmann::json::parse(f);
    for (auto it = j.begin(); it != j.end(); ++it)
      if (it.key() != "slot" && it.key() != "shm" && it.key() != "source" && it.key() != "lut")
        throw std::invalid_argument("unknown config key '" + it.key() + "'");
    auto inst = std::make_unique<Instance>();
    inst->slot = j.at("slot").get<std::string>();
    if (inst->slot.empty() || inst->slot.size() >= 32) throw std::invalid_argument("bad slot name");
    inst->shm = j.value("shm", "/meteor_cam_" + inst->slot);
    inst->source = j.value("source", std::string("hub"));
    inst->lut_path = j.value("lut", std::string());
    if (!inst->lut_path.empty()) inst->LoadLut();
    meteor_tap::CudaCheck(cudaStreamCreateWithFlags(&inst->stream, cudaStreamNonBlocking), "stream");
    inst->writer = std::make_unique<meteor_tap::Writer>(inst->shm, inst->slot, inst->source, true);
    return inst.release();
  } catch (const std::exception& e) {
    SetError(error, bytes, std::string("meteor_tap: ") + e.what());
    return nullptr;
  }
}

int Process(void* opaque, const CameraGpuFrame* frame, CameraConsumerResult* result, char* error,
            size_t bytes) {
  if (!opaque || !frame || !result) return 1;
  auto* inst = static_cast<Instance*>(opaque);
  const auto t0 = std::chrono::steady_clock::now();
  if (inst->lut_dev && (int(frame->width) != inst->lut_src_w || int(frame->height) != inst->lut_src_h)) {
    SetError(error, bytes, "frame size does not match the LUT source size");
    return 1;
  }
  Source src{frame->rgba_device, frame->rgba_texture, int(frame->width), int(frame->height),
             int(frame->pitch)};
  Map map{inst->lut_dev, float(frame->width) / W, float(frame->height) / H};
  const auto lease = inst->writer->Begin();
  const dim3 block(32, 8), grid((W + 31) / 32, (H + 7) / 8);
  TapKernel<<<grid, block, 0, inst->stream>>>(src, map, lease.device);
  cudaError_t e = cudaGetLastError();
  if (e == cudaSuccess) e = cudaStreamSynchronize(inst->stream);  // GPU reads must finish before return
  if (e != cudaSuccess) {
    SetError(error, bytes, std::string("meteor_tap CUDA: ") + cudaGetErrorString(e));
    return CAMERA_PROCESS_FATAL;  // asynchronous CUDA failure: let the hub restart cleanly
  }
  inst->writer->Commit(lease, frame->sequence, frame->timestamp_ns, frame->health_flags, frame->mean_luma);

  std::snprintf(result->schema, sizeof(result->schema), "%s", "meteor.tap.v1");
  Payload p{};
  p.write_count = inst->writer->write_count();
  p.ring_index = lease.index;
  p.lut = inst->lut_dev ? 1 : 0;
  std::snprintf(p.slot, sizeof(p.slot), "%s", inst->slot.c_str());
  std::memcpy(result->payload, &p, sizeof(p));
  result->payload_bytes = sizeof(p);
  result->process_ms = result->inference_ms =
      std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
  return 0;
}

void Destroy(void* opaque) { delete static_cast<Instance*>(opaque); }

const CameraConsumerApi kApi{CAMERA_CONSUMER_ABI, sizeof(CameraConsumerApi), "meteor_tap", Create,
                             Process, Destroy};

}  // namespace

extern "C" const CameraConsumerApi* camera_consumer_get_api() { return &kApi; }
