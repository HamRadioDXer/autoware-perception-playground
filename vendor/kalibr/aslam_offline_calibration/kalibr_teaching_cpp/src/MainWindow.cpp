#include "kalibr_teaching_cpp/MainWindow.hpp"
#include "kalibr_teaching_cpp/TeachingWindow.hpp"
#include "kalibr_teaching_cpp/ThemeManager.hpp"
#include "kalibr_teaching_cpp/FastCalibYamlExporter.hpp"
#include "kalibr_teaching_cpp/KalibrJobRunner.hpp"
#include "kalibr_teaching_cpp/widgets/SettingsDialog.hpp"
#include <QApplication>
#include <QButtonGroup>
#include <QCloseEvent>
#include <QCryptographicHash>
#include <QDateTime>
#include <QDesktopServices>
#include <QFileDialog>
#include <QFileInfo>
#include <QFormLayout>
#include <QGroupBox>
#include <QHBoxLayout>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeyEvent>
#include <QMenu>
#include <QMessageBox>
#include <QRegularExpression>
#include <QScrollArea>
#include <QScrollBar>
#include <QSettings>
#include <QSignalBlocker>
#include <QStandardPaths>
#include <QStatusBar>
#include <QStyle>
#include <QTabBar>
#include <QTextEdit>
#include <QUrl>
#include <QVBoxLayout>
#include <opencv2/imgproc.hpp>
#include <signal.h>
#include <unistd.h>

