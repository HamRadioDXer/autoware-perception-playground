// tap_selftest -- exercise libmeteor_tap.so without a camera or camera_hub.
//
//   tap_selftest <libmeteor_tap.so> <image.jpg> [workdir]
//
// 1. Upscales the image to 1920x1080 RGBA in pitch-linear device memory (the
//    hub's pitch path), feeds it through the plugin's create/process, reads the
//    shm ring back and compares with the original image (PSNR).
// 2. Repeats through an explicit plain-scale LUT file: must match path 1.
// 3. Times process() over 200 frames.
#include "camera_hub/consumer.h"
#include "meteor_tap_ring.hpp"

#include <dlfcn.h>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <vector>

static double Psnr(const uint8_t* a, const uint8_t* b, size_t n) {
  double se = 0;
  for (size_t i = 0; i < n; ++i) se += double(a[i] - b[i]) * (a[i] - b[i]);
  return se == 0 ? 99.0 : 10 * std::log10(255.0 * 255.0 / (se / n));
}

static std::vector<uint8_t> ReadNewest(const std::string& shm) {
  meteor_tap::Reader r(shm, false);
  meteor_tap::Reader::Frame f[METEOR_TAP_RING];
  const int n = r.Snapshot(f);
  if (!n) throw std::runtime_error("no readable frame in " + shm);
  auto* best = &f[0];
  for (int i = 1; i < n; ++i) if (f[i].capture_ts_ns > best->capture_ts_ns) best = &f[i];
  std::vector<uint8_t> v(r.pixels(best->index), r.pixels(best->index) + METEOR_TAP_FRAME_BYTES);
  if (!r.StillValid(*best)) throw std::runtime_error("slot overwritten during read");
  return v;
}

