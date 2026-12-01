#pragma once
// Engine outputs -> MeteorResultFrame (objects, planner, traffic light, lane map).
// Thresholds follow deploy/cpp/render.cpp (vehicle 0.35 / VRU 0.15, stationary logit > 0,
// trajectory fallback |wp6| < 0.5 m) and deploy/runtime.py _box_nms (centre-in-box NMS).
#include "decode.hpp"
#include "meteor_live_shm.h"
#include "meteor_rt.hpp"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <stdexcept>

namespace meteor_live {

inline const TensorView& Out(const OutMap& out, const char* nm) {
  auto it = out.find(nm);
  if (it == out.end()) throw std::runtime_error(std::string("engine output missing: ") + nm);
  return it->second;
}

inline std::vector<Box3D> CentreNms(std::vector<Box3D> boxes, float shrink = 0.8f, float margin = 0.2f) {
  std::sort(boxes.begin(), boxes.end(), [](const Box3D& a, const Box3D& b) { return a.sc > b.sc; });
  std::vector<Box3D> kept;
  for (const auto& b : boxes) {
    bool dup = false;
    for (const auto& k : kept) {
      if (k.cls != b.cls) continue;
      const float dx = b.x - k.x, dy = b.y - k.y, c = std::cos(k.yaw), s = std::sin(k.yaw);
      if (std::fabs(c * dx + s * dy) < k.l / 2 * shrink + margin &&
          std::fabs(-s * dx + c * dy) < k.w / 2 * shrink + margin) { dup = true; break; }
    }
    if (!dup) kept.push_back(b);
  }
  return kept;
}

inline void FillResult(const OutMap& out, MeteorResultFrame& r) {
  // ---- planner: ego [1,42] = 3 modes x (6 wp x 2) | 3 mode logits | steer, accel, brake logit
  const float* ego = static_cast<const float*>(Out(out, "ego").ptr);
  int k = 0;
  for (int i = 1; i < 3; ++i) if (ego[36 + i] > ego[36 + k]) k = i;
  const float mx = ego[36 + k];
  float sum = 0;
  for (int i = 0; i < 3; ++i) sum += (r.ego_prob[i] = std::exp(ego[36 + i] - mx));
  for (int i = 0; i < 3; ++i) r.ego_prob[i] /= sum;
  r.ego_mode = uint32_t(k);
  std::memcpy(r.ego_xy, ego + k * 12, sizeof(r.ego_xy));
  r.steer_rad = ego[39];
  r.accel_mps2 = ego[40];
  r.brake_prob = 1.f / (1.f + std::exp(-ego[41]));

  // ---- traffic light [1,4] logits (may be skipped by the runtime)
  if (out.count("tl")) {
    const float* tl = static_cast<const float*>(out.at("tl").ptr);
    const float m = *std::max_element(tl, tl + 4);
    float s = 0;
    for (int i = 0; i < 4; ++i) s += (r.tl_prob[i] = std::exp(tl[i] - m));
    for (int i = 0; i < 4; ++i) r.tl_prob[i] /= s;
  } else {
    std::fill(r.tl_prob, r.tl_prob + 4, 0.f);
  }

  // ---- 3D objects on the 0.4 m det grid
  const auto& hm = Out(out, "hm");
  const int C = int(hm.shape[1]), H = int(hm.shape[2]), W = int(hm.shape[3]);
  auto all = decode_boxes(static_cast<const float*>(hm.ptr), static_cast<const float*>(Out(out, "reg").ptr),
                          C, H, W, 0.15f, 64);
  std::vector<Box3D> det;
  for (const auto& b : all)
    if (b.sc > (b.cls == 0 ? 0.35f : 0.15f)) det.push_back(b);
  det = CentreNms(det);
  const float* stat = out.count("stationary") ? static_cast<const float*>(out.at("stationary").ptr) : nullptr;
  const float* traj = out.count("traj") ? static_cast<const float*>(out.at("traj").ptr) : nullptr;
  const int trajC = traj ? int(out.at("traj").shape[1]) : 0;
  r.n_objects = 0;
  for (const auto& b : det) {
    if (r.n_objects >= METEOR_MAX_OBJECTS) break;
    auto& o = r.objects[r.n_objects++];
    o.cls = b.cls;
    o.score = b.sc;
    o.x = b.x; o.y = b.y; o.length = b.l; o.width = b.w; o.yaw = b.yaw;
    const int row = int((80.f - b.x) / 0.4f), col = int((50.f - b.y) / 0.4f);
    const bool in = row >= 0 && row < H && col >= 0 && col < W;
    float wp[12] = {0};
    if (traj && in) {
      float v[39] = {0};
      for (int q = 0; q < trajC && q < 39; ++q) v[q] = traj[size_t(q) * H * W + size_t(row) * W + col];
      int kb = 0;
      if (trajC >= 39)
        for (int q = 1; q < 3; ++q) if (v[36 + q] > v[36 + kb]) kb = q;
      std::memcpy(wp, v + (trajC >= 39 ? kb * 12 : 0), sizeof(wp));
    }
    for (int q = 0; q < 6; ++q) {  // offsets -> absolute ego-frame positions
      o.future_xy[2 * q] = b.x + wp[2 * q];
      o.future_xy[2 * q + 1] = b.y + wp[2 * q + 1];
    }
    o.stationary = (stat && in) ? stat[size_t(row) * W + col] > 0.f : std::hypot(wp[10], wp[11]) < 0.5f;
  }

  // ---- BEV lane map: uint8 argmax [1,800,500]
  const auto& lane = Out(out, "lane");
  if (lane.dtype != nvinfer1::DataType::kUINT8 || lane.shape[lane.shape.size() - 2] != METEOR_LANE_H ||
      lane.shape.back() != METEOR_LANE_W)
    throw std::runtime_error("lane output must be uint8 [1,800,500] (export with --argmax-out)");
  std::memcpy(r.lane, lane.ptr, sizeof(r.lane));
}

}  // namespace meteor_live