namespace kalibr_teaching_cpp {
namespace {
class CalibrationProcess : public QProcess {
public:
  explicit CalibrationProcess(QObject *parent) : QProcess(parent) {}
protected:
  void setupChildProcess() override { ::setsid(); }
};
QLabel *label(const QString &text, const char *role = nullptr) {
  auto *l = new QLabel(text);
  if (role) l->setProperty("role", role);
  return l;
}
QByteArray signature(const QString &path) {
  QFile f(path);
  if (!f.open(QIODevice::ReadOnly)) return {};
  const QFileInfo info(f);
  return QByteArray::number(info.lastModified().toMSecsSinceEpoch()) + ':' +
         QByteArray::number(info.size()) + ':' + QCryptographicHash::hash(f.readAll(), QCryptographicHash::Sha256);
}
QImage toImage(const cv::Mat &mat) {
  if (mat.empty()) return {};
  return QImage(mat.data, mat.cols, mat.rows, static_cast<int>(mat.step),
                mat.channels() == 1 ? QImage::Format_Grayscale8 : QImage::Format_BGR888).copy();
}
// Metadata is small; this never touches image payloads on the UI thread.
QString imageTopic(const QString &bag, int *count = nullptr) {
  QFile file(bag + "/metadata.yaml");
  if (!file.open(QIODevice::ReadOnly)) return {};
  const QString text = QString::fromUtf8(file.readAll());
  if (count) *count = QRegularExpression("message_count:\\s*(\\d+)").match(text).captured(1).toInt();
  const QRegularExpression names("(?m)^([ \\t]*)name:[ \\t]*['\"]?([^'\"\\s]+)['\"]?[^\\n]*\\n\\1type:[ \\t]*['\"]?(sensor_msgs/msg/(?:CompressedImage|Image))['\"]?");
  return names.match(text).captured(2);
}
void repolish(QWidget *w) { w->style()->unpolish(w); w->style()->polish(w); w->update(); }
}

MainWindow::MainWindow(QWidget *parent) : QMainWindow(parent) {
  setObjectName("kalibrWorkbench");
  setWindowTitle("Kalibr Studio · 单目相机标定工作台");
  resize(1440, 900);
  settings_ = AppSettingsStore::load();
  buildUi();
  applyTheme();
  applySettings(settings_, false);
  cancel_ = std::make_shared<std::atomic_bool>(false);
  worker_ = new ReviewWorker(cancel_);
  worker_->moveToThread(&review_thread_);
  connect(&review_thread_, &QThread::finished, worker_, &QObject::deleteLater);
  qRegisterMetaType<ReviewFramePtr>();
  connect(worker_, &ReviewWorker::sessionReady, this,
          [this](quint64 generation, const QStringList &topics, const QString &active,
                 quint64 count, const QString &error) {
    if (generation != generation_ || closing_) return;
    session_loading_ = false; worker_busy_ = false; frame_count_ = count;
    { QSignalBlocker guard(topic_combo_); topic_combo_->clear(); topic_combo_->addItems(topics); topic_combo_->setCurrentText(active); }
    source_topic_ = active;
    seek_->setRange(0, count ? static_cast<int>(count - 1) : 0);
    frame_spin_->setRange(count ? 1 : 0, static_cast<int>(count));
    if (!error.isEmpty()) { setStatus("读取失败", "error"); preview_->clearImage("无法载入图像\n请检查数据源和标定板设置"); detection_info_->setText(error); logLine(error); }
    else if (!count) { setStatus("话题中没有图像", "warning"); preview_->clearImage("该话题没有图像消息\n请选择其他话题或数据源"); }
    else { logLine(QString("轻量索引已就绪 · %1 帧 · %2").arg(count).arg(active)); showFrame(0); }
    refreshActions();
  });
  connect(worker_, &ReviewWorker::frameReady, this, &MainWindow::onFrame);
  connect(worker_, &ReviewWorker::exportFinished, this,
          [this](const QString &out, bool ok, int added, int duplicates, const QString &message) {
    exporting_ = false; worker_busy_ = false;
    if (closing_) return;
    if (ok) {
      setCuratedBag(out);
      setStatus("精选数据已就绪", "ok");
      logLine(QString("导出完成 · 新增 %1 帧 / 重复跳过 %2 帧\n清单: %3").arg(added).arg(duplicates).arg(message));
      if (duplicates || message.contains("selected_frames")) logLine("追加操作的原 Bag 备份路径见清单 previous_bag_backup 字段。");
    } else { setStatus("导出未完成", "error"); logLine(message); QMessageBox::warning(this, "导出未完成", message); }
    refreshActions();
  });
  review_thread_.start();
  play_timer_.setSingleShot(true);
  connect(&play_timer_, &QTimer::timeout, this, &MainWindow::nextFrame);
  process_ = new CalibrationProcess(this);
  KalibrJobRunner::applyChildEnvironment(*process_);
  connect(process_, &QProcess::readyReadStandardOutput, this, &MainWindow::onCalibOutput);
  connect(process_, QOverload<int,QProcess::ExitStatus>::of(&QProcess::finished), this, &MainWindow::onCalibFinished);
  connect(process_, &QProcess::started, this, [this] {
    process_group_ = process_->processId();
    stage_ = "读取精选数据 / 提取角点";
    if (stopped_) stopCalibration();
  });
  connect(process_, &QProcess::errorOccurred, this, [this](QProcess::ProcessError e) {
    if (e == QProcess::FailedToStart) {
      calibrating_ = false; elapsed_timer_.stop(); kill_timer_.stop();
      setStatus("启动失败", "error"); job_status_->setText("无法启动标定: " + process_->errorString());
      logLine(job_status_->text()); refreshActions();
    }
  });
  elapsed_timer_.setInterval(1000);
  connect(&elapsed_timer_, &QTimer::timeout, this, [this] {
    job_status_->setText(QString("%1 · 已运行 %2 秒 · %3").arg(stage_).arg(run_elapsed_.elapsed()/1000).arg(run_settings_.camera_model));
  });
  kill_timer_.setSingleShot(true); kill_timer_.setInterval(3000);
  connect(&kill_timer_, &QTimer::timeout, this, [this] {
    if (process_->state() != QProcess::NotRunning && process_->processId() > 0)
      ::kill(-static_cast<pid_t>(process_->processId()), SIGKILL);
  });
  if (!settings_.curated_bag.isEmpty()) setCuratedBag(settings_.curated_bag, false);
  QSettings ini(AppSettingsStore::configPath(), QSettings::IniFormat);
  main_splitter_->restoreState(ini.value("workbench_v2/layout/main").toByteArray());
  review_splitter_->restoreState(ini.value("workbench_v2/layout/review").toByteArray());
  qApp->installEventFilter(this);
  refreshActions();
}

MainWindow::~MainWindow() {
  qApp->removeEventFilter(this);
  cancel_->store(true);
  review_thread_.quit();
  review_thread_.wait();
  if (process_->state()!=QProcess::NotRunning && process_group_>0) {
    ::kill(-static_cast<pid_t>(process_group_),SIGKILL);
    process_->waitForFinished(3000);
  }
}

void MainWindow::buildUi() {
  auto *root_widget = new QWidget;
  root_widget->setObjectName("workbench"); setCentralWidget(root_widget);
  auto *root = new QVBoxLayout(root_widget);
  root->setContentsMargins(10, 8, 10, 4); root->setSpacing(8);
  auto *header = new QFrame; header->setObjectName("header"); header->setFixedHeight(54);
  auto *h = new QHBoxLayout(header); h->setContentsMargins(12, 6, 12, 6); h->setSpacing(6);
  auto *brand = label("KALIBR STUDIO", "brand"); brand->setToolTip("单目相机标定 · 教学工作台");
  h->addWidget(brand); h->addSpacing(6);
  auto addDivider = [h] {
    auto *divider = new QFrame; divider->setObjectName("toolbarDivider");
    divider->setFixedSize(1, 22); h->addWidget(divider); h->addSpacing(6);
  };
  addDivider();
  auto makeButton = [](const QString &text, const char *name, const char *cls = nullptr) {
    auto *b = new QPushButton(text); b->setObjectName(name);
    if (cls) b->setProperty("cls", cls);
    return b;
  };
  auto *navigation = new QFrame; navigation->setObjectName("workspaceNavigation");
  auto *nav_layout = new QHBoxLayout(navigation); nav_layout->setContentsMargins(3,3,3,3); nav_layout->setSpacing(2);
  auto *review_page = makeButton("01  审帧", "reviewPageButton", "navigation");
  auto *report_page = makeButton("02  标定与报告", "reportPageButton", "navigation");
  auto *nav_group = new QButtonGroup(this); nav_group->setExclusive(true);
  for (auto *b : {review_page,report_page}) { b->setCheckable(true); nav_group->addButton(b); nav_layout->addWidget(b); }
  review_page->setChecked(true); h->addWidget(navigation); h->addSpacing(6); addDivider();
  open_btn_ = makeButton("打开数据", "openBagButton");
  export_btn_ = makeButton("导出精选", "exportButton");
  calib_btn_ = makeButton("开始标定", "calibrateButton", "primary");
  stop_btn_ = makeButton("停止", "stopCalibrationButton", "danger");
  settings_btn_ = makeButton("设置", "settingsButton");
  for (auto *b : {open_btn_,export_btn_,calib_btn_,stop_btn_}) h->addWidget(b);
  h->addStretch();
  auto *view_button = makeButton("视图", "viewMenuButton");
  auto *view_menu = new QMenu(view_button); view_menu->setObjectName("viewMenu"); view_button->setMenu(view_menu);
  auto viewAction = [view_menu](const QString &text, const char *name, bool checked) {
    auto *action = view_menu->addAction(text); action->setObjectName(name);
    action->setCheckable(true); action->setChecked(checked); return action;
  };
  auto *teaching_action = view_menu->addAction("教学实验 · EXP04");
  teaching_action->setObjectName("teachingModeAction");
  connect(teaching_action, &QAction::triggered, this, [this] {
    auto *window = findChild<TeachingWindow *>("teachingWindow", Qt::FindDirectChildrenOnly);
    if (!window) { window = new TeachingWindow(this); window->setObjectName("teachingWindow"); window->setWindowFlag(Qt::Window, true); }
    window->show(); window->raise(); window->activateWindow();
  });
  view_menu->addSeparator();
  auto *side_toggle = viewAction("采集与参数", "toggleSidebarAction", true);
  auto *selection_toggle = viewAction("已选帧（审帧页）", "toggleSelectionAction", true);
  auto *log_toggle = viewAction("运行日志", "toggleLogAction", false);
  h->addWidget(view_button); h->addWidget(settings_btn_);
  root->addWidget(header);
  connect(open_btn_, &QPushButton::clicked, this, &MainWindow::pickBag);
  connect(export_btn_, &QPushButton::clicked, this, [this]{ exportCuratedBag(); });
  connect(calib_btn_, &QPushButton::clicked, this, &MainWindow::startCalibration);
  connect(stop_btn_, &QPushButton::clicked, this, &MainWindow::stopCalibration);
  connect(settings_btn_, &QPushButton::clicked, this, &MainWindow::openSettings);

  main_splitter_ = new QSplitter;
  main_splitter_->setChildrenCollapsible(false);
  sidebar_ = new QScrollArea; sidebar_->setObjectName("inspector"); sidebar_->setMinimumWidth(240); sidebar_->setMaximumWidth(340);
  auto *scroll = static_cast<QScrollArea *>(sidebar_); scroll->setWidgetResizable(true);
  auto *side_content = new QWidget; side_content->setObjectName("inspectorContent");
  auto *side = new QVBoxLayout(side_content); side->setContentsMargins(12,10,12,12); side->setSpacing(10);
  auto *side_title = label("采集与参数", "section"); side_title->setObjectName("inspectorTitle"); side_title->setFixedHeight(34); side->addWidget(side_title);
  connect(side_toggle, &QAction::toggled, sidebar_, &QWidget::setVisible);
  auto *data = new QGroupBox("01  数据源"); auto *dl = new QVBoxLayout(data);
  bag_edit_ = new QLineEdit; bag_edit_->setObjectName("bagPathEdit"); bag_edit_->setPlaceholderText("ROS2 Bag 目录 · 回车加载");
  dl->addWidget(bag_edit_); dl->addWidget(label("图像话题", "muted"));
  topic_combo_ = new QComboBox; topic_combo_->setObjectName("topicCombo");
  topic_combo_->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon); topic_combo_->setMinimumContentsLength(12);
  dl->addWidget(topic_combo_); side->addWidget(data);
  connect(bag_edit_, &QLineEdit::returnPressed, this, [this]{ loadBag(bag_edit_->text().trimmed()); });
  connect(topic_combo_, QOverload<int>::of(&QComboBox::activated), this, [this](int) {
    const QString topic = topic_combo_->currentText();
    if (topic != source_topic_) {
      QSignalBlocker block(topic_combo_); topic_combo_->setCurrentText(source_topic_);
      loadBag(source_path_, topic);
    }
  });
  auto *board = new QGroupBox("02  标定配置"); auto *bl = new QVBoxLayout(board);
  board_info_ = label(""); board_info_->setWordWrap(true); bl->addWidget(board_info_);
  auto *configure = makeButton("编辑标定板与相机模型…", "configureButton"); bl->addWidget(configure);
  connect(configure, &QPushButton::clicked, settings_btn_, &QPushButton::click);
  side->addWidget(board);
  pose_panel_ = new PoseGuidancePanel; side->addWidget(pose_panel_);
  auto *coverage_note = label("覆盖度表示采集姿态的多样性，不代表标定精度合格。", "muted");
  coverage_note->setWordWrap(true); side->addWidget(coverage_note);
  append_btn_ = makeButton("追加到当前精选 Bag…", "appendButton"); side->addWidget(append_btn_);
  connect(append_btn_, &QPushButton::clicked, this, [this]{ exportCuratedBag(true); });
  side->addStretch(); scroll->setWidget(side_content);
  main_splitter_->addWidget(sidebar_);

