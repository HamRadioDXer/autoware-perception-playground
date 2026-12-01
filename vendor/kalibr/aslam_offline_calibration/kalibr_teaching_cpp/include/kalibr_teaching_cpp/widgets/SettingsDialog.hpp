#pragma once

#include "kalibr_teaching_cpp/AppSettings.hpp"

#include <QDialog>

class QCheckBox;
class QComboBox;
class QDoubleSpinBox;
class QLineEdit;
class QSpinBox;

namespace kalibr_teaching_cpp {

class SettingsDialog : public QDialog {
  Q_OBJECT
 public:
  explicit SettingsDialog(QWidget* parent = nullptr);

  void setSettings(const AppSettings& settings);
  AppSettings settings() const;

 signals:
  void applyRequested();

 private:
  void buildUi();
  void pickTargetYaml();
  void loadYamlToFields();
  void saveYamlFromFields();

  QLineEdit* target_yaml_edit_ = nullptr;
  QSpinBox* tag_cols_spin_ = nullptr;
  QSpinBox* tag_rows_spin_ = nullptr;
  QDoubleSpinBox* tag_size_spin_ = nullptr;
  QDoubleSpinBox* tag_spacing_spin_ = nullptr;
  QComboBox* camera_model_combo_ = nullptr;
  QDoubleSpinBox* mi_tol_spin_ = nullptr;
  QSpinBox* play_interval_spin_ = nullptr;
  QCheckBox* auto_detect_check_ = nullptr;
  QCheckBox* no_final_filtering_check_ = nullptr;
  QCheckBox* single_threaded_check_ = nullptr;
  QComboBox* theme_combo_ = nullptr;
};

}  // namespace kalibr_teaching_cpp
