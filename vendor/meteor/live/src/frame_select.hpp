#pragma once
// Picks one frame per camera for one METEOR inference (pure logic, unit-tested).
//
// Cameras belong to hardware-synchronised groups (e.g. video0-3 = A, video4-7 = B);
// groups are not synchronised with each other. Per group:
//   1. cameras whose newest frame is older than max_age are "stale" (fed as zeros);
//   2. ref = the OLDEST of the fresh cameras' newest timestamps -- the latest
//      trigger every fresh camera of the group has already delivered;
//   3. every fresh camera takes its ring frame closest to ref; a residual
//      |ts - ref| > group_skew flags the group (sync broken or a dropped trigger).
// A camera without a group forms a group of its own.
#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <limits>
#include <map>
#include <string>
#include <vector>

namespace meteor_live {

struct RingFrame {   // one readable ring entry
  uint32_t index = 0;
  uint64_t seq = 0, hub_sequence = 0;
  int64_t ts_ns = 0;
};

struct CamInput {
  bool configured = false;      // slot is wired to a camera
  bool readable = false;        // its shm ring is open
  std::string group;            // "" = own group
  std::vector<RingFrame> frames;
};

enum class Pick { kAbsent, kOk, kStale, kNoShm };

struct Selection {
  std::vector<Pick> pick;
  std::vector<RingFrame> frame;      // valid where pick == kOk
  std::map<std::string, int64_t> group_ref_ns;
  std::map<std::string, double> group_skew_ms;  // max |ts - ref| inside the group
  bool skew_exceeded = false;
  double inter_group_ms = 0;         // spread of group references
  int64_t oldest_ref_ns = 0;
};

inline Selection SelectFrames(const std::vector<CamInput>& cams, int64_t now_ns, int64_t max_age_ns,
                              int64_t group_skew_ns) {
  const size_t n = cams.size();
  Selection s;
  s.pick.assign(n, Pick::kAbsent);
  s.frame.assign(n, RingFrame{});
  auto group_of = [&](size_t i) { return cams[i].group.empty() ? "#" + std::to_string(i) : cams[i].group; };

  std::map<std::string, std::vector<size_t>> fresh;  // group -> fresh camera indices
  std::vector<int64_t> newest(n, 0);
  for (size_t i = 0; i < n; ++i) {
    if (!cams[i].configured) continue;
    if (!cams[i].readable) { s.pick[i] = Pick::kNoShm; continue; }
    int64_t t = std::numeric_limits<int64_t>::min();
    for (const auto& f : cams[i].frames) t = std::max(t, f.ts_ns);
    if (cams[i].frames.empty() || now_ns - t > max_age_ns) { s.pick[i] = Pick::kStale; continue; }
    newest[i] = t;
    fresh[group_of(i)].push_back(i);
  }
  int64_t ref_min = std::numeric_limits<int64_t>::max(), ref_max = std::numeric_limits<int64_t>::min();
  for (const auto& [g, idx] : fresh) {
    int64_t ref = std::numeric_limits<int64_t>::max();
    for (size_t i : idx) ref = std::min(ref, newest[i]);
    double skew = 0;
    for (size_t i : idx) {
      const RingFrame* best = nullptr;
      int64_t bd = std::numeric_limits<int64_t>::max();
      for (const auto& f : cams[i].frames) {
        const int64_t d = std::llabs(f.ts_ns - ref);
        if (d < bd) { bd = d; best = &f; }
      }
      s.pick[i] = Pick::kOk;
      s.frame[i] = *best;
      skew = std::max(skew, bd / 1e6);
    }
    s.group_ref_ns[g] = ref;
    s.group_skew_ms[g] = skew;
    if (skew * 1e6 > group_skew_ns) s.skew_exceeded = true;
    ref_min = std::min(ref_min, ref);
    ref_max = std::max(ref_max, ref);
  }
  if (!fresh.empty()) {
    s.inter_group_ms = (ref_max - ref_min) / 1e6;
    s.oldest_ref_ns = ref_min;
  }
  return s;
}

// True if some group advanced past what the previous inference used.
inline bool HasNewData(const Selection& cur, const std::map<std::string, int64_t>& prev_refs) {
  for (const auto& [g, ref] : cur.group_ref_ns) {
    auto it = prev_refs.find(g);
    if (it == prev_refs.end() || ref > it->second) return true;
  }
  return false;
}

}  // namespace meteor_live