  auto *workspace = new QWidget; auto *wl = new QVBoxLayout(workspace); wl->setContentsMargins(0,0,0,0); wl->setSpacing(8);
  pages_ = new QTabWidget; pages_->setObjectName("workspacePages");
  // One global navigation row; keep the stacked pages and their existing indexes.
  pages_->tabBar()->hide();
  connect(review_page, &QPushButton::clicked, this, [this]{ pages_->setCurrentIndex(0); });
  connect(report_page, &QPushButton::clicked, this, [this]{ pages_->setCurrentIndex(1); });
  connect(pages_, &QTabWidget::currentChanged, this, [review_page,report_page,selection_toggle](int index) {
    (index == 0 ? review_page : report_page)->setChecked(true); selection_toggle->setEnabled(index == 0);
  });
  auto *review = new QWidget; review->setObjectName("reviewSurface");
  auto *rl = new QVBoxLayout(review); rl->setContentsMargins(12,10,12,12); rl->setSpacing(8);
  review_splitter_ = new QSplitter; review_splitter_->setChildrenCollapsible(false);
  auto *review_center = new QWidget; auto *rc = new QVBoxLayout(review_center); rc->setContentsMargins(0,0,4,0); rc->setSpacing(8);
  auto *image_toolbar = new QWidget; image_toolbar->setObjectName("reviewToolbar"); image_toolbar->setFixedHeight(34);
  auto *image_header = new QHBoxLayout(image_toolbar); image_header->setContentsMargins(0,0,0,0); image_header->setSpacing(6);
  image_header->addWidget(label("图像预览", "section")); image_header->addSpacing(8);
  metrics_ = label("精选 0 帧  ·  采集覆盖 0 / 16", "muted"); metrics_->setObjectName("selectionMetrics");
  image_header->addWidget(metrics_); image_header->addStretch();
  auto *fit = makeButton("适配", "fitImageButton"); auto *actual = makeButton("1:1", "actualImageButton");
  fit->setProperty("cls","compact"); actual->setProperty("cls","compact");
  image_header->addWidget(fit); image_header->addWidget(actual); rc->addWidget(image_toolbar);
  preview_ = new ImageViewport; rc->addWidget(preview_, 1);
  connect(fit, &QPushButton::clicked, preview_, &ImageViewport::fitImage);
  connect(actual, &QPushButton::clicked, preview_, &ImageViewport::actualSize);
  frame_info_ = label("尚未载入图像", "muted"); frame_info_->setObjectName("frameInfo"); rc->addWidget(frame_info_);
  auto *seek_row = new QHBoxLayout;
  seek_ = new QSlider(Qt::Horizontal); seek_->setObjectName("frameSeek"); seek_->setRange(0,0);
  frame_spin_ = new QSpinBox; frame_spin_->setObjectName("frameNumber"); frame_spin_->setRange(0,0); frame_spin_->setPrefix("帧 "); frame_spin_->setKeyboardTracking(false); frame_spin_->setMaximumWidth(120);
  seek_row->addWidget(seek_,1); seek_row->addWidget(frame_spin_); rc->addLayout(seek_row);
  connect(seek_, &QSlider::valueChanged, this, [this](int index){ setPlaying(false); showFrame(index); });
  connect(frame_spin_, QOverload<int>::of(&QSpinBox::valueChanged), this, [this](int n){ if (n > 0) { setPlaying(false); showFrame(n-1); } });
  detection_info_ = label("操作提示：A 接受 · Space 跳过 · ← → 切帧 · Ctrl+Z 撤销", "muted");
  detection_info_->setObjectName("detectionInfo"); detection_info_->setWordWrap(true); detection_info_->setMinimumHeight(38); rc->addWidget(detection_info_);
  auto *controls = new QHBoxLayout; controls->setSpacing(6);
  prev_btn_ = makeButton("上一帧", "previousButton"); play_btn_ = makeButton("播放", "playButton"); play_btn_->setCheckable(true);
  next_btn_ = makeButton("下一帧", "nextButton"); detect_btn_ = makeButton("检测", "detectButton");
  accept_btn_ = makeButton("接受 · A", "acceptButton", "primary"); skip_btn_ = makeButton("跳过", "skipButton");
  for (auto *b : {prev_btn_,play_btn_,next_btn_,detect_btn_,accept_btn_,skip_btn_}) { controls->addWidget(b); b->setSizePolicy(QSizePolicy::Expanding,QSizePolicy::Fixed); }
  rc->addLayout(controls);
  connect(prev_btn_, &QPushButton::clicked, this, &MainWindow::prevFrame);
  connect(next_btn_, &QPushButton::clicked, this, [this]{ setPlaying(false); nextFrame(); });
  connect(skip_btn_, &QPushButton::clicked, this, [this]{ setPlaying(false); nextFrame(); });
  connect(play_btn_, &QPushButton::clicked, this, [this]{ setPlaying(!playing_); });
  connect(detect_btn_, &QPushButton::clicked, this, [this]{ setPlaying(false); showFrame(current_index_,true); });
  connect(accept_btn_, &QPushButton::clicked, this, &MainWindow::acceptCurrentFrame);
  review_splitter_->addWidget(review_center);
  selection_panel_ = new QWidget; selection_panel_->setObjectName("selectionPanel"); selection_panel_->setMinimumWidth(150);
  auto *sl = new QVBoxLayout(selection_panel_); sl->setContentsMargins(10,0,0,0); sl->setSpacing(8);
  auto *selection_title = label("已选帧", "section"); selection_title->setObjectName("selectionTitle"); selection_title->setFixedHeight(34); sl->addWidget(selection_title);
  auto *selected_hint = label("点击回看 · 支持多选移除", "muted"); selected_hint->setWordWrap(true); sl->addWidget(selected_hint);
  selected_list_ = new QListWidget; selected_list_->setObjectName("selectedFrames"); selected_list_->setIconSize(QSize(96,64));
  selected_list_->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
  selected_list_->setSelectionMode(QAbstractItemView::ExtendedSelection); selected_list_->setWordWrap(true); sl->addWidget(selected_list_,1);
  remove_btn_ = makeButton("移除 · Del", "removeSelectionButton"); undo_btn_ = makeButton("撤销 · Ctrl+Z", "undoSelectionButton");
  sl->addWidget(remove_btn_); sl->addWidget(undo_btn_);
  connect(selected_list_, &QListWidget::itemClicked, this, [this](QListWidgetItem *i){ setPlaying(false); showFrame(i->data(Qt::UserRole).toULongLong()); });
  connect(selected_list_, &QListWidget::itemSelectionChanged, this, &MainWindow::refreshActions);
  connect(remove_btn_, &QPushButton::clicked, this, &MainWindow::removeSelected);
  connect(undo_btn_, &QPushButton::clicked, this, &MainWindow::undoSelection);
  connect(selection_toggle, &QAction::toggled, selection_panel_, &QWidget::setVisible);
  review_splitter_->addWidget(selection_panel_); review_splitter_->setStretchFactor(0,1); review_splitter_->setSizes({760,200});
  rl->addWidget(review_splitter_,1); pages_->addTab(review,"01  审帧");

