#include "dla_runtime.hpp"
#include "dataset.hpp"
#include "live_input.hpp"
#include "results.hpp"
#include <csignal>
#include <deque>

namespace md {
namespace {
volatile std::sig_atomic_t stopLive = 0;
void stopSignal(int) { stopLive = 1; }
struct Options {
  fs::path assets, rig, report, reference, ready;
  fs::path root = "/home/jetson/meteor";
  std::string result = "/meteor_dla_result", vehicle = "/meteor_vehicle";
  double duration = 0, idleTimeout = 15;
  uint64_t frames = 0;
  bool replay = false, check = false, trace = false;
};
Options options(int argc, char **argv) {
  Options o;
  for (int i = 1; i < argc; ++i) {
    const std::string a = argv[i];
    if (a == "--help") {
      std::cout << "C++ live METEOR: DLA0 + DLA1 + GPU\n"
        "meteor_dla_live --assets DIR --rig FILE [--replay] [--check]\n"
        "  --duration SECONDS --frames N --idle-timeout SECONDS\n"
        "  --result-shm NAME --vehicle-shm NAME --report DIR [--trace]\n"
        "  --reference DATASET_RUN (replay validation only) --ready-file FILE\n"
        "No power-mode changes. Camera mode requires a vehicle calibration bundle.\n";
      std::exit(0);
    }
    if (a == "--replay") { o.replay = true; continue; }
    if (a == "--check") { o.check = true; continue; }
    if (a == "--trace") { o.trace = true; continue; }
    require(i + 1 < argc, "Missing option value: " + a);
    const std::string v = argv[++i];
    if (a == "--root") o.root = v;
    else if (a == "--assets") o.assets = v;
    else if (a == "--rig") o.rig = v;
    else if (a == "--report") o.report = v;
    else if (a == "--reference") o.reference = v;
    else if (a == "--ready-file") o.ready = v;
    else if (a == "--result-shm") o.result = v;
    else if (a == "--vehicle-shm") o.vehicle = v;
    else if (a == "--duration") o.duration = std::stod(v);
    else if (a == "--idle-timeout") o.idleTimeout = std::stod(v);
    else if (a == "--frames") {
      const auto n = std::stoll(v);
      require(n > 0, "--frames must be positive");
      o.frames = uint64_t(n);
    } else throw std::runtime_error("Unknown option: " + a);
  }
  if (o.assets.empty()) o.assets = o.root / "out/dla_live_cpp_v1";
  require(!o.rig.empty(), "--rig is required; camera roles must be explicit");
  require(std::isfinite(o.duration) && o.duration >= 0 &&
              std::isfinite(o.idleTimeout) && o.idleTimeout > 0,
          "Invalid duration/idle timeout");
  require(validShmName(o.result) && validShmName(o.vehicle) && o.result != o.vehicle,
          "Invalid result/vehicle shared-memory name");
  require(o.reference.empty() || o.replay, "--reference requires --replay");
  require(!o.trace || !o.report.empty(), "--trace requires --report");
  return o;
}

Json interrupts() {
  std::istringstream input(readText("/proc/interrupts"));
  std::string line;
  Json out = Json::object();
  while (std::getline(input, line))
    for (int core = 0; core < 2; ++core) {
      const auto name = "nvdla" + std::to_string(core);
      if (line.find(name) == std::string::npos) continue;
      std::istringstream row(line);
      std::string word;
      row >> word;
      uint64_t count = 0;
      while (row >> word) {
        if (word.find_first_not_of("0123456789") != std::string::npos) break;
        count += std::stoull(word);
      }
      out[name] = count;
    }
  return out;
}

struct DecodeViews {
  std::map<std::string, std::vector<float>> floats;
  OutMap views;
  DecodeViews() = default;
  void update(const Engine &e) {
    const std::map<std::string, std::vector<int64_t>> expected = {
      {"ego",{1,42}}, {"tl",{1,4}}, {"hm",{1,2,400,250}},
      {"reg",{1,6,400,250}}, {"stationary",{1,1,400,250}},
      {"traj",{1,39,400,250}}, {"lane",{1,800,500}}};
    for (const auto &[name, shape] : expected) {
      const auto &t = e.tensors.at(name);
      require(!t.input && t.shape == shape, "Unexpected live output layout: " + name);
      if (name == "lane") {
        require(t.type == nvinfer1::DataType::kUINT8, "Expected uint8 lane");
        views[name] = {t.host, t.type, t.shape};
      } else {
        require(t.type == nvinfer1::DataType::kHALF ||
                    t.type == nvinfer1::DataType::kFLOAT, "Expected floating output");
        const size_t count = t.bytes / (t.type == nvinfer1::DataType::kHALF ? 2 : 4);
        auto &v = floats[name];
        v.resize(count);
        cv::Mat src(1, int(count), t.type == nvinfer1::DataType::kHALF ? CV_16F : CV_32F, t.host);
        cv::Mat dst(1, int(count), CV_32F, v.data());
        src.convertTo(dst, CV_32F);
        require(cv::checkRange(dst), "Non-finite decoded output: " + name);
        views[name] = {v.data(), nvinfer1::DataType::kFLOAT, t.shape};
      }
    }
  }
};

struct Window {
  std::deque<double> values;
  void add(double x) { values.push_back(x); if (values.size() > 4096) values.pop_front(); }
  Json stats() const {
    if (values.empty()) return nullptr;
    std::vector<double> v(values.begin(), values.end());
    return {{"samples",v.size()}, {"median",percentile(v,.5)},
            {"p95",percentile(v,.95)}, {"max",*std::max_element(v.begin(),v.end())}};
  }
};
struct ReadyFile {
  fs::path path;
  ~ReadyFile() { if (!path.empty()) { std::error_code ec; fs::remove(path, ec); } }
};
} // namespace

int liveRun(const Options &o) {
  const auto cfg = liveConfig(o.assets, o.rig, o.replay);
  std::cout << "CALIBRATION_OK domain=" << (o.replay ? "dataset_replay" : "vehicle")
            << " sha256=" << cfg.calibrationSha << std::endl;
  if (o.check) return 0;
  LiveLock inferenceLock(o.root / "out/.dla_pipeline.lock");
  LiveLock resultLock(fs::path("/tmp") / ("meteor_dla" + o.result.substr(1) + ".lock"));
  for (const auto &s : cfg.rig.slots)
    require(s.absent || (s.shm != o.result && s.shm != o.vehicle),
            "Shared-memory channels must have distinct names");
  if (!o.report.empty()) {
    fs::create_directories(o.report);
    require(!fs::exists(o.report / "summary.json") &&
                !fs::exists(o.report / "timing.jsonl"), "Report directory already contains a run");
  }
  std::ofstream trace;
  if (o.trace) {
    trace.open(o.report / "timing.jsonl");
    require(bool(trace), "Cannot create timing trace");
  }
  std::unique_ptr<Scene> refScene;
  std::map<uint64_t, size_t> refIndex;
  if (!o.reference.empty()) {
    const auto info = readJson(o.reference / "result.json");
    refScene = std::make_unique<Scene>(
        info.at("metadata").at("scene").get<std::string>(), o.assets, 0, false);
    for (size_t i = 0; i < refScene->frames.size(); ++i)
      refIndex[uint64_t(refScene->frames[i].index) + 1] = i;
    for (const auto &s : cfg.rig.slots)
      require(!s.absent, "Exact dataset comparison requires all eight camera slots");
  }
  cudaCheck(cudaSetDeviceFlags(cudaDeviceScheduleBlockingSync | cudaDeviceMapHost));
  Hybrid h(o.assets);
  LiveInput input(cfg, o.vehicle);
  std::array<LivePacket, 2> packets;
  double prefixEstimate = 15, tailEstimate = 70;
  for (int repeat = 0; repeat < 2; ++repeat)
    for (int slot = 0; slot < 2; ++slot) {
      const auto start = now();
      h.prepare(packets[slot].rgb.data(), 0, slot);
      prefixEstimate = (now() - start) * 1000;
      h.launch(slot);
      tailEstimate = h.finish(slot);
    }
  for (auto &tail : h.tails) tail->capture();
  DecodeViews views;
  // Do not reset a result channel belonging to another live process.
  bool activeWriter = false;
  try {
    meteor_live::ShmObject<MeteorResultHeader> old(o.result, false);
    const auto *header = old.get();
    activeWriter = meteor_tap::Load(&header->magic) == METEOR_RESULT_MAGIC &&
                   header->owner_pid > 0 &&
                   (kill(header->owner_pid, 0) == 0 || errno == EPERM);
  } catch (const std::exception &) {}
  require(!activeWriter, "Result channel already has a live writer");
  meteor_live::ResultWriter writer(o.result);
  ReadyFile ready;
  if (!o.ready.empty()) {
    require(!fs::exists(o.ready), "Ready file already exists");
    writeJson(o.ready, {{"pid",getpid()}, {"mode",o.replay?"replay":"camera"},
                       {"calibration_sha256",cfg.calibrationSha}});
    ready.path = o.ready;
  }
  const auto irqBefore = interrupts();
  const double start = now();
  double lastInput = start, lastPrint = start;
  double firstAdmission = 0, firstPublication = 0, lastPublication = 0;
  uint64_t submitted = 0, completed = 0, compared = 0, speedDegraded = 0;
  uint64_t mismatchCount = 0;
  std::set<uint64_t> referenceSequences;
  int pending = -1, nextSlot = 0;
  bool timeout = false;
  Window admissionLatency, ptsLatency, tailLatency, prefixLatency, decodeLatency;
  std::cout << "READY DLA0+DLA1+GPU; latest frames; input="
            << (o.replay ? "REPLAY" : "CAMERA") << " result=" << o.result << std::endl;

  auto publish = [&](int slot, double tailMs, int64_t outputsReadyNs) {
    const auto &p = packets[slot];
    if (refScene) {
      const auto seq = p.sequences[0];
      require(seq && std::all_of(p.sequences.begin(), p.sequences.end(),
                  [&](auto s) { return s == seq; }), "Reference input is not a coherent frame set");
      require(!(p.degraded & METEOR_DEGRADED_SPEED) && refIndex.count(seq),
              "Reference input speed/frame unavailable");
      const size_t index = refIndex.at(seq);
      require(p.speed == refScene->frames[index].speed, "Replay speed differs from reference frame");
      auto ref = loadNpz(o.reference / "predictions" / (numbered(index) + ".npz"));
      require(ref.size() == 19, "Reference output set mismatch");
      for (const auto &[name,t] : h.tails[slot]->tensors) {
        if (t.input) continue;
        const auto &a = ref.at(name);
        const bool equal = a.shape == t.shape && a.dtype == t.dtype &&
                           a.data.size() == t.bytes &&
                           std::memcmp(a.data.data(), t.host, t.bytes) == 0;
        ++compared;
        if (!equal) {
          ++mismatchCount;
          std::cerr << "MISMATCH frame=" << index << " tensor=" << name << std::endl;
        }
      }
      referenceSequences.insert(seq);
    }
    const auto decodeStart = meteor_tap::NowNs();
    views.update(*h.tails[slot]);
    auto *r = writer.Begin();
    r->frame_id = completed + 1;
    r->capture_ts_ns = p.oldestTs;
    r->degraded = p.degraded;
    r->v0 = p.speed;
    r->inter_group_ms = p.interGroupMs;
    r->infer_ms = float((outputsReadyNs - p.admittedNs) / 1e6);
    std::copy(p.timestamps.begin(),p.timestamps.end(),r->cam_ts_ns);
    std::copy(p.sequences.begin(),p.sequences.end(),r->cam_hub_seq);
    std::copy(p.states.begin(),p.states.end(),r->cam_state);
    std::copy(p.groupSkew.begin(),p.groupSkew.end(),r->group_skew_ms);
    meteor_live::FillResult(views.views, *r);
    writer.Publish();
    ++completed;
    lastPublication = r->publish_ts_ns / 1e9;
    if (!firstPublication) firstPublication = lastPublication;
    speedDegraded += (p.degraded & METEOR_DEGRADED_SPEED) != 0;
    const double endToEnd = (r->publish_ts_ns - p.oldestTs) / 1e6;
    const double decoding = (r->publish_ts_ns - decodeStart) / 1e6;
    admissionLatency.add(r->infer_ms); ptsLatency.add(endToEnd);
    tailLatency.add(tailMs); prefixLatency.add(p.prefixMs); decodeLatency.add(decoding);
    if (trace) {
      trace << Json{{"frame",completed}, {"hub_sequences",p.sequences},
          {"camera_timestamps_ns",p.timestamps}, {"v0",p.speed}, {"degraded",p.degraded},
          {"admission_to_outputs_ms",r->infer_ms}, {"prefix_ms",p.prefixMs},
          {"gpu_tail_and_output_ms",tailMs}, {"decode_publish_ms",decoding},
          {"oldest_pts_to_publish_ms",endToEnd},
          {"publish_ts_ns",r->publish_ts_ns}}.dump() << '\n';
      require(bool(trace), "Timing trace write failed");
    }
    if (now() - lastPrint >= 2) {
      std::cout << "LIVE frames=" << completed << " fps=" << completed/(now()-start)
                << " inference_ms=" << r->infer_ms << " pts_to_result_ms=" << endToEnd
                << " objects=" << r->n_objects << " speed_degraded=" << speedDegraded
                << " compared=" << compared << std::endl;
      lastPrint = now();
    }
  };
  auto finishPending = [&]() {
    const int slot = pending;
    const double ms = h.finish(slot);
    const auto finished = meteor_tap::NowNs();
    pending = -1;
    publish(slot, ms, finished);
    tailEstimate = .8 * tailEstimate + .2 * ms;
  };
  while (!stopLive && (!o.duration || now()-start < o.duration)) {
    if (o.frames && submitted >= o.frames) break;
    if (pending >= 0) {
      const auto query = cudaStreamQuery(h.tails[pending]->stream);
      if (query == cudaSuccess) finishPending();
      else {
        require(query == cudaErrorNotReady, "GPU stream failed");
        // Admit the newest camera set just before DLA can overlap the final
        // portion of the previous tail. There is no growing frame queue.
        const double prepAt = h.launchTimes[pending] +
                              std::max(0.0,tailEstimate-prefixEstimate-3)/1000;
        if (now() < prepAt) {
          std::this_thread::sleep_for(std::chrono::milliseconds(1));
          continue;
        }
      }
    }
    auto &packet = packets[nextSlot];
    if (!input.next(packet)) {
      if (now()-lastInput > o.idleTimeout) {
        timeout = true;
        std::cerr << "INPUT_TIMEOUT: no complete fresh camera group; inference paused\n";
        std::cerr << "CAMERA_STATES " << Json(input.states).dump() << '\n';
        break;
      }
      std::this_thread::sleep_for(std::chrono::milliseconds(1));
      continue;
    }
    packet.slot = nextSlot;
    lastInput = now();
    if (!firstAdmission) firstAdmission = packet.admittedNs / 1e9;
    h.prepare(packet.rgb.data(), packet.speed, nextSlot);
    packet.prefixMs = (meteor_tap::NowNs()-packet.admittedNs)/1e6;
    prefixEstimate = .8*prefixEstimate + .2*packet.prefixMs;
    if (pending >= 0) {
      const int previous = pending;
      const double ms = h.finish(previous);
      const auto finished = meteor_tap::NowNs();
      h.launch(nextSlot);
      pending = nextSlot;
      publish(previous, ms, finished);
      tailEstimate = .8*tailEstimate + .2*ms;
    } else {
      h.launch(nextSlot);
      pending = nextSlot;
    }
    ++submitted;
    nextSlot ^= 1;
  }
  if (pending >= 0) finishPending();
  const double elapsed = now()-start;
  const auto irqAfter = interrupts();
  Json irqDelta = Json::object();
  bool dlaVerified = true;
  for (int i = 0; i < 2; ++i) {
    const auto name = "nvdla" + std::to_string(i);
    if (!irqBefore.contains(name) || !irqAfter.contains(name)) {
      irqDelta[name] = nullptr; dlaVerified = false;
    } else {
      const auto d = irqAfter.at(name).get<uint64_t>() - irqBefore.at(name).get<uint64_t>();
      irqDelta[name] = d;
      dlaVerified &= d >= completed;
    }
  }
  const bool success = completed > 0 && !timeout && !mismatchCount && dlaVerified &&
                       (!o.frames || completed == o.frames);
  Json summary = {
    {"success",success}, {"runtime","C++17 TensorRT dual DLA live"}, {"input_kind",o.replay?"replay":"camera"},
    {"calibration_sha256",cfg.calibrationSha}, {"frames",completed}, {"elapsed_s",elapsed},
    {"throughput_fps",elapsed>0?completed/elapsed:0}, {"dla_irq_delta",irqDelta},
    {"steady_result_hz",completed>1?(completed-1)/(lastPublication-firstPublication):0},
    {"initial_input_wait_s",firstAdmission?firstAdmission-start:elapsed},
    {"dla_activity_verified",dlaVerified}, {"input_timeout",timeout},
    {"speed_degraded_frames",speedDegraded}, {"reference_tensors_compared",compared},
    {"reference_enabled",bool(refScene)},
    {"reference_unique_frames",referenceSequences.size()}, {"reference_mismatches",mismatchCount},
    {"rejected_poll_iterations",input.rejectedGroups}, {"torn_groups",input.tornGroups},
    {"last_camera_states",input.states},
    {"skipped_source_frames_sum_across_cameras",input.skippedSourceFrames},
    {"admission_to_outputs_ms",admissionLatency.stats()},
    {"oldest_pts_to_publish_ms",ptsLatency.stats()}, {"gpu_tail_and_output_ms",tailLatency.stats()},
    {"prefix_ms",prefixLatency.stats()}, {"decode_publish_ms",decodeLatency.stats()},
    {"latency_window","Most recent up to 4096 results; PTS is not exposure timestamp"},
    {"timing_scope","Throughput includes input selection/copy, DLA+GPU, all 19 D2H outputs, "
       "selected-head decoding and result publication. Excludes engine warmup and camera acquisition. "
       "If --reference is used it also includes synchronous reference IO/comparison; do not benchmark it."},
    {"result_shm",o.result}, {"camera_order",liveCameras},
    {"power_mode",runRead({"nvpmodel","-q"})}
  };
  if (!o.report.empty()) writeJson(o.report / "summary.json", summary);
  std::cout << "SUMMARY " << summary.dump() << std::endl;
  return success ? 0 : 1;
}
} // namespace md

int main(int argc, char **argv) {
  try {
    std::signal(SIGINT, md::stopSignal);
    std::signal(SIGTERM, md::stopSignal);
    return md::liveRun(md::options(argc, argv));
  } catch (const std::exception &e) {
    std::cerr << "METEOR DLA live error: " << e.what() << '\n';
    return 1;
  }
}
