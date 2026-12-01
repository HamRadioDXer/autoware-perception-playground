#include "decode.hpp"
#include "dla_runtime.hpp"
#include "video.hpp"
#include <csignal>
#include <numeric>
#include <sys/file.h>
#include <sys/resource.h>

namespace md {
struct Options {
  std::string action = "video";
  fs::path root = "/home/jetson/meteor", assets, scene, out, reference;
  int frames = 0;
};
void usage() {
  std::cout
      << "METEOR C++ 双 DLA INT8 v3.0\n"
         "用法: meteor_dla [check|test|video|render] [选项]\n"
         "  check   校验引擎、插件、标定、字体；不执行推理\n"
         "  test    C++ 读取数据，DLA0+DLA1+GPU "
         "推理，保存19个原始输出和解码结果\n"
         "  video   test 后用 C++ 渲染中文界面，原生 FFmpeg 编码 "
         "H.264（默认）\n"
         "  render  读取 --out 中已保存的 C++ 结果生成视频，不重复推理\n"
         "选项: --root DIR --assets DIR --scene DIR --out DIR --frames N "
         "--reference CAPTURE_DIR\n"
         "默认使用全部147帧。功率模式跟随当前设置，支持 "
         "MAXN/40W；不修改功率模式。\n"
         "147帧测试保存约5.4 GB原始输出，需至少8 GiB可用内存和7 GiB可用磁盘。\n"
         "推理FPS不包含解码、模型初始化、结果校验/写盘、画图和编码。\n";
}
Options options(int argc, char **argv) {
  Options o;
  int i = 1;
  if (i < argc && std::string(argv[i]).rfind("--", 0) != 0)
    o.action = argv[i++];
  for (; i < argc; ++i) {
    std::string k = argv[i];
    if (k == "--help" || k == "-h") {
      usage();
      std::exit(0);
    }
    require(i + 1 < argc, "Missing option value: " + k);
    std::string v = argv[++i];
    if (k == "--root")
      o.root = v;
    else if (k == "--assets")
      o.assets = v;
    else if (k == "--scene")
      o.scene = v;
    else if (k == "--out")
      o.out = v;
    else if (k == "--reference")
      o.reference = v;
    else if (k == "--frames") {
      o.frames = std::stoi(v);
      require(o.frames > 0, "--frames must be positive");
    } else
      throw std::runtime_error("Unknown option: " + k);
  }
  if (o.action == "help" || o.action == "-h") {
    usage();
    std::exit(0);
  }
  require(o.action == "check" || o.action == "test" || o.action == "video" ||
              o.action == "render",
          "Unknown action: " + o.action);
  if (o.assets.empty())
    o.assets = o.root / "out/dla_cpp_v3";
  if (o.scene.empty()) {
    std::vector<fs::path> scenes;
    for (auto &e : fs::directory_iterator(o.root / "data/valday"))
      if (fs::is_regular_file(e.path() / "manifest.json"))
        scenes.push_back(e.path());
    std::sort(scenes.begin(), scenes.end());
    require(!scenes.empty(), "No valday dataset");
    o.scene = scenes.front();
  }
  if (o.out.empty()) {
    require(o.action != "render", "render requires --out");
    o.out = o.root / "out" / ("dla_cpp_" + stamp());
  }
  return o;
}
struct Lock {
  int fd = -1;
  explicit Lock(const fs::path &p) {
    fd = open(p.c_str(), O_WRONLY | O_CREAT | O_CLOEXEC, 0664);
    require(fd >= 0, "Cannot open inference lock");
    require(flock(fd, LOCK_EX | LOCK_NB) == 0,
            "Another METEOR run holds the inference lock");
  }
  ~Lock() {
    if (fd >= 0)
      close(fd);
  }
};
struct Telemetry {
  pid_t pid = -1;
  explicit Telemetry(const fs::path &p) {
    int fd = open(p.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0664);
    require(fd >= 0, "Cannot open telemetry log");
    pid = fork();
    require(pid >= 0, "Telemetry fork failed");
    if (!pid) {
      dup2(fd, STDOUT_FILENO);
      dup2(fd, STDERR_FILENO);
      close(fd);
      execlp("tegrastats", "tegrastats", "--interval", "100", nullptr);
      _exit(127);
    }
    close(fd);
  }
  void stop() {
    if (pid > 0) {
      kill(pid, SIGTERM);
      int st;
      while (waitpid(pid, &st, 0) < 0 && errno == EINTR) {
      }
      pid = -1;
    }
  }
  ~Telemetry() { stop(); }
};
double cpuSeconds() {
  rusage r{};
  require(getrusage(RUSAGE_SELF, &r) == 0, "getrusage failed");
  return r.ru_utime.tv_sec + r.ru_utime.tv_usec / 1e6 + r.ru_stime.tv_sec +
         r.ru_stime.tv_usec / 1e6;
}
std::array<uint64_t, 2> cpuTicks() {
  std::ifstream f("/proc/stat");
  std::string key;
  f >> key;
  uint64_t total = 0, idle = 0, v;
  for (int i = 0; i < 8; ++i) {
    f >> v;
    total += v;
    if (i == 3 || i == 4)
      idle += v;
  }
  return {total, idle};
}
Json dlaActivity() {
  std::istringstream input(readText("/proc/interrupts"));
  std::string line;
  Json out = Json::object();
  while (std::getline(input, line))
    for (int core = 0; core < 2; ++core) {
      std::string name = "nvdla" + std::to_string(core);
      if (line.find(name) == std::string::npos)
        continue;
      std::istringstream row(line);
      std::string x;
      row >> x;
      uint64_t count = 0;
      while (row >> x) {
        if (x.empty() || !std::all_of(x.begin(), x.end(), [](char c) {
              return c >= '0' && c <= '9';
            }))
          break;
        count += std::stoull(x);
      }
      out[name] = count;
    }
  return out;
}
Json check(const Options &o) {
  auto m = readJson(o.assets / "assets.json");
  Json files = Json::array();
  for (auto &f : m.at("files")) {
    auto p = o.assets / f.at("name").get<std::string>();
    auto hash = sha256(p);
    require(hash == f.at("sha256"), "SHA256 mismatch: " + p.string());
    files.push_back({{"name", f.at("name")}, {"sha256", hash}});
  }
  auto power = runRead({"nvpmodel", "-q"});
  std::istringstream lines(power);
  std::string first;
  std::getline(lines, first);
  auto colon = first.find(':');
  std::string label =
      colon == std::string::npos ? first : first.substr(colon + 1);
  label.erase(0, label.find_first_not_of(" \t"));
  require(fs::is_regular_file(o.assets / "NotoSansCJK-Bold.ttc"),
          "Chinese font missing");
  require(fs::is_regular_file(o.scene / "manifest.json"), "Dataset missing");
  auto free = fs::space(o.root / "out").available;
  Json out = {{"success", true},
              {"runtime", "C++17"},
              {"version", "3.0.0"},
              {"power_mode", power},
              {"power_mode_label", label},
              {"verified_assets", files},
              {"free_disk_bytes", free},
              {"boot_id", readText("/proc/sys/kernel/random/boot_id")}};
  std::cout << "CHECK " << out.dump() << std::endl;
  return out;
}
Json decoded(const Arrays &arrays, int frame) {
  RenderViews data(arrays);
  auto &e = data.floats.at("ego");
  std::vector<double> probs(3);
  float mx = *std::max_element(e.begin() + 36, e.begin() + 39);
  double sum = 0;
  int best = 0;
  for (int k = 0; k < 3; ++k) {
    probs[k] = std::exp(double(e[36 + k] - mx));
    sum += probs[k];
    if (e[36 + k] > e[36 + best])
      best = k;
  }
  for (auto &p : probs)
    p /= sum;
  Json paths = Json::array();
  for (int k = 0; k < 3; ++k) {
    Json points = Json::array();
    for (int j = 0; j < 6; ++j)
      points.push_back({e[k * 12 + j * 2], e[k * 12 + j * 2 + 1]});
    paths.push_back(points);
  }
  auto boxes =
      decode_boxes(data.floats.at("hm").data(), data.floats.at("reg").data(), 2,
                   400, 250, .15f, 64);
  std::vector<Box3D> kept;
  Json objects = Json::array();
  auto &traj = data.floats.at("traj");
  auto &stationary = data.floats.at("stationary");
  for (auto &b : boxes) {
    if (b.sc < (b.cls == 0 ? .35f : .15f))
      continue;
    bool duplicate = false;
    for (auto &q : kept)
      if (q.cls == b.cls) {
        float dx = b.x - q.x, dy = b.y - q.y;
        float lx = std::cos(q.yaw) * dx + std::sin(q.yaw) * dy,
              ly = -std::sin(q.yaw) * dx + std::cos(q.yaw) * dy;
        if (std::abs(lx) < q.l * .4f + .2f && std::abs(ly) < q.w * .4f + .2f) {
          duplicate = true;
          break;
        }
      }
    if (duplicate)
      continue;
    kept.push_back(b);
    int r = int((80 - b.x) / .4f), c = int((50 - b.y) / .4f);
    bool in = r >= 0 && r < 400 && c >= 0 && c < 250;
    Json obj = {{"class", b.cls == 0 ? "vehicle" : "vru"},
                {"score", b.sc},
                {"x", b.x},
                {"y", b.y},
                {"length", b.l},
                {"width", b.w},
                {"yaw", b.yaw}};
    if (in) {
      size_t i = size_t(r) * 250 + c;
      int k = 0;
      for (int j = 1; j < 3; ++j)
        if (traj[(36 + j) * 100000 + i] > traj[(36 + k) * 100000 + i])
          k = j;
      Json future = Json::array();
      for (int j = 0; j < 6; ++j)
        future.push_back({b.x + traj[(k * 12 + j * 2) * 100000 + i],
                          b.y + traj[(k * 12 + j * 2 + 1) * 100000 + i]});
      obj["future_xy"] = future;
      obj["stationary"] = stationary[i] > 0;
    }
    objects.push_back(obj);
  }
  return {{"frame", frame},
          {"coordinate_frame", "ego: x forward, y left, metres"},
          {"waypoint_dt_s", .5},
          {"ego_paths", paths},
          {"ego_probabilities", probs},
          {"ego_selected_mode", best},
          {"steer_rad", e[39]},
          {"accel_mps2", e[40]},
          {"brake_probability", 1 / (1 + std::exp(-double(e[41])))},
          {"objects", objects},
          {"note", "Prediction outputs; no actuator commands. Raw tensors "
                   "remain authoritative; visualization may apply smoothing."}};
}
Json capture(const Options &o, const Json &preflight) {
  require(!fs::exists(o.out), "Output directory already exists");
  size_t memAvailable = 0;
  std::istringstream mem(readText("/proc/meminfo"));
  std::string line;
  while (std::getline(mem, line))
    if (line.rfind("MemAvailable:", 0) == 0) {
      std::istringstream row(line);
      std::string key;
      row >> key >> memAvailable;
      memAvailable *= 1024;
    }
  require(memAvailable > 8ull * 1024 * 1024 * 1024,
          "Need at least 8 GiB available RAM for dataset capture");
  require(fs::space(o.root / "out").available > 7ull * 1024 * 1024 * 1024,
          "Need at least 7 GiB free disk");
  fs::create_directories(o.out / "predictions");
  double allStart = now();
  std::cout << "OUTPUT " << o.out << std::endl;
  Scene scene(o.scene, o.assets, o.frames, true);
  std::cout << "DECODED " << scene.frames.size() << " frames" << std::endl;
  Arrays specs;
  std::map<std::string, std::vector<uint8_t>> storage;
  Json timings = Json::array();
  double elapsed = 0, processCpu = 0;
  std::array<uint64_t, 2> cpuBefore{}, cpuAfter{};
  Json irqBefore, irqAfter;
  {
    Hybrid h(o.assets);
    size_t frameBytes = 0;
    for (auto &[n, t] : h.tails[0]->tensors)
      if (!t.input) {
        Array a;
        a.dtype = t.dtype;
        a.shape = t.shape;
        specs.emplace(n, a);
        storage[n].resize(t.bytes * scene.frames.size());
        frameBytes += t.bytes;
      }
    std::cout << "ALLOCATED_OUTPUTS " << frameBytes * scene.frames.size()
              << std::endl;
    for (int k = 0; k < 4; ++k)
      for (int slot = 0; slot < 2; ++slot) {
        h.prepare(scene.frames[0].rgb.data(), scene.frames[0].speed, slot);
        h.launch(slot);
        h.finish(slot);
      }
    for (auto &e : h.tails)
      e->capture();
    std::vector<double> prep, tail;
    for (int k = 0; k < 8; ++k) {
      double t = now();
      h.prepare(scene.frames[0].rgb.data(), scene.frames[0].speed, 0);
      prep.push_back((now() - t) * 1000);
      h.launch(0);
      tail.push_back(h.finish(0));
    }
    double prefixEstimate = percentile(prep, .5),
           tailEstimate = percentile(tail, .5);
    Telemetry monitor(o.out / "tegrastats.log");
    irqBefore = dlaActivity();
    cpuBefore = cpuTicks();
    double cpu0 = cpuSeconds();
    std::cout << "PIPELINE_START DLA0+DLA1 GPU; C++ only" << std::endl;
    double start = now();
    struct Pending {
      int frame, slot;
      double admitted, prefix;
    };
    Pending pending{};
    bool hasPending = false;
    auto finish = [&](Pending p) {
      double tailMs = h.finish(p.slot), completed = now();
      return Json{{"frame", p.frame},
                  {"latency_ms", (completed - p.admitted) * 1000},
                  {"prefix_ms", p.prefix},
                  {"gpu_tail_and_output_ms", tailMs},
                  {"admitted_at_ms", (p.admitted - start) * 1000},
                  {"completed_at_ms", (completed - start) * 1000}};
    };
    auto consume = [&](Pending p, const Json &row) {
      for (auto &[n, t] : h.tails[p.slot]->tensors)
        if (!t.input)
          std::memcpy(storage[n].data() + size_t(p.frame) * t.bytes, t.host,
                      t.bytes);
      timings.push_back(row);
    };
    for (size_t i = 0; i < scene.frames.size(); ++i) {
      int slot = i % 2;
      if (hasPending) {
        double delay = h.launchTimes[pending.slot] +
                       (tailEstimate - prefixEstimate - 3) / 1000 - now();
        if (delay > 0)
          std::this_thread::sleep_for(std::chrono::duration<double>(delay));
      }
      double admitted = now();
      h.prepare(scene.frames[i].rgb.data(), scene.frames[i].speed, slot);
      double prefix = (now() - admitted) * 1000;
      if (hasPending) {
        auto row = finish(pending);
        h.launch(slot);
        consume(pending, row);
        tailEstimate = .8 * tailEstimate +
                       .2 * row.at("gpu_tail_and_output_ms").get<double>();
        prefixEstimate = .8 * prefixEstimate + .2 * prefix;
      } else
        h.launch(slot);
      pending = {int(i), slot, admitted, prefix};
      hasPending = true;
    }
    if (hasPending) {
      auto row = finish(pending);
      consume(pending, row);
    }
    elapsed = now() - start;
    processCpu = cpuSeconds() - cpu0;
    cpuAfter = cpuTicks();
    irqAfter = dlaActivity();
    monitor.stop();
  }
  writeJson(o.out / "timing.json", timings);
  std::vector<double> latencies;
  for (auto &row : timings)
    latencies.push_back(row.at("latency_ms"));
  Json irqDelta = Json::object();
  for (int i = 0; i < 2; ++i) {
    auto key = "nvdla" + std::to_string(i);
    require(irqBefore.contains(key) && irqAfter.contains(key),
            "DLA IRQ telemetry unavailable");
    irqDelta[key] =
        irqAfter[key].get<uint64_t>() - irqBefore[key].get<uint64_t>();
    require(irqDelta[key].get<uint64_t>() >= scene.frames.size(),
            "DLA interrupt count too small");
  }
  Json metadata = {{"runtime", "C++17 TensorRT CUDA"},
                   {"version", "3.0.0"},
                   {"power_mode", preflight.at("power_mode")},
                   {"power_mode_label", preflight.at("power_mode_label")},
                   {"assets", preflight.at("verified_assets")},
                   {"scene", o.scene.string()},
                   {"camera_order", cameras},
                   {"dla_cores", {0, 1}},
                   {"cuda_graph", true},
                   {"output_specs", Json::object()}};
  for (auto &[n, a] : specs)
    metadata["output_specs"][n] = {
        {"dtype", a.dtype},
        {"shape", a.shape},
        {"bytes_per_frame", storage[n].size() / scene.frames.size()}};
  Json result = {
      {"success", false},
      {"frames", scene.frames.size()},
      {"metadata", metadata},
      {"power_mode_label", preflight.at("power_mode_label")},
      {"pipeline_throughput_fps", scene.frames.size() / elapsed},
      {"capture_elapsed_s", elapsed},
      {"average_completion_interval_ms", elapsed * 1000 / scene.frames.size()},
      {"inference_median_ms", percentile(latencies, .5)},
      {"inference_p95_ms", percentile(latencies, .95)},
      {"inference_p99_ms", percentile(latencies, .99)},
      {"process_cpu_seconds", processCpu},
      {"process_cpu_percent_one_core", 100 * processCpu / elapsed},
      {"process_cpu_percent_all_online_cores",
       100 * processCpu / elapsed / sysconf(_SC_NPROCESSORS_ONLN)},
      {"system_cpu_percent", 100.0 *
                                 (double(cpuAfter[0] - cpuBefore[0]) -
                                  double(cpuAfter[1] - cpuBefore[1])) /
                                 double(cpuAfter[0] - cpuBefore[0])},
      {"dla_irq_delta", irqDelta},
      {"timing_scope",
       "Predecoded input; CPU input copy, H2D, normalization, dual DLA, GPU "
       "tail, all 19 D2H outputs and RAM result copy. Excludes image decoding, "
       "allocation, engine initialization, output validation, saving, "
       "decoding, visualization and video encoding."},
      {"latency_scope", "Input admission to output ready; excludes camera "
                        "acquisition and pre-admission wait."}};
  std::cout << "PIPELINE_TIMING " << result.dump() << std::endl;
  std::ofstream structured(o.out / "decoded_results.jsonl");
  Json comparison = Json::array();
  bool exact = true;
  size_t tensorsCompared = 0;
  for (size_t i = 0; i < scene.frames.size(); ++i) {
    Arrays arrays;
    for (auto &[n, s] : specs) {
      Array a = s;
      size_t bytes = storage[n].size() / scene.frames.size();
      a.data.assign(storage[n].begin() + i * bytes,
                    storage[n].begin() + (i + 1) * bytes);
      if (a.dtype == "<f2") {
        for (size_t j = 0; j < a.data.size(); j += 2)
          require((u16(a.data.data() + j) & 0x7c00) != 0x7c00,
                  "Nonfinite output: " + n);
      } else if (a.dtype == "<f4")
        for (size_t j = 0; j < a.data.size(); j += 4) {
          float x;
          std::memcpy(&x, a.data.data() + j, 4);
          require(std::isfinite(x), "Nonfinite output: " + n);
        }
      arrays.emplace(n, std::move(a));
    }
    if (!o.reference.empty()) {
      auto ref = loadNpz(o.reference / "predictions" / (numbered(i) + ".npz"));
      require(ref.size() == arrays.size(), "Reference output set mismatch");
      for (auto &[n, a] : arrays) {
        auto &b = ref.at(n);
        bool same =
            a.shape == b.shape && a.dtype == b.dtype && a.data == b.data;
        ++tensorsCompared;
        if (!same) {
          exact = false;
          double maxError = 0;
          if (a.shape == b.shape)
            for (size_t j = 0; j < a.count(); ++j)
              maxError =
                  std::max(maxError, double(std::abs(a.value(j) - b.value(j))));
          comparison.push_back({{"frame", i},
                                {"output", n},
                                {"max_abs_error", maxError},
                                {"shape_match", a.shape == b.shape},
                                {"dtype_match", a.dtype == b.dtype}});
        }
      }
    }
    saveNpz(o.out / "predictions" / (numbered(i) + ".npz"), arrays);
    structured << decoded(arrays, scene.frames[i].index).dump() << '\n';
    if (i == 0 || i == scene.frames.size() / 2 ||
        i + 1 == scene.frames.size()) {
      auto reread = loadNpz(o.out / "predictions" / (numbered(i) + ".npz"));
      for (auto &[n, a] : arrays)
        require(a.data == reread.at(n).data, "Native NPZ roundtrip failed");
    }
    if (i % 20 == 0 || i + 1 == scene.frames.size())
      std::cout << "VALIDATED_SAVED " << i + 1 << "/" << scene.frames.size()
                << std::endl;
  }
  structured.close();
  require(bool(structured), "Decoded result write failed");
  auto after = runRead({"nvpmodel", "-q"});
  require(after == preflight.at("power_mode"),
          "Power mode changed during test");
  require(readText("/proc/sys/kernel/random/boot_id") ==
              preflight.at("boot_id"),
          "Boot ID changed");
  result["reference"] =
      o.reference.empty() ? Json(nullptr) : Json(o.reference.string());
  result["reference_compared_tensors"] = tensorsCompared;
  result["all_19_outputs_all_frames_bit_exact"] =
      o.reference.empty() ? Json(nullptr) : Json(exact);
  result["all_outputs_finite"] = true;
  result["whole_test_elapsed_s"] = now() - allStart;
  result["success"] = exact;
  result["mismatches"] = comparison;
  writeJson(o.out / "result.json", result);
  writeJson(o.out / "preflight.json", preflight);
  require(exact, "C++ outputs differ from reference; see result.json");
  std::cout << "COMPLETE " << scene.frames.size() << " frames, "
            << result.at("pipeline_throughput_fps") << " FPS" << std::endl;
  return result;
}
} // namespace md

