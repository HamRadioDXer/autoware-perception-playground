#include "kalibr_teaching_cpp/widgets/ReprojectionCorners3DView.hpp"

#include "kalibr_teaching_cpp/widgets/PlotCanvas.hpp"

#include <QFont>
#include <QMouseEvent>
#include <QPainter>
#include <QQuaternion>
#include <QWheelEvent>
#include <QtMath>
#include <algorithm>

namespace kalibr_teaching_cpp {

namespace {

QVector3D quatInverseRotate(const QVector4D &q, const QVector3D &v) {
  return reportRotation(q).conjugated().rotatedVector(v);
}

QString formatMeters(float v) {
  if (std::abs(v) >= 1.f)
    return QString::number(v, 'f', 2) + " m";
  if (std::abs(v) >= 0.01f)
    return QString::number(v, 'f', 3) + " m";
  return QString::number(v * 1000.f, 'f', 1) + " mm";
}

} // namespace

ReprojectionCorners3DView::ReprojectionCorners3DView(QWidget *parent)
    : QWidget(parent) {
  setMinimumSize(120, 100);
  setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
  setAutoFillBackground(true);
}

void ReprojectionCorners3DView::clear() {
  poses_.clear();
  target_grid_.clear();
  grid_rows_ = 0;
  grid_cols_ = 0;
  frames_.clear();
  max_view_index_ = 1;
  updateBounds();
  update();
}

void ReprojectionCorners3DView::buildTargetGridFromAprilGrid(
    const AprilGridConfig &cfg) {
  const int rows = static_cast<int>(2 * cfg.tag_rows);
  const int cols = static_cast<int>(2 * cfg.tag_cols);
  std::vector<QVector3D> corners;
  for (int r = 0; r < rows; ++r) {
    for (int c = 0; c < cols; ++c) {
      const float x = (c / 2) * (1.f + static_cast<float>(cfg.tag_spacing)) *
                          static_cast<float>(cfg.tag_size) +
                      (c % 2) * static_cast<float>(cfg.tag_size);
      const float y = (r / 2) * (1.f + static_cast<float>(cfg.tag_spacing)) *
                          static_cast<float>(cfg.tag_size) +
                      (r % 2) * static_cast<float>(cfg.tag_size);
      corners.push_back(QVector3D(x, y, 0.f));
    }
  }
  target_grid_ = corners;
  grid_rows_ = rows;
  grid_cols_ = cols;
  rebuildPointCloud();
}

void ReprojectionCorners3DView::setCameraFrameScene(
    const std::vector<CalibPose> &poses,
    const std::vector<QVector3D> &target_grid, int grid_rows, int grid_cols) {
  poses_ = poses;
  target_grid_ = target_grid;
  grid_rows_ = grid_rows;
  grid_cols_ = grid_cols;
  rebuildPointCloud();
}

void ReprojectionCorners3DView::rebuildPointCloud() {
  frames_.clear();
  if (poses_.empty() || target_grid_.empty() || grid_rows_ < 2 ||
      grid_cols_ < 2) {
    max_view_index_ = 1;
    updateBounds();
    update();
    return;
  }

  max_view_index_ = static_cast<int>(poses_.size());
  for (size_t view_id = 0; view_id < poses_.size(); ++view_id) {
    const CalibPose &pose = poses_[view_id];
    const double t =
        static_cast<double>(view_id) / std::max(1, max_view_index_ - 1);

    FrameCloud frame;
    frame.view_id = static_cast<int>(view_id);
    frame.color = jetColor(t);

    for (const QVector3D &p_t : target_grid_) {
      const QVector3D delta = p_t - pose.t;
      frame.corners.push_back(quatInverseRotate(pose.q, delta));
    }
    frames_.push_back(frame);
  }

  updateBounds();
  resetView();
}

void ReprojectionCorners3DView::updateBounds() {
  QVector3D mn(1e9, 1e9, 1e9);
  QVector3D mx(-1e9, -1e9, -1e9);
  bool has = false;

  auto expand = [&](const QVector3D &p) {
    has = true;
    mn.setX(std::min(mn.x(), p.x()));
    mn.setY(std::min(mn.y(), p.y()));
    mn.setZ(std::min(mn.z(), p.z()));
    mx.setX(std::max(mx.x(), p.x()));
    mx.setY(std::max(mx.y(), p.y()));
    mx.setZ(std::max(mx.z(), p.z()));
  };

  expand(QVector3D(0, 0, 0));
  for (const FrameCloud &frame : frames_) {
    for (const QVector3D &p : frame.corners)
      expand(p);
  }

  if (!has) {
    center_ = QVector3D(0, 0, 0.5f);
    extent_ = QVector3D(0.2f, 0.2f, 0.2f);
    span_ = 0.2f;
    return;
  }

  center_ = (mn + mx) * 0.5f;
  extent_ = mx - mn;
  span_ = std::max({extent_.x(), extent_.y(), extent_.z(), 0.15f});
}

QRectF ReprojectionCorners3DView::plotArea() const {
  const qreal top = 24;
  const qreal bottom = 32;
  const qreal left = 8;
  const qreal right = 76;
  return QRectF(left, top, std::max(20.0, width() - left - right),
                std::max(20.0, height() - top - bottom));
}

void ReprojectionCorners3DView::resetView() {
  auto_fit_ = true;
  yaw_ = 0.85f;
  pitch_ = 0.55f;
  roll_ = 0.f;
  pan_x_ = 0.f;
  pan_y_ = 0.f;
  autoFitScale();
  update();
}

void ReprojectionCorners3DView::setOpticalAxisView() {
  auto_fit_ = true;
  yaw_ = 0.f;
  pitch_ = 0.f;
  roll_ = 0.f;
  pan_x_ = 0.f;
  pan_y_ = 0.f;
  autoFitScale();
  update();
}

void ReprojectionCorners3DView::autoFitScale() {
  const QRectF area = plotArea();
  float halfX=.05f, halfY=.05f;
  auto expand=[&](const QVector3D &p) {
    const auto view=rotatePoint(p-center_);
    halfX=std::max(halfX,std::abs(view.x()));
    halfY=std::max(halfY,std::abs(view.y()));
  };
  expand(QVector3D(0,0,0));
  for (const auto &frame : frames_) for (const auto &p : frame.corners) expand(p);
  scale_=std::min(float(area.width())*.40f/halfX,float(area.height())*.40f/halfY);
}

double ReprojectionCorners3DView::niceBarLengthM() const {
  const float targetPx = 70.f;
  const float raw = targetPx / std::max(scale_, 1.f);
  const double mag = std::pow(
      10.0, std::floor(std::log10(std::max(static_cast<double>(raw), 1e-6))));
  const double norm = raw / mag;
  double nice = 1.0;
  if (norm < 1.5)
    nice = 1.0;
  else if (norm < 3.5)
    nice = 2.0;
  else if (norm < 7.5)
    nice = 5.0;
  else
    nice = 10.0;
  return nice * mag;
}

QVector3D ReprojectionCorners3DView::rotatePoint(const QVector3D &v) const {
  const float cy = std::cos(yaw_);
  const float sy = std::sin(yaw_);
  const float cp = std::cos(pitch_);
  const float sp = std::sin(pitch_);
  const float cr = std::cos(roll_);
  const float sr = std::sin(roll_);
  const float x1 = cy * v.x() + sy * v.z();
  const float z1 = -sy * v.x() + cy * v.z();
  const float y2 = cp * v.y() - sp * z1;
  const float z2 = sp * v.y() + cp * z1;
  return QVector3D(cr * x1 - sr * y2, sr * x1 + cr * y2, z2);
}

QPointF ReprojectionCorners3DView::project(const QVector3D &p) const {
  const QRectF area = plotArea();
  const QVector3D view = rotatePoint(p - center_);
  return QPointF(area.center().x() + pan_x_ + view.x() * scale_,
                 area.center().y() + pan_y_ + view.y() * scale_);
}

void ReprojectionCorners3DView::drawCameraOrigin(QPainter &g) const {
  const float axisLen = std::max(0.04f, span_ * 0.08f);
  const QPointF o = project(QVector3D(0, 0, 0));

  g.setPen(QPen(QColor(200, 40, 40), 2));
  g.drawLine(o, project(QVector3D(axisLen, 0, 0)));
  g.setPen(QPen(QColor(40, 160, 40), 2));
  g.drawLine(o, project(QVector3D(0, axisLen, 0)));
  g.setPen(QPen(QColor(40, 100, 200), 2));
  const QPointF optical = project(QVector3D(0, 0, axisLen));
  g.drawLine(o, optical);

  const QPointF right = project(QVector3D(axisLen * 0.35f, 0, 0));
  const QPointF down = project(QVector3D(0, axisLen * 0.35f, 0));
  g.setBrush(QColor(80, 80, 80, 70));
  g.setPen(QPen(palette().color(QPalette::WindowText), 1));
  QPolygonF body;
  body << optical << right << down;
  g.drawPolygon(body);

  g.setBrush(palette().color(QPalette::WindowText));
  g.drawEllipse(o, 4, 4);
  g.setPen(palette().color(QPalette::WindowText));
  QFont f = g.font();
  f.setPixelSize(12);
  g.setFont(f);
  g.drawText(QRectF(o.x() + 4, o.y() - 10, 36, 12),
             Qt::AlignLeft | Qt::AlignVCenter, "相机");
}

void ReprojectionCorners3DView::drawFrameClouds(QPainter &g) const {
  if (grid_rows_ < 2 || grid_cols_ < 2)
    return;

  for (const FrameCloud &frame : frames_) {
    if (frame.corners.size() < static_cast<size_t>(grid_rows_ * grid_cols_))
      continue;

    g.setPen(QPen(frame.color, 1.2));
    for (int r = 0; r < grid_rows_; ++r) {
      for (int c = 0; c < grid_cols_ - 1; ++c) {
        const int i0 = r * grid_cols_ + c;
        const int i1 = i0 + 1;
        g.drawLine(project(frame.corners[i0]), project(frame.corners[i1]));
      }
    }
    for (int c = 0; c < grid_cols_; ++c) {
      for (int r = 0; r < grid_rows_ - 1; ++r) {
        const int i0 = r * grid_cols_ + c;
        const int i1 = (r + 1) * grid_cols_ + c;
        g.drawLine(project(frame.corners[i0]), project(frame.corners[i1]));
      }
    }

    g.setPen(frame.color);
    for (const QVector3D &p : frame.corners) {
      const QPointF pt = project(p);
      g.drawEllipse(pt, 2, 2);
    }
  }
}

void ReprojectionCorners3DView::drawScaleBar(QPainter &g) const {
  const QRectF area = plotArea();
  const double barM = niceBarLengthM();
  const float barPx = static_cast<float>(barM) * scale_;
  const int x0 = static_cast<int>(area.left() + 6);
  const int y0 = static_cast<int>(area.bottom() - 4);
  g.setPen(QPen(palette().color(QPalette::WindowText), 2));
  g.drawLine(x0, y0, x0 + static_cast<int>(barPx), y0);
  g.drawLine(x0, y0 - 4, x0, y0 + 4);
  g.drawLine(x0 + static_cast<int>(barPx), y0 - 4, x0 + static_cast<int>(barPx),
             y0 + 4);
  g.setPen(palette().color(QPalette::WindowText));
  QFont f = g.font();
  f.setPixelSize(12);
  g.setFont(f);
  g.drawText(x0, y0 - 16, formatMeters(static_cast<float>(barM)));
}

void ReprojectionCorners3DView::drawScaleLegend(QPainter &g) const {
  const QRectF area = plotArea();
  const int cbRight = width() - 8;
  const int cbWidth = 12;
  const int x = cbRight - cbWidth;
  const int y0 = static_cast<int>(area.top());
  const int h = static_cast<int>(area.height());
  for (int y = 0; y < h; ++y) {
    const double t = 1.0 - static_cast<double>(y) / h;
    g.setPen(jetColor(t));
    g.drawLine(x, y0 + y, x + cbWidth - 1, y0 + y);
  }
  g.setPen(palette().color(QPalette::WindowText));
  QFont f = g.font();
  f.setPixelSize(12);
  g.setFont(f);
  g.setBrush(Qt::NoBrush);
  g.drawRect(x, y0, cbWidth, h);
  g.drawText(cbRight + 2, y0 + 10, QString::number(max_view_index_ - 1));
  g.drawText(cbRight + 2, y0 + h - 12, "0");
  g.drawText(x - 40, y0 - 14, cbWidth + 80, 12, Qt::AlignHCenter | Qt::AlignTop,
             "图像序号");
}

void ReprojectionCorners3DView::drawOrientationGizmo(QPainter &g) const {
  const QRectF area = plotArea();
  const QPointF origin(area.right() - 45, area.bottom() - 28);
  const float len = 20.f;
  const QVector3D axes[] = {QVector3D(len, 0, 0), QVector3D(0, len, 0),
                            QVector3D(0, 0, len)};
  const QColor colors[] = {QColor(180, 60, 60), QColor(60, 150, 60),
                           QColor(60, 100, 180)};
  const char *labels[] = {"X(m)", "Y(m)", "Z(m)"};
  for (int i = 0; i < 3; ++i) {
    const QVector3D dir = rotatePoint(axes[i]);
    const QPointF tip(origin.x() + dir.x(), origin.y() + dir.y());
    g.setPen(QPen(colors[i], 2));
    g.drawLine(origin, tip);
    g.drawText(tip.x() + 2, tip.y() + 4, labels[i]);
  }
}

void ReprojectionCorners3DView::resizeEvent(QResizeEvent *event) {
  QWidget::resizeEvent(event);
  if (auto_fit_) autoFitScale();
}

void ReprojectionCorners3DView::paintEvent(QPaintEvent *) {
  QPainter g(this);
  g.setRenderHint(QPainter::Antialiasing, true);
  g.fillRect(rect(), palette().color(QPalette::Window));

  const QRectF area = plotArea();
  g.setPen(palette().color(QPalette::Mid));
  g.drawRect(area);

  if (frames_.empty()) {
    g.setPen(palette().color(QPalette::WindowText));
    g.drawText(area, Qt::AlignCenter, "无位姿/标定板数据");
    return;
  }

  drawFrameClouds(g);
  drawCameraOrigin(g);
  drawScaleBar(g);
  drawScaleLegend(g);
  drawOrientationGizmo(g);
}

void ReprojectionCorners3DView::mousePressEvent(QMouseEvent *event) {
  last_mouse_ = event->pos();
  if (event->button() == Qt::LeftButton)
    dragging_rotate_ = true;
  if (event->button() == Qt::RightButton || event->button() == Qt::MiddleButton)
    dragging_pan_ = true;
}

void ReprojectionCorners3DView::mouseMoveEvent(QMouseEvent *event) {
  const QPoint delta = event->pos() - last_mouse_;
  if (dragging_rotate_) {
    auto_fit_ = false;
    if (event->modifiers() & Qt::ShiftModifier) {
      roll_ += delta.x() * 0.008f;
      roll_ = std::remainder(roll_, static_cast<float>(2.0 * M_PI));
    } else {
      yaw_ += delta.x() * 0.008f;
      pitch_ -= delta.y() * 0.008f;
      pitch_ = std::max(-1.45f, std::min(1.45f, pitch_));
    }
    update();
  } else if (dragging_pan_) {
    auto_fit_ = false;
    pan_x_ += delta.x();
    pan_y_ += delta.y();
    update();
  }
  last_mouse_ = event->pos();
}

void ReprojectionCorners3DView::mouseReleaseEvent(QMouseEvent *event) {
  if (event->button() == Qt::LeftButton)
    dragging_rotate_ = false;
  if (event->button() == Qt::RightButton || event->button() == Qt::MiddleButton)
    dragging_pan_ = false;
}

void ReprojectionCorners3DView::mouseDoubleClickEvent(QMouseEvent *) {
  resetView();
}

void ReprojectionCorners3DView::wheelEvent(QWheelEvent *event) {
  auto_fit_ = false;
  const float steps = event->angleDelta().y() / 120.f;
  scale_ *= std::pow(1.12f, steps);
  const QRectF area = plotArea();
  const float minDim =
      static_cast<float>(std::min(area.width(), area.height()));
  scale_ = std::max(minDim / (span_ * 25.f),
                    std::min(minDim / (span_ * 0.06f), scale_));
  update();
}

} // namespace kalibr_teaching_cpp
