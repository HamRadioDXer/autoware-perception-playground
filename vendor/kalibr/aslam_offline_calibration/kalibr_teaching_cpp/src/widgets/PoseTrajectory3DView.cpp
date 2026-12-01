#include "kalibr_teaching_cpp/widgets/PoseTrajectory3DView.hpp"

#include <QFont>
#include <QMouseEvent>
#include <QPainter>
#include <QSizePolicy>
#include <QPolygonF>
#include <QWheelEvent>
#include <QQuaternion>
#include <QtMath>
#include <algorithm>

namespace kalibr_teaching_cpp {

namespace {

QVector3D quatRotate(const QVector4D& q, const QVector3D& v) {
  return reportRotation(q).rotatedVector(v);
}

QString formatMeters(float v) {
  if (std::abs(v) >= 1.f) return QString::number(v, 'f', 2) + " m";
  if (std::abs(v) >= 0.01f) return QString::number(v, 'f', 3) + " m";
  return QString::number(v * 1000.f, 'f', 1) + " mm";
}

}  // namespace

PoseTrajectory3DView::PoseTrajectory3DView(QWidget* parent) : QWidget(parent) {
  setMinimumSize(120, 100);
  setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
  setAutoFillBackground(true);
}

void PoseTrajectory3DView::clear() {
  poses_.clear();
  target_grid_.clear();
  grid_rows_ = 0;
  grid_cols_ = 0;
  updateBounds();
  update();
}

void PoseTrajectory3DView::setTargetGrid(const std::vector<QVector3D>& corners, int rows, int cols) {
  target_grid_ = corners;
  grid_rows_ = rows;
  grid_cols_ = cols;
  updateBounds();
  if (!poses_.empty()) autoFitScale();
  update();
}

void PoseTrajectory3DView::buildTargetGridFromAprilGrid(const AprilGridConfig& cfg) {
  const int rows = static_cast<int>(2 * cfg.tag_rows);
  const int cols = static_cast<int>(2 * cfg.tag_cols);
  std::vector<QVector3D> corners;
  for (int r = 0; r < rows; ++r) {
    for (int c = 0; c < cols; ++c) {
      const float x = (c / 2) * (1.f + static_cast<float>(cfg.tag_spacing)) * static_cast<float>(cfg.tag_size) +
                      (c % 2) * static_cast<float>(cfg.tag_size);
      const float y = (r / 2) * (1.f + static_cast<float>(cfg.tag_spacing)) * static_cast<float>(cfg.tag_size) +
                      (r % 2) * static_cast<float>(cfg.tag_size);
      corners.push_back(QVector3D(x, y, 0.f));
    }
  }
  setTargetGrid(corners, rows, cols);
}

void PoseTrajectory3DView::setPoses(const std::vector<CalibPose>& poses) {
  poses_ = poses;
  updateBounds();
  resetView();
}

void PoseTrajectory3DView::updateBounds() {
  QVector3D mn(1e9, 1e9, 1e9);
  QVector3D mx(-1e9, -1e9, -1e9);
  bool has = false;

  auto expand = [&](const QVector3D& p) {
    has = true;
    mn.setX(std::min(mn.x(), p.x()));
    mn.setY(std::min(mn.y(), p.y()));
    mn.setZ(std::min(mn.z(), p.z()));
    mx.setX(std::max(mx.x(), p.x()));
    mx.setY(std::max(mx.y(), p.y()));
    mx.setZ(std::max(mx.z(), p.z()));
  };

  for (const CalibPose& pose : poses_) expand(pose.t);
  for (const QVector3D& p : target_grid_) expand(p);

  if (!has) {
    center_ = QVector3D(0, 0, 1);
    extent_ = QVector3D(0.2f, 0.2f, 0.2f);
    span_ = 0.2f;
    return;
  }

  center_ = (mn + mx) * 0.5f;
  extent_ = mx - mn;
  span_ = std::max({extent_.x(), extent_.y(), extent_.z(), 0.15f});
}

QRectF PoseTrajectory3DView::plotArea() const {
  const qreal top = 6;
  const qreal bottom = 32;
  const qreal left = 8;
  const qreal right = 8;
  return QRectF(left, top, std::max(20.0, width() - left - right),
                std::max(20.0, height() - top - bottom));
}

void PoseTrajectory3DView::resetView() {
  auto_fit_ = true;
  yaw_ = 0.75f;
  pitch_ = 0.45f;
  pan_x_ = 0.f;
  pan_y_ = 0.f;
  autoFitScale();
  update();
}

void PoseTrajectory3DView::autoFitScale() {
  const QRectF area = plotArea();
  float halfX=.05f, halfY=.05f;
  auto expand=[&](const QVector3D &p) {
    const auto view=rotatePoint(p-center_);
    halfX=std::max(halfX,std::abs(view.x()));
    halfY=std::max(halfY,std::abs(view.y()));
  };
  for (const auto &p : target_grid_) expand(p);
  for (const auto &pose : poses_) expand(pose.t);
  scale_=std::min(float(area.width())*.40f/halfX,float(area.height())*.40f/halfY);
}

double PoseTrajectory3DView::niceBarLengthM() const {
  const float targetPx = 80.f;
  const float raw = targetPx / std::max(scale_, 1.f);
  const double mag = std::pow(10.0, std::floor(std::log10(std::max(static_cast<double>(raw), 1e-6))));
  const double norm = raw / mag;
  double nice = 1.0;
  if (norm < 1.5) nice = 1.0;
  else if (norm < 3.5) nice = 2.0;
  else if (norm < 7.5) nice = 5.0;
  else nice = 10.0;
  return nice * mag;
}

QVector3D PoseTrajectory3DView::rotatePoint(const QVector3D& v) const {
  const float cy = std::cos(yaw_);
  const float sy = std::sin(yaw_);
  const float cp = std::cos(pitch_);
  const float sp = std::sin(pitch_);
  const float x1 = cy * v.x() + sy * v.z();
  const float z1 = -sy * v.x() + cy * v.z();
  const float y2 = cp * v.y() - sp * z1;
  return QVector3D(x1, y2, sp * v.y() + cp * z1);
}

QPointF PoseTrajectory3DView::project(const QVector3D& p) const {
  const QRectF area = plotArea();
  const QVector3D rel = p - center_;
  const QVector3D view = rotatePoint(rel);
  return QPointF(area.center().x() + pan_x_ + view.x() * scale_,
                 area.center().y() + pan_y_ - view.y() * scale_);
}

void PoseTrajectory3DView::drawTargetGrid(QPainter& g) const {
  if (target_grid_.size() < 4 || grid_rows_ < 2 || grid_cols_ < 2) return;

  const int idx00 = 0;
  const int idx01 = grid_cols_ - 1;
  const int idx10 = (grid_rows_ - 1) * grid_cols_;
  const int idx11 = grid_rows_ * grid_cols_ - 1;
  if (idx11 >= static_cast<int>(target_grid_.size())) return;

  QPolygonF board;
  board << project(target_grid_[idx00]) << project(target_grid_[idx01]) << project(target_grid_[idx11])
        << project(target_grid_[idx10]);
  g.setBrush(QColor(120, 190, 120, 45));
  g.setPen(QPen(QColor(50, 110, 50), 1.2));
  g.drawPolygon(board);

  g.setPen(QPen(QColor(70, 140, 70, 140), 0.8));
  for (int r = 0; r < grid_rows_; ++r) {
    for (int c = 0; c < grid_cols_ - 1; ++c) {
      const int i0 = r * grid_cols_ + c;
      const int i1 = i0 + 1;
      if (i1 < static_cast<int>(target_grid_.size())) {
        g.drawLine(project(target_grid_[i0]), project(target_grid_[i1]));
      }
    }
  }
  for (int c = 0; c < grid_cols_; ++c) {
    for (int r = 0; r < grid_rows_ - 1; ++r) {
      const int i0 = r * grid_cols_ + c;
      const int i1 = (r + 1) * grid_cols_ + c;
      if (i1 < static_cast<int>(target_grid_.size())) {
        g.drawLine(project(target_grid_[i0]), project(target_grid_[i1]));
      }
    }
  }

  const QVector3D origin(0, 0, 0);
  const float axisLen = std::max(0.03f, span_ * 0.05f);
  const QPointF o = project(origin);
  g.setPen(QPen(QColor(200, 40, 40), 1.5));
  g.drawLine(o, project(origin + QVector3D(axisLen, 0, 0)));
  g.setPen(QPen(QColor(40, 160, 40), 1.5));
  g.drawLine(o, project(origin + QVector3D(0, axisLen, 0)));
  g.setPen(QPen(QColor(40, 100, 200), 1.5));
  g.drawLine(o, project(origin + QVector3D(0, 0, axisLen)));

  // board label omitted in plot — see panel header
}

void PoseTrajectory3DView::drawCameras(QPainter& g) const {
  if (poses_.size() < 2) return;

  const float axisLen = std::max(0.04f, span_ * 0.07f);

  g.setPen(QPen(palette().color(QPalette::Mid), 1.4));
  for (size_t i = 1; i < poses_.size(); ++i) {
    g.drawLine(project(poses_[i - 1].t), project(poses_[i].t));
  }

  for (size_t i = 0; i < poses_.size(); ++i) {
    const CalibPose& p = poses_[i];
    const QPointF center = project(p.t);
    const QVector3D optical = quatRotate(p.q, QVector3D(0, 0, 1));
    const QPointF lookTip = project(p.t + optical * axisLen);

    g.setPen(QPen(QColor(220, 120, 20), 1.6));
    g.drawLine(center, lookTip);

    g.setBrush(QColor(230, 130, 30));
    g.setPen(QPen(QColor(180, 90, 10), 1));
    g.drawEllipse(center, 3, 3);

    const QVector3D right = quatRotate(p.q, QVector3D(axisLen * 0.35f, 0, 0));
    const QVector3D down = quatRotate(p.q, QVector3D(0, axisLen * 0.35f, 0));
    QPolygonF body;
    body << lookTip << project(p.t + right) << project(p.t + down);
    g.setBrush(QColor(255, 180, 60, 90));
    g.setPen(QPen(QColor(200, 110, 20, 160), 0.8));
    g.drawPolygon(body);
  }

  if (!poses_.empty()) {
    const QPointF last = project(poses_.back().t);
    g.setPen(QColor(160, 80, 0));
    QFont f = g.font();
    f.setPixelSize(12);
    g.setFont(f);
    g.drawText(QRectF(last.x() + 4, last.y() - 12, 40, 12), Qt::AlignLeft | Qt::AlignVCenter, "相机");
  }
}

void PoseTrajectory3DView::drawScaleBar(QPainter& g) const {
  const QRectF area = plotArea();
  const double barM = niceBarLengthM();
  const float barPx = static_cast<float>(barM) * scale_;
  const int x0 = static_cast<int>(area.left() + 6);
  const int y0 = static_cast<int>(area.bottom() - 6);
  g.setPen(QPen(palette().color(QPalette::WindowText), 2));
  g.drawLine(x0, y0, x0 + static_cast<int>(barPx), y0);
  g.drawLine(x0, y0 - 4, x0, y0 + 4);
  g.drawLine(x0 + static_cast<int>(barPx), y0 - 4, x0 + static_cast<int>(barPx), y0 + 4);
  g.setPen(palette().color(QPalette::WindowText));
  QFont f = g.font();
  f.setPixelSize(12);
  g.setFont(f);
  g.drawText(x0, y0 - 16, formatMeters(static_cast<float>(barM)));
}

void PoseTrajectory3DView::drawOrientationGizmo(QPainter& g) const {
  const QRectF area = plotArea();
  const QPointF origin(area.right() - 36, area.bottom() - 36);
  const float len = 24.f;
  const QVector3D axes[] = {QVector3D(1, 0, 0), QVector3D(0, 1, 0), QVector3D(0, 0, 1)};
  const QColor colors[] = {QColor(200, 40, 40), QColor(40, 160, 40), QColor(40, 100, 200)};
  const char* labels[] = {"X", "Y", "Z"};
  for (int i = 0; i < 3; ++i) {
    const QVector3D dir = rotatePoint(axes[i]);
    const QPointF tip(origin.x() + dir.x() * len, origin.y() - dir.y() * len);
    g.setPen(QPen(colors[i], 2));
    g.drawLine(origin, tip);
    g.drawText(tip.x() + 2, tip.y() + 4, labels[i]);
  }
}

void PoseTrajectory3DView::resizeEvent(QResizeEvent *event) {
  QWidget::resizeEvent(event);
  if (auto_fit_) autoFitScale();
}

void PoseTrajectory3DView::paintEvent(QPaintEvent*) {
  QPainter g(this);
  g.setRenderHint(QPainter::Antialiasing, true);
  g.fillRect(rect(), palette().color(QPalette::Window));

  const QRectF area = plotArea();
  g.setPen(palette().color(QPalette::Mid));
  g.drawRect(area);

  if (poses_.size() < 2 && target_grid_.empty()) {
    g.setPen(palette().color(QPalette::WindowText));
    g.drawText(area, Qt::AlignCenter, "无位姿数据");
    return;
  }

  drawTargetGrid(g);
  drawCameras(g);
  drawScaleBar(g);
  drawOrientationGizmo(g);
}

void PoseTrajectory3DView::mousePressEvent(QMouseEvent* event) {
  last_mouse_ = event->pos();
  if (event->button() == Qt::LeftButton) dragging_rotate_ = true;
  if (event->button() == Qt::RightButton || event->button() == Qt::MiddleButton) dragging_pan_ = true;
}

void PoseTrajectory3DView::mouseMoveEvent(QMouseEvent* event) {
  const QPoint delta = event->pos() - last_mouse_;
  if (dragging_rotate_) {
    auto_fit_ = false;
    yaw_ += delta.x() * 0.008f;
    pitch_ += delta.y() * 0.008f;
    pitch_ = std::max(-1.45f, std::min(1.45f, pitch_));
    update();
  } else if (dragging_pan_) {
    auto_fit_ = false;
    pan_x_ += delta.x();
    pan_y_ += delta.y();
    update();
  }
  last_mouse_ = event->pos();
}

void PoseTrajectory3DView::mouseReleaseEvent(QMouseEvent* event) {
  if (event->button() == Qt::LeftButton) dragging_rotate_ = false;
  if (event->button() == Qt::RightButton || event->button() == Qt::MiddleButton) dragging_pan_ = false;
}

void PoseTrajectory3DView::mouseDoubleClickEvent(QMouseEvent*) { resetView(); }

void PoseTrajectory3DView::wheelEvent(QWheelEvent* event) {
  auto_fit_ = false;
  const float steps = event->angleDelta().y() / 120.f;
  const float factor = std::pow(1.12f, steps);
  scale_ *= factor;
  const QRectF area = plotArea();
  const float minDim = static_cast<float>(std::min(area.width(), area.height()));
  const float minScale = minDim / (span_ * 25.f);
  const float maxScale = minDim / (span_ * 0.08f);
  scale_ = std::max(minScale, std::min(maxScale, scale_));
  update();
}

}  // namespace kalibr_teaching_cpp
