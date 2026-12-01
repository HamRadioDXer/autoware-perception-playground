#pragma once

#include <aslam/cameras/GridCalibrationTargetBase.hpp>
#include <aslam/cameras/GridCalibrationTargetObservation.hpp>
#include <aslam/cameras/GridDetector.hpp>
#include <boost/shared_ptr.hpp>
#include <opencv2/core.hpp>
#include <string>

namespace kalibr_teaching_cpp {

struct AprilGridConfig {
  size_t tag_rows = 7;
  size_t tag_cols = 7;
  double tag_size = 0.08;
  double tag_spacing = 0.3;
};

AprilGridConfig loadAprilGridYaml(const std::string& path, std::string& error);
bool saveAprilGridYaml(const std::string& path, const AprilGridConfig& cfg, std::string& error);

class TargetDetector {
 public:
  bool loadTarget(const std::string& yaml_path);
  bool loadTarget(const AprilGridConfig& config);
  bool detect(const cv::Mat& image, double timestamp_sec,
              aslam::cameras::GridCalibrationTargetObservation& observation) const;
  aslam::cameras::GridCalibrationTargetObservation createObservation() const;
  const AprilGridConfig& config() const { return config_; }
  std::string lastError() const { return last_error_; }

 private:
  bool initDetector();

  AprilGridConfig config_;
  boost::shared_ptr<aslam::cameras::GridDetector> detector_;
  aslam::cameras::GridCalibrationTargetBase::Ptr grid_;
  mutable std::string last_error_;
};

}  // namespace kalibr_teaching_cpp
