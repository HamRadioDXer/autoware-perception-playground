#pragma once

#include <QString>
#include <QVector2D>
#include <QVector3D>
#include <QVector4D>
#include <QQuaternion>
#include <vector>

namespace kalibr_teaching_cpp {

struct CalibPose {
  double timestamp = 0.0;
  QVector3D t;
  QVector4D q;  // Kalibr sm::Transformation: x, y, z, w (JPL/passive)
};

// sm::kinematics::quat2r uses the conjugate of Qt's Hamilton convention.
// Keep the JSON format unchanged; convert only at the rendering boundary.
inline QQuaternion reportRotation(const QVector4D &q) {
  return QQuaternion(q.w(),-q.x(),-q.y(),-q.z()).normalized();
}

struct CalibCameraReport {
  int cam_id = 0;
  int width = 0;
  int height = 0;
  std::vector<CalibPose> poses;
  std::vector<QVector2D> polar_error;     // angle deg, error px
  std::vector<QVector2D> azimuthal_error;
  std::vector<QVector2D> reproj_corners;
  std::vector<QVector2D> reproj_errors;
  std::vector<int> reproj_view_index;
};

struct CalibReportData {
  std::vector<QVector3D> target_grid;
  int target_grid_rows = 0;
  int target_grid_cols = 0;
  std::vector<CalibCameraReport> cameras;

  const CalibCameraReport* cam0() const {
    if (cameras.empty()) return nullptr;
    return &cameras[0];
  }
};

class CalibReportLoader {
 public:
  static bool load(const QString& path, CalibReportData& out, QString& error);
};

}  // namespace kalibr_teaching_cpp
