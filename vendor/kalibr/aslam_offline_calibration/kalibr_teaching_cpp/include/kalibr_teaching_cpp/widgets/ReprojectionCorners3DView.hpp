#pragma once

#include "kalibr_teaching_cpp/CalibReportData.hpp"
#include "kalibr_teaching_cpp/TargetDetector.hpp"

#include <QColor>
#include <QWidget>
#include <QRectF>
#include <QVector3D>
#include <vector>

class QPainter;

namespace kalibr_teaching_cpp {

/** Interactive 3D: calibration board corners in camera frame (meters). */
class ReprojectionCorners3DView : public QWidget {
  Q_OBJECT
public:
  explicit ReprojectionCorners3DView(QWidget *parent = nullptr);

  void setCameraFrameScene(const std::vector<CalibPose> &poses,
                           const std::vector<QVector3D> &target_grid,
                           int grid_rows, int grid_cols);
  void buildTargetGridFromAprilGrid(const AprilGridConfig &cfg);
  void clear();
  void setOpticalAxisView();

protected:
  void resizeEvent(QResizeEvent *event) override;
  void paintEvent(QPaintEvent *event) override;
  void mousePressEvent(QMouseEvent *event) override;
  void mouseMoveEvent(QMouseEvent *event) override;
  void mouseReleaseEvent(QMouseEvent *event) override;
  void mouseDoubleClickEvent(QMouseEvent *event) override;
  void wheelEvent(QWheelEvent *event) override;

private:
  struct FrameCloud {
    int view_id = 0;
    QColor color;
    std::vector<QVector3D> corners;
  };

  void rebuildPointCloud();
  void updateBounds();
  void resetView();
  void autoFitScale();
  QRectF plotArea() const;
  QPointF project(const QVector3D &p) const;
  QVector3D rotatePoint(const QVector3D &v) const;
  void drawCameraOrigin(QPainter &g) const;
  void drawFrameClouds(QPainter &g) const;
  void drawScaleBar(QPainter &g) const;
  void drawScaleLegend(QPainter &g) const;
  void drawOrientationGizmo(QPainter &g) const;
  double niceBarLengthM() const;

  std::vector<CalibPose> poses_;
  std::vector<QVector3D> target_grid_;
  int grid_rows_ = 0;
  int grid_cols_ = 0;
  std::vector<FrameCloud> frames_;
  int max_view_index_ = 1;

  QVector3D center_;
  QVector3D extent_;
  float span_ = 1.f;
  float yaw_ = 0.85f;
  float pitch_ = 0.55f;
  float roll_ = 0.f;
  bool auto_fit_ = true;
  float scale_ = 1.f;
  float pan_x_ = 0.f;
  float pan_y_ = 0.f;
  QPoint last_mouse_;
  bool dragging_rotate_ = false;
  bool dragging_pan_ = false;
};

} // namespace kalibr_teaching_cpp
