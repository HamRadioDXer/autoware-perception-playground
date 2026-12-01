#pragma once

#include <QString>

namespace kalibr_teaching_cpp {

struct AprilGridConfig;

namespace UiTheme {
constexpr const char *kWorkbench = "workbench_dark";
constexpr const char *kLight = "light";
constexpr const char *kDarkIndustrial = "dark_industrial";
} // namespace UiTheme

struct AppSettings {
  QString target_yaml;
  int tag_cols = 7;
  int tag_rows = 7;
  double tag_size = 0.08;
  double tag_spacing = 0.3;
  QString camera_model = "pinhole-radtan";
  double mi_tol = -1.0;
  int play_interval_ms = 500;
  bool auto_detect = true;
  bool no_final_filtering = true;
  bool single_threaded = true;
  QString curated_bag;
  QString ui_theme = UiTheme::kWorkbench;

  AprilGridConfig aprilGridConfig() const;
  void setAprilGridConfig(const AprilGridConfig &cfg);
};

class AppSettingsStore {
public:
  static QString configPath();
  static AppSettings load();
  static bool save(const AppSettings &settings);
  static AppSettings defaults();
};

} // namespace kalibr_teaching_cpp
