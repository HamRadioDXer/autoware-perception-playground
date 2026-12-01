#pragma once

#include "kalibr_teaching_cpp/PoseGuidance.hpp"

#include <QLabel>
#include <QProgressBar>
#include <QWidget>

#include <vector>

namespace kalibr_teaching_cpp {

class PoseGuidancePanel : public QWidget {
  Q_OBJECT
 public:
  explicit PoseGuidancePanel(QWidget* parent = nullptr);
  void reset();
  void updateFromTracker(const PoseCoverageTracker& tracker, const PoseInfo* current = nullptr);

 private:
  void buildUi();
  void refreshCells(const PoseCoverageTracker& tracker);

  PoseCoverageTracker tracker_;
  QLabel* hint_title_ = nullptr;
  QLabel* hint_action_ = nullptr;
  QLabel* current_pose_ = nullptr;
  QProgressBar* coverage_bar_ = nullptr;
  QLabel* coverage_label_ = nullptr;
  std::vector<QLabel*> cells_;
};

}  // namespace kalibr_teaching_cpp
