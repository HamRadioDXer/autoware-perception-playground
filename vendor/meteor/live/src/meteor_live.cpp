// meteor_live -- multi-camera METEOR inference on the meteor_tap shm rings.
//
//   meteor_live --engine eng.engine --rig rig.json [--out debug.mp4] [--duration S]
//               [--dump DIR] [--result-shm /meteor_result] [--vehicle-shm /meteor_vehicle]
//
// Loop: snapshot every camera ring -> pick one frame per camera (frame_select.hpp:
// per hardware-sync group, stale cameras fed as zeros) -> copy into a pinned engine
// input slot -> infer -> decode -> publish /meteor_result. Inference starts as soon as
// a group delivers a newer frame than the last inference used (no queueing).
// --out renders the 12-task debug view in a side thread (frames dropped while busy).
// --dump writes lane map + raw ego vector for every inference whose cameras all
// carry the same hub sequence (replay: frame index + 1; validation, see tools/ref_dump.py).
#include "frame_select.hpp"
#include "meteor_live_channels.hpp"
#include "meteor_rt.hpp"
#include "render.hpp"
#include "results.hpp"
#include "rig.hpp"

#include <opencv2/opencv.hpp>

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <csignal>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <memory>
#include <mutex>
#include <set>
#include <thread>

namespace fs = std::filesystem;
using meteor_live::Pick;
using meteor_tap::NowNs;

namespace {

std::atomic<bool> g_stop{false};
void OnSignal(int) { g_stop = true; }

constexpr size_t kFrameBytes = METEOR_TAP_FRAME_BYTES;

// CHW RGB uint8 -> BGR Mat (for the debug renderer)
cv::Mat ToBgr(const uint8_t* chw) {
  cv::Mat m(METEOR_TAP_H, METEOR_TAP_W, CV_8UC3);
  const size_t plane = size_t(METEOR_TAP_W) * METEOR_TAP_H;
  for (size_t i = 0; i < plane; ++i) {
    m.data[3 * i] = chw[2 * plane + i];
    m.data[3 * i + 1] = chw[plane + i];
    m.data[3 * i + 2] = chw[i];
  }
  return m;
}

struct Stats {
  long n = 0, degraded_cam = 0, degraded_skew = 0, degraded_speed = 0, torn = 0;
  double infer_ms = 0, copy_ms = 0, inter_group_ms = 0, latency_ms = 0;
  void Reset() { *this = Stats{}; }
};

}  // namespace