  auto *calibration = new QWidget; calibration->setObjectName("reportSurface"); auto *cl = new QVBoxLayout(calibration); cl->setContentsMargins(12,12,12,12); cl->setSpacing(10);
  calibration_inputs_ = new QWidget;
  auto *input_layout = new QVBoxLayout(calibration_inputs_); input_layout->setContentsMargins(0,0,0,0);
  cl->addWidget(calibration_inputs_);
  auto *bag_row = new QHBoxLayout;
  bag_row->addWidget(label("精选数据", "section")); curated_edit_ = new QLineEdit; curated_edit_->setObjectName("curatedBagEdit"); curated_edit_->setPlaceholderText("导出精选 Bag，或打开历史精选目录");
  history_btn_ = makeButton("浏览…", "browseCuratedButton"); bag_row->addWidget(curated_edit_,1); bag_row->addWidget(history_btn_); input_layout->addLayout(bag_row);
  connect(history_btn_, &QPushButton::clicked, this, [this] {
    const QString p = QFileDialog::getExistingDirectory(this,"选择精选 Bag",curated_path_); if (!p.isEmpty()) setCuratedBag(p);
  });
  connect(curated_edit_, &QLineEdit::editingFinished, this, [this]{ if (curated_edit_->text().trimmed() != curated_path_) setCuratedBag(curated_edit_->text().trimmed()); });
  curated_info_ = label("先审帧并导出数据，再开始标定。", "muted"); curated_info_->setWordWrap(true); input_layout->addWidget(curated_info_);
  job_status_ = label("确认精选数据与相机模型后，点击顶部「开始标定」。", "muted"); job_status_->setObjectName("calibrationStatus"); job_status_->setWordWrap(true); cl->addWidget(job_status_);
  auto *report_actions = new QHBoxLayout;
  calibration_inputs_toggle_ = makeButton("标定数据与参数", "toggleCalibrationInputs");
  calibration_inputs_toggle_->setCheckable(true); calibration_inputs_toggle_->setChecked(true);
  report_actions->addWidget(calibration_inputs_toggle_);
  connect(calibration_inputs_toggle_, &QPushButton::toggled, calibration_inputs_, &QWidget::setVisible);
  auto *load = makeButton("查看已有报告", "loadReportButton");
  auto *folder = makeButton("打开结果目录", "openResultsButton");
  report_actions->addWidget(load); report_actions->addWidget(folder); report_actions->addStretch(); cl->addLayout(report_actions);
  connect(load, &QPushButton::clicked, this, [this]{ if (!calibrating_ && !curated_path_.isEmpty()) { loadReport(curated_path_, settings_); job_status_->setText("查看历史结果 · " + curated_path_); setStatus("历史报告"); } });
  connect(folder, &QPushButton::clicked, this, [this]{ if (!curated_path_.isEmpty()) QDesktopServices::openUrl(QUrl::fromLocalFile(QFileInfo(curated_path_).absolutePath())); });
  report_ = new CalibReportPanel; cl->addWidget(report_,1);
  result_text_ = new QPlainTextEdit; result_text_->setReadOnly(true); result_text_->setMaximumHeight(150); result_text_->hide(); cl->addWidget(result_text_);
  auto *raw_toggle = makeButton("原始内参 YAML", "toggleYamlButton"); raw_toggle->setCheckable(true); report_actions->addWidget(raw_toggle);
  connect(raw_toggle, &QPushButton::toggled, result_text_, &QWidget::setVisible);
  pages_->addTab(calibration,"02  标定与报告"); wl->addWidget(pages_,1);
  task_progress_ = new ActivityProgress; wl->addWidget(task_progress_);
  log_ = new QPlainTextEdit; log_->setObjectName("runLog"); log_->setReadOnly(true); log_->setMaximumBlockCount(1800); log_->setMaximumHeight(150); log_->hide();
  connect(log_toggle, &QAction::toggled, log_, &QWidget::setVisible); wl->addWidget(log_);
  main_splitter_->addWidget(workspace); main_splitter_->setStretchFactor(1,1); main_splitter_->setSizes({280,1100});
  root->addWidget(main_splitter_,1);
  // Keep both the thin activity track and status text in permanent layout slots.
  activity_ = label("", "muted"); activity_->setObjectName("activityIndicator");
  activity_->setFixedWidth(150); activity_->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
  statusBar()->addPermanentWidget(activity_);
  status_ = label("等待导入", "muted"); status_->setObjectName("statusPill");
  status_->setAlignment(Qt::AlignCenter); statusBar()->addPermanentWidget(status_);
  statusBar()->showMessage("打开数据 → 审帧与采集覆盖 → 导出精选 → 标定与报告   |   原始 Bag 只读");
}

