#include "kalibr_teaching_cpp/widgets/CalibReportPanel.hpp"
#include "kalibr_teaching_cpp/widgets/CalibPlotWidgets.hpp"
#include "kalibr_teaching_cpp/widgets/PoseTrajectory3DView.hpp"
#include <QComboBox>
#include <QFile>
#include <QFrame>
#include <QGridLayout>
#include <QRegularExpression>
#include <QScrollArea>
#include <QVBoxLayout>
#include <cmath>
#include <limits>

namespace kalibr_teaching_cpp {
namespace {
QLabel *text(const QString &s, const char *role) {
  auto *label = new QLabel(s); label->setProperty("role",role); label->setWordWrap(true); return label;
}
void clearStack(QStackedWidget *stack) {
  while (stack->count()) { auto *w = stack->widget(0); stack->removeWidget(w); delete w; }
}
}
CalibReportPanel::CalibReportPanel(QWidget *parent) : QWidget(parent) {
  auto *root = new QVBoxLayout(this); root->setContentsMargins(0,0,0,0);
  placeholder_ = text("等待一次完整的标定\n\n完成后可查看内参、重投影误差与三维位姿。\n覆盖更多有效视角，比重复采集相同姿态更有帮助。","muted");
  placeholder_->setObjectName("reportPlaceholder"); placeholder_->setAlignment(Qt::AlignCenter);
  root->addWidget(placeholder_,1);
  tabs_ = new QTabWidget; tabs_->setObjectName("reportTabs");
  auto *overview_scroll = new QScrollArea; overview_scroll->setWidgetResizable(true);
  auto *overview = new QWidget; auto *layout = new QVBoxLayout(overview); layout->setContentsMargins(20,20,20,20); layout->setSpacing(18);
  layout->addWidget(text("标定结果概览","section"));
  auto *cards = new QHBoxLayout; cards->setSpacing(12);
  auto card = [cards](const QString &title, QLabel *&value, const char *name) {
    auto *frame = new QFrame; auto *l = new QVBoxLayout(frame);
    l->setContentsMargins(10,10,10,10); l->addWidget(text(title,"muted"));
    value = text("未获取","metric"); value->setObjectName(name); l->addWidget(value); cards->addWidget(frame,1);
  };
  card("重投影 RMS / px",rms_,"reportRms");
  card("报告中的有效位姿",poses_,"reportPoseCount");
  card("图像分辨率",resolution_,"reportResolution");
  layout->addLayout(cards);
  camera_summary_ = text("相机内参 · 未获取","section"); camera_summary_->setObjectName("cameraSummary");
  camera_summary_->setTextInteractionFlags(Qt::TextSelectableByMouse); layout->addWidget(camera_summary_);
  layout->addWidget(text("RMS = √mean(dx² + dy²)，统计报告中的全部重投影误差。\n位姿数量来自求解器报告，不等于人工选帧数量；缺少数据时显示「未获取」。","muted"));
  layout->addWidget(text("如何阅读报告\n先看总体误差，再检查误差是否集中在画面边缘、特定角度或个别视角。\n三维检查用于核对采集距离和角度分布；软件不根据单一数值自动判定合格。","muted"));
  layout->addStretch(); overview_scroll->setWidget(overview); tabs_->addTab(overview_scroll,"结果概览");
  auto addPage = [this](const QString &title, const QStringList &choices, QStackedWidget *&stack) {
    auto *page = new QWidget; auto *l = new QVBoxLayout(page);
    auto *combo = new QComboBox; combo->addItems(choices); l->addWidget(combo);
    stack = new QStackedWidget; l->addWidget(stack,1);
    connect(combo,QOverload<int>::of(&QComboBox::currentIndexChanged),stack,&QStackedWidget::setCurrentIndex);
    tabs_->addTab(page,title);
  };
  addPage("误差分析",{"重投影误差 · 按视角着色","极角与重投影误差","方位角与重投影误差"},errors_);
  addPage("三维检查",{"相机位姿 · 标定板坐标系","重投影角点与相机视角"},spatial_);
  tabs_->hide(); root->addWidget(tabs_,1);
}
double CalibReportPanel::reprojectionRms(const CalibCameraReport &cam) {
  if (cam.reproj_errors.empty()) return std::numeric_limits<double>::quiet_NaN();
  double sum = 0;
  for (const auto &e : cam.reproj_errors) {
    if (!std::isfinite(e.x()) || !std::isfinite(e.y())) return std::numeric_limits<double>::quiet_NaN();
    sum += double(e.x())*e.x() + double(e.y())*e.y();
  }
  return std::sqrt(sum/cam.reproj_errors.size());
}
void CalibReportPanel::showPlaceholder(const QString &message) {
  placeholder_->setText(message); placeholder_->show(); tabs_->hide();
}
void CalibReportPanel::loadReport(const CalibReportData &data, const AprilGridConfig &target) {
  const auto *cam = data.cam0(); if (!cam) { showPlaceholder("报告数据为空"); return; }
  clearStack(errors_); clearStack(spatial_);
  const double rms = reprojectionRms(*cam);
  rms_->setText(std::isfinite(rms) ? QString::number(rms,'f',4) : "未获取");
  poses_->setText(cam->poses.empty() ? "未获取" : QString::number(cam->poses.size()));
  resolution_->setText(cam->width>0 && cam->height>0 ? QString("%1 × %2").arg(cam->width).arg(cam->height) : "未获取");
  camera_summary_->setText("相机模型与内参 · 未获取");
  errors_->addWidget(CalibPlotWidgets::makeReprojectionErrorsWidget(*cam,errors_));
  errors_->addWidget(CalibPlotWidgets::makePolarErrorWidget(*cam,errors_));
  errors_->addWidget(CalibPlotWidgets::makeAzimuthalErrorWidget(*cam,errors_));
  auto *pose_host = new QWidget; auto *l = new QVBoxLayout(pose_host);
  l->addWidget(text("相机位姿 · 目标坐标系 / m","section"));
  l->addWidget(text("绿色为标定板，橙色为相机 · 左键旋转 · 右键平移 · 滚轮缩放 · 双击复位","muted"));
  auto *pose = new PoseTrajectory3DView;
  pose->setPoses(cam->poses);
  if (!data.target_grid.empty() && data.target_grid_rows>0 && data.target_grid_cols>0) pose->setTargetGrid(data.target_grid,data.target_grid_rows,data.target_grid_cols);
  else pose->buildTargetGridFromAprilGrid(target);
  l->addWidget(pose,1); spatial_->addWidget(pose_host);
  spatial_->addWidget(CalibPlotWidgets::makeReprojection3DWidget(*cam,data.target_grid,data.target_grid_rows,data.target_grid_cols,target,spatial_));
  for (auto *combo : tabs_->findChildren<QComboBox *>()) combo->setCurrentIndex(0);
  errors_->setCurrentIndex(0); spatial_->setCurrentIndex(0); tabs_->setCurrentIndex(0);
  placeholder_->hide(); tabs_->show();
}
void CalibReportPanel::setCameraSummary(const QString &path) {
  QFile file(path); if (!file.open(QIODevice::ReadOnly)) return;
  const QString content=QString::fromUtf8(file.readAll());
  const auto field=[&content](const QString &key) {
    auto m=QRegularExpression("(?m)^[ \\t]+"+key+":[ \\t]*([^\\n]+)").match(content);
    return m.hasMatch() ? m.captured(1).trimmed() : QString("未获取");
  };
  const auto intrinsics=field("intrinsics").remove('[').remove(']').split(',');
  const auto displayNumber=[](const QString &s) { bool ok=false; const double v=s.trimmed().toDouble(&ok); return ok ? QString::number(v,'f',6) : QString("未获取"); };
  QString intrinsicsText="内参  "+field("intrinsics");
  if (field("camera_model")=="pinhole" && intrinsics.size()==4)
    intrinsicsText=QString("焦距内参  fx = %1 px   ·   fy = %2 px\n主点内参  cx = %3 px   ·   cy = %4 px")
        .arg(displayNumber(intrinsics[0]),displayNumber(intrinsics[1]),displayNumber(intrinsics[2]),displayNumber(intrinsics[3]));
  camera_summary_->setText(QString("模型  %1  /  %2\n%3\n畸变系数  %4")
      .arg(field("camera_model"),field("distortion_model"),intrinsicsText,field("distortion_coeffs")));
}
}
