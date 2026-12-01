// meteor_replay_feed -- play a METEOR scene into the meteor_tap shm rings, like the
// camera hubs would, so meteor_live can be tested end to end without cameras.
//
//   meteor_replay_feed --scene DIR --rig rig.json [--fps 10] [--group-offset-ms 12]
//                      [--loop] [--frames N] [--drop SLOT]...
//
// Every configured (non-absent) rig slot gets its own ring. Per scene frame k, the
// slots of group "A" are stamped t_k, the slots of every further group t_k + offset
// (and written that much later), modelling two hardware-synced groups that are not
// synced with each other. hub_sequence = scene frame index + 1 (meteor_live --dump uses
// it to recognise coherent input sets). Ego speed from ego_motion.npz goes to
// /meteor_vehicle. --drop SLOT stops feeding a slot (camera-failure test).
#include "meteor_live_channels.hpp"
#include "meteor_tap_ring.hpp"
#include "npz.hpp"

#include <nlohmann/json.hpp>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>

#include <atomic>
#include <chrono>
#include <csignal>
#include <cstdio>
#include <fstream>
#include <map>
#include <memory>
#include <set>
#include <thread>

using json = nlohmann::json;
using meteor_tap::NowNs;

static std::atomic<bool> g_stop{false};
static void OnSignal(int) { g_stop = true; }

static void ToChw(const cv::Mat& bgr, uint8_t* dst) {
  const size_t plane = size_t(METEOR_TAP_W) * METEOR_TAP_H;
  for (size_t i = 0; i < plane; ++i) {
    dst[i] = bgr.data[3 * i + 2];
    dst[plane + i] = bgr.data[3 * i + 1];
    dst[2 * plane + i] = bgr.data[3 * i];
  }
}

int main(int argc, char** argv) {
  std::string scene, rig_path;
  double fps = 10, offset_ms = 12;
  bool loop = false;
  long max_frames = 0;
  std::set<std::string> drop;
  for (int i = 1; i < argc; ++i) {
    std::string a = argv[i];
    auto next = [&]() { return std::string(argv[++i]); };
    if (a == "--scene") scene = next();
    else if (a == "--rig") rig_path = next();
    else if (a == "--fps") fps = std::stod(next());
    else if (a == "--group-offset-ms") offset_ms = std::stod(next());
    else if (a == "--loop") loop = true;
    else if (a == "--frames") max_frames = std::stol(next());
    else if (a == "--drop") drop.insert(next());
    else { std::fprintf(stderr, "unknown arg %s\n", a.c_str()); return 2; }
  }
  if (scene.empty() || rig_path.empty()) {
    std::fprintf(stderr, "usage: meteor_replay_feed --scene DIR --rig rig.json [--fps 10] [--group-offset-ms 12] [--loop]\n");
    return 2;
  }
  std::signal(SIGINT, OnSignal);
  std::signal(SIGTERM, OnSignal);

  json man = json::parse(std::ifstream(scene + "/manifest.json"));
  json rig = json::parse(std::ifstream(rig_path));
  struct Feed { std::string slot, group; std::unique_ptr<meteor_tap::Writer> w; };
  std::vector<Feed> feeds;
  for (auto it = rig["slots"].begin(); it != rig["slots"].end(); ++it) {
    if (it->value("absent", false)) continue;
    Feed f;
    f.slot = it.key();
    f.group = it->value("group", std::string("A"));
    f.w = std::make_unique<meteor_tap::Writer>(it->value("shm", "/meteor_cam_" + f.slot), f.slot, "replay", false);
    feeds.push_back(std::move(f));
  }
  std::vector<float> v0s;
  try {
    auto z = npz_load(scene + "/ego_motion.npz");
    if (z.count("v0")) v0s = z["v0"].data;
  } catch (...) {
    std::fprintf(stderr, "[replay] no ego_motion.npz v0: speed 0\n");
  }
  meteor_live::VehicleWriter vehicle("/meteor_vehicle", "replay");

  const auto& frames = man["frames"];
  std::fprintf(stderr, "[replay] %s: %zu frames, %zu slots, %.1f fps, group offset %.1f ms\n",
               man.value("scene", std::string("?")).c_str(), frames.size(), feeds.size(), fps, offset_ms);
  const auto period = std::chrono::nanoseconds(int64_t(1e9 / fps));
  auto tick = std::chrono::steady_clock::now();
  long written = 0;
  std::vector<uint8_t> chw(METEOR_TAP_FRAME_BYTES);
  do {
    for (size_t k = 0; k < frames.size() && !g_stop; ++k) {
      if (max_frames && written >= max_frames) { g_stop = true; break; }
      const auto& fr = frames[k];
      const long fidx = fr.value("frame", long(k));
      // decode first, then publish group by group at the modelled trigger times
      std::map<std::string, cv::Mat> img;
      for (auto& f : feeds) {
        cv::Mat m = cv::imread(scene + "/" + fr["imgs"][f.slot].get<std::string>());
        if (m.empty()) { std::fprintf(stderr, "[replay] missing image %s frame %ld\n", f.slot.c_str(), fidx); continue; }
        if (m.cols != int(METEOR_TAP_W) || m.rows != int(METEOR_TAP_H))
          cv::resize(m, m, {int(METEOR_TAP_W), int(METEOR_TAP_H)}, 0, 0, cv::INTER_AREA);
        img[f.slot] = m;
      }
      std::this_thread::sleep_until(tick);
      const int64_t t_a = NowNs();
      std::map<std::string, int> group_rank;  // groups in name order: "A" at t_k, the next at t_k + offset, ...
      {
        std::set<std::string> groups;
        for (auto& f : feeds) groups.insert(f.group);
        for (const auto& g : groups) group_rank[g] = int(group_rank.size());
      }
      for (int rank = 0; rank < int(group_rank.size()); ++rank) {
        const int64_t ts = t_a + int64_t(rank * offset_ms * 1e6);
        while (NowNs() < ts) std::this_thread::sleep_for(std::chrono::microseconds(200));
        for (auto& f : feeds) {
          if (group_rank[f.group] != rank || drop.count(f.slot) || !img.count(f.slot)) continue;
          ToChw(img[f.slot], chw.data());
          auto lease = f.w->Begin();
          std::memcpy(lease.host, chw.data(), chw.size());
          f.w->Commit(lease, uint64_t(fidx) + 1 /* hub_sequence = frame + 1 */, ts, 1 /*CAMERA_HEALTH_SAMPLED*/, 100.f);
        }
      }
      vehicle.Write(fidx < (long)v0s.size() ? v0s[fidx] : 0.f);
      ++written;
      tick += period;
      if (std::chrono::steady_clock::now() > tick + 4 * period) tick = std::chrono::steady_clock::now();
    }
  } while (loop && !g_stop);
  std::fprintf(stderr, "[replay] wrote %ld frame sets\n", written);
  return 0;
}