int main(int argc, char** argv) {
  std::string engine, rig_path, out_path, dump_dir, result_shm = "/meteor_result", vehicle_shm = "/meteor_vehicle";
  double duration = 0;
  for (int i = 1; i < argc; ++i) {
    std::string a = argv[i];
    auto next = [&]() -> std::string {
      if (i + 1 >= argc) throw std::invalid_argument(a + " needs a value");
      return argv[++i];
    };
    if (a == "--engine") engine = next();
    else if (a == "--rig") rig_path = next();
    else if (a == "--out") out_path = next();
    else if (a == "--dump") dump_dir = next();
    else if (a == "--duration") duration = std::stod(next());
    else if (a == "--result-shm") result_shm = next();
    else if (a == "--vehicle-shm") vehicle_shm = next();
    else {
      std::fprintf(stderr, "unknown arg %s\n", a.c_str());
      return 2;
    }
  }
  if (engine.empty() || rig_path.empty()) {
    std::fprintf(stderr, "usage: meteor_live --engine E --rig rig.json [--out V.mp4] [--duration S] [--dump DIR]\n");
    return 2;
  }
  std::signal(SIGINT, OnSignal);
  std::signal(SIGTERM, OnSignal);

  // occ / flow / unknown / lane-graph heads are not consumed here: leave them on the device
  const std::set<std::string> skip = {"occ", "flow", "unk", "pl", "lg_pts", "lg_meta", "lg_adj", "bev_tok"};
  MeteorRT rt(engine, skip, /*nOutSlots=*/2, /*nInSlots=*/2);
  if (!rt.imgsAreU8()) {
    std::fprintf(stderr, "engine must take uint8 images (export with --uint8-in)\n");
    return 1;
  }
  const int N = int(rt.shapeOf("imgs")[1]);
  std::vector<std::string> cams(CAM_IN8, CAM_IN8 + N);
  const auto rig = meteor_live::LoadRig(rig_path, cams);
  std::fprintf(stderr, "[live] engine %s, %d camera slots, max_age %.0f ms, group_skew %.0f ms\n", engine.c_str(), N,
               rig.max_age_ms, rig.group_skew_ms);
  for (const auto& s : rig.slots)
    std::fprintf(stderr, "  %-17s %s\n", s.name.c_str(),
                 s.absent ? "absent (zero image)" : (s.shm + "  group " + (s.group.empty() ? "-" : s.group)).c_str());

  // ---- inputs ---------------------------------------------------------------
  std::vector<std::unique_ptr<meteor_tap::Reader>> readers(N);
  int64_t last_open_try = 0;
  auto refresh_readers = [&]() {
    const int64_t now = NowNs();
    if (now - last_open_try < 1000000000LL) return;
    last_open_try = now;
    for (int i = 0; i < N; ++i) {
      const auto& s = rig.slots[i];
      if (s.absent) continue;
      if (readers[i] && !readers[i]->Replaced()) continue;
      try {
        readers[i] = std::make_unique<meteor_tap::Reader>(s.shm, false);
        std::fprintf(stderr, "[live] %s: attached %s (source %s)\n", s.name.c_str(), s.shm.c_str(),
                     readers[i]->header()->source);
      } catch (const std::exception&) {
        readers[i].reset();
      }
    }
  };
  std::unique_ptr<meteor_live::ShmObject<MeteorVehicle>> vehicle;
  int64_t last_vehicle_try = 0;

  meteor_live::ResultWriter results(result_shm);
  if (!dump_dir.empty()) fs::create_directories(dump_dir);

  // ---- debug renderer ---------------------------------------------------------
  std::mutex rmx;
  std::condition_variable rcv;
  std::atomic<int> render_slot{-1};  // output slot held by the renderer, -1 = idle
  struct RenderJob { OutMap out; std::vector<cv::Mat> raw; float v0 = 0; double dt = 0, fps = 0; };
  RenderJob job;
  bool job_ready = false;
  std::thread renderer;
  cv::VideoWriter vw;
  if (!out_path.empty()) {
    if (fs::path(out_path).has_parent_path()) fs::create_directories(fs::path(out_path).parent_path());
    vw.open(out_path, cv::VideoWriter::fourcc('m', 'p', '4', 'v'), 10, {1920, 1080});
    renderer = std::thread([&] {
      while (true) {
        RenderJob j;
        {
          std::unique_lock<std::mutex> lk(rmx);
          rcv.wait(lk, [&] { return job_ready || g_stop.load(); });
          if (!job_ready) return;
          j = std::move(job);
          job_ready = false;
        }
        cv::Mat canvas = compose_frame(j.raw, cams, rig.K.data(), rig.Tc.data(), j.v0, j.out, j.dt, j.fps);
        vw.write(canvas);
        render_slot = -1;
      }
    });
  }

  // ---- main loop ----------------------------------------------------------------
  std::map<std::string, int64_t> prev_refs;
  Stats st;
  uint64_t frame_id = 0;
  int in_slot = 0;
  const int64_t t_start = NowNs();
  int64_t t_report = t_start;
  long dumps = 0, total = 0;
  while (!g_stop) {
    if (duration > 0 && (NowNs() - t_start) / 1e9 > duration) break;
    refresh_readers();

    // snapshot all rings
    std::vector<meteor_live::CamInput> in(N);
    for (int i = 0; i < N; ++i) {
      in[i].configured = !rig.slots[i].absent;
      in[i].group = rig.slots[i].group;
      if (!readers[i]) continue;
      in[i].readable = true;
      meteor_tap::Reader::Frame f[METEOR_TAP_RING];
      const int n = readers[i]->Snapshot(f);
      for (int k = 0; k < n; ++k)
        in[i].frames.push_back({f[k].index, f[k].seq, f[k].hub_sequence, f[k].capture_ts_ns});
    }
    const int64_t now = NowNs();
    auto sel = meteor_live::SelectFrames(in, now, int64_t(rig.max_age_ms * 1e6), int64_t(rig.group_skew_ms * 1e6));
    if (sel.group_ref_ns.empty() || !meteor_live::HasNewData(sel, prev_refs)) {
      std::this_thread::sleep_for(std::chrono::microseconds(500));
      continue;
    }
    prev_refs = sel.group_ref_ns;

    // copy the chosen frames into the pinned input slot (seqlock-checked)
    const int64_t tc0 = NowNs();
    auto* dst = static_cast<uint8_t*>(rt.inputSlot(in_slot));
    MeteorResultFrame* r = results.Begin();
    r->degraded = 0;
    for (int i = 0; i < N; ++i) {
      uint8_t* d = dst + size_t(i) * kFrameBytes;
      r->cam_ts_ns[i] = 0;
      r->cam_hub_seq[i] = 0;
      switch (sel.pick[i]) {
        case Pick::kAbsent: r->cam_state[i] = METEOR_CAM_ABSENT; break;
        case Pick::kStale: r->cam_state[i] = METEOR_CAM_STALE; break;
        case Pick::kNoShm: r->cam_state[i] = METEOR_CAM_NO_SHM; break;
        case Pick::kOk: r->cam_state[i] = METEOR_CAM_OK; break;
      }
      if (sel.pick[i] == Pick::kOk) {
        const auto& f = sel.frame[i];
        std::memcpy(d, readers[i]->pixels(f.index), kFrameBytes);
        meteor_tap::Reader::Frame chk;
        chk.index = f.index;
        chk.seq = f.seq;
        if (readers[i]->StillValid(chk)) {
          r->cam_ts_ns[i] = f.ts_ns;
          r->cam_hub_seq[i] = f.hub_sequence;
          continue;
        }
        r->cam_state[i] = METEOR_CAM_TORN;
        ++st.torn;
      }
      std::memset(d, 0, kFrameBytes);
      if (!rig.slots[i].absent) r->degraded |= METEOR_DEGRADED_CAMERA;
    }
    const double copy_ms = (NowNs() - tc0) / 1e6;
    if (sel.skew_exceeded) r->degraded |= METEOR_DEGRADED_GROUP_SKEW;

    // ego speed
    float v0 = float(rig.default_speed_mps);
    if (!vehicle && now - last_vehicle_try > 1000000000LL) {
      last_vehicle_try = now;
      try { vehicle = std::make_unique<meteor_live::ShmObject<MeteorVehicle>>(vehicle_shm, false); } catch (...) {}
    }
    float vs = 0;
    if (vehicle && meteor_live::ReadVehicle(vehicle->get(), int64_t(rig.speed_max_age_ms * 1e6), vs)) v0 = vs;
    else r->degraded |= METEOR_DEGRADED_SPEED;

    // infer into the output slot the renderer is not holding
    const int out_slot = render_slot.load() == 0 ? 1 : 0;
    const int64_t ti0 = NowNs();
    OutMap out = rt.infer(dst, rig.K.data(), rig.Tc.data(), v0, nullptr, out_slot);
    const double infer_ms = (NowNs() - ti0) / 1e6;

    r->frame_id = ++frame_id;
    r->capture_ts_ns = sel.oldest_ref_ns;
    r->inter_group_ms = float(sel.inter_group_ms);
    int gi = 0;
    for (const auto& [g, sk] : sel.group_skew_ms) if (gi < 2) r->group_skew_ms[gi++] = float(sk);
    r->v0 = v0;
    r->infer_ms = float(infer_ms);
    meteor_live::FillResult(out, *r);
    results.Publish();

    // validation dump: only when every used camera carries the same hub sequence
    if (!dump_dir.empty()) {
      uint64_t seq = 0;
      bool coherent = true;
      for (int i = 0; i < N; ++i) {
        if (r->cam_state[i] != METEOR_CAM_OK) { if (!rig.slots[i].absent) coherent = false; continue; }
        if (!seq) seq = r->cam_hub_seq[i];
        else if (r->cam_hub_seq[i] != seq) coherent = false;
      }
      if (coherent && seq) {
        const std::string base = dump_dir + "/f" + std::to_string(seq);
        cv::imwrite(base + "_lane.png", cv::Mat(METEOR_LANE_H, METEOR_LANE_W, CV_8UC1, r->lane));
        std::ofstream(base + "_ego.bin", std::ios::binary)
            .write(static_cast<const char*>(out.at("ego").ptr), 42 * sizeof(float));
        std::ofstream(base + ".json") << "{\"hub_seq\": " << seq << ", \"v0\": " << v0
                                      << ", \"n_objects\": " << r->n_objects << "}\n";
        ++dumps;
      }
    }

    // hand the frame to the renderer if it is idle
    if (vw.isOpened() && render_slot.load() < 0) {
      std::vector<cv::Mat> raw;
      for (int i = 0; i < N; ++i) raw.push_back(ToBgr(dst + size_t(i) * kFrameBytes));
      {
        std::lock_guard<std::mutex> lk(rmx);
        job.out = out;
        job.raw = std::move(raw);
        job.v0 = v0;
        job.dt = infer_ms;
        job.fps = total / std::max(1e-3, (NowNs() - t_start) / 1e9);
        job_ready = true;
        render_slot = out_slot;
      }
      rcv.notify_one();
    }
    in_slot ^= 1;

    // stats
    ++st.n;
    ++total;
    st.infer_ms += infer_ms;
    st.copy_ms += copy_ms;
    st.inter_group_ms += sel.inter_group_ms;
    st.latency_ms += (NowNs() - sel.oldest_ref_ns) / 1e6;
    st.degraded_cam += (r->degraded & METEOR_DEGRADED_CAMERA) != 0;
    st.degraded_skew += (r->degraded & METEOR_DEGRADED_GROUP_SKEW) != 0;
    st.degraded_speed += (r->degraded & METEOR_DEGRADED_SPEED) != 0;
    if (NowNs() - t_report > 2000000000LL) {
      const double secs = (NowNs() - t_report) / 1e9;
      std::string cs;
      for (int i = 0; i < N; ++i) cs += "-OSTN"[std::min<uint32_t>(r->cam_state[i], 4)];  // absent/ok/stale/torn/no-shm
      std::fprintf(stderr,
                   "[live] %.1f inf/s  infer %.1f ms  copy %.2f ms  capture->result %.1f ms  inter-group %.1f ms  "
                   "v0 %.2f  objs %u  cams[%s]  degraded cam/skew/speed %ld/%ld/%ld  torn %ld\n",
                   st.n / secs, st.infer_ms / st.n, st.copy_ms / st.n, st.latency_ms / st.n, st.inter_group_ms / st.n,
                   v0, r->n_objects, cs.c_str(), st.degraded_cam, st.degraded_skew, st.degraded_speed, st.torn);
      st.Reset();
      t_report = NowNs();
    }
  }
  g_stop = true;
  rcv.notify_all();
  if (renderer.joinable()) renderer.join();
  if (vw.isOpened()) vw.release();
  std::fprintf(stderr, "[live] done: %ld inferences, %ld validation dumps\n", total, dumps);
  return 0;
}