int main(int argc, char** argv) {
  if (argc < 3) {
    std::fprintf(stderr, "usage: tap_selftest <libmeteor_tap.so> <image.jpg> [workdir]\n");
    return 2;
  }
  const std::string work = argc > 3 ? argv[3] : "/tmp";
  void* so = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
  if (!so) { std::fprintf(stderr, "dlopen: %s\n", dlerror()); return 1; }
  auto get = reinterpret_cast<CameraConsumerGetApi>(dlsym(so, "camera_consumer_get_api"));
  const CameraConsumerApi* api = get ? get() : nullptr;
  if (!api || api->abi_version != CAMERA_CONSUMER_ABI || api->struct_bytes != sizeof(CameraConsumerApi)) {
    std::fprintf(stderr, "bad consumer API\n");
    return 1;
  }
  cudaSetDeviceFlags(cudaDeviceScheduleBlockingSync | cudaDeviceMapHost);  // as camera_hub does

  // reference image (METEOR size) and a 1920x1080 "camera" frame made from it
  cv::Mat ref = cv::imread(argv[2]);
  if (ref.empty()) { std::fprintf(stderr, "cannot read %s\n", argv[2]); return 1; }
  cv::resize(ref, ref, {int(METEOR_TAP_W), int(METEOR_TAP_H)}, 0, 0, cv::INTER_AREA);
  cv::Mat big, rgba;
  cv::resize(ref, big, {1920, 1080}, 0, 0, cv::INTER_CUBIC);
  cv::cvtColor(big, rgba, cv::COLOR_BGR2RGBA);
  uint8_t* dev = nullptr;
  size_t pitch = 0;
  meteor_tap::CudaCheck(cudaMallocPitch(&dev, &pitch, 1920 * 4, 1080), "cudaMallocPitch");
  meteor_tap::CudaCheck(cudaMemcpy2D(dev, pitch, rgba.data, rgba.step, 1920 * 4, 1080, cudaMemcpyHostToDevice), "upload");
  std::vector<uint8_t> ref_chw(METEOR_TAP_FRAME_BYTES);
  const size_t plane = size_t(METEOR_TAP_W) * METEOR_TAP_H;
  for (size_t i = 0; i < plane; ++i) {
    ref_chw[i] = ref.data[3 * i + 2];
    ref_chw[plane + i] = ref.data[3 * i + 1];
    ref_chw[2 * plane + i] = ref.data[3 * i];
  }

  CameraGpuFrame fr{};
  fr.width = 1920; fr.height = 1080; fr.pitch = uint32_t(pitch); fr.rgba_device = dev;
  fr.health_flags = CAMERA_HEALTH_SAMPLED; fr.mean_luma = 100.f;

  auto run = [&](const std::string& cfg_json, const std::string& shm, int frames, double* ms) {
    const std::string cfg = work + "/tap_selftest_cfg.json";
    std::ofstream(cfg) << cfg_json;
    char err[512] = {};
    void* inst = api->create(cfg.c_str(), err, sizeof(err));
    if (!inst) throw std::runtime_error(std::string("create: ") + err);
    const auto t0 = std::chrono::steady_clock::now();
    for (int k = 0; k < frames; ++k) {
      CameraConsumerResult res{};
      fr.sequence = k + 1;
      fr.timestamp_ns = meteor_tap::NowNs();
      if (api->process(inst, &fr, &res, err, sizeof(err)) != 0) throw std::runtime_error(std::string("process: ") + err);
    }
    if (ms) *ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count() / frames;
    api->destroy(inst);
    return ReadNewest(shm);
  };

  int fails = 0;
  // 1. plain resize path
  double ms = 0;
  auto plain = run(R"({"slot":"SELFTEST","shm":"/meteor_cam_SELFTEST","source":"selftest"})",
                   "/meteor_cam_SELFTEST", 200, &ms);
  const double p1 = Psnr(plain.data(), ref_chw.data(), plain.size());
  std::printf("[1] plain resize 1920x1080 -> 768x432: PSNR vs original %.1f dB  (%s)\n", p1, p1 > 30 ? "OK" : "FAIL");
  fails += p1 <= 30;
  std::printf("[3] process(): %.3f ms/frame over 200 frames (kernel + sync + shm commit)\n", ms);

  // 2. explicit LUT that encodes the same plain scale
  const std::string lut = work + "/tap_selftest_identity.lut";
  {
    std::ofstream f(lut, std::ios::binary);
    const uint32_t hdr[5] = {1, METEOR_TAP_W, METEOR_TAP_H, 1920, 1080};
    f.write("MLUT", 4);
    f.write(reinterpret_cast<const char*>(hdr), sizeof(hdr));
    for (uint32_t y = 0; y < METEOR_TAP_H; ++y)
      for (uint32_t x = 0; x < METEOR_TAP_W; ++x) {
        const float xy[2] = {(x + 0.5f) * 2.5f - 0.5f, (y + 0.5f) * 2.5f - 0.5f};
        f.write(reinterpret_cast<const char*>(xy), sizeof(xy));
      }
  }
  auto via_lut = run(R"({"slot":"SELFTEST","shm":"/meteor_cam_SELFTEST","lut":")" + lut + R"("})",
                     "/meteor_cam_SELFTEST", 3, nullptr);
  int maxd = 0;
  for (size_t i = 0; i < via_lut.size(); ++i) maxd = std::max(maxd, std::abs(int(via_lut[i]) - int(plain[i])));
  std::printf("[2] LUT path vs plain path: max |diff| = %d  (%s)\n", maxd, maxd <= 2 ? "OK" : "FAIL");
  fails += maxd > 2;

  // keep a visual check
  cv::Mat out(METEOR_TAP_H, METEOR_TAP_W, CV_8UC3);
  for (size_t i = 0; i < plane; ++i) {
    out.data[3 * i] = plain[2 * plane + i];
    out.data[3 * i + 1] = plain[plane + i];
    out.data[3 * i + 2] = plain[i];
  }
  cv::imwrite(work + "/tap_selftest_out.png", out);
  shm_unlink("/meteor_cam_SELFTEST");
  cudaFree(dev);
  std::printf("%s\n", fails ? "SELFTEST FAIL" : "SELFTEST PASS");
  return fails ? 1 : 0;
}
