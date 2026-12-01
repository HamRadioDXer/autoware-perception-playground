#pragma once
#include "array_io.hpp"
#include "meteor_rt.hpp"
#include <NvInferPlugin.h>
#include <condition_variable>
#include <dlfcn.h>
#include <functional>
#include <future>
#include <memory>
#include <mutex>
#include <thread>

namespace md {
inline void cudaCheck(cudaError_t r) {
  require(r == cudaSuccess, std::string("CUDA: ") + cudaGetErrorString(r));
}
struct Logger : nvinfer1::ILogger {
  void log(Severity s, const char *msg) noexcept override {
    if (s <= Severity::kWARNING)
      std::cerr << "[TRT] " << msg << std::endl;
  }
};
inline Logger logger;
inline std::string dtypeName(nvinfer1::DataType t) {
  switch (t) {
  case nvinfer1::DataType::kUINT8:
    return "|u1";
  case nvinfer1::DataType::kHALF:
    return "<f2";
  case nvinfer1::DataType::kFLOAT:
    return "<f4";
  default:
    throw std::runtime_error("Unexpected tensor dtype");
  }
}
struct Tensor {
  std::string name, dtype;
  nvinfer1::DataType type;
  std::vector<int64_t> shape;
  size_t bytes = 0;
  bool input = false;
  void *host = nullptr;
  void *device = nullptr;
};
class Engine {
public:
  std::unique_ptr<nvinfer1::IRuntime> runtime;
  std::unique_ptr<nvinfer1::ICudaEngine> engine;
  std::unique_ptr<nvinfer1::IExecutionContext> context;
  std::map<std::string, Tensor> tensors;
  cudaStream_t stream = nullptr;
  cudaGraph_t graph = nullptr;
  cudaGraphExec_t graphExec = nullptr;
  Engine(const fs::path &path, int dla = -1) {
    runtime.reset(nvinfer1::createInferRuntime(logger));
    require(bool(runtime), "TRT runtime failed");
    runtime->setEngineHostCodeAllowed(true);
    if (dla >= 0)
      runtime->setDLACore(dla);
    auto blob = binary(path);
    engine.reset(runtime->deserializeCudaEngine(blob.data(), blob.size()));
    require(bool(engine), "TRT engine load failed: " + path.string());
    context.reset(engine->createExecutionContext());
    require(bool(context), "TRT context failed");
    cudaCheck(cudaStreamCreate(&stream));
    for (int i = 0; i < engine->getNbIOTensors(); ++i) {
      std::string n = engine->getIOTensorName(i);
      auto dims = engine->getTensorShape(n.c_str());
      Tensor t;
      t.name = n;
      t.type = engine->getTensorDataType(n.c_str());
      t.dtype = dtypeName(t.type);
      t.input =
          engine->getTensorIOMode(n.c_str()) == nvinfer1::TensorIOMode::kINPUT;
      size_t count = 1;
      for (int j = 0; j < dims.nbDims; ++j) {
        require(dims.d[j] > 0, "Dynamic shapes unsupported");
        t.shape.push_back(dims.d[j]);
        count *= dims.d[j];
      }
      require(engine->getTensorFormat(n.c_str()) ==
                  nvinfer1::TensorFormat::kLINEAR,
              "Expected linear IO");
      t.bytes = count * size_t(t.dtype.back() - '0');
      cudaCheck(cudaHostAlloc(&t.host, t.bytes, cudaHostAllocDefault));
      cudaCheck(cudaMalloc(&t.device, t.bytes));
      require(context->setTensorAddress(n.c_str(), t.device),
              "Tensor binding failed");
      tensors.emplace(n, std::move(t));
    }
  }
  ~Engine() {
    if (stream)
      cudaStreamSynchronize(stream);
    if (graphExec)
      cudaGraphExecDestroy(graphExec);
    if (graph)
      cudaGraphDestroy(graph);
    context.reset();
    engine.reset();
    runtime.reset();
    for (auto &[n, t] : tensors) {
      if (t.host)
        cudaFreeHost(t.host);
      if (t.device)
        cudaFree(t.device);
    }
    if (stream)
      cudaStreamDestroy(stream);
  }
  void enqueue() {
    if (graphExec)
      cudaCheck(cudaGraphLaunch(graphExec, stream));
    else
      require(context->enqueueV3(stream), "enqueueV3 failed");
  }
  void sync() { cudaCheck(cudaStreamSynchronize(stream)); }
  void capture() {
    sync();
    cudaCheck(cudaStreamBeginCapture(stream, cudaStreamCaptureModeThreadLocal));
    bool ok = context->enqueueV3(stream);
    auto status = cudaStreamEndCapture(stream, &graph);
    require(ok, "TRT graph enqueue failed");
    cudaCheck(status);
    cudaCheck(cudaGraphInstantiate(&graphExec, graph, 0));
  }
  void copyOutputs() {
    for (auto &[n, t] : tensors)
      if (!t.input)
        cudaCheck(cudaMemcpyAsync(t.host, t.device, t.bytes,
                                  cudaMemcpyDeviceToHost, stream));
  }
};
class Worker {
  std::mutex mutex;
  std::condition_variable cv;
  std::function<void()> task;
  bool stop = false;
  std::thread thread;

public:
  Worker()
      : thread([this] {
          for (;;) {
            std::function<void()> f;
            {
              std::unique_lock<std::mutex> lock(mutex);
              cv.wait(lock, [&] { return stop || bool(task); });
              if (stop && !task)
                return;
              f = std::move(task);
              task = {};
            }
            f();
          }
        }) {}
  ~Worker() {
    {
      std::lock_guard<std::mutex> l(mutex);
      stop = true;
    }
    cv.notify_one();
    thread.join();
  }
  std::future<void> submit(std::function<void()> f) {
    auto p = std::make_shared<std::packaged_task<void()>>(std::move(f));
    auto future = p->get_future();
    {
      std::lock_guard<std::mutex> l(mutex);
      require(!task, "DLA worker queue overflow");
      task = [p] { (*p)(); };
    }
    cv.notify_one();
    return future;
  }
};
class Hybrid {
  void *plugin = nullptr;
  void *normalizer = nullptr;
  using Normalize = int (*)(const unsigned char *, void *, size_t,
                            cudaStream_t);
  Normalize normalize = nullptr;
  std::array<std::unique_ptr<Worker>, 2> workers;
  cudaStream_t prepStream = nullptr;
  void *host = nullptr;
  void *raw = nullptr;
  void *normalized = nullptr;
  std::array<std::array<cudaEvent_t, 2>, 2> events{};

public:
  static constexpr size_t imageBytes = 8 * 3 * 432 * 768;
  std::array<std::unique_ptr<Engine>, 2> tails, dlas;
  std::array<double, 2> launchTimes{};
  explicit Hybrid(const fs::path &assets) {
    cudaCheck(cudaSetDevice(0));
    plugin =
        dlopen((assets / "libmeteor_lift.so").c_str(), RTLD_NOW | RTLD_GLOBAL);
    require(plugin != nullptr, "Cannot load lift plugin");
    require(initLibNvInferPlugins(&logger, ""), "Plugin initialization failed");
    // This library uses REGISTER_TENSORRT_PLUGIN (dlopen static registration),
    // not the optional getCreators library entry point used by loadLibrary().
    // Engine deserialization checks the creator name/version serialized in the
    // selected engine; do not substitute names from a different plugin build.
    normalizer =
        dlopen((assets / "libdla_normalize.so").c_str(), RTLD_NOW | RTLD_LOCAL);
    require(normalizer != nullptr, "Cannot load CUDA normalizer");
    normalize =
        reinterpret_cast<Normalize>(dlsym(normalizer, "meteor_dla_normalize"));
    require(normalize != nullptr, "Normalizer symbol missing");
    for (int i = 0; i < 2; ++i)
      tails[i] = std::make_unique<Engine>(assets / "gpu_tail_int8.engine");
    for (int i = 0; i < 2; ++i) {
      dlas[i] =
          std::make_unique<Engine>(assets / "backbone_b4_dla_int8.engine", i);
      workers[i] = std::make_unique<Worker>();
    }
    cudaCheck(cudaStreamCreate(&prepStream));
    cudaCheck(cudaHostAlloc(&host, imageBytes, cudaHostAllocDefault));
    cudaCheck(cudaMalloc(&raw, imageBytes));
    cudaCheck(cudaMalloc(&normalized, imageBytes * 2));
    for (int i = 0; i < 2; ++i) {
      require(dlas[i]->runtime->getDLACore() == i,
              "DLA core selection mismatch");
      require(dlas[i]->context->setTensorAddress(
                  "/net/Reshape_output_0",
                  static_cast<char *>(normalized) + i * imageBytes),
              "DLA input binding failed");
      for (int j = 0; j < 2; ++j)
        cudaCheck(cudaEventCreate(&events[i][j]));
    }
    size_t outputs = 0;
    for (auto &[n, t] : tails[0]->tensors)
      if (!t.input)
        ++outputs;
    require(outputs == 19, "Selected release must have all 19 outputs");
  }
  ~Hybrid() {
    for (auto &w : workers)
      w.reset();
    for (auto &e : dlas)
      e.reset();
    for (auto &e : tails)
      e.reset();
    for (auto &p : events)
      for (auto e : p)
        if (e)
          cudaEventDestroy(e);
    if (prepStream)
      cudaStreamDestroy(prepStream);
    if (host)
      cudaFreeHost(host);
    if (raw)
      cudaFree(raw);
    if (normalized)
      cudaFree(normalized);
    // Keep the registered plugin library loaded for the process lifetime.
    if (normalizer)
      dlclose(normalizer);
  }
  void prepare(const uint8_t *imgs, float speed, int slot) {
    std::memcpy(host, imgs, imageBytes);
    cudaCheck(cudaMemcpyAsync(raw, host, imageBytes, cudaMemcpyHostToDevice,
                              prepStream));
    cudaCheck(static_cast<cudaError_t>(
        normalize(static_cast<const unsigned char *>(raw), normalized,
                  imageBytes, prepStream)));
    auto &v = tails[slot]->tensors.at("v0");
    require(v.bytes == 4, "Unexpected v0 tensor");
    std::memcpy(v.host, &speed, 4);
    cudaCheck(cudaMemcpyAsync(v.device, v.host, 4, cudaMemcpyHostToDevice,
                              prepStream));
    cudaCheck(cudaStreamSynchronize(prepStream));
    for (int core = 0; core < 2; ++core)
      for (int level = 1; level <= 4; ++level) {
        std::string n = "/net/lat" + std::to_string(level) + "/Conv_output_0";
        auto &t = tails[slot]->tensors.at(n);
        require(
            dlas[core]->context->setTensorAddress(
                n.c_str(), static_cast<char *>(t.device) + core * t.bytes / 2),
            "DLA output binding failed");
      }
    std::array<std::future<void>, 2> futures;
    for (int core = 0; core < 2; ++core)
      futures[core] = workers[core]->submit([&, core] {
        cudaCheck(cudaSetDevice(0));
        dlas[core]->enqueue();
        dlas[core]->sync();
      });
    // Wait both workers even if one fails, before releasing any engine buffers.
    std::exception_ptr error;
    for (auto &f : futures)
      try {
        f.get();
      } catch (...) {
        error = std::current_exception();
      }
    if (error)
      std::rethrow_exception(error);
  }
  void launch(int slot) {
    launchTimes[slot] = now();
    auto &t = *tails[slot];
    cudaCheck(cudaEventRecord(events[slot][0], t.stream));
    t.enqueue();
    t.copyOutputs();
    cudaCheck(cudaEventRecord(events[slot][1], t.stream));
  }
  double finish(int slot) {
    tails[slot]->sync();
    float ms = 0;
    cudaCheck(cudaEventElapsedTime(&ms, events[slot][0], events[slot][1]));
    return ms;
  }
};
} // namespace md
