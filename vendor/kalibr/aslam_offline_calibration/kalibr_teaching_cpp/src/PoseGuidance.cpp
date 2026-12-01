#include "kalibr_teaching_cpp/PoseGuidance.hpp"

#include <aslam/cameras/GridCalibrationTargetObservation.hpp>
#include <opencv2/imgproc.hpp>
#include <sstream>

namespace kalibr_teaching_cpp {

namespace {

const char* kScreenZones[] = {
    "screen_tl", "screen_tc", "screen_tr", "screen_ml", "screen_center", "screen_mr",
    "screen_bl", "screen_bc", "screen_br",
};
const char* kDistanceKeys[] = {"dist_near", "dist_mid", "dist_far"};
const char* kTiltKeys[] = {"tilt_pitch_up", "tilt_pitch_down", "tilt_yaw_left", "tilt_yaw_right"};
const char* kPoseLabels[] = {
    "画面左上", "画面上方", "画面右上", "画面左侧", "画面正中", "画面右侧",
    "画面左下", "画面下方", "画面右下",
    "近距离", "中距离", "远距离",
    "俯仰↑", "俯仰↓", "偏航←", "偏航→",
};
// OpenCV Hershey fonts only support ASCII — use these on the image overlay.
const char* kPoseOverlayLabels[] = {
    "TL", "Top", "TR", "Left", "Center", "Right",
    "BL", "Bottom", "BR",
    "Near", "Mid", "Far",
    "Pitch+", "Pitch-", "Yaw<-", "Yaw->",
};
const char* kPoseActions[] = {
    "把标定板移到画面左上角，仍保持完整入画",
    "把标定板移到画面上方中央",
    "把标定板移到画面右上角",
    "把标定板移到画面左侧",
    "标定板居中、正对相机",
    "把标定板移到画面右侧",
    "把标定板移到画面左下角",
    "把标定板移到画面下方",
    "把标定板移到画面右下角",
    "靠近相机（约占画面 1/3 以上），保持清晰",
    "中等距离，标定板清晰充满画面中部",
    "远离相机（标定板较小但仍可检测）",
    "绕水平轴向上倾斜（顶部远离相机）",
    "绕水平轴向下倾斜（底部远离相机）",
    "向左偏转（左侧远离相机）",
    "向右偏转（右侧远离相机）",
};
const char* kPosePriority[] = {
    "screen_center", "dist_mid", "tilt_yaw_left", "tilt_yaw_right",
    "tilt_pitch_up", "tilt_pitch_down", "screen_tl", "screen_tr",
    "screen_bl", "screen_br", "screen_ml", "screen_mr", "screen_tc", "screen_bc",
    "dist_near", "dist_far",
};
const char* kAllKeys[] = {
    "screen_tl", "screen_tc", "screen_tr", "screen_ml", "screen_center", "screen_mr",
    "screen_bl", "screen_bc", "screen_br",
    "dist_near", "dist_mid", "dist_far",
    "tilt_pitch_up", "tilt_pitch_down", "tilt_yaw_left", "tilt_yaw_right",
};

std::string zoneFromPoint(double rx, double ry) {
  int col = rx < 0.33 ? 0 : (rx > 0.67 ? 2 : 1);
  int row = ry < 0.33 ? 0 : (ry > 0.67 ? 2 : 1);
  return kScreenZones[row * 3 + col];
}

std::string distanceKey(double area_ratio) {
  if (area_ratio > 0.14) return "dist_near";
  if (area_ratio < 0.045) return "dist_far";
  return "dist_mid";
}

double span(const std::vector<cv::Point2f>& pts) {
  if (pts.size() < 2) return 0.0;
  cv::Point2f mn = pts[0], mx = pts[0];
  for (const auto& p : pts) {
    mn.x = std::min(mn.x, p.x);
    mn.y = std::min(mn.y, p.y);
    mx.x = std::max(mx.x, p.x);
    mx.y = std::max(mx.y, p.y);
  }
  return cv::norm(mx - mn);
}

int keyIndex(const std::string& key) {
  for (size_t i = 0; i < sizeof(kAllKeys) / sizeof(kAllKeys[0]); ++i) {
    if (key == kAllKeys[i]) return static_cast<int>(i);
  }
  return -1;
}

}  // namespace

PoseInfo classifyPoseFromObservation(
    const std::vector<cv::Point2f>& img_pts,
    const std::vector<cv::Point3f>& tgt_pts,
    int image_width, int image_height) {
  PoseInfo info;
  if (img_pts.size() < 4 || image_width <= 0 || image_height <= 0) {
    return info;
  }

  double cx = 0, cy = 0;
  for (const auto& p : img_pts) {
    cx += p.x;
    cy += p.y;
  }
  cx /= img_pts.size();
  cy /= img_pts.size();
  double rx = cx / image_width;
  double ry = cy / image_height;

  float xmin = img_pts[0].x, xmax = img_pts[0].x, ymin = img_pts[0].y, ymax = img_pts[0].y;
  for (const auto& p : img_pts) {
    xmin = std::min(xmin, p.x);
    xmax = std::max(xmax, p.x);
    ymin = std::min(ymin, p.y);
    ymax = std::max(ymax, p.y);
  }
  double area_ratio = (xmax - xmin) * (ymax - ymin) / (image_width * image_height);

  info.screen_zone = zoneFromPoint(rx, ry);
  info.distance = distanceKey(area_ratio);
  info.area_ratio = area_ratio;
  info.active_keys.push_back(info.screen_zone);
  info.active_keys.push_back(info.distance);

  std::vector<float> tgt_x, tgt_y;
  for (const auto& p : tgt_pts) tgt_x.push_back(p.x);
  for (const auto& p : tgt_pts) tgt_y.push_back(p.y);
  std::sort(tgt_x.begin(), tgt_x.end());
  std::sort(tgt_y.begin(), tgt_y.end());
  float tgt_x_med = tgt_x[tgt_x.size() / 2];
  float tgt_y_med = tgt_y[tgt_y.size() / 2];

  std::vector<cv::Point2f> left, right, top, bottom;
  for (size_t i = 0; i < img_pts.size() && i < tgt_pts.size(); ++i) {
    if (tgt_pts[i].x < tgt_x_med) left.push_back(img_pts[i]);
    else right.push_back(img_pts[i]);
    if (tgt_pts[i].y < tgt_y_med) top.push_back(img_pts[i]);
    else bottom.push_back(img_pts[i]);
  }

  double top_span = span(top);
  double bottom_span = span(bottom);
  double left_span = span(left);
  double right_span = span(right);

  if (top_span > 0 && bottom_span > 0) {
    if (top_span < bottom_span * 0.82) info.tilts.push_back("tilt_pitch_up");
    if (bottom_span < top_span * 0.82) info.tilts.push_back("tilt_pitch_down");
  }
  if (left_span > 0 && right_span > 0) {
    if (left_span < right_span * 0.82) info.tilts.push_back("tilt_yaw_left");
    if (right_span < left_span * 0.82) info.tilts.push_back("tilt_yaw_right");
  }
  for (const auto& t : info.tilts) info.active_keys.push_back(t);

  std::ostringstream oss;
  std::ostringstream oss_overlay;
  bool first = true;
  for (const auto& key : info.active_keys) {
    int idx = keyIndex(key);
    if (idx < 0) continue;
    if (!first) {
      oss << " | ";
      oss_overlay << " | ";
    }
    oss << kPoseLabels[idx];
    oss_overlay << kPoseOverlayLabels[idx];
    first = false;
  }
  info.summary = oss.str();
  info.summary_overlay = oss_overlay.str();
  return info;
}

PoseInfo classifyPoseFromObservation(
    const aslam::cameras::GridCalibrationTargetObservation& observation,
    int image_width, int image_height) {
  std::vector<cv::Point2f> img;
  std::vector<cv::Point3f> tgt;
  observation.getCornersImageFrame(img);
  observation.getCornersTargetFrame(tgt);
  return classifyPoseFromObservation(img, tgt, image_width, image_height);
}

void drawPoseGuidesOnImage(cv::Mat& bgr, const PoseInfo& pose) {
  if (bgr.empty()) return;
  int w = bgr.cols, h = bgr.rows;
  for (int i = 1; i < 3; ++i) {
    int x = w * i / 3;
    int y = h * i / 3;
    cv::line(bgr, cv::Point(x, 0), cv::Point(x, h), cv::Scalar(70, 70, 70), 1);
    cv::line(bgr, cv::Point(0, y), cv::Point(w, y), cv::Scalar(70, 70, 70), 1);
  }
  if (!pose.summary_overlay.empty()) {
    cv::rectangle(bgr, cv::Point(0, 0), cv::Point(w, 36), cv::Scalar(0, 0, 0), -1);
    cv::putText(bgr, pose.summary_overlay, cv::Point(8, 24), cv::FONT_HERSHEY_SIMPLEX, 0.55,
                cv::Scalar(255, 255, 255), 1, cv::LINE_AA);
  }
}

void PoseCoverageTracker::reset() {
  covered_.assign(16, 0);
  total_frames_ = 0;
  success_frames_ = 0;
}

void PoseCoverageTracker::update(const PoseInfo& pose, bool success) {
  total_frames_++;
  if (!success) return;
  success_frames_++;
  for (const auto& key : pose.active_keys) {
    int idx = keyIndex(key);
    if (idx >= 0) covered_[idx]++;
  }
}

double PoseCoverageTracker::coverageRatio() const {
  size_t n = coveredCount();
  return static_cast<double>(n) / totalPoseKeys();
}

size_t PoseCoverageTracker::coveredCount() const {
  size_t n = 0;
  for (int c : covered_) if (c > 0) n++;
  return n;
}

bool PoseCoverageTracker::isCovered(const std::string& key) const {
  int idx = keyIndex(key);
  return idx >= 0 && covered_[idx] > 0;
}

size_t PoseCoverageTracker::totalPoseKeys() { return 16; }

std::string PoseCoverageTracker::nextHintLabel() const {
  for (const char* key : kPosePriority) {
    int idx = keyIndex(key);
    if (idx >= 0 && covered_[idx] == 0) return kPoseLabels[idx];
  }
  return "位姿覆盖充分";
}

std::string PoseCoverageTracker::nextHintAction() const {
  for (const char* key : kPosePriority) {
    int idx = keyIndex(key);
    if (idx >= 0 && covered_[idx] == 0) return kPoseActions[idx];
  }
  return "可停止采集或再补充少量随机姿态";
}

}  // namespace kalibr_teaching_cpp
