// tap_read -- inspect meteor_tap shm rings from another process (diagnostics only).
//
//   tap_read [--seconds N] [--dump DIR] /meteor_cam_CAM_FRONT_WIDE [/meteor_cam_... ...]
//
// Prints once per second for every ring: frames/s, age of the newest frame,
// writer process liveness and the capture-timestamp spread across rings.
// --dump writes the newest frame of each ring as DIR/<slot>.png (seqlock-checked).
#include "meteor_tap_ring.hpp"

#include <opencv2/imgcodecs.hpp>

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <memory>
#include <thread>
#include <vector>

using meteor_tap::Reader;

static bool Newest(const Reader& r, Reader::Frame& out) {
  Reader::Frame f[METEOR_TAP_RING];
  const int n = r.Snapshot(f);
  if (!n) return false;
  out = *std::max_element(f, f + n, [](auto& a, auto& b) { return a.capture_ts_ns < b.capture_ts_ns; });
  return true;
}

static bool Dump(const Reader& r, const std::string& dir) {
  for (int attempt = 0; attempt < 5; ++attempt) {
    Reader::Frame f;
    if (!Newest(r, f)) return false;
    std::vector<uint8_t> chw(r.pixels(f.index), r.pixels(f.index) + METEOR_TAP_FRAME_BYTES);
    if (!r.StillValid(f)) continue;  // writer overwrote it during the copy
    cv::Mat bgr(METEOR_TAP_H, METEOR_TAP_W, CV_8UC3);
    const size_t plane = size_t(METEOR_TAP_W) * METEOR_TAP_H;
    for (size_t i = 0; i < plane; ++i) {
      bgr.data[3 * i + 0] = chw[2 * plane + i];
      bgr.data[3 * i + 1] = chw[plane + i];
      bgr.data[3 * i + 2] = chw[i];
    }
    const std::string path = dir + "/" + r.header()->slot_name + ".png";
    cv::imwrite(path, bgr);
    std::printf("  dumped %s (hub seq %llu)\n", path.c_str(), (unsigned long long)f.hub_sequence);
    return true;
  }
  return false;
}

int main(int argc, char** argv) {
  int seconds = 5;
  std::string dump;
  std::vector<std::string> names;
  for (int i = 1; i < argc; ++i) {
    std::string a = argv[i];
    if (a == "--seconds" && i + 1 < argc) seconds = std::stoi(argv[++i]);
    else if (a == "--dump" && i + 1 < argc) dump = argv[++i];
    else names.push_back(a);
  }
  if (names.empty()) {
    std::fprintf(stderr, "usage: tap_read [--seconds N] [--dump DIR] /meteor_cam_<SLOT> ...\n");
    return 2;
  }
  std::vector<std::unique_ptr<Reader>> readers;
  for (auto& n : names) {
    try {
      readers.push_back(std::make_unique<Reader>(n, false));
    } catch (const std::exception& e) {
      std::fprintf(stderr, "%s\n", e.what());
      return 1;
    }
  }
  std::vector<uint64_t> last(readers.size());
  for (size_t i = 0; i < readers.size(); ++i) last[i] = meteor_tap::Load(&const_cast<MeteorTapHeader*>(readers[i]->header())->write_count);
  for (int s = 0; s < seconds; ++s) {
    std::this_thread::sleep_for(std::chrono::seconds(1));
    const int64_t now = meteor_tap::NowNs();
    int64_t tmin = INT64_MAX, tmax = INT64_MIN;
    for (size_t i = 0; i < readers.size(); ++i) {
      auto& r = *readers[i];
      const uint64_t wc = meteor_tap::Load(&const_cast<MeteorTapHeader*>(r.header())->write_count);
      Reader::Frame f;
      const bool ok = Newest(r, f);
      std::printf("%-18s src=%-8s fps=%5.1f age=%7.1f ms luma=%5.1f health=%u writer=%s%s\n",
                  r.header()->slot_name, r.header()->source, double(wc - last[i]),
                  ok ? (now - f.capture_ts_ns) / 1e6 : -1.0, ok ? f.mean_luma : 0.f,
                  ok ? f.health_flags : 0, r.OwnerAlive() ? "alive" : "DEAD",
                  r.Replaced() ? " (shm replaced: reopen)" : "");
      last[i] = wc;
      if (ok) {
        tmin = std::min(tmin, f.capture_ts_ns);
        tmax = std::max(tmax, f.capture_ts_ns);
      }
    }
    if (readers.size() > 1 && tmin <= tmax)
      std::printf("  newest-frame capture spread across rings: %.1f ms\n", (tmax - tmin) / 1e6);
  }
  if (!dump.empty())
    for (auto& r : readers) Dump(*r, dump);
  return 0;
}
