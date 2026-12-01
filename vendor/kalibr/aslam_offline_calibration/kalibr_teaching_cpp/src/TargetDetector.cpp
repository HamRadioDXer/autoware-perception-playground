#include "kalibr_teaching_cpp/TargetDetector.hpp"

#include <aslam/cameras.hpp>
#include <aslam/cameras/GridCalibrationTargetAprilgrid.hpp>
#include <aslam/cameras/GridDetector.hpp>
#include <aslam/Time.hpp>
#include <fstream>
#include <sstream>
#include <cmath>
#include <QSaveFile>
#include <QTextStream>
#include <QRegularExpression>
#include <QLocale>

namespace kalibr_teaching_cpp {

using namespace aslam::cameras;

static double parseYamlDouble(const std::string& line) {
  auto pos = line.find(':');
  if (pos == std::string::npos) return 0.0;
  return std::stod(line.substr(pos + 1));
}

static size_t parseYamlSize(const std::string& line) {
  return static_cast<size_t>(parseYamlDouble(line));
}

AprilGridConfig loadAprilGridYaml(const std::string& path, std::string& error) {
  AprilGridConfig cfg;
  std::ifstream in(path);
  if (!in) {
    error = "Cannot open yaml: " + path;
    return cfg;
  }
  std::string line;
  try {
  while (std::getline(in, line)) {
  if (line.find_first_not_of(" \t") == std::string::npos || line[line.find_first_not_of(" \t")] == '#') continue;
  if (line.find("tagCols") != std::string::npos) cfg.tag_cols = parseYamlSize(line);
  if (line.find("tagRows") != std::string::npos) cfg.tag_rows = parseYamlSize(line);
  if (line.find("tagSize") != std::string::npos) cfg.tag_size = parseYamlDouble(line);
  if (line.find("tagSpacing") != std::string::npos) cfg.tag_spacing = parseYamlDouble(line);
  }
  if (cfg.tag_rows<2 || cfg.tag_rows>32 || cfg.tag_cols<2 || cfg.tag_cols>32 ||
      !std::isfinite(cfg.tag_size) || cfg.tag_size<=0 || !std::isfinite(cfg.tag_spacing) || cfg.tag_spacing<=0)
    error = "标定板行列数、边长或间距无效";
  } catch (const std::exception &e) { error = std::string("标定板 YAML 数值无效: ") + e.what(); }
  return cfg;
}

bool saveAprilGridYaml(const std::string& path, const AprilGridConfig& cfg, std::string& error) {
  QSaveFile file(QString::fromStdString(path));
  if (!file.open(QIODevice::WriteOnly | QIODevice::Text)) {
    error = "Cannot write yaml: " + path;
    return false;
  }
  QTextStream out(&file); out.setLocale(QLocale::c()); out.setRealNumberPrecision(17);
  out << "target_type: 'aprilgrid'\n";
  out << "tagCols: " << static_cast<qulonglong>(cfg.tag_cols) << "\n";
  out << "tagRows: " << static_cast<qulonglong>(cfg.tag_rows) << "\n";
  out << "tagSize: " << cfg.tag_size << "\n";
  out << "tagSpacing: " << cfg.tag_spacing << "\n";
  out.flush();
  if (out.status()!=QTextStream::Ok || !file.commit()) {
    error = "Failed writing yaml: " + path;
    return false;
  }
  return true;
}

bool TargetDetector::initDetector() {
  using namespace aslam::cameras;
  GridCalibrationTargetAprilgrid::AprilgridOptions options;
  options.showExtractionVideo = false;
  options.minTagsForValidObs =
      static_cast<unsigned int>(std::max(config_.tag_rows, config_.tag_cols) + 1);

  GridCalibrationTargetAprilgrid::Ptr grid(
      new GridCalibrationTargetAprilgrid(
          config_.tag_rows, config_.tag_cols, config_.tag_size, config_.tag_spacing, options));
  grid_ = grid;

  boost::shared_ptr<DistortedPinholeCameraGeometry> geometry(
      new DistortedPinholeCameraGeometry());

  GridDetector::GridDetectorOptions det_options;
  det_options.filterCornerOutliers = false;
  detector_.reset(new GridDetector(geometry, grid, det_options));
  return true;
}

bool TargetDetector::loadTarget(const std::string& yaml_path) {
  last_error_.clear();
  std::string err;
  config_ = loadAprilGridYaml(yaml_path, err);
  if (!err.empty()) {
    last_error_ = err;
    return false;
  }
  return initDetector();
}

bool TargetDetector::loadTarget(const AprilGridConfig& config) {
  last_error_.clear();
  if (config.tag_rows<2 || config.tag_rows>32 || config.tag_cols<2 || config.tag_cols>32 ||
      !std::isfinite(config.tag_size) || config.tag_size<=0 || !std::isfinite(config.tag_spacing) || config.tag_spacing<=0) {
    last_error_ = "标定板参数无效"; return false;
  }
  config_ = config;
  return initDetector();
}

bool TargetDetector::detect(const cv::Mat& image, double timestamp_sec,
                            GridCalibrationTargetObservation& observation) const {
  if (!detector_) {
    last_error_ = "Detector not loaded";
    return false;
  }
  aslam::Time stamp(timestamp_sec);
  return detector_->findTargetNoTransformation(image, stamp, observation);
}

GridCalibrationTargetObservation TargetDetector::createObservation() const {
  return GridCalibrationTargetObservation(grid_);
}

}  // namespace kalibr_teaching_cpp
