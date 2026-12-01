#pragma once
#include "kalibr_teaching_cpp/AppSettings.hpp"
#include "kalibr_teaching_cpp/ReviewWorker.hpp"
#include "kalibr_teaching_cpp/widgets/CalibReportPanel.hpp"
#include "kalibr_teaching_cpp/widgets/PoseGuidancePanel.hpp"
#include "kalibr_teaching_cpp/widgets/ImageViewport.hpp"
#include "kalibr_teaching_cpp/widgets/ActivityProgress.hpp"
#include <QMainWindow>
#include <QThread>
#include <QProcess>
#include <QElapsedTimer>
#include <QTemporaryDir>
#include <QTimer>
#include <QLabel>
#include <QLineEdit>
#include <QComboBox>
#include <QPushButton>
#include <QListWidget>
#include <QSlider>
#include <QSpinBox>
#include <QSplitter>
#include <QTabWidget>
#include <QPlainTextEdit>

namespace kalibr_teaching_cpp {
class MainWindow : public QMainWindow {
  Q_OBJECT
public:
  explicit MainWindow(QWidget *parent = nullptr);
  ~MainWindow() override;
protected:
  bool eventFilter(QObject *object, QEvent *event) override;
  void closeEvent(QCloseEvent *event) override;
private:
  friend class WorkbenchTest;
  void buildUi();
  void applyTheme();
  void logLine(const QString &message);
  void setStatus(const QString &message, const QString &state = "idle");
  void refreshActions();
  void updateActivity();
  void pickBag();
  void loadBag(const QString &path, const QString &topic = QString(), bool confirmed = false);
  bool confirmClearSelection();
  void showFrame(size_t index, bool forceDetect = false);
  void dispatchFrame();
  void onFrame(ReviewFramePtr frame);
  void acceptCurrentFrame();
  void removeSelected();
  void undoSelection();
  void rebuildSelection();
  void nextFrame();
  void prevFrame();
  void setPlaying(bool playing);
  void exportCuratedBag(bool append = false);
  void setCuratedBag(const QString &path, bool persist = true);
  void updateCalibHints();
  void startCalibration();
  void stopCalibration();
  void onCalibOutput();
  void onCalibFinished(int code, QProcess::ExitStatus status);
  void loadReport(const QString &bag, const AppSettings &settings);
  void openSettings();
  bool applySettings(AppSettings settings, bool persist);
  bool locked() const;
  void saveLayout();

  AppSettings settings_, run_settings_;
  QThread review_thread_;
  ReviewWorker *worker_ = nullptr;
  std::shared_ptr<std::atomic_bool> cancel_;
  ReviewFramePtr current_frame_;
  SelectedFramesModel selection_;
  struct SelectionEdit { bool added; std::vector<SelectedFrame> frames; };
  std::vector<SelectionEdit> undo_;
  PoseCoverageTracker coverage_;
  quint64 generation_ = 0, frame_count_ = 0;
  size_t current_index_ = 0;
  bool session_loading_ = false, worker_busy_ = false, pending_ = false;
  bool requested_detect_ = false, accept_pending_ = false, exporting_ = false;
  bool playing_ = false, calibrating_ = false, stopped_ = false, closing_ = false;
  QString source_path_, source_topic_, curated_path_, curated_topic_, run_bag_;
  QString output_tail_, stage_;
  QByteArray old_chain_signature_, old_report_signature_;
  std::unique_ptr<QTemporaryDir> run_temp_;
  QElapsedTimer run_elapsed_;
  QTimer play_timer_, elapsed_timer_, kill_timer_;
  QProcess *process_ = nullptr;
  qint64 process_group_ = 0;

  QSplitter *main_splitter_ = nullptr, *review_splitter_ = nullptr;
  QWidget *sidebar_ = nullptr, *selection_panel_ = nullptr;
  QWidget *calibration_inputs_ = nullptr;
  QPushButton *calibration_inputs_toggle_ = nullptr;
  QLabel *status_ = nullptr, *frame_info_ = nullptr, *metrics_ = nullptr;
  QLabel *detection_info_ = nullptr, *board_info_ = nullptr, *job_status_ = nullptr;
  QLabel *curated_info_ = nullptr;
  QLineEdit *bag_edit_ = nullptr, *curated_edit_ = nullptr;
  QComboBox *topic_combo_ = nullptr;
  QSpinBox *frame_spin_ = nullptr;
  QSlider *seek_ = nullptr;
  ImageViewport *preview_ = nullptr;
  QListWidget *selected_list_ = nullptr;
  PoseGuidancePanel *pose_panel_ = nullptr;
  QTabWidget *pages_ = nullptr;
  CalibReportPanel *report_ = nullptr;
  QPlainTextEdit *log_ = nullptr, *result_text_ = nullptr;
  QLabel *activity_ = nullptr;
  ActivityProgress *task_progress_ = nullptr;
  QPushButton *open_btn_ = nullptr, *settings_btn_ = nullptr, *export_btn_ = nullptr;
  QPushButton *append_btn_ = nullptr, *calib_btn_ = nullptr, *stop_btn_ = nullptr;
  QPushButton *play_btn_ = nullptr, *accept_btn_ = nullptr, *detect_btn_ = nullptr;
  QPushButton *prev_btn_ = nullptr, *next_btn_ = nullptr, *skip_btn_ = nullptr;
  QPushButton *remove_btn_ = nullptr, *undo_btn_ = nullptr, *history_btn_ = nullptr;
};
}
