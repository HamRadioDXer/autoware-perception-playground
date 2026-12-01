#pragma once

#include "kalibr_teaching_cpp/CalibReportData.hpp"
#include "kalibr_teaching_cpp/TargetDetector.hpp"

#include <QWidget>
#include <QRectF>
#include <QVector3D>
#include <QVector4D>
#include <vector>

class QPainter;

namespace kalibr_teaching_cpp {

// Projection is drawn with QPainter; no GPU/OpenGL context is needed.
class PoseTrajectory3DView : public QWidget {
  Q_OBJECT
 public:
  explicit PoseTrajectory3DView(QWidget* parent = nullptr);

  void setPoses(const std::vector<CalibPose>& poses);
  void setTargetGrid(const std::vector<QVector3D>& corners, int rows, int cols);
  void buildTargetGridFromAprilGrid(const AprilGridConfig& cfg);
  void clear();

 protected:
  void resizeEvent(QResizeEvent *event) override;
  void paintEvent(QPaintEvent* event) override;
  void mousePressEvent(QMouseEvent* event) override;
  void mouseMoveEvent(QMouseEvent* event) override;
  void mouseReleaseEvent(QMouseEvent* event) override;
  void mouseDoubleClickEvent(QMouseEvent* event) override;
  void wheelEvent(QWheelEvent* event) override;

 private:
  void updateBounds();
  void resetView();
  void autoFitScale();
  QRectF plotArea() const;
  QPointF project(const QVector3D& p) const;
  QVector3D rotatePoint(const QVector3D& v) const;
  void drawTargetGrid(QPainter& g) const;
  void drawCameras(QPainter& g) const;
  void drawScaleBar(QPainter& g) const;
  void drawOrientationGizmo(QPainter& g) const;
  double niceBarLengthM() const;

  std::vector<CalibPose> poses_;
  std::vector<QVector3D> target_grid_;
  int grid_rows_ = 0;
  int grid_cols_ = 0;

  QVector3D center_;
  QVector3D extent_;
  float span_ = 1.f;
  float yaw_ = 0.75f;
  float pitch_ = 0.45f;
  bool auto_fit_ = true;
  float scale_ = 120.f;
  float pan_x_ = 0.f;
  float pan_y_ = 0.f;
  QPoint last_mouse_;
  bool dragging_rotate_ = false;
  bool dragging_pan_ = false;
};

}  // namespace kalibr_teaching_cpp
