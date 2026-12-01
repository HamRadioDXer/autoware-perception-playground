#include "kalibr_teaching_cpp/widgets/CalibPlotWidgets.hpp"

#include "kalibr_teaching_cpp/widgets/ReprojectionCorners3DView.hpp"

#include <QHBoxLayout>
#include <QLabel>
#include <QPushButton>
#include <QSizePolicy>
#include <QVBoxLayout>
#include <QVariant>
#include <algorithm>

namespace kalibr_teaching_cpp {

namespace {

static std::vector<QVector3D>
buildTargetGridFallback(const std::vector<QVector3D> &target_grid,
                        int target_grid_rows, int target_grid_cols,
                        const AprilGridConfig &target_fallback, int &grid_rows,
                        int &grid_cols) {
  std::vector<QVector3D> grid = target_grid;
  grid_rows = target_grid_rows;
  grid_cols = target_grid_cols;
  if (!grid.empty() && grid_rows > 0 && grid_cols > 0)
    return grid;

  grid_rows = static_cast<int>(2 * target_fallback.tag_rows);
  grid_cols = static_cast<int>(2 * target_fallback.tag_cols);
  for (int r = 0; r < grid_rows; ++r) {
    for (int c = 0; c < grid_cols; ++c) {
      const float x =
          (c / 2) * (1.f + static_cast<float>(target_fallback.tag_spacing)) *
              static_cast<float>(target_fallback.tag_size) +
          (c % 2) * static_cast<float>(target_fallback.tag_size);
      const float y =
          (r / 2) * (1.f + static_cast<float>(target_fallback.tag_spacing)) *
              static_cast<float>(target_fallback.tag_size) +
          (r % 2) * static_cast<float>(target_fallback.tag_size);
      grid.push_back(QVector3D(x, y, 0.f));
    }
  }
  return grid;
}

} // namespace

static QWidget *makeAngleErrorDualPlot(const CalibCameraReport &cam,
                                       const char *title,
                                       const std::vector<QVector2D> &data,
                                       const char *xLabel, QWidget *parent) {
  auto *root = new QWidget(parent);
  root->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
  auto *lay = new QHBoxLayout(root);
  lay->setContentsMargins(0, 0, 0, 0);
  lay->setSpacing(4);

  auto *scatter = new PlotCanvas(root);
  scatter->setTitle(title);
  scatter->setXLabel(xLabel);
  scatter->setYLabel("重投影误差 (px)");

  QVector<QPointF> pts;
  QVector<QColor> colors;
  for (const QVector2D &v : data) {
    pts.append(QPointF(v.x(), v.y()));
    colors.append(QColor(79, 157, 244, 200));
  }
  std::sort(pts.begin(), pts.end(),
            [](const QPointF &a, const QPointF &b) { return a.x() < b.x(); });
  QVector<QPointF> linePts = pts;
  scatter->setLineData(linePts, QColor(79, 157, 244));

  auto *hist = new PlotCanvas(root);
  hist->setXLabel(xLabel);
  hist->setYLabel("观测数");
  QVector<double> angles;
  for (const QVector2D &v : data)
    angles.append(v.x());
  hist->setHistogramData(angles, 30);

  lay->addWidget(scatter, 1);
  lay->addWidget(hist, 1);
  return root;
}

QWidget *CalibPlotWidgets::makePolarErrorWidget(const CalibCameraReport &cam,
                                                QWidget *parent) {
  const QString title = QString("cam%1: 极角误差").arg(cam.cam_id);
  return makeAngleErrorDualPlot(cam, title.toUtf8().constData(),
                                cam.polar_error, "极角 θ (deg)", parent);
}

QWidget *
CalibPlotWidgets::makeAzimuthalErrorWidget(const CalibCameraReport &cam,
                                           QWidget *parent) {
  const QString title = QString("cam%1: 方位角误差").arg(cam.cam_id);
  return makeAngleErrorDualPlot(cam, title.toUtf8().constData(),
                                cam.azimuthal_error, "方位角 φ (deg)", parent);
}

QWidget *CalibPlotWidgets::makeReprojection3DWidget(
    const CalibCameraReport &cam, const std::vector<QVector3D> &target_grid,
    int target_grid_rows, int target_grid_cols,
    const AprilGridConfig &target_fallback, QWidget *parent) {
  auto *root = new QWidget(parent);
  root->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
  auto *lay = new QVBoxLayout(root);
  lay->setContentsMargins(1, 0, 1, 0);
  lay->setSpacing(0);

  auto *corners_title =
      new QLabel(QString("cam%1: 重投影 3D（相机坐标系 m）").arg(cam.cam_id));
  corners_title->setObjectName("plotTitle");
  auto *corners_hint = new QLabel(
      "X右/Y下 · 左键旋转 · Shift滚转 · 右键平移 · 滚轮缩放 · 双击斜视");
  corners_hint->setObjectName("plotHint");
  corners_hint->setWordWrap(true);
  auto *corners3d = new ReprojectionCorners3DView(root);
  auto *front_view_button = new QPushButton("光轴正视", root);
  front_view_button->setProperty("cls", "secondary");
  front_view_button->setToolTip(
      "从相机光心后方向 +Z 光轴观察，方向与相机图像一致");
  QObject::connect(front_view_button, &QPushButton::clicked, corners3d,
                   &ReprojectionCorners3DView::setOpticalAxisView);
  auto *controls = new QHBoxLayout;
  controls->setContentsMargins(0, 0, 0, 0);
  controls->addWidget(corners_hint, 1);
  controls->addWidget(front_view_button);
  lay->addWidget(corners_title);
  lay->addLayout(controls);

  int grid_rows = 0;
  int grid_cols = 0;
  const std::vector<QVector3D> grid =
      buildTargetGridFallback(target_grid, target_grid_rows, target_grid_cols,
                              target_fallback, grid_rows, grid_cols);
  corners3d->setCameraFrameScene(cam.poses, grid, grid_rows, grid_cols);
  lay->addWidget(corners3d, 1);
  return root;
}

QWidget *
CalibPlotWidgets::makeReprojectionErrorsWidget(const CalibCameraReport &cam,
                                               QWidget *parent) {
  auto *root = new QWidget(parent);
  root->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
  auto *lay = new QVBoxLayout(root);
  lay->setContentsMargins(0, 0, 0, 0);

  const int maxView = cam.reproj_view_index.empty()
                          ? 1
                          : *std::max_element(cam.reproj_view_index.begin(),
                                              cam.reproj_view_index.end()) +
                                1;

  auto *errors = new PlotCanvas(root);
  errors->setTitle(QString("cam%1: 重投影误差分布").arg(cam.cam_id));
  errors->setXLabel("误差 Δu (px)");
  errors->setYLabel("误差 Δv (px)");
  errors->setEqualAspect(true);

  QVector<QPointF> epts;
  QVector<QColor> ecolors;
  for (size_t i = 0; i < cam.reproj_errors.size(); ++i) {
    epts.append(QPointF(cam.reproj_errors[i].x(), cam.reproj_errors[i].y()));
    const double t = static_cast<double>(cam.reproj_view_index[i]) /
                     std::max(1, maxView - 1);
    ecolors.append(jetColor(t));
  }
  errors->setScatterData(epts, ecolors);
  errors->setShowColorbarHint(true);
  errors->setColorbarLabel("视角编号");
  errors->setMaxColorIndex(maxView-1);

  lay->addWidget(errors, 1);
  return root;
}

} // namespace kalibr_teaching_cpp
