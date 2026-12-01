#pragma once
// Typed mappings of /meteor_vehicle and /meteor_result (layout: meteor_live_shm.h).
#include "meteor_live_shm.h"
#include "meteor_tap_ring.hpp"  // NowNs, BootId, Load/Store

#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cerrno>
#include <cstring>
#include <stdexcept>
#include <string>

namespace meteor_live {

using meteor_tap::Load;
using meteor_tap::NowNs;
using meteor_tap::Store;

template <typename T>
class ShmObject {
 public:
  ShmObject(const std::string& name, bool create) : name_(name) {
    fd_ = shm_open(name.c_str(), create ? (O_CREAT | O_RDWR) : O_RDWR, 0660);
    if (fd_ < 0) throw std::runtime_error("shm_open " + name + ": " + std::strerror(errno));
    struct stat st{};
    fstat(fd_, &st);
    if (create) {
      if (ftruncate(fd_, sizeof(T)) != 0) throw std::runtime_error("ftruncate " + name);
    } else if (st.st_size != (off_t)sizeof(T)) {
      close(fd_);
      throw std::runtime_error("shm " + name + " has unexpected size (ABI mismatch?)");
    }
    p_ = static_cast<T*>(mmap(nullptr, sizeof(T), PROT_READ | PROT_WRITE, MAP_SHARED, fd_, 0));
    if (p_ == MAP_FAILED) {
      close(fd_);
      throw std::runtime_error("mmap " + name);
    }
  }
  ~ShmObject() {
    if (p_ && p_ != MAP_FAILED) munmap(p_, sizeof(T));
    if (fd_ >= 0) close(fd_);
  }
  ShmObject(const ShmObject&) = delete;
  ShmObject& operator=(const ShmObject&) = delete;
  T* get() const { return p_; }

 private:
  std::string name_;
  int fd_ = -1;
  T* p_ = nullptr;
};

// ---- ego speed -------------------------------------------------------------
class VehicleWriter {
 public:
  VehicleWriter(const std::string& name, const std::string& source) : m_(name, true) {
    auto* v = m_.get();
    std::memset(v, 0, sizeof(*v));
    v->abi = METEOR_LIVE_ABI;
    std::snprintf(v->source, sizeof(v->source), "%s", source.c_str());
    Store(&v->magic, METEOR_VEHICLE_MAGIC);
  }
  void Write(float mps) {
    auto* v = m_.get();
    Store(&v->seq, Load(&v->seq) | 1ULL);
    v->longitudinal_mps = mps;
    v->stamp_ns = NowNs();
    Store(&v->seq, Load(&v->seq) + 1);
  }

 private:
  ShmObject<MeteorVehicle> m_;
};

// Returns true and the speed when a consistent sample younger than max_age_ns exists.
inline bool ReadVehicle(const MeteorVehicle* v, int64_t max_age_ns, float& mps) {
  if (Load(&v->magic) != METEOR_VEHICLE_MAGIC || v->abi != METEOR_LIVE_ABI) return false;
  for (int i = 0; i < 4; ++i) {
    const uint64_t a = Load(&v->seq);
    if (a == 0 || (a & 1ULL)) continue;
    const float s = v->longitudinal_mps;
    const int64_t t = v->stamp_ns;
    if (Load(&v->seq) != a) continue;
    if (NowNs() - t > max_age_ns) return false;
    mps = s;
    return true;
  }
  return false;
}

// ---- results ---------------------------------------------------------------
class ResultWriter {
 public:
  explicit ResultWriter(const std::string& name) : m_(name, true) {
    auto* h = m_.get();
    std::memset(h, 0, sizeof(*h));
    h->abi = METEOR_LIVE_ABI;
    h->frame_bytes = sizeof(MeteorResultFrame);
    h->owner_pid = getpid();
    std::snprintf(h->boot_id, sizeof(h->boot_id), "%s", meteor_tap::BootId().c_str());
    Store(&h->magic, METEOR_RESULT_MAGIC);
  }
  // Buffer to fill; its seq is odd until Publish().
  MeteorResultFrame* Begin() {
    auto* h = m_.get();
    cur_ = &h->buf[Load(&h->write_count) % 2];
    Store(&cur_->seq, (Load(&cur_->seq) | 1ULL));
    return cur_;
  }
  void Publish() {
    auto* h = m_.get();
    cur_->publish_ts_ns = NowNs();
    Store(&cur_->seq, Load(&cur_->seq) + 1);
    Store(&h->write_count, Load(&h->write_count) + 1);
  }

 private:
  ShmObject<MeteorResultHeader> m_;
  MeteorResultFrame* cur_ = nullptr;
};

// Copies the newest consistent result; false if none yet or the writer kept overwriting.
inline bool ReadResult(const MeteorResultHeader* h, MeteorResultFrame& out) {
  if (Load(&h->magic) != METEOR_RESULT_MAGIC || h->abi != METEOR_LIVE_ABI) return false;
  for (int i = 0; i < 4; ++i) {
    const uint64_t wc = Load(&h->write_count);
    if (!wc) return false;
    const auto& b = h->buf[(wc - 1) % 2];
    const uint64_t a = Load(&b.seq);
    if (a & 1ULL) continue;
    std::memcpy(&out, &b, sizeof(out));
    if (Load(&b.seq) == a) return true;
  }
  return false;
}

}  // namespace meteor_live
