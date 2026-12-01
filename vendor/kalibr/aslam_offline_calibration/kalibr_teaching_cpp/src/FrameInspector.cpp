#include "kalibr_teaching_cpp/FrameInspector.hpp"

#include <Eigen/Core>
#include <opencv2/imgproc.hpp>

namespace kalibr_teaching_cpp {

FrameInspector::FrameInspector(TargetDetector* detector) : detector_(detector) {}

static double blurScore(const cv::Mat& gray) {
  if (gray.empty()) return 0.0;
  cv::Mat lap;
  cv::Laplacian(gray, lap, CV_64F);
  cv::Scalar mean, stddev;
  cv::meanStdDev(lap, mean, stddev);
  return stddev[0] * stddev[0];
}

static std::string failureHint(bool success, int corner_count, double blur_var) {
  if (success) {
    if (corner_count < 20) return "检测成功但角点较少：请倾斜标定板或调整距离";
    return "检测成功";
  }
  std::string hint;
  if (blur_var < 80.0) hint += "图像可能模糊，请减慢移动速度";
  if (corner_count == 0) {
    if (!hint.empty()) hint += "；";
    hint += "未检测到 tag：检查标定板入画与 yaml 尺寸";
  } else {
    if (!hint.empty()) hint += "；";
    hint += "tag 不足：请展示更多标定板区域";
  }
  return hint.empty() ? "检测失败" : hint;
}

static cv::Mat drawOverlay(const cv::Mat& gray, bool success, int corner_count,
                           const aslam::cameras::GridCalibrationTargetObservation* obs,
                           const PoseInfo& pose) {
  cv::Mat bgr;
  if (gray.channels() == 1) cv::cvtColor(gray, bgr, cv::COLOR_GRAY2BGR);
  else bgr = gray.clone();
  const int h = bgr.rows;

  drawPoseGuidesOnImage(bgr, pose);

  if (success && obs) {
    std::vector<unsigned int> idxs;
    obs->getCornersIdx(idxs);
    for (unsigned int i : idxs) {
      Eigen::Vector2d pt;
      if (obs->imagePoint(i, pt)) {
        cv::circle(bgr, cv::Point(static_cast<int>(pt.x()), static_cast<int>(pt.y())), 4,
                   cv::Scalar(255, 0, 0), 2);
      }
    }
    cv::putText(bgr, "OK", cv::Point(20, 40), cv::FONT_HERSHEY_SIMPLEX, 1.0, cv::Scalar(0, 200, 0), 2);
    if (corner_count > 0) {
      const std::string corners = "corners:" + std::to_string(corner_count);
      cv::putText(bgr, corners, cv::Point(20, h - 12), cv::FONT_HERSHEY_SIMPLEX, 0.5,
                  cv::Scalar(0, 140, 255), 1, cv::LINE_AA);
    }
  } else {
    cv::putText(bgr, "Detection failed!", cv::Point(40, 60), cv::FONT_HERSHEY_SIMPLEX, 1.2,
                cv::Scalar(0, 0, 255), 3);
  }
  return bgr;
}

InspectionResult FrameInspector::inspect(
    const cv::Mat& image, double timestamp_sec,
    const aslam::cameras::GridCalibrationTargetObservation* /*cached*/) {
  InspectionResult result;
  if (image.empty()) {
    result.hint = "空图像";
    return result;
  }

  aslam::cameras::GridCalibrationTargetObservation obs = detector_->createObservation();
  bool success = detector_->detect(image, timestamp_sec, obs);
  result.success = success;
  result.blur_var = blurScore(image);

  if (success) {
    std::vector<unsigned int> corner_idxs;
    obs.getCornersIdx(corner_idxs);
    result.corner_count = static_cast<int>(corner_idxs.size());
    result.pose = classifyPoseFromObservation(obs, image.cols, image.rows);
  } else {
    result.corner_count = 0;
  }
  result.hint = failureHint(success, result.corner_count, result.blur_var);
  result.overlay_bgr = drawOverlay(image, success, result.corner_count,
                                     success ? &obs : nullptr, result.pose);
  return result;
}

}  // namespace kalibr_teaching_cpp
