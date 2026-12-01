#include "kalibr_teaching_cpp/AppSettings.hpp"

#include <QDir>
#include <QFileInfo>
#include <QSettings>
#include <QStandardPaths>

#include "kalibr_teaching_cpp/TargetDetector.hpp"

namespace kalibr_teaching_cpp {

namespace {

constexpr const char *kLegacyTargetYaml =
    "/home/wk/wk/cali_tools/kalibr-master/calib_config/aprilgrid.yaml";

QString defaultTargetYamlPath() {
  const QFileInfo settings_file(AppSettingsStore::configPath());
  return settings_file.dir().filePath("aprilgrid.yaml");
}

} // namespace

AprilGridConfig AppSettings::aprilGridConfig() const {
  AprilGridConfig cfg;
  cfg.tag_cols = static_cast<size_t>(tag_cols);
  cfg.tag_rows = static_cast<size_t>(tag_rows);
  cfg.tag_size = tag_size;
  cfg.tag_spacing = tag_spacing;
  return cfg;
}

void AppSettings::setAprilGridConfig(const AprilGridConfig &cfg) {
  tag_cols = static_cast<int>(cfg.tag_cols);
  tag_rows = static_cast<int>(cfg.tag_rows);
  tag_size = cfg.tag_size;
  tag_spacing = cfg.tag_spacing;
}

QString AppSettingsStore::configPath() {
  const QString dir =
      QStandardPaths::writableLocation(QStandardPaths::AppConfigLocation);
  QDir().mkpath(dir);
  return dir + "/settings.ini";
}

AppSettings AppSettingsStore::defaults() {
  AppSettings settings;
  settings.target_yaml = defaultTargetYamlPath();
  return settings;
}

AppSettings AppSettingsStore::load() {
  AppSettings s = defaults();
  QSettings ini(configPath(), QSettings::IniFormat);
  ini.beginGroup("kalibr_teaching_cpp");
  if (ini.contains("target_yaml"))
    s.target_yaml = ini.value("target_yaml").toString();
  if (ini.contains("tag_cols"))
    s.tag_cols = ini.value("tag_cols").toInt();
  if (ini.contains("tag_rows"))
    s.tag_rows = ini.value("tag_rows").toInt();
  if (ini.contains("tag_size"))
    s.tag_size = ini.value("tag_size").toDouble();
  if (ini.contains("tag_spacing"))
    s.tag_spacing = ini.value("tag_spacing").toDouble();
  if (ini.contains("camera_model"))
    s.camera_model = ini.value("camera_model").toString();
  if (ini.contains("mi_tol"))
    s.mi_tol = ini.value("mi_tol").toDouble();
  if (ini.contains("play_interval_ms"))
    s.play_interval_ms = ini.value("play_interval_ms").toInt();
  if (ini.contains("auto_detect"))
    s.auto_detect = ini.value("auto_detect").toBool();
  if (ini.contains("no_final_filtering"))
    s.no_final_filtering = ini.value("no_final_filtering").toBool();
  if (ini.contains("single_threaded"))
    s.single_threaded = ini.value("single_threaded").toBool();
  if (ini.contains("curated_bag"))
    s.curated_bag = ini.value("curated_bag").toString();
  // Versioned appearance preserves the old theme key and calibration settings.
  s.ui_theme = ini.value("workbench_v2/theme", UiTheme::kWorkbench).toString();
  const bool hasStoredGrid = ini.contains("tag_cols");
  const bool migrateTargetYaml =
      s.target_yaml.isEmpty() ||
      s.target_yaml == QString::fromLatin1(kLegacyTargetYaml);
  if (migrateTargetYaml) {
    s.target_yaml = defaultTargetYamlPath();
    ini.setValue("target_yaml", s.target_yaml);
  }
  ini.endGroup();
  if (migrateTargetYaml)
    ini.sync();

  if (!hasStoredGrid && !s.target_yaml.isEmpty()) {
    std::string err;
    const AprilGridConfig fromYaml =
        loadAprilGridYaml(s.target_yaml.toStdString(), err);
    if (err.empty())
      s.setAprilGridConfig(fromYaml);
  }
  if (s.target_yaml == defaultTargetYamlPath() &&
      !QFileInfo::exists(s.target_yaml)) {
    std::string err;
    saveAprilGridYaml(s.target_yaml.toStdString(), s.aprilGridConfig(), err);
  }
  return s;
}

bool AppSettingsStore::save(const AppSettings &settings) {
  QSettings ini(configPath(), QSettings::IniFormat);
  ini.beginGroup("kalibr_teaching_cpp");
  ini.setValue("target_yaml", settings.target_yaml);
  ini.setValue("tag_cols", settings.tag_cols);
  ini.setValue("tag_rows", settings.tag_rows);
  ini.setValue("tag_size", settings.tag_size);
  ini.setValue("tag_spacing", settings.tag_spacing);
  ini.setValue("camera_model", settings.camera_model);
  ini.setValue("mi_tol", settings.mi_tol);
  ini.setValue("play_interval_ms", settings.play_interval_ms);
  ini.setValue("auto_detect", settings.auto_detect);
  ini.setValue("no_final_filtering", settings.no_final_filtering);
  ini.setValue("single_threaded", settings.single_threaded);
  ini.setValue("curated_bag", settings.curated_bag);
  ini.setValue("workbench_v2/theme", settings.ui_theme);
  ini.endGroup();
  ini.sync();
  return ini.status() == QSettings::NoError;
}

} // namespace kalibr_teaching_cpp
