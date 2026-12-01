#pragma once
// Shared-memory ring that carries one camera's METEOR-ready image from a
// camera-hub plugin (writer, libmeteor_tap.so) to meteor_live (reader).
//
// One POSIX shm object per METEOR slot, e.g. /meteor_cam_CAM_FRONT_WIDE:
//   [MeteorTapHeader][pad to 4096][pixels slot 0][pixels slot 1]...
// Pixels are planar RGB uint8 CHW 3x432x768 -- exactly one camera of the
// METEOR `imgs` input. The writer's GPU writes them in place (the mapping is
// cudaHostRegister'ed), so there is no extra copy.
//
// Consistency is a per-slot seqlock: the writer stores an odd seq, writes
// pixels + metadata, then stores seq+1 (even). A reader copies a slot only if
// it sees the same even seq before and after the copy.
// All cross-process fields are accessed with __atomic builtins.
#include <stdint.h>

#define METEOR_TAP_MAGIC UINT64_C(0x3156504154454d4d)  // "MMETAPV1"
#define METEOR_TAP_ABI 1U
#define METEOR_TAP_W 768U
#define METEOR_TAP_H 432U
#define METEOR_TAP_RING 4U
#define METEOR_TAP_FRAME_BYTES (3ULL * METEOR_TAP_W * METEOR_TAP_H)
#define METEOR_TAP_PIXEL_OFFSET 4096ULL
#define METEOR_TAP_TOTAL_BYTES (METEOR_TAP_PIXEL_OFFSET + METEOR_TAP_RING * METEOR_TAP_FRAME_BYTES)

#ifdef __cplusplus
extern "C" {
#endif

typedef struct MeteorTapSlot {
  uint64_t seq;            // seqlock: odd = being written, even (>0) = readable
  uint64_t hub_sequence;   // camera-hub frame sequence
  int64_t capture_ts_ns;   // camera-hub timestamp (pipeline PTS, CLOCK_MONOTONIC)
  int64_t write_ts_ns;     // CLOCK_MONOTONIC when the pixels became readable
  uint32_t health_flags;   // copied from the hub frame (CAMERA_HEALTH_*)
  float mean_luma;
  uint32_t reserved[2];
} MeteorTapSlot;

typedef struct MeteorTapHeader {
  uint64_t magic;
  uint32_t abi, header_bytes;
  char slot_name[32];        // METEOR slot, e.g. CAM_FRONT_WIDE
  char source[32];           // hub camera id or "replay"
  uint32_t width, height, ring, reserved0;
  uint64_t pixel_offset, frame_bytes;
  int32_t owner_pid;
  uint32_t reserved1;
  char boot_id[40];
  uint64_t write_count;      // frames published so far; latest slot = (write_count-1) % ring
  MeteorTapSlot slots[METEOR_TAP_RING];
} MeteorTapHeader;

#ifdef __cplusplus
}
static_assert(sizeof(MeteorTapHeader) <= METEOR_TAP_PIXEL_OFFSET, "header must fit before pixels");
#endif
