#pragma once

#include "kalibr_imucam_teaching_cpp/BagInspector.hpp"
#include "kalibr_imucam_teaching_cpp/ReportData.hpp"

#include <QCheckBox>
#include <QDoubleSpinBox>
#include <QLabel>
#include <QLineEdit>
#include <QMainWindow>
#include <QProcess>
#include <QPushButton>
#include <QScrollArea>
#include <QSpinBox>
#include <QTabWidget>
#include <QTextEdit>

namespace kalibr_imucam_teaching_cpp {

class MainWindow : public QMainWindow {
  Q_OBJECT
 public:
  explicit MainWindow(QWidget* parent = nullptr);

 private:
  void buildUi();
  void browseDirectory(QLineEdit* edit, const QString& title);
  void browseFile(QLineEdit* edit, const QString& title, const QString& filter);
  void inspectData();
  void startCalibration();
  void stopCalibration();
  void setupProcess();
  void onProcessOutput();
  void onProcessFinished(int code, QProcess::ExitStatus status);
  void onProcessError(QProcess::ProcessError error);
  void loadResults();
  void loadReport(const QString& jsonPath);
  void renderReport(const ImucamReport& report);
  void appendLog(const QString& text);
  void setBusy(bool busy);
  bool validateInputs(QString& error) const;
  QString outputBase() const;
  QString resolveExecutable(const QString& name) const;
  QStringList prefixPathsFromEnv() const;
  QStringList imuYamlFiles() const;

  QLineEdit* bag_edit_ = nullptr;
  QLineEdit* camchain_edit_ = nullptr;
  QLineEdit* imu_edit_ = nullptr;
  QLineEdit* target_edit_ = nullptr;
  QDoubleSpinBox* bag_freq_spin_ = nullptr;
  QSpinBox* max_iter_spin_ = nullptr;
  QDoubleSpinBox* padding_spin_ = nullptr;
  QCheckBox* no_time_check_ = nullptr;
  QCheckBox* recompute_chain_check_ = nullptr;
  QCheckBox* export_poses_check_ = nullptr;
  QLabel* status_label_ = nullptr;
  QTextEdit* check_view_ = nullptr;
  QTextEdit* log_view_ = nullptr;
  QTextEdit* result_view_ = nullptr;
  QScrollArea* report_scroll_ = nullptr;
  QWidget* report_host_ = nullptr;
  QTabWidget* tabs_ = nullptr;
  QPushButton* run_button_ = nullptr;
  QPushButton* stop_button_ = nullptr;
  QProcess* process_ = nullptr;
  QString output_tail_;
  BagInspection last_inspection_;
};

}  // namespace kalibr_imucam_teaching_cpp
