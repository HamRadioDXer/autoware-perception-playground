#pragma once

#include <QPointF>
#include <QString>
#include <QVector>
#include <QVector3D>

namespace kalibr_imucam_teaching_cpp {

struct Vec3Series {
  QVector<double> t;
  QVector<QVector3D> v;
};

struct ImuReport {
  int imu_id = 0;
  QString topic;
  QVector<QPointF> sample_dt_ms;
  Vec3Series gyro_measured;
  Vec3Series gyro_predicted;
  Vec3Series gyro_error;
  Vec3Series gyro_bias;
  Vec3Series accel_measured;
  Vec3Series accel_predicted;
  Vec3Series accel_error;
  Vec3Series accel_bias;
  double gyro_sigma = 0.0;
  double accel_sigma = 0.0;
};

struct CameraReport {
  int cam_id = 0;
  QVector<QPointF> reprojection_errors;
  QVector<int> view_index;
};

struct ImucamReport {
  QString summary;
  Vec3Series trajectory;
  QVector<ImuReport> imus;
  QVector<CameraReport> cameras;
};

class ReportDataLoader {
 public:
  static bool load(const QString& path, ImucamReport& out, QString& error);
};

}  // namespace kalibr_imucam_teaching_cpp
