#pragma once
#include "kalibr_teaching_cpp/CalibReportData.hpp"
#include "kalibr_teaching_cpp/TargetDetector.hpp"
#include <QLabel>
#include <QTabWidget>
#include <QStackedWidget>

namespace kalibr_teaching_cpp {
class CalibReportPanel : public QWidget {
  Q_OBJECT
public:
  explicit CalibReportPanel(QWidget *parent = nullptr);
  void loadReport(const CalibReportData &data, const AprilGridConfig &targetFallback = AprilGridConfig());
  void showPlaceholder(const QString &message);
  void setCameraSummary(const QString &camchainPath);
  static double reprojectionRms(const CalibCameraReport &camera);
private:
  QLabel *placeholder_ = nullptr, *rms_ = nullptr, *poses_ = nullptr;
  QLabel *resolution_ = nullptr, *camera_summary_ = nullptr;
  QTabWidget *tabs_ = nullptr;
  QStackedWidget *errors_ = nullptr, *spatial_ = nullptr;
};
}
