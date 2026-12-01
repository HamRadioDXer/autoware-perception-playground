#pragma once
#include "kalibr_teaching_cpp/TeachingApi.hpp"
#include "kalibr_teaching_cpp/widgets/ImageViewport.hpp"
#include "kalibr_teaching_cpp/widgets/PoseGuidancePanel.hpp"
#include "kalibr_teaching_cpp/widgets/CalibReportPanel.hpp"
#include <QMainWindow>
#include <QJsonArray>
#include <QSet>
#include <QPointer>
#include <QTemporaryDir>
#include <QTimer>
#include <QElapsedTimer>
#include <QComboBox>
#include <QDoubleSpinBox>
#include <QSpinBox>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTableWidget>
#include <QVBoxLayout>

namespace kalibr_teaching_cpp {
class TeachingWindow : public QMainWindow {
  Q_OBJECT
public:
  explicit TeachingWindow(QWidget *parent = nullptr);
  ~TeachingWindow() override;
  void loginFromPlatform(const QString &baseUrl, const QString &ticket, int sessionId);
protected:
  bool eventFilter(QObject *obj, QEvent *event) override;
  void closeEvent(QCloseEvent *event) override;
private:
  friend class TeachingModeTest;
  void takeEditor();
  void releaseEditor();
  void saveDraft(std::function<void(bool)> done = {});
  void applyWorkspace(const QJsonObject &value);
  void buildUi();
  QString sessionPath() const;
  QString path(const QString &suffix = {}) const;
  void login();
  void bindSession(const QJsonObject &session);
  void refresh();
  void renderState(const QJsonObject &state);
  void renderSession(const QJsonObject &session);
  void applyCourse(const QJsonObject &course);
  void updateActions();
  void message(const QString &text, bool error = false);
  void saveConfiguration();
  void pickBag();
  void importFiles(const QString &name, const QStringList &files);
  void uploadNext(int index);
  void useDataset(const QJsonObject &dataset, bool loadFrames);
  void inspectDataset();
  void loadFrames();
  void setFrames(const QJsonArray &frames);
  void showFrame(int row);
  void toggleCurrent();
  void selectionChanged();
  void saveSelection(bool run);
  void startRun();
  void trackJob(const QJsonObject &job);
  void pollJob();
  void finishJob(const QJsonObject &job);
  void capture();
  void stopOrCancel(bool stop);
  void loadArtifacts(const QJsonObject &job);
  void downloadArtifact(const QString &job, const QJsonArray &artifacts, int index);
  void saveAnswers(bool submit);
  void submit();
  void report();
  void retry();
  PoseInfo framePose(const QJsonObject &frame) const;
  TeachingApi api_;
  QTemporaryDir cache_;
  QTimer poll_, play_, editor_poll_, state_poll_, draft_timer_;
  bool editing_ = false, configuration_loaded_ = false;
  QString editor_token_;
  QJsonObject workspace_state_;
  QPushButton *editor_button_;
  QElapsedTimer capture_elapsed_;
  QJsonObject course_, state_, session_, active_job_;
  QJsonArray frames_;
  QSet<int> selected_;
  QString dataset_, username_, uploaded_dataset_, loaded_report_;
  QStringList upload_files_;
  int session_id_ = 0, current_row_ = -1, submission_id_ = 0;
  quint64 generation_ = 0;
  bool busy_ = false, readonly_ = false, dirty_ = false, polling_ = false, closing_ = false, image_busy_ = false;
  bool platform_login_ = false;
  QPointer<QNetworkReply> image_reply_;
  QLineEdit *server_, *username_edit_, *password_;
  QLabel *identity_, *steps_, *status_, *frame_info_, *job_info_, *sync_info_;
  QPushButton *login_, *configure_, *import_, *inspect_, *accept_, *save_selection_, *run_, *capture_, *stop_, *cancel_, *answers_save_, *submit_, *report_button_, *retry_, *play_button_;
  QComboBox *model_, *datasets_, *streams_, *cameras_;
  QSpinBox *cols_, *rows_, *duration_;
  QDoubleSpinBox *size_, *spacing_;
  QWidget *workspace_, *configuration_, *quiz_container_;
  QVBoxLayout *quiz_layout_;
  QTableWidget *frame_table_;
  ImageViewport *image_;
  PoseGuidancePanel *pose_;
  CalibReportPanel *report_panel_;
  QPlainTextEdit *score_, *analysis_;
  QTabWidget *pages_;
  QHash<QString, QComboBox *> answers_;
};
}
