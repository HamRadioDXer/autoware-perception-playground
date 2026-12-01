#pragma once
// Shared-memory channels of meteor_live besides the camera rings:
//   /meteor_vehicle  ego speed in   (written by meteor_ros_bridge from Autoware, or meteor_replay_feed)
//   /meteor_result   perception out (written by meteor_live, read by meteor_ros_bridge / tools)
// Both use the same seqlock convention as meteor_tap_shm.h (odd = being written).
#include <stdint.h>

#define METEOR_VEHICLE_MAGIC UINT64_C(0x3148455645544d4d)  // "MMTEVEH1"
#define METEOR_RESULT_MAGIC UINT64_C(0x3153455245544d4d)   // "MMTERES1"
#define METEOR_LIVE_ABI 1U
#define METEOR_MAX_CAMS 8U
#define METEOR_MAX_OBJECTS 128U
#define METEOR_LANE_H 800U
#define METEOR_LANE_W 500U

#ifdef __cplusplus
extern "C" {
#endif

typedef struct MeteorVehicle {
  uint64_t magic;
  uint32_t abi, reserved;
  uint64_t seq;               // seqlock
  float longitudinal_mps;     // VelocityReport.longitudinal_velocity
  float reserved_f;
  int64_t stamp_ns;           // CLOCK_MONOTONIC when written
  char source[32];            // "autoware", "replay", ...
} MeteorVehicle;

// per-camera state in a result
enum MeteorCamState { METEOR_CAM_ABSENT = 0, METEOR_CAM_OK = 1, METEOR_CAM_STALE = 2, METEOR_CAM_TORN = 3,
                      METEOR_CAM_NO_SHM = 4 };
// degraded bits
#define METEOR_DEGRADED_CAMERA 1U      // a configured camera was not used (stale / missing / torn)
#define METEOR_DEGRADED_GROUP_SKEW 2U  // a hardware-synced group exceeded group_skew_ms
#define METEOR_DEGRADED_SPEED 4U       // no fresh ego speed; default used

typedef struct MeteorObject {  // ego frame (base_link on ground): x forward, y left, metres
  int32_t cls;                 // 0 vehicle, 1 VRU
  float score, x, y, length, width, yaw;
  uint32_t stationary;         // parked / stopped
  float future_xy[12];         // 6 waypoints at 0.5 s, absolute ego-frame positions
} MeteorObject;

typedef struct MeteorResultFrame {
  uint64_t seq;                // seqlock of this buffer
  uint64_t frame_id;           // increments per inference
  int64_t capture_ts_ns;       // oldest group reference time used
  int64_t publish_ts_ns;
  int64_t cam_ts_ns[METEOR_MAX_CAMS];       // model input order
  uint64_t cam_hub_seq[METEOR_MAX_CAMS];
  uint32_t cam_state[METEOR_MAX_CAMS];      // MeteorCamState
  float group_skew_ms[2], inter_group_ms;
  float v0;
  uint32_t degraded;
  float infer_ms;
  // planner (selected mode)
  uint32_t ego_mode;
  float ego_prob[3];
  float ego_xy[12];            // 6 waypoints at 0.5 s, ego frame
  float steer_rad, accel_mps2, brake_prob;
  float tl_prob[4];            // none, green, yellow, red
  uint32_t n_objects;
  MeteorObject objects[METEOR_MAX_OBJECTS];
  uint8_t lane[METEOR_LANE_H * METEOR_LANE_W];  // BEV classes, row 0 = +80 m ahead, col 0 = +50 m left
} MeteorResultFrame;

typedef struct MeteorResultHeader {
  uint64_t magic;
  uint32_t abi, frame_bytes;
  int32_t owner_pid;
  uint32_t reserved;
  char boot_id[40];
  uint64_t write_count;        // latest buffer = (write_count - 1) % 2
  MeteorResultFrame buf[2];
} MeteorResultHeader;

#ifdef __cplusplus
}
#endif
