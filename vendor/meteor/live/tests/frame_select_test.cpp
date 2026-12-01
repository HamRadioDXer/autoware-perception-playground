// Unit tests for frame_select.hpp (no GPU, no shm).
#include "frame_select.hpp"

#include <cstdio>

using namespace meteor_live;

static int fails = 0;
#define EXPECT(c) do { if (!(c)) { std::printf("FAIL line %d: %s\n", __LINE__, #c); ++fails; } } while (0)

static CamInput Cam(const std::string& g, std::vector<int64_t> ts_ms) {
  CamInput c;
  c.configured = c.readable = true;
  c.group = g;
  uint32_t i = 0;
  for (auto t : ts_ms) c.frames.push_back({i++, 2 * (t + 1), uint64_t(t), t * 1000000});
  return c;
}

int main() {
  const int64_t ms = 1000000;
  {  // two synced groups, B lagging A by 12 ms; one A camera one trigger behind
    std::vector<CamInput> cams = {Cam("A", {900, 933, 966, 1000}), Cam("A", {900, 933, 966, 1000}),
                                  Cam("A", {866, 900, 933, 966}),  Cam("B", {912, 945, 978}),
                                  Cam("B", {912, 945, 978}), CamInput{}};
    auto s = SelectFrames(cams, 1010 * ms, 150 * ms, 10 * ms);
    EXPECT(s.group_ref_ns["A"] == 966 * ms);  // oldest newest-frame in A
    EXPECT(s.frame[0].ts_ns == 966 * ms && s.frame[1].ts_ns == 966 * ms && s.frame[2].ts_ns == 966 * ms);
    EXPECT(s.group_ref_ns["B"] == 978 * ms);
    EXPECT(!s.skew_exceeded);
    EXPECT(s.inter_group_ms == 12.0);
    EXPECT(s.pick[5] == Pick::kAbsent);
  }
  {  // a stale camera is excluded and does not drag the group back
    std::vector<CamInput> cams = {Cam("A", {966, 1000}), Cam("A", {500, 533})};
    auto s = SelectFrames(cams, 1010 * ms, 150 * ms, 10 * ms);
    EXPECT(s.pick[1] == Pick::kStale);
    EXPECT(s.group_ref_ns["A"] == 1000 * ms);
  }
  {  // sync broken inside a group -> skew flag
    std::vector<CamInput> cams = {Cam("A", {1000}), Cam("A", {980})};
    auto s = SelectFrames(cams, 1010 * ms, 150 * ms, 10 * ms);
    EXPECT(s.skew_exceeded);
    EXPECT(s.group_skew_ms["A"] == 20.0);
  }
  {  // ungrouped cameras form their own groups; no shm -> kNoShm
    CamInput dead;
    dead.configured = true;
    std::vector<CamInput> cams = {Cam("", {1000}), Cam("", {990}), dead};
    auto s = SelectFrames(cams, 1010 * ms, 150 * ms, 10 * ms);
    EXPECT(s.group_ref_ns.size() == 2);
    EXPECT(!s.skew_exceeded);
    EXPECT(s.pick[2] == Pick::kNoShm);
  }
  {  // HasNewData only when a group advances
    std::vector<CamInput> cams = {Cam("A", {1000}), Cam("B", {1005})};
    auto s = SelectFrames(cams, 1010 * ms, 150 * ms, 10 * ms);
    EXPECT(HasNewData(s, {}));
    EXPECT(!HasNewData(s, s.group_ref_ns));
    auto prev = s.group_ref_ns;
    prev["B"] -= 1;
    EXPECT(HasNewData(s, prev));
  }
  std::printf("%s\n", fails ? "frame_select_test FAIL" : "frame_select_test PASS");
  return fails ? 1 : 0;
}
