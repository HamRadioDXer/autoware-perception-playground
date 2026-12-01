#pragma once

#include <opencv2/core.hpp>
#include <string>
#include <vector>

namespace aslam {
namespace cameras {
class GridCalibrationTargetObservation;
}
}

namespace kalibr_teaching_cpp {

struct PoseInfo {
  std::vector<std::string> active_keys;
  std::string screen_zone;
  std::string distance;
  std::vector<std::string> tilts;
  std::string summary;
  std::string summary_overlay;  // ASCII only — OpenCV putText cannot render UTF-8
  double area_ratio = 0.0;
};

PoseInfo classifyPoseFromObservation(
    const std::vector<cv::Point2f>& image_corners,
    const std::vector<cv::Point3f>& target_corners,
    int image_width, int image_height);

PoseInfo classifyPoseFromObservation(
    const aslam::cameras::GridCalibrationTargetObservation& observation,
    int image_width, int image_height);

void drawPoseGuidesOnImage(cv::Mat& bgr, const PoseInfo& pose);

class PoseCoverageTracker {
 public:
  void reset();
  void update(const PoseInfo& pose, bool success);
  double coverageRatio() const;
  size_t coveredCount() const;
  std::string nextHintLabel() const;
  std::string nextHintAction() const;
  bool isCovered(const std::string& key) const;
  static size_t totalPoseKeys();

 private:
  std::vector<int> covered_;
  size_t total_frames_ = 0;
  size_t success_frames_ = 0;
};

}  // namespace kalibr_teaching_cpp