int main(int argc, char **argv) {
  std::signal(SIGPIPE, SIG_IGN);
  cv::setNumThreads(1);
  md::fs::path output;
  try {
    auto o = md::options(argc, argv);
    output = o.out;
    auto preflight = md::check(o);
    if (o.action == "check")
      return 0;
    md::Lock lock(o.root / "out/.dla_pipeline.lock");
    if (o.action == "render") {
      auto result = md::readJson(o.out / "result.json");
      md::require(result.at("success").get<bool>(), "Capture did not pass");
      md::Scene scene(result.at("metadata").at("scene").get<std::string>(),
                      o.assets, result.at("frames").get<int>(), false);
      md::renderVideo(scene, o.out, o.assets / "NotoSansCJK-Bold.ttc");
      return 0;
    }
    auto result = md::capture(o, preflight);
    if (o.action == "video") {
      md::Scene scene(o.scene, o.assets, result.at("frames").get<int>(), false);
      md::renderVideo(scene, o.out, o.assets / "NotoSansCJK-Bold.ttc");
    }
    return 0;
  } catch (const std::exception &e) {
    std::cerr << "ERROR: " << e.what() << std::endl;
    if (!output.empty() && md::fs::is_directory(output))
      try {
        md::writeJson(output / "failure.json",
                      {{"success", false}, {"error", e.what()}});
      } catch (...) {
      }
    return 1;
  }
}
