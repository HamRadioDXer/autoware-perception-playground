#pragma once
// Writer / reader helpers for the meteor_tap shm ring (layout: meteor_tap_shm.h).
// Header-only; used by libmeteor_tap.so, meteor_replay_feed, tap_read and meteor_live.
#include "meteor_tap_shm.h"

#include <cuda_runtime.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include <cerrno>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <stdexcept>
#include <string>

namespace meteor_tap {

inline int64_t NowNs() {
  timespec t{};
  clock_gettime(CLOCK_MONOTONIC, &t);
  return int64_t(t.tv_sec) * 1000000000LL + t.tv_nsec;
}

inline std::string BootId() {
  std::ifstream f("/proc/sys/kernel/random/boot_id");
  std::string s;
  std::getline(f, s);
  return s;
}

inline uint64_t Load(const uint64_t* p) { return __atomic_load_n(p, __ATOMIC_ACQUIRE); }
inline void Store(uint64_t* p, uint64_t v) { __atomic_store_n(p, v, __ATOMIC_RELEASE); }

inline void CudaCheck(cudaError_t e, const char* what) {
  if (e != cudaSuccess) throw std::runtime_error(std::string(what) + ": " + cudaGetErrorString(e));
}

// Maps an shm object of METEOR_TAP_TOTAL_BYTES; optionally registers it with CUDA
// so a kernel can write / a copy engine can read the pixels in place.
class Mapping {
 public:
  Mapping(const std::string& name, bool create, bool cuda_register) : name_(name) {
    fd_ = shm_open(name.c_str(), create ? (O_CREAT | O_RDWR) : O_RDWR, 0660);
    if (fd_ < 0) throw std::runtime_error("shm_open " + name + ": " + std::strerror(errno));
    struct stat st{};
    fstat(fd_, &st);
    inode_ = st.st_ino;
    if (create) {
      if (ftruncate(fd_, METEOR_TAP_TOTAL_BYTES) != 0)
        throw std::runtime_error("ftruncate " + name + ": " + std::strerror(errno));
    } else if (st.st_size != (off_t)METEOR_TAP_TOTAL_BYTES) {
      close(fd_);
      throw std::runtime_error("shm " + name + " has unexpected size");
    }
    base_ = static_cast<uint8_t*>(mmap(nullptr, METEOR_TAP_TOTAL_BYTES, PROT_READ | PROT_WRITE,
                                       MAP_SHARED, fd_, 0));
    if (base_ == MAP_FAILED) {
      close(fd_);
      throw std::runtime_error("mmap " + name + ": " + std::strerror(errno));
    }
    if (cuda_register) {
      CudaCheck(cudaHostRegister(base_, METEOR_TAP_TOTAL_BYTES, cudaHostRegisterMapped),
                "cudaHostRegister shm");
      registered_ = true;
      CudaCheck(cudaHostGetDevicePointer(reinterpret_cast<void**>(&dev_base_), base_, 0),
                "cudaHostGetDevicePointer shm");
    }
  }
  ~Mapping() {
    if (registered_) cudaHostUnregister(base_);
    if (base_ && base_ != MAP_FAILED) munmap(base_, METEOR_TAP_TOTAL_BYTES);
    if (fd_ >= 0) close(fd_);
  }
  Mapping(const Mapping&) = delete;
  Mapping& operator=(const Mapping&) = delete;

  MeteorTapHeader* header() const { return reinterpret_cast<MeteorTapHeader*>(base_); }
  uint8_t* pixels(uint32_t i) const { return base_ + METEOR_TAP_PIXEL_OFFSET + i * METEOR_TAP_FRAME_BYTES; }
  uint8_t* device_pixels(uint32_t i) const {
    return dev_base_ ? dev_base_ + METEOR_TAP_PIXEL_OFFSET + i * METEOR_TAP_FRAME_BYTES : nullptr;
  }
  // true when the name now points to a different shm object (writer recreated it)
  bool Replaced() const {
    int fd = shm_open(name_.c_str(), O_RDONLY, 0);
    if (fd < 0) return true;
    struct stat st{};
    fstat(fd, &st);
    close(fd);
    return st.st_ino != inode_;
  }

 private:
  std::string name_;
  int fd_ = -1;
  ino_t inode_ = 0;
  uint8_t* base_ = nullptr;
  uint8_t* dev_base_ = nullptr;
  bool registered_ = false;
};

class Writer {
 public:
  struct Lease {
    uint32_t index;
    uint8_t* host;
    uint8_t* device;  // null unless the mapping is CUDA-registered
  };

