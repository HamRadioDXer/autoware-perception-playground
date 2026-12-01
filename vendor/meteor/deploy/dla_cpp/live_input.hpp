#pragma once
// Native live-input contract. The engine bundle owns the projection calibration.
// A replay bundle cannot be used for cameras by changing just the rig JSON.
#include "common.hpp"
#include "frame_select.hpp"
#include "meteor_live_channels.hpp"
#include "rig.hpp"
#include <memory>
#include <set>
#include <sys/file.h>

namespace md {
inline const std::vector<std::string> liveCameras = {
    "CAM_FRONT_WIDE", "CAM_FRONT_LEFT", "CAM_FRONT_RIGHT", "CAM_BACK_WIDE",
    "CAM_BACK_LEFT", "CAM_BACK_RIGHT", "CAM_FRONT_NARROW", "CAM_BACK_NARROW"};

struct LiveLock {
  int fd = -1;
  explicit LiveLock(const fs::path &path) {
    fd = open(path.c_str(), O_CREAT | O_RDWR | O_CLOEXEC, 0664);
    require(fd >= 0, "Cannot open lock: " + path.string());
    if (flock(fd, LOCK_EX | LOCK_NB) != 0) {
      close(fd);
      fd = -1;
      throw std::runtime_error("Another process holds " + path.string());
    }
  }
  ~LiveLock() { if (fd >= 0) close(fd); }
  LiveLock(const LiveLock &) = delete;
  LiveLock &operator=(const LiveLock &) = delete;
};

inline bool validShmName(const std::string &s) {
  return s.size() > 1 && s.size() < 200 && s[0] == '/' &&
         s.find_first_not_of(
             "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-", 1) ==
             std::string::npos;
}

struct LiveConfig {
  meteor_live::Rig rig;
  std::vector<std::string> sources;
  bool replay = false;
  double interGroupLimitMs = 40;
  std::string calibrationSha;
  Json assetManifest;
};

inline LiveConfig liveConfig(const fs::path &assets, const fs::path &rigPath,
                             bool replay) {
  LiveConfig c;
  c.replay = replay;
  c.assetManifest = readJson(assets / "assets.json");
  const std::string domain = replay ? "dataset_replay" : "vehicle";
  require(c.assetManifest.value("calibration_domain", "") == domain,
          "Engine calibration domain mismatch: camera mode requires a vehicle "
          "bundle; the valday bundle requires explicit --replay");
  require(c.assetManifest.at("camera_order") == Json(liveCameras),
          "Engine camera order mismatch");
  const std::set<std::string> required = {
      "backbone_b4_dla_int8.engine", "gpu_tail_int8.engine",
      "libmeteor_lift.so", "libdla_normalize.so", "calibration.json"};
  std::set<std::string> seen;
  for (const auto &f : c.assetManifest.at("files")) {
    const std::string name = f.at("name");
    require(required.count(name) && seen.insert(name).second,
            "Unexpected or duplicate asset: " + name);
    const auto digest = sha256(assets / name);
    require(digest == f.at("sha256"), "SHA256 mismatch: " + name);
    if (name == "calibration.json") c.calibrationSha = digest;
  }
  require(seen == required, "Live asset manifest must bind engines AND calibration.json");
  const auto j = readJson(rigPath);
  require(j.value("input_kind", "") == (replay ? "replay" : "camera"),
          "Rig input_kind does not match selected mode");
  require(j.value("calibration_sha256", "") == c.calibrationSha,
          "Rig calibration digest differs from engine bundle");
  c.rig = meteor_live::LoadRig(rigPath.string(), liveCameras);
  require(std::isfinite(c.rig.max_age_ms) && c.rig.max_age_ms > 0 &&
              c.rig.max_age_ms <= 1000 &&
              std::isfinite(c.rig.group_skew_ms) && c.rig.group_skew_ms >= 0 &&
              std::isfinite(c.rig.speed_max_age_ms) && c.rig.speed_max_age_ms > 0 &&
              std::isfinite(c.rig.default_speed_mps),
          "Invalid rig age, skew or speed");
  c.interGroupLimitMs = j.value("inter_group_max_ms", 40.0);
  require(std::isfinite(c.interGroupLimitMs) && c.interGroupLimitMs >= 0 &&
              c.interGroupLimitMs <= 1000, "Invalid inter_group_max_ms");
  const auto geom = readJson(assets / "calibration.json");
  std::set<std::string> names, sources, groups;
  int configured = 0;
  for (size_t i = 0; i < liveCameras.size(); ++i) {
    const auto &s = c.rig.slots[i];
    const auto &g = geom.at("cams").at(s.name);
    require(g.at("K").size() == 3 && g.at("T_ego_cam").size() == 4,
            "Invalid calibration dimensions");
    for (int r = 0; r < 3; ++r) {
      require(g.at("K")[r].size() == 3, "Invalid K row");
      for (int k = 0; k < 3; ++k)
        require(std::isfinite(s.K[r * 3 + k]) &&
                    s.K[r * 3 + k] == g.at("K")[r][k].get<float>(),
                "Rig K differs from baked engine calibration: " + s.name);
    }
    require(s.K[0] > 0 && s.K[4] > 0 && s.K[8] == 1, "Invalid intrinsics");
    for (int r = 0; r < 4; ++r) {
      require(g.at("T_ego_cam")[r].size() == 4, "Invalid pose row");
      for (int k = 0; k < 4; ++k)
        require(std::isfinite(s.T_ego_cam[r * 4 + k]) &&
                    s.T_ego_cam[r * 4 + k] == g.at("T_ego_cam")[r][k].get<float>(),
                "Rig pose differs from baked engine calibration: " + s.name);
    }
    const auto &t = s.T_ego_cam;
    const double det = t[0] * (t[5]*t[10] - t[6]*t[9]) -
                       t[1] * (t[4]*t[10] - t[6]*t[8]) +
                       t[2] * (t[4]*t[9] - t[5]*t[8]);
    require(t[12] == 0 && t[13] == 0 && t[14] == 0 && t[15] == 1 &&
                std::abs(det - 1) < .001, "Invalid camera rigid transform");
    const std::string source = s.absent ? "" :
        j.at("slots").at(s.name).at("source").get<std::string>();
    c.sources.push_back(source);
    if (s.absent) continue;
    ++configured;
    require(validShmName(s.shm) && names.insert(s.shm).second,
            "Invalid or duplicated camera shm: " + s.shm);
    groups.insert(s.group.empty() ? "#" + std::to_string(i) : s.group);
    if (replay) {
      require(source == "replay", "Replay slot must require source=replay");
    } else {
      require(source.rfind("video", 0) == 0 && source.size() > 5 &&
                  source.find_first_not_of("0123456789", 5) == std::string::npos &&
                  sources.insert(source).second,
              "Camera slot must name a unique videoN source");
    }
  }
  require(configured > 0 && groups.size() <= 2,
          "Need configured cameras and at most two timestamp groups");
  return c;
}

struct LivePacket {
  std::vector<uint8_t> rgb = std::vector<uint8_t>(8 * METEOR_TAP_FRAME_BYTES);
  std::array<uint64_t, 8> sequences{};
  std::array<int64_t, 8> timestamps{};
  std::array<uint32_t, 8> states{};
  std::array<float, 2> groupSkew{};
  float speed = 0, interGroupMs = 0;
  uint32_t degraded = 0;
  int64_t oldestTs = 0, admittedNs = 0;
  double prefixMs = 0;
  int slot = 0;
};

inline bool liveSpeed(const MeteorVehicle *v, int64_t now, int64_t maxAge, float &speed) {
  if (meteor_tap::Load(&v->magic) != METEOR_VEHICLE_MAGIC ||
      v->abi != METEOR_LIVE_ABI) return false;
  for (int attempt = 0; attempt < 4; ++attempt) {
    const auto seq = meteor_tap::Load(&v->seq);
    if (!seq || (seq & 1)) continue;
    const auto stamp = v->stamp_ns;
    const auto value = v->longitudinal_mps;
    if (meteor_tap::Load(&v->seq) != seq) continue;
    if (!std::isfinite(value) || stamp <= 0 || stamp > now || now-stamp > maxAge)
      return false;
    speed = value;
    return true;
  }
  return false;
}

inline bool acceptableSelection(const meteor_live::Selection &sel,
                                const LiveConfig &c, int64_t now) {
  if (sel.group_ref_ns.empty() || sel.skew_exceeded ||
      sel.inter_group_ms > c.interGroupLimitMs) return false;
  for (size_t i = 0; i < c.rig.slots.size(); ++i) {
    if (c.rig.slots[i].absent) continue;
    if (sel.pick[i] != meteor_live::Pick::kOk ||
        sel.frame[i].ts_ns <= 0 || sel.frame[i].ts_ns > now ||
        now - sel.frame[i].ts_ns > int64_t(c.rig.max_age_ms * 1e6))
      return false;
  }
  return true;
}

class LiveInput {
  const LiveConfig &c;
  std::string vehicleName, boot = meteor_tap::BootId();
  std::array<std::unique_ptr<meteor_tap::Reader>, 8> readers;
  std::unique_ptr<meteor_live::ShmObject<MeteorVehicle>> vehicle;
  int64_t lastOpen = 0;
  std::map<std::string, int64_t> prev;
  std::array<int64_t, 8> lastTs{};
  std::array<uint64_t, 8> lastSeq{};
  bool identityMatches(size_t i) const {
    const auto *h = readers[i]->header();
    return meteor_tap::Load(&h->magic) == METEOR_TAP_MAGIC &&
           strnlen(h->slot_name,sizeof h->slot_name) < sizeof h->slot_name &&
           std::string(h->slot_name) == c.rig.slots[i].name &&
           strnlen(h->source,sizeof h->source) < sizeof h->source &&
           std::string(h->source) == c.sources[i] &&
           strnlen(h->boot_id,sizeof h->boot_id) < sizeof h->boot_id &&
           std::string(h->boot_id) == boot;
  }
public:
  uint64_t rejectedGroups = 0, tornGroups = 0, skippedSourceFrames = 0;
  std::array<std::string,8> states{};
  explicit LiveInput(const LiveConfig &cfg, std::string v)
      : c(cfg), vehicleName(std::move(v)) {}
  bool next(LivePacket &p) {
    const auto now = meteor_tap::NowNs();
    if (now - lastOpen > 250000000LL) {
      lastOpen = now;
      for (size_t i = 0; i < 8; ++i) {
        if (c.rig.slots[i].absent) continue;
        if (readers[i] && !readers[i]->Replaced() && readers[i]->OwnerAlive())
          continue;
        readers[i].reset();
        try {
          auto r = std::make_unique<meteor_tap::Reader>(c.rig.slots[i].shm, false);
          readers[i] = std::move(r);
        } catch (const std::exception &) { /* Attach again after writer starts. */ }
      }
      // Reopen speed input so a producer that recreates its object can recover.
      vehicle.reset();
      try {
        vehicle = std::make_unique<meteor_live::ShmObject<MeteorVehicle>>(
            vehicleName, false);
      } catch (const std::exception &) {}
    }
    std::vector<meteor_live::CamInput> in(8);
    for (size_t i = 0; i < 8; ++i) {
      auto &x = in[i];
      x.configured = !c.rig.slots[i].absent;
      x.group = c.rig.slots[i].group;
      states[i] = x.configured ? "no_reader" : "absent";
      if (!readers[i]) continue;
      if (!readers[i]->OwnerAlive()) { states[i] = "writer_dead"; continue; }
      if (readers[i]->Replaced()) { states[i] = "ring_replaced"; continue; }
      // Writers recreate headers in place without necessarily changing the shm
      // inode. Recheck identity at admission, including after producer restart.
      if (!identityMatches(i)) { states[i] = "identity_mismatch"; continue; }
      x.readable = true;
      meteor_tap::Reader::Frame frames[METEOR_TAP_RING];
      const int n = readers[i]->Snapshot(frames);
      for (int k = 0; k < n; ++k) {
        const auto &f = frames[k];
        if (f.capture_ts_ns > 0 && f.capture_ts_ns <= now &&
            now - f.capture_ts_ns <= int64_t(c.rig.max_age_ms * 1e6))
          x.frames.push_back({f.index, f.seq, f.hub_sequence, f.capture_ts_ns});
      }
      states[i] = x.frames.empty() ? "stale_or_invalid_timestamp" : "fresh";
    }
    const auto sel = meteor_live::SelectFrames(in, now,
        int64_t(c.rig.max_age_ms * 1e6), int64_t(c.rig.group_skew_ms * 1e6));
    if (!acceptableSelection(sel, c, now)) { ++rejectedGroups; return false; }
    if (!meteor_live::HasNewData(sel, prev)) return false;
    p.admittedNs = now;
    p.oldestTs = INT64_MAX;
    p.degraded = 0;
    p.groupSkew.fill(0);
    p.interGroupMs = float(sel.inter_group_ms);
    int group = 0;
    for (const auto &[name, skew] : sel.group_skew_ms)
      p.groupSkew[group++] = float(skew);
    for (size_t i = 0; i < 8; ++i) {
      auto *dst = p.rgb.data() + i * METEOR_TAP_FRAME_BYTES;
      p.sequences[i] = 0; p.timestamps[i] = 0;
      if (c.rig.slots[i].absent) {
        std::memset(dst, 0, METEOR_TAP_FRAME_BYTES);
        p.states[i] = METEOR_CAM_ABSENT;
        continue;
      }
      const auto &f = sel.frame[i];
      std::memcpy(dst, readers[i]->pixels(f.index), METEOR_TAP_FRAME_BYTES);
      meteor_tap::Reader::Frame check;
      check.index = f.index; check.seq = f.seq;
      if (!readers[i]->StillValid(check)) { ++tornGroups; return false; }
      p.states[i] = METEOR_CAM_OK;
      p.sequences[i] = f.hub_sequence;
      p.timestamps[i] = f.ts_ns;
      p.oldestTs = std::min(p.oldestTs, f.ts_ns);
    }
    // Copy time is part of the freshness check, not hidden behind admission.
    const auto copied = meteor_tap::NowNs();
    if (copied - p.oldestTs > int64_t(c.rig.max_age_ms * 1e6)) return false;
    p.speed = float(c.rig.default_speed_mps);
    float speed = 0;
    if (vehicle && liveSpeed(vehicle->get(), copied,
          int64_t(c.rig.speed_max_age_ms * 1e6), speed))
      p.speed = speed;
    else p.degraded |= METEOR_DEGRADED_SPEED;
    for (size_t i = 0; i < 8; ++i) {
      if (p.timestamps[i] > lastTs[i] && lastSeq[i] &&
          p.sequences[i] > lastSeq[i] + 1)
        skippedSourceFrames += p.sequences[i] - lastSeq[i] - 1;
      lastTs[i] = p.timestamps[i]; lastSeq[i] = p.sequences[i];
    }
    prev = sel.group_ref_ns;
    return true;
  }
};
} // namespace md
