#pragma once

#include "kalibr_teaching_cpp/PoseGuidance.hpp"
#include "kalibr_teaching_cpp/TargetDetector.hpp"

#include <opencv2/core.hpp>
#include <string>

namespace kalibr_teaching_cpp {

struct InspectionResult {
  bool success = false;
  int corner_count = 0;
  double blur_var = 0.0;
  std::string hint;
  PoseInfo pose;
  cv::Mat overlay_bgr;
};

class FrameInspector {
 public:
  explicit FrameInspector(TargetDetector* detector);

  InspectionResult inspect(const cv::Mat& image, double timestamp_sec,
                           const aslam::cameras::GridCalibrationTargetObservation* observation = nullptr);

 private:
  TargetDetector* detector_;
};

}  // namespace kalibr_teaching_cpp