  Writer(const std::string& shm, const std::string& slot, const std::string& source, bool cuda_register)
      : map_(shm, true, cuda_register) {
    auto* h = map_.header();
    std::memset(h, 0, sizeof(MeteorTapHeader));
    h->abi = METEOR_TAP_ABI;
    h->header_bytes = sizeof(MeteorTapHeader);
    std::snprintf(h->slot_name, sizeof(h->slot_name), "%s", slot.c_str());
    std::snprintf(h->source, sizeof(h->source), "%s", source.c_str());
    h->width = METEOR_TAP_W;
    h->height = METEOR_TAP_H;
    h->ring = METEOR_TAP_RING;
    h->pixel_offset = METEOR_TAP_PIXEL_OFFSET;
    h->frame_bytes = METEOR_TAP_FRAME_BYTES;
    h->owner_pid = getpid();
    std::snprintf(h->boot_id, sizeof(h->boot_id), "%s", BootId().c_str());
    Store(&h->magic, METEOR_TAP_MAGIC);  // last: readers check magic first
  }

  // Marks the next ring slot as being written (odd seq) and returns where to write.
  Lease Begin() {
    auto* h = map_.header();
    const uint32_t i = uint32_t(Load(&h->write_count) % METEOR_TAP_RING);
    uint64_t s = Load(&h->slots[i].seq);
    Store(&h->slots[i].seq, (s | 1ULL) + ((s & 1ULL) ? 2ULL : 0ULL));
    return {i, map_.pixels(i), map_.device_pixels(i)};
  }

  // Pixels must be complete (GPU synchronized) before this call.
  void Commit(const Lease& l, uint64_t hub_sequence, int64_t capture_ts_ns, uint32_t health_flags,
              float mean_luma) {
    auto* h = map_.header();
    auto& s = h->slots[l.index];
    s.hub_sequence = hub_sequence;
    s.capture_ts_ns = capture_ts_ns;
    s.health_flags = health_flags;
    s.mean_luma = mean_luma;
    s.write_ts_ns = NowNs();
    Store(&s.seq, Load(&s.seq) + 1);  // odd -> even: readable
    Store(&h->write_count, Load(&h->write_count) + 1);
  }

  uint64_t write_count() const { return Load(&map_.header()->write_count); }

 private:
  Mapping map_;
};

class Reader {
 public:
  struct Frame {
    uint32_t index = 0;
    uint64_t seq = 0, hub_sequence = 0;
    int64_t capture_ts_ns = 0, write_ts_ns = 0;
    uint32_t health_flags = 0;
    float mean_luma = 0;
  };

  Reader(const std::string& shm, bool cuda_register) : map_(shm, false, cuda_register) {
    auto* h = map_.header();
    if (Load(&h->magic) != METEOR_TAP_MAGIC || h->abi != METEOR_TAP_ABI ||
        h->width != METEOR_TAP_W || h->height != METEOR_TAP_H || h->ring != METEOR_TAP_RING)
      throw std::runtime_error("shm " + shm + " is not a meteor_tap ring (ABI " +
                               std::to_string(METEOR_TAP_ABI) + ")");
  }

  const MeteorTapHeader* header() const { return map_.header(); }
  const uint8_t* pixels(uint32_t i) const { return map_.pixels(i); }
  const uint8_t* device_pixels(uint32_t i) const { return map_.device_pixels(i); }
  bool Replaced() const { return map_.Replaced(); }
  bool OwnerAlive() const {
    const int pid = map_.header()->owner_pid;
    return pid > 0 && (kill(pid, 0) == 0 || errno == EPERM);
  }

  // Readable frames currently in the ring (unordered); returns the count.
  int Snapshot(Frame out[METEOR_TAP_RING]) const {
    int n = 0;
    auto* h = map_.header();
    for (uint32_t i = 0; i < METEOR_TAP_RING; ++i) {
      const auto& s = h->slots[i];
      const uint64_t a = Load(&s.seq);
      if (a == 0 || (a & 1ULL)) continue;
      Frame f;
      f.index = i;
      f.seq = a;
      f.hub_sequence = s.hub_sequence;
      f.capture_ts_ns = s.capture_ts_ns;
      f.write_ts_ns = s.write_ts_ns;
      f.health_flags = s.health_flags;
      f.mean_luma = s.mean_luma;
      if (Load(&s.seq) == a) out[n++] = f;
    }
    return n;
  }

  // After copying a frame's pixels: true if the writer did not touch the slot meanwhile.
  bool StillValid(const Frame& f) const { return Load(&map_.header()->slots[f.index].seq) == f.seq; }

 private:
  Mapping map_;
};

}  // namespace meteor_tap
