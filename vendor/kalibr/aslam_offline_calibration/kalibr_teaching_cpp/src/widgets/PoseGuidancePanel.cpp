#include "kalibr_teaching_cpp/widgets/PoseGuidancePanel.hpp"

#include <QLabel>
#include <QProgressBar>
#include <QVBoxLayout>
#include <QHBoxLayout>
#include <QGridLayout>
#include <QGroupBox>
#include <QStyle>
#include <QVariant>

namespace kalibr_teaching_cpp {

static const char* kCellLabels[] = {
    "左上", "上方", "右上", "左侧", "正中", "右侧", "左下", "下方", "右下",
    "近距离", "中距离", "远距离", "俯仰↑", "俯仰↓", "偏航←", "偏航→",
};
static const char* kCellKeys[] = {
    "screen_tl", "screen_tc", "screen_tr", "screen_ml", "screen_center", "screen_mr",
    "screen_bl", "screen_bc", "screen_br",
    "dist_near", "dist_mid", "dist_far",
    "tilt_pitch_up", "tilt_pitch_down", "tilt_yaw_left", "tilt_yaw_right",
};

PoseGuidancePanel::PoseGuidancePanel(QWidget* parent) : QWidget(parent) {
  tracker_.reset();
  buildUi();
  reset();
}

void PoseGuidancePanel::buildUi() {
  auto* lay = new QVBoxLayout(this);
  lay->setContentsMargins(0,0,0,0);
  auto* group = new QGroupBox("03  采集覆盖与提示");
  auto* gl = new QVBoxLayout(group);

  hint_title_ = new QLabel("下一步建议");
  hint_title_->setProperty("role","section");
  gl->addWidget(hint_title_);

  hint_action_ = new QLabel("人工接受有效帧后，这里提示还缺哪种位姿");
  hint_action_->setWordWrap(true);
  hint_action_->setProperty("state","warning");
  gl->addWidget(hint_action_);

  current_pose_ = new QLabel("当前帧: —");
  current_pose_->setProperty("role","muted");
  current_pose_->setWordWrap(true);
  gl->addWidget(current_pose_);

  auto* grid = new QGridLayout();
  for (int i = 0; i < 9; ++i) {
    auto* cell = new QLabel(kCellLabels[i]);
    cell->setAlignment(Qt::AlignCenter);
    cell->setMinimumHeight(28);
    cells_.push_back(cell);
    grid->addWidget(cell, i / 3, i % 3);
  }
  gl->addLayout(grid);

  auto* dist_row = new QHBoxLayout();
  for (int i = 9; i < 12; ++i) {
    auto* cell = new QLabel(kCellLabels[i]);
    cell->setAlignment(Qt::AlignCenter);
    cells_.push_back(cell);
    dist_row->addWidget(cell);
  }
  gl->addLayout(dist_row);

  auto* tilt_row = new QGridLayout();
  for (int i = 12; i < 16; ++i) {
    auto* cell = new QLabel(kCellLabels[i]);
    cell->setAlignment(Qt::AlignCenter);
    cells_.push_back(cell);
    tilt_row->addWidget(cell,(i-12)/2,(i-12)%2);
  }
  gl->addLayout(tilt_row);

  coverage_bar_ = new QProgressBar();
  coverage_bar_->setRange(0, 100);
  coverage_bar_->setTextVisible(false);
  gl->addWidget(coverage_bar_);

  coverage_label_ = new QLabel("0/16 类位姿已采集");
  gl->addWidget(coverage_label_);

  lay->addWidget(group);
}

void PoseGuidancePanel::reset() {
  tracker_.reset();
  updateFromTracker(tracker_, nullptr);
}

void PoseGuidancePanel::updateFromTracker(const PoseCoverageTracker& tracker,
                                          const PoseInfo* current) {
  tracker_ = tracker;
  refreshCells(tracker_);
  hint_action_->setText(QString::fromStdString(tracker.nextHintAction()));
  hint_title_->setText(tracker.coveredCount() >= PoseCoverageTracker::totalPoseKeys()
                           ? "位姿覆盖完成"
                           : "下一步建议");
  int ratio = static_cast<int>(tracker.coverageRatio() * 100);
  coverage_bar_->setValue(ratio);
  coverage_label_->setText(
      QString("%1 / 16 类已采集 · 绿色为已覆盖").arg(tracker.coveredCount()));
  coverage_label_->setWordWrap(true);
  if (current && !current->summary.empty()) {
    current_pose_->setText(QString("当前帧: %1").arg(QString::fromStdString(current->summary)));
  } else current_pose_->setText("当前帧：尚无有效姿态");
}

void PoseGuidancePanel::refreshCells(const PoseCoverageTracker& tracker) {
  for (size_t i = 0; i < cells_.size() && i < 16; ++i) {
    bool covered = tracker.isCovered(kCellKeys[i]);
    cells_[i]->setProperty("coverage",covered ? "covered" : "empty");
    cells_[i]->style()->unpolish(cells_[i]);
    cells_[i]->style()->polish(cells_[i]);
  }
}

}  // namespace kalibr_teaching_cpp
