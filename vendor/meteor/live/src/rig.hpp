#pragma once
// rig.json: which shm ring feeds each METEOR slot, its sync group and its calibration.
//
// {
//   "manifest": "/path/scene/manifest.json",      optional: K / T_ego_cam from a METEOR scene
//   "max_age_ms": 150, "group_skew_ms": 10,       optional (these defaults)
//   "speed_max_age_ms": 200, "default_speed_mps": 0,
//   "slots": {
//     "CAM_FRONT_WIDE":  {"shm": "/meteor_cam_CAM_FRONT_WIDE", "group": "A",
//                         "K": [9 floats, 768x432], "T_ego_cam": [16 floats]},   K / T override the manifest
//     "CAM_BACK_NARROW": {"absent": true, "pose_from": "CAM_BACK_WIDE"}
//   }
// }
// A slot that is not listed is absent. An absent slot is fed a zero image with the
// geometry of pose_from (default: the same fallback chain as deploy/orin_realtime.py).
#include <nlohmann/json.hpp>

#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

namespace meteor_live {

struct SlotConfig {
  std::string name;
  bool absent = true;
  std::string shm, group, pose_from;
  bool has_geom = false;
  std::array<float, 9> K{};
  std::array<float, 16> T_ego_cam{};
};

struct Rig {
  std::vector<SlotConfig> slots;  // model input order
  double max_age_ms = 150, group_skew_ms = 10, speed_max_age_ms = 200, default_speed_mps = 0;
  std::vector<float> K;   // N*9   (absent slots: borrowed geometry)
  std::vector<float> Tc;  // N*16  T_cam_ego = inv(T_ego_cam)
};

inline std::array<float, 16> InvertRigid(const std::array<float, 16>& T) {
  // [R t; 0 1]^-1 = [R^T -R^T t; 0 1]; checks the rotation is orthonormal
  std::array<float, 16> o{};
  for (int r = 0; r < 3; ++r)
    for (int c = 0; c < 3; ++c) o[r * 4 + c] = T[c * 4 + r];
  for (int r = 0; r < 3; ++r)
    o[r * 4 + 3] = -(o[r * 4 + 0] * T[3] + o[r * 4 + 1] * T[7] + o[r * 4 + 2] * T[11]);
  o[15] = 1;
  for (int a = 0; a < 3; ++a)
    for (int b = 0; b < 3; ++b) {
      double d = 0;
      for (int k = 0; k < 3; ++k) d += T[k * 4 + a] * T[k * 4 + b];
      if (std::fabs(d - (a == b)) > 1e-3) throw std::runtime_error("T_ego_cam rotation is not orthonormal");
    }
  return o;
}

inline Rig LoadRig(const std::string& path, const std::vector<std::string>& model_cams) {
  std::ifstream f(path);
  if (!f) throw std::runtime_error("cannot open rig " + path);
  const auto j = nlohmann::json::parse(f);
  Rig rig;
  rig.max_age_ms = j.value("max_age_ms", rig.max_age_ms);
  rig.group_skew_ms = j.value("group_skew_ms", rig.group_skew_ms);
  rig.speed_max_age_ms = j.value("speed_max_age_ms", rig.speed_max_age_ms);
  rig.default_speed_mps = j.value("default_speed_mps", rig.default_speed_mps);

  nlohmann::json man;
  if (j.contains("manifest")) {
    std::ifstream mf(j["manifest"].get<std::string>());
    if (!mf) throw std::runtime_error("cannot open manifest " + j["manifest"].get<std::string>());
    man = nlohmann::json::parse(mf);
  }
  const auto& js = j.at("slots");
  for (auto it = js.begin(); it != js.end(); ++it)
    if (std::find(model_cams.begin(), model_cams.end(), it.key()) == model_cams.end())
      throw std::runtime_error("rig slot '" + it.key() + "' is not a model camera");

  std::map<std::string, size_t> idx;
  for (const auto& name : model_cams) {
    SlotConfig s;
    s.name = name;
    if (js.contains(name)) {
      const auto& e = js[name];
      s.absent = e.value("absent", false);
      s.shm = e.value("shm", "/meteor_cam_" + name);
      s.group = e.value("group", std::string());
      s.pose_from = e.value("pose_from", std::string());
    }
    if (man.contains("cams") && man["cams"].contains(name)) {
      const auto& c = man["cams"][name];
      for (int i = 0; i < 9; ++i) s.K[i] = c["K"][i / 3][i % 3].get<float>();
      for (int i = 0; i < 16; ++i) s.T_ego_cam[i] = c["T_ego_cam"][i / 4][i % 4].get<float>();
      s.has_geom = true;
    }
    if (js.contains(name) && js[name].contains("K")) {
      for (int i = 0; i < 9; ++i) s.K[i] = js[name]["K"][i].get<float>();
      for (int i = 0; i < 16; ++i) s.T_ego_cam[i] = js[name].at("T_ego_cam")[i].get<float>();
      s.has_geom = true;
    }
    if (!s.absent && !s.has_geom) throw std::runtime_error("slot " + name + " has no K / T_ego_cam");
    idx[name] = rig.slots.size();
    rig.slots.push_back(s);
  }
  // geometry for absent slots: explicit pose_from, else orin_realtime.py's fallback chain
  const std::map<std::string, std::string> fb = {{"CAM_BACK_NARROW", "CAM_BACK_WIDE"},
                                                 {"CAM_FRONT_NARROW", "CAM_FRONT_WIDE"},
                                                 {"CAM_BACK_WIDE", "CAM_BACK_LEFT"},
                                                 {"CAM_FRONT_WIDE", "CAM_FRONT_NARROW"}};
  for (auto& s : rig.slots) {
    if (s.has_geom) continue;
    std::string src = !s.pose_from.empty() ? s.pose_from : (fb.count(s.name) ? fb.at(s.name) : "");
    const SlotConfig* d = (!src.empty() && idx.count(src) && rig.slots[idx[src]].has_geom) ? &rig.slots[idx[src]] : nullptr;
    if (!d)
      for (const auto& o : rig.slots) if (o.has_geom) { d = &o; break; }
    if (!d) throw std::runtime_error("no slot has geometry");
    s.K = d->K;
    s.T_ego_cam = d->T_ego_cam;
  }
  for (const auto& s : rig.slots) {
    rig.K.insert(rig.K.end(), s.K.begin(), s.K.end());
    const auto tc = InvertRigid(s.T_ego_cam);
    rig.Tc.insert(rig.Tc.end(), tc.begin(), tc.end());
  }
  return rig;
}

}  // namespace meteor_live