void MainWindow::applyTheme() {
  qApp->setPalette(ThemeManager::paletteForTheme(settings_.ui_theme));
  qApp->setStyleSheet(ThemeManager::stylesheetForTheme(settings_.ui_theme));
}
void MainWindow::logLine(const QString &message) { log_->appendPlainText(QTime::currentTime().toString("HH:mm:ss  ") + message); }
void MainWindow::setStatus(const QString &message, const QString &state) {
  status_->setText(message); status_->setToolTip(message); status_->setProperty("state", state); repolish(status_);
}
bool MainWindow::locked() const { return session_loading_ || exporting_ || calibrating_ || closing_; }
void MainWindow::refreshActions() {
  const bool free = !locked();
  open_btn_->setEnabled(free); settings_btn_->setEnabled(free); bag_edit_->setEnabled(free); topic_combo_->setEnabled(free);
  history_btn_->setEnabled(free); curated_edit_->setEnabled(free);
  export_btn_->setEnabled(free && !worker_busy_ && selection_.count());
  append_btn_->setEnabled(export_btn_->isEnabled() && !curated_topic_.isEmpty());
  calib_btn_->setEnabled(free && !worker_busy_ && !curated_topic_.isEmpty());
  stop_btn_->setEnabled(calibrating_ && !stopped_);
  const bool review = free && frame_count_;
  seek_->setEnabled(review); frame_spin_->setEnabled(review); selected_list_->setEnabled(review);
  prev_btn_->setEnabled(review && current_index_ > 0); next_btn_->setEnabled(review && current_index_ + 1 < frame_count_);
  skip_btn_->setEnabled(next_btn_->isEnabled()); play_btn_->setEnabled(review);
  accept_btn_->setEnabled(review && !worker_busy_ && current_frame_ && current_frame_->error.isEmpty() && !selection_.contains(current_index_));
  detect_btn_->setEnabled(review && !worker_busy_ && current_frame_ && current_frame_->error.isEmpty());
  remove_btn_->setEnabled(free && !selected_list_->selectedItems().isEmpty()); undo_btn_->setEnabled(free && !undo_.empty());
  updateActivity();
}
void MainWindow::updateActivity() {
  const QString activity = closing_ ? "正在安全退出…" : calibrating_ ? "标定计算中…" :
      exporting_ ? "正在导出数据…" : session_loading_ ? "正在建立索引…" :
      worker_busy_ ? "正在读取 / 检测…" : playing_ ? "正在播放…" : QString();
  activity_->setText(activity);
  task_progress_->setActive(locked() || worker_busy_ || playing_);
}
bool MainWindow::confirmClearSelection() {
  if (!selection_.count()) return true;
  return QMessageBox::question(this,"切换审帧任务", "切换数据源、话题或标定板会清空当前已选帧与撤销记录。\n尚未导出的选择将丢失，是否继续？",
                              QMessageBox::Yes|QMessageBox::Cancel, QMessageBox::Cancel) == QMessageBox::Yes;
}
void MainWindow::pickBag() {
  const QString path = QFileDialog::getExistingDirectory(this,"打开 ROS2 Bag（原始数据只读）",source_path_);
  if (!path.isEmpty()) loadBag(path);
}
void MainWindow::loadBag(const QString &path, const QString &topic, bool confirmed) {
  if (locked() || path.isEmpty()) return;
  if (!QFileInfo::exists(path + "/metadata.yaml")) { QMessageBox::warning(this,"无法打开数据","所选目录没有 metadata.yaml"); bag_edit_->setText(source_path_); return; }
  if (!confirmed && !confirmClearSelection()) { bag_edit_->setText(source_path_); return; }
  setPlaying(false); ++generation_; pending_ = false; accept_pending_ = false;
  selection_.clear(); undo_.clear(); rebuildSelection(); current_frame_.reset(); frame_count_ = 0;
  source_path_ = path; bag_edit_->setText(path); bag_edit_->setToolTip(path);
  session_loading_ = true; worker_busy_ = true; setStatus("建立图像索引…");
  preview_->clearImage("正在建立只读索引…\n图像将按需加载，不预读整包像素");
  detection_info_->setText("可以继续调整窗口和查看日志，索引在后台运行。");
  refreshActions();
  const auto cfg = settings_.aprilGridConfig(); const auto gen = generation_;
  QMetaObject::invokeMethod(worker_, [this,gen,path,topic,cfg]{ worker_->openSession(gen,path,topic,cfg); }, Qt::QueuedConnection);
}
void MainWindow::showFrame(size_t index, bool forceDetect) {
  if (locked() || !frame_count_) return;
  current_index_ = std::min(index, static_cast<size_t>(frame_count_-1));
  current_frame_.reset(); accept_pending_ = false;
  pose_panel_->updateFromTracker(coverage_,nullptr);
  requested_detect_ = forceDetect || settings_.auto_detect;
  pending_ = true;
  { QSignalBlocker a(seek_), b(frame_spin_); seek_->setValue(static_cast<int>(current_index_)); frame_spin_->setValue(static_cast<int>(current_index_+1)); }
  frame_info_->setText(QString("帧 %1 / %2 · 正在读取").arg(current_index_+1).arg(frame_count_));
  detection_info_->setText(requested_detect_ ? "正在读取 / 检测当前帧…" : "正在读取当前帧…");
  detection_info_->setProperty("state","idle"); repolish(detection_info_);
  // Never leave a previous frame's overlay visible under the new frame number.
  preview_->clearImage("正在加载所选帧…");
  if (!worker_busy_) dispatchFrame();
  refreshActions();
}
void MainWindow::dispatchFrame() {
  pending_ = false; worker_busy_ = true;
  const auto gen = generation_; const auto index = current_index_; const bool detect = requested_detect_;
  QMetaObject::invokeMethod(worker_,[this,gen,index,detect]{ worker_->requestFrame(gen,index,detect); },Qt::QueuedConnection);
}
void MainWindow::onFrame(ReviewFramePtr frame) {
  if (closing_ || frame->generation != generation_) return;
  const bool current = frame->index == current_index_ && !pending_;
  if (current) {
    if (frame->error.isEmpty()) {
      const auto &overlay = frame->inspection.overlay_bgr;
      preview_->setImage(toImage(frame->inspected && !overlay.empty() ? overlay : frame->gray));
      frame_info_->setText(QString("帧 %1 / %2   ·   %3 × %4   ·   t = %5 s")
                          .arg(current_index_+1).arg(frame_count_).arg(frame->gray.cols).arg(frame->gray.rows).arg(frame->timestamp_nsec/1e9,0,'f',3));
      if (frame->complete) {
        current_frame_ = frame;
        if (frame->inspected) {
          const auto &r = frame->inspection;
          detection_info_->setText(QString("%1 · 角点 %2 · 清晰度 %3\n%4  %5")
              .arg(r.success ? "检测成功" : "检测未通过").arg(r.corner_count).arg(r.blur_var,0,'f',0)
              .arg(QString::fromStdString(r.pose.summary), QString::fromStdString(r.hint)));
          detection_info_->setProperty("state",r.success ? "ok" : "warning");
          pose_panel_->updateFromTracker(coverage_, r.success ? &r.pose : nullptr);
          setStatus(r.success ? "审帧中" : "需要检查此帧",r.success ? "ok" : "warning");
        } else { detection_info_->setText("尚未检测 · 接受此帧时会先检测 AprilGrid，确认后再计入选择。"); setStatus("审帧中"); }
        repolish(detection_info_);
      }
    } else { preview_->clearImage("图像读取失败"); detection_info_->setText(frame->error); logLine(frame->error); setStatus("读取失败","error"); setPlaying(false); }
  }
  if (!frame->complete) return;
  worker_busy_ = false;
  if (pending_) dispatchFrame();
  else if (current && accept_pending_) { accept_pending_ = false; acceptCurrentFrame(); }
  else if (playing_ && current) play_timer_.start(settings_.play_interval_ms);
  refreshActions();
}
void MainWindow::acceptCurrentFrame() {
  if (locked() || worker_busy_ || !current_frame_ || !current_frame_->error.isEmpty() || selection_.contains(current_index_)) return;
  setPlaying(false);
  if (!current_frame_->inspected) { showFrame(current_index_,true); accept_pending_ = true; return; }
  const auto &r = current_frame_->inspection;
  if (!r.success) {
    QMessageBox box(QMessageBox::Warning,"此帧未通过检测", "这帧不能提供可靠的角点观测，不会计入姿态覆盖。\n建议跳过或补拍。仍要保留到精选 Bag 吗？",QMessageBox::NoButton,this);
    auto *keep = box.addButton("仍然保留此帧",QMessageBox::AcceptRole);
    box.addButton("返回审帧",QMessageBox::RejectRole); box.exec();
    if (box.clickedButton() != keep) return;
  }
  SelectedFrame sf; sf.frame_index=current_index_; sf.timestamp_nsec=current_frame_->timestamp_nsec;
  sf.detection_success=r.success; sf.corner_count=r.corner_count; sf.pose=r.pose; sf.hint=r.hint;
  const auto &src = r.overlay_bgr.empty() ? current_frame_->gray : r.overlay_bgr;
  const double scale = std::min(128.0/src.cols,80.0/src.rows);
  cv::resize(src,sf.thumbnail_bgr,cv::Size(),scale,scale,cv::INTER_AREA);
  selection_.add(sf); undo_.push_back({true,{sf}}); rebuildSelection();
  selected_list_->clearSelection();
  for (int i=0;i<selected_list_->count();++i) {
    auto *item=selected_list_->item(i);
    if (item->data(Qt::UserRole).toULongLong()==sf.frame_index) {
      item->setSelected(true); selected_list_->scrollToItem(item); break;
    }
  }
  nextFrame();
}
void MainWindow::rebuildSelection() {
  const int scroll=selected_list_->verticalScrollBar()->value();
  std::vector<qulonglong> selectedIds;
  for (auto *item : selected_list_->selectedItems()) selectedIds.push_back(item->data(Qt::UserRole).toULongLong());
  QSignalBlocker block(selected_list_); selected_list_->clear(); coverage_.reset();
  for (const auto &f : selection_.frames()) {
    if (f.detection_success) coverage_.update(f.pose,true);
    auto *item = new QListWidgetItem(QIcon(QPixmap::fromImage(toImage(f.thumbnail_bgr))),
           QString("#%1\n%2 · %3 点").arg(f.frame_index+1).arg(f.detection_success ? "已选" : "未通过").arg(f.corner_count));
    item->setData(Qt::UserRole,static_cast<qulonglong>(f.frame_index));
    item->setToolTip(QString::fromStdString(f.hint)); selected_list_->addItem(item);
    item->setSelected(std::find(selectedIds.begin(),selectedIds.end(),f.frame_index)!=selectedIds.end());
  }
  selected_list_->verticalScrollBar()->setValue(scroll);
  const auto *pose=current_frame_ && current_frame_->inspected && current_frame_->inspection.success ? &current_frame_->inspection.pose : nullptr;
  pose_panel_->updateFromTracker(coverage_,pose);
  metrics_->setText(QString("精选 %1 帧  ·  采集覆盖 %2 / 16").arg(selection_.count()).arg(coverage_.coveredCount()));
  refreshActions();
}
void MainWindow::removeSelected() {
  if (locked()) return;
  SelectionEdit edit{false,{}};
  for (auto *item : selected_list_->selectedItems()) {
    SelectedFrame f;
    if (selection_.remove(item->data(Qt::UserRole).toULongLong(),&f)) edit.frames.push_back(f);
  }
  if (!edit.frames.empty()) undo_.push_back(std::move(edit));
  rebuildSelection();
}
void MainWindow::undoSelection() {
  if (locked() || undo_.empty()) return;
  auto edit = undo_.back(); undo_.pop_back();
  for (const auto &f : edit.frames) { if (edit.added) selection_.remove(f.frame_index); else selection_.add(f); }
  rebuildSelection();
}
void MainWindow::prevFrame() { setPlaying(false); if (current_index_>0) showFrame(current_index_-1); }
void MainWindow::nextFrame() {
  if (current_index_+1<frame_count_) showFrame(current_index_+1);
  else setPlaying(false);
}
void MainWindow::setPlaying(bool playing) {
  playing_ = playing && !locked() && frame_count_ > 0;
  play_btn_->setChecked(playing_); play_btn_->setText(playing_ ? "暂停" : "播放");
  play_timer_.stop();
  if (playing_ && !worker_busy_) play_timer_.start(settings_.play_interval_ms);
  updateActivity();
}
void MainWindow::exportCuratedBag(bool append) {
  if (locked() || worker_busy_ || !selection_.count()) return;
  setPlaying(false); QString out;
  if (append) {
    out = curated_path_;
    if (curated_topic_.isEmpty()) return;
    if (QFileInfo(out).canonicalFilePath() == QFileInfo(source_path_).canonicalFilePath()) {
      QMessageBox::warning(this,"原始数据保护","不能在审帧期间替换当前数据源。请导出到新目录，或打开补拍 Bag 后追加。" ); return;
    }
    if (QMessageBox::question(this,"追加精选数据","将按图像内容去重并追加到：\n"+out+"\n\n原 Bag 会保留为同级隐藏备份，位置写入清单。",QMessageBox::Yes|QMessageBox::Cancel,QMessageBox::Cancel)!=QMessageBox::Yes) return;
  } else {
    const QString parent = QFileDialog::getExistingDirectory(this,"选择输出父目录（将新建 rosbag2_curated）");
    if (parent.isEmpty()) return;
    out = QDir(parent).filePath("rosbag2_curated");
    if (QFileInfo::exists(out)) out = QDir(parent).filePath("rosbag2_curated_"+QDateTime::currentDateTime().toString("yyyyMMdd_HHmmss_zzz"));
  }
  exporting_ = true; worker_busy_ = true; setStatus(append ? "后台合并数据…" : "后台导出数据…"); refreshActions();
  const auto selected = selection_; const auto topic = curated_topic_;
  QMetaObject::invokeMethod(worker_,[this,selected,out,append,topic]{ worker_->exportSelection(selected,out,append,topic); },Qt::QueuedConnection);
}
void MainWindow::setCuratedBag(const QString &path, bool persist) {
  if (calibrating_ || exporting_) return;
  if (path.trimmed()!=curated_path_) {
    report_->showPlaceholder("已切换精选数据\n点击「开始标定」生成新结果，或「查看已有报告」读取历史结果。");
    result_text_->clear();
  }
  curated_path_ = path.trimmed(); curated_topic_ = imageTopic(curated_path_);
  curated_edit_->setText(curated_path_); curated_edit_->setToolTip(curated_path_);
  settings_.curated_bag = curated_path_;
  if (!frame_count_ && !curated_topic_.isEmpty()) setStatus("精选数据已就绪","ok");
  if (persist) AppSettingsStore::save(settings_);
  updateCalibHints(); refreshActions();
}
void MainWindow::updateCalibHints() {
  int count = 0; imageTopic(curated_path_,&count);
  if (curated_topic_.isEmpty()) curated_info_->setText(curated_path_.isEmpty() ? "尚未选择精选数据 · 导出当前选择，或浏览已有 Bag。" : "数据路径不可用或没有受支持的图像话题，请重新选择。");
  else curated_info_->setText(QString("%1 条消息 · %2\n模型 %3 · AprilGrid %4 × %5 · 标签 %6 m · 间距比 %7")
      .arg(count).arg(curated_topic_,settings_.camera_model).arg(settings_.tag_cols).arg(settings_.tag_rows).arg(settings_.tag_size).arg(settings_.tag_spacing));
}
void MainWindow::startCalibration() {
  if (locked() || worker_busy_ || curated_topic_.isEmpty()) return;
  QString executable = KalibrJobRunner::resolveExecutable("kalibr_calibrate_cameras");
  if (!QFileInfo(executable).isExecutable()) executable = QStandardPaths::findExecutable(executable);
  if (executable.isEmpty()) { QMessageBox::warning(this,"无法启动","未找到 kalibr_calibrate_cameras，请通过仓库启动脚本加载 ROS / Kalibr 环境。"); return; }
  int count = 0; imageTopic(curated_path_,&count);
  if (count <= 0) { QMessageBox::warning(this,"无法标定","精选 Bag 中没有消息。"); return; }
  const QString warning = QString("仅使用精选 Bag 的 %1 条消息进行标定。\n%2\n\n模型：%3\n结果写入 Bag 同级目录，同名结果可能被 Kalibr 更新。是否开始？")
                          .arg(count).arg(curated_path_,settings_.camera_model);
  if (QMessageBox::question(this,"开始单目标定",warning,QMessageBox::Yes|QMessageBox::Cancel,QMessageBox::Cancel)!=QMessageBox::Yes) return;
  run_temp_.reset(new QTemporaryDir(QDir::tempPath()+"/kalibr-ui-run-XXXXXX"));
  if (!run_temp_->isValid()) { QMessageBox::warning(this,"无法启动","无法创建本次标定参数快照目录。"); return; }
  run_settings_ = settings_; run_bag_ = curated_path_;
  const QString target = run_temp_->filePath("aprilgrid.yaml"); std::string error;
  if (!saveAprilGridYaml(target.toStdString(),run_settings_.aprilGridConfig(),error)) { QMessageBox::warning(this,"参数快照失败",QString::fromStdString(error)); return; }
  QStringList args{"--bag",run_bag_,"--topics",curated_topic_,"--models",run_settings_.camera_model,
                   "--target",target,"--dont-show-report","--mi-tol",QString::number(run_settings_.mi_tol)};
  if (run_settings_.single_threaded) args << "--single-threaded";
  if (run_settings_.no_final_filtering) args << "--no-final-filtering";
  old_chain_signature_ = signature(run_bag_+"-camchain.yaml"); old_report_signature_ = signature(run_bag_+"-report-data.json");
  setPlaying(false); calibrating_ = true; stopped_ = false; output_tail_.clear(); stage_ = "启动标定";
  report_->showPlaceholder("本次标定正在运行\n运行阶段与耗时见上方，详细输出见运行日志。"); result_text_->clear();
  setStatus("标定运行中"); run_elapsed_.start(); elapsed_timer_.start(); pages_->setCurrentIndex(1); refreshActions();
  logLine("启动标定: " + executable + " " + args.join(' '));
  process_->start(executable,args);
}
void MainWindow::stopCalibration() {
  if (!calibrating_) return;
  stopped_ = true; stage_ = "正在停止标定"; setStatus("正在停止…","warning");
  if (process_->processId()>0) {
    ::kill(-static_cast<pid_t>(process_->processId()),SIGTERM);
    if (!kill_timer_.isActive()) kill_timer_.start();
  }
  refreshActions();
}
void MainWindow::onCalibOutput() {
  const QString text = QString::fromUtf8(process_->readAllStandardOutput());
  output_tail_ = (output_tail_ + text).right(10000);
  if (!text.trimmed().isEmpty()) logLine(text.trimmed());
  if (stopped_) return;
  if (text.contains("Extracting",Qt::CaseInsensitive)) stage_="提取角点";
  if (text.contains("Initializing",Qt::CaseInsensitive)) stage_="初始化相机";
  if (text.contains("Optimization",Qt::CaseInsensitive) || text.contains("iteration",Qt::CaseInsensitive) || text.contains("Processing view",Qt::CaseInsensitive)) stage_="优化标定参数";
  if (text.contains("Generating report",Qt::CaseInsensitive) || text.contains("Writing",Qt::CaseInsensitive)) stage_="生成结果与报告";
}
void MainWindow::onCalibFinished(int code, QProcess::ExitStatus exitStatus) {
  onCalibOutput(); calibrating_=false; elapsed_timer_.stop(); kill_timer_.stop();
  // A parent can exit before an uncooperative child; finish stopping our group.
  if (stopped_ && process_group_>0) ::kill(-static_cast<pid_t>(process_group_),SIGKILL);
  process_group_=0;
  const auto chain = signature(run_bag_+"-camchain.yaml");
  const bool fresh = !chain.isEmpty() && chain != old_chain_signature_;
  const bool ok = !stopped_ && code == 0 && exitStatus == QProcess::NormalExit && fresh;
  if (!ok) {
    const QString message = stopped_ ? "标定已停止" : (code != 0 || exitStatus != QProcess::NormalExit ? "标定失败" : "未生成本次标定结果");
    setStatus(message,stopped_ ? "warning" : "error");
    job_status_->setText(QString("%1 · 退出码 %2 · 用时 %3 秒").arg(message).arg(code).arg(run_elapsed_.elapsed()/1000));
    report_->showPlaceholder(message+"\n未将历史输出视为本次结果。详细原因请展开运行日志。");
    result_text_->setPlainText(output_tail_);
  } else {
    setStatus("标定完成","ok"); job_status_->setText(QString("本次标定完成 · 用时 %1 秒 · %2").arg(run_elapsed_.elapsed()/1000).arg(run_settings_.camera_model));
    const auto reportSignature = signature(run_bag_+"-report-data.json");
    if (!reportSignature.isEmpty() && reportSignature != old_report_signature_) loadReport(run_bag_,run_settings_);
    else report_->showPlaceholder("相机内参已生成，但本次未生成可用的报告数据。\n可查看原始内参 YAML；历史图表不会自动加载。");
    QFile chainFile(run_bag_+"-camchain.yaml"); if (chainFile.open(QIODevice::ReadOnly)) result_text_->setPlainText(QString::fromUtf8(chainFile.readAll()));
    QString error; const QString out=run_bag_+"-fast-calib2-camera.yaml";
    if (FastCalibYamlExporter::exportFromCamchain(run_bag_+"-camchain.yaml",out,error)) logLine("FAST-Calib2 相机 YAML: "+out);
    else logLine(error);
  }
  logLine(job_status_->text()); run_temp_.reset(); refreshActions();
}
void MainWindow::loadReport(const QString &bag, const AppSettings &settings) {
  CalibReportData data; QString error;
  if (!CalibReportLoader::load(bag+"-report-data.json",data,error)) { report_->showPlaceholder("报告未获取\n"+error); return; }
  report_->loadReport(data,settings.aprilGridConfig());
  report_->setCameraSummary(bag+"-camchain.yaml");
  calibration_inputs_toggle_->setChecked(false);
  QFile chain(bag+"-camchain.yaml"); result_text_->clear();
  if (chain.open(QIODevice::ReadOnly)) result_text_->setPlainText(QString::fromUtf8(chain.readAll()));
  logLine("已加载报告: "+bag+"-report-data.json");
}
bool MainWindow::applySettings(AppSettings settings, bool persist) {
  if (locked()) return false;
  const bool gridChanged = settings.tag_rows != settings_.tag_rows || settings.tag_cols != settings_.tag_cols ||
                           settings.tag_size != settings_.tag_size || settings.tag_spacing != settings_.tag_spacing;
  if (gridChanged && !confirmClearSelection()) return false;
  settings.curated_bag = curated_path_.isEmpty() ? settings_.curated_bag : curated_path_;
  settings_ = settings; applyTheme();
  board_info_->setText(QString("%1\nAprilGrid %2 × %3\n标签边长 %4 m  ·  间距比 %5\n%6")
      .arg(settings_.camera_model).arg(settings_.tag_cols).arg(settings_.tag_rows).arg(settings_.tag_size).arg(settings_.tag_spacing)
      .arg(settings_.auto_detect ? "自动检测已开启" : "手动检测"));
  updateCalibHints();
  if (persist && !AppSettingsStore::save(settings_)) { QMessageBox::warning(this,"保存失败","无法写入软件配置文件。参数已应用到本次会话。"); }
  if (gridChanged && !source_path_.isEmpty()) loadBag(source_path_,source_topic_,true);
  return true;
}
void MainWindow::openSettings() {
  if (locked()) return;
  setPlaying(false); SettingsDialog dialog(this); dialog.setSettings(settings_);
  connect(&dialog,&SettingsDialog::applyRequested,this,[this,&dialog]{ if (applySettings(dialog.settings(),false)) logLine("参数已应用；未改写用户标定板 YAML。"); });
  if (dialog.exec()==2) applySettings(dialog.settings(),true);
}
bool MainWindow::eventFilter(QObject *object, QEvent *event) {
  if (event->type()!=QEvent::KeyPress || QApplication::activeModalWidget() || QApplication::activePopupWidget() || pages_->currentIndex()!=0 || locked()) return QMainWindow::eventFilter(object,event);
  auto *focus = QApplication::focusWidget();
  auto *receiver=qobject_cast<QWidget *>(object);
  if (receiver && qobject_cast<TeachingWindow *>(receiver->window())) return false;
  if (receiver && receiver!=this && !isAncestorOf(receiver)) return false;
  // Navigation and menu controls retain normal keyboard activation. In
  // particular, Space on the report button must not skip the current frame.
  auto *header=findChild<QFrame *>("header");
  if (header && ((receiver && header->isAncestorOf(receiver)) || (focus && header->isAncestorOf(focus)))) return false;
  const auto editing=[](QWidget *widget) {
    return qobject_cast<QLineEdit *>(widget) || qobject_cast<QAbstractSpinBox *>(widget) ||
           qobject_cast<QComboBox *>(widget) || qobject_cast<QPlainTextEdit *>(widget) || qobject_cast<QTextEdit *>(widget);
  };
  // During modal close/focus restoration, the key receiver can precede the
  // application's global focus update. Both must be protected from shortcuts.
  if (editing(focus) || editing(receiver)) return false;
  auto *key = static_cast<QKeyEvent *>(event);
  if (key->matches(QKeySequence::Undo)) undoSelection();
  else if (key->modifiers()!=Qt::NoModifier) return false;
  else if (key->key()==Qt::Key_A) acceptCurrentFrame();
  else if (key->key()==Qt::Key_Space) { setPlaying(false); nextFrame(); }
  else if (key->key()==Qt::Key_Left) prevFrame();
  else if (key->key()==Qt::Key_Right) { setPlaying(false); nextFrame(); }
  else if (key->key()==Qt::Key_Delete) removeSelected();
  else return false;
  return true;
}
void MainWindow::saveLayout() {
  QSettings ini(AppSettingsStore::configPath(),QSettings::IniFormat);
  ini.setValue("workbench_v2/layout/main",main_splitter_->saveState());
  ini.setValue("workbench_v2/layout/review",review_splitter_->saveState());
}
void MainWindow::closeEvent(QCloseEvent *event) {
  if (closing_) {
    if (process_->state()==QProcess::NotRunning && !review_thread_.isRunning()) { saveLayout(); event->accept(); return; }
    event->ignore(); return;
  }
  if ((calibrating_ || exporting_ || selection_.count()) &&
      QMessageBox::question(this,"退出工作台","退出会停止本窗口的后台任务。未导出的选择将丢失。是否退出？",QMessageBox::Yes|QMessageBox::Cancel,QMessageBox::Cancel)!=QMessageBox::Yes) {
    event->ignore(); return;
  }
  closing_=true; setPlaying(false); cancel_->store(true); pending_=false;
  if (calibrating_) stopCalibration();
  review_thread_.quit();
  setStatus("正在安全退出…"); refreshActions(); event->ignore();
  auto *poll = new QTimer(this); poll->setInterval(100);
  connect(poll,&QTimer::timeout,this,[this,poll]{ if (!review_thread_.isRunning() && process_->state()==QProcess::NotRunning) { poll->stop(); close(); } });
  poll->start();
}
}
