#pragma once

#include "kalibr_teaching_cpp/PoseGuidance.hpp"

#include <opencv2/core.hpp>
#include <string>
#include <vector>

namespace kalibr_teaching_cpp {

struct SelectedFrame {
  size_t frame_index = 0;
  uint64_t timestamp_nsec = 0;
  bool detection_success = false;
  int corner_count = 0;
  PoseInfo pose;
  std::string hint;
  cv::Mat thumbnail_bgr;
};

class SelectedFramesModel {
 public:
  void clear();
  bool contains(size_t frame_index) const;
  void add(const SelectedFrame& frame);
  bool remove(size_t frame_index, SelectedFrame *removed = nullptr);
  const std::vector<SelectedFrame>& frames() const { return frames_; }
  size_t count() const { return frames_.size(); }

 private:
  std::vector<SelectedFrame> frames_;
};

}  // namespace kalibr_teaching_cpp
