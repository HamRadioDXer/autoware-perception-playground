#pragma once

#include "kalibr_teaching_cpp/CalibReportData.hpp"
#include "kalibr_teaching_cpp/TargetDetector.hpp"
#include "kalibr_teaching_cpp/widgets/PlotCanvas.hpp"

#include <QWidget>
#include <vector>

#include <QVector3D>

namespace kalibr_teaching_cpp {

class CalibPlotWidgets {
 public:
  static QWidget* makePolarErrorWidget(const CalibCameraReport& cam, QWidget* parent);
  static QWidget* makeAzimuthalErrorWidget(const CalibCameraReport& cam, QWidget* parent);
  static QWidget* makeReprojection3DWidget(const CalibCameraReport& cam,
                                           const std::vector<QVector3D>& target_grid,
                                           int target_grid_rows, int target_grid_cols,
                                           const AprilGridConfig& target_fallback,
                                           QWidget* parent);
  static QWidget* makeReprojectionErrorsWidget(const CalibCameraReport& cam, QWidget* parent);
};

}  // namespace kalibr_teaching_cpp
