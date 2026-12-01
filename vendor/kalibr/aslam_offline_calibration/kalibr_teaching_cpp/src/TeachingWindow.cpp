#include "kalibr_teaching_cpp/TeachingWindow.hpp"
#include "kalibr_teaching_cpp/CalibReportData.hpp"
#include "kalibr_teaching_cpp/ThemeManager.hpp"
#include "kalibr_teaching_cpp/AppSettings.hpp"
#include <QApplication>
#include <QCloseEvent>
#include <QDesktopServices>
#include <QDir>
#include <QFileDialog>
#include <QFileInfo>
#include <QFormLayout>
#include <QGroupBox>
#include <QHeaderView>
#include <QJsonDocument>
#include <QKeyEvent>
#include <QMessageBox>
#include <QScrollArea>
#include <QSignalBlocker>
#include <QSplitter>
#include <QTextBrowser>
#include <algorithm>

namespace kalibr_teaching_cpp {
namespace {
QPushButton *button(const QString &text, const char *name) {
  auto *b = new QPushButton(text); b->setObjectName(name); return b;
}
bool terminal(const QString &status) {
  return status != "QUEUED" && status != "RUNNING";
}
QString statusText(const QString &status) {
  const QHash<QString, QString> labels{{"CREATED", "待开始"}, {"READY", "已就绪"}, {"RUNNING", "运行中"}, {"QUEUED", "排队中"}, {"SUCCEEDED", "已完成"}, {"FAILED", "失败"}, {"CANCELLED", "已取消"}, {"TIMED_OUT", "已超时"}, {"INTERRUPTED", "已中断"}, {"COMPLETED", "已完成"}, {"PENDING", "未开始"}, {"UPLOADING", "上传中"}, {"IMPORTED", "待检测"}, {"INSPECTING", "检测中"}};
  return labels.value(status, status);
}
QString poseLabel(const QString &key) {
  const QHash<QString, QString> labels{{"screen_tl", "左上"}, {"screen_tc", "上方"}, {"screen_tr", "右上"}, {"screen_ml", "左侧"}, {"screen_center", "正中"}, {"screen_mr", "右侧"}, {"screen_bl", "左下"}, {"screen_bc", "下方"}, {"screen_br", "右下"}, {"dist_near", "近距离"}, {"dist_mid", "中距离"}, {"dist_far", "远距离"}};
  return labels.value(key, key);
}
QString kindText(const QString &kind) {
  return QHash<QString, QString>{{"INSPECT", "数据检测"}, {"CALIBRATE", "标定与独立验证"}, {"CAPTURE", "相机采集"}}.value(kind, kind);
}
QString number(const QJsonObject &obj, const QString &key) {
  return obj.value(key).isDouble() ? QString::number(obj.value(key).toDouble(), 'f', 3) : QString("—");
}
}
TeachingWindow::TeachingWindow(QWidget *parent) : QMainWindow(parent), api_(this) {
  setAttribute(Qt::WA_DeleteOnClose); setWindowTitle("Kalibr Studio · EXP04 教学实验");
  const auto theme = AppSettingsStore::load().ui_theme;
  if (!parent) { qApp->setPalette(ThemeManager::paletteForTheme(theme)); qApp->setStyleSheet(ThemeManager::stylesheetForTheme(theme)); }
  resize(1380, 880); buildUi(); updateActions();
  editor_poll_.setInterval(20000);
  connect(&editor_poll_, &QTimer::timeout, this, [this] { if (!editing_ || closing_) return; api_.json("PUT", path("/editor"), {}, [this](const QJsonValue &, const QString &error) { if (!error.isEmpty()) { editing_ = false; editor_token_.clear(); api_.clearEditor(); editor_poll_.stop(); message(error, true); updateActions(); } }); });
  state_poll_.setInterval(5000); connect(&state_poll_, &QTimer::timeout, this, [this] { if (!busy_ && !dirty_ && !closing_) refresh(); });
  draft_timer_.setSingleShot(true); draft_timer_.setInterval(700); connect(&draft_timer_, &QTimer::timeout, this, [this] { if (editing_ && dirty_ && !busy_ && active_job_.isEmpty()) saveDraft(); });
  connect(&api_, &TeachingApi::editorLost, this, [this] { editing_ = false; editor_poll_.stop(); updateActions(); });
  poll_.setInterval(1200); connect(&poll_, &QTimer::timeout, this, &TeachingWindow::pollJob);
  play_.setInterval(600); connect(&play_, &QTimer::timeout, this, [this] {
    if (image_busy_) return;
    if (current_row_ + 1 < frames_.size()) frame_table_->setCurrentCell(current_row_ + 1, 1);
    else { play_.stop(); play_button_->setText("播放"); }
  });
  connect(&api_, &TeachingApi::uploadProgress, this, [this](qint64 sent, qint64 total) {
    if (total > 0) sync_info_->setText(QString("正在上传 %1 / %2 MB").arg(sent / 1048576.0, 0, 'f', 1).arg(total / 1048576.0, 0, 'f', 1));
  });
  qApp->installEventFilter(this);
}
TeachingWindow::~TeachingWindow() { closing_ = true; qApp->removeEventFilter(this); api_.clearToken(); }
QString TeachingWindow::sessionPath() const { return QString("/api/v1/sessions/%1").arg(session_id_); }
QString TeachingWindow::path(const QString &suffix) const { return sessionPath() + "/calibration" + suffix; }
void TeachingWindow::buildUi() {
  auto *root = new QWidget; setCentralWidget(root); auto *layout = new QVBoxLayout(root);
  auto *auth = new QHBoxLayout;
  server_ = new QLineEdit("http://127.0.0.1:8000"); server_->setObjectName("teachingServer"); server_->setMaximumWidth(290);
  username_edit_ = new QLineEdit; username_edit_->setObjectName("teachingUsername"); username_edit_->setPlaceholderText("学生账号"); username_edit_->setMaximumWidth(170);
  password_ = new QLineEdit; password_->setObjectName("teachingPassword"); password_->setPlaceholderText("密码"); password_->setEchoMode(QLineEdit::Password); password_->setMaximumWidth(170);
  login_ = button("登录并领取 EXP04", "teachingLogin"); identity_ = new QLabel("尚未登录");
  for (QWidget *w : QList<QWidget *>{server_, username_edit_, password_, login_, identity_}) auth->addWidget(w);
  auth->addStretch(); layout->addLayout(auth);
  connect(login_, &QPushButton::clicked, this, &TeachingWindow::login);
  connect(password_, &QLineEdit::returnPressed, this, &TeachingWindow::login);
  steps_ = new QLabel("参数配置 → 数据准备 → 样本精选 → 标定验证 → 答题提交"); steps_->setWordWrap(true); layout->addWidget(steps_);
  workspace_ = new QWidget; auto *work = new QHBoxLayout(workspace_); work->setContentsMargins(0, 0, 0, 0);
  auto *scroll = new QScrollArea; scroll->setWidgetResizable(true); scroll->setMinimumWidth(275); scroll->setMaximumWidth(340);
  auto *side = new QWidget; auto *side_layout = new QVBoxLayout(side);
  configuration_ = new QGroupBox("1. 核对标定配置"); auto *form = new QFormLayout(configuration_);
  model_ = new QComboBox; model_->addItems({"pinhole-radtan", "pinhole-equi"}); form->addRow("模型", model_);
  cols_ = new QSpinBox; rows_ = new QSpinBox; cols_->setRange(1, 30); rows_->setRange(1, 30); cols_->setValue(7); rows_->setValue(7);
  size_ = new QDoubleSpinBox; size_->setDecimals(4); size_->setRange(.001, 1); size_->setValue(.08); size_->setSuffix(" m");
  spacing_ = new QDoubleSpinBox; spacing_->setDecimals(4); spacing_->setRange(.01, 2); spacing_->setValue(.3);
  form->addRow("AprilGrid 列", cols_); form->addRow("AprilGrid 行", rows_); form->addRow("标签边长", size_); form->addRow("间距 / 边长", spacing_);
  configure_ = button("核对并保存配置", "teachingConfigure"); form->addRow(configure_); side_layout->addWidget(configuration_);
  editor_button_ = button("领取编辑权", "teachingEditor"); side_layout->insertWidget(0, editor_button_);
  connect(editor_button_, &QPushButton::clicked, this, [this] { if (editing_) releaseEditor(); else takeEditor(); });
  connect(configure_, &QPushButton::clicked, this, &TeachingWindow::saveConfiguration);
  connect(model_, &QComboBox::currentTextChanged, this, [this] { updateActions(); });
  for (auto *spin : {cols_, rows_}) connect(spin, QOverload<int>::of(&QSpinBox::valueChanged), this, [this] { updateActions(); });
  for (auto *spin : {size_, spacing_}) connect(spin, QOverload<double>::of(&QDoubleSpinBox::valueChanged), this, [this] { updateActions(); });
  auto *data = new QGroupBox("2. 数据准备"); auto *dl = new QVBoxLayout(data);
  import_ = button("导入本地 Bag 目录…", "teachingImport"); dl->addWidget(import_);
  datasets_ = new QComboBox; datasets_->setObjectName("teachingDatasets"); dl->addWidget(datasets_);
  streams_ = new QComboBox; dl->addWidget(streams_);
  inspect_ = button("检测并固定训练 / 验证划分", "teachingInspect"); dl->addWidget(inspect_);
  auto *capture_group = new QGroupBox("实车单相机采集"); auto *cap = new QFormLayout(capture_group);
  cameras_ = new QComboBox; duration_ = new QSpinBox; duration_->setRange(1, 180); duration_->setValue(60); duration_->setSuffix(" 秒");
  cap->addRow("相机", cameras_); cap->addRow("最长时长", duration_);
  capture_ = button("开始采集", "teachingCapture"); cap->addRow(capture_); dl->addWidget(capture_group); side_layout->addWidget(data);
  connect(import_, &QPushButton::clicked, this, &TeachingWindow::pickBag);
  connect(inspect_, &QPushButton::clicked, this, &TeachingWindow::inspectDataset);
  connect(capture_, &QPushButton::clicked, this, &TeachingWindow::capture);
  connect(datasets_, QOverload<int>::of(&QComboBox::activated), this, [this](int index) {
    if (!editing_ || readonly_ || busy_) return;
    useDataset(datasets_->itemData(index).toJsonObject(), false); dirty_ = true;
    saveDraft([this](bool ok) { if (ok) loadFrames(); });
  });
  pose_ = new PoseGuidancePanel; side_layout->addWidget(pose_);
  auto *note = new QLabel("覆盖度描述样本多样性，最终精度以后台独立验证为准。验证保留帧不能加入求解。"); note->setWordWrap(true); side_layout->addWidget(note); side_layout->addStretch();
  scroll->setWidget(side); work->addWidget(scroll);
  pages_ = new QTabWidget; work->addWidget(pages_, 1);
  auto *review = new QWidget; auto *rl = new QVBoxLayout(review);
  auto *controls = new QHBoxLayout;
  auto *prev = button("← 上一帧", "teachingPrevious"); auto *next = button("下一帧 →", "teachingNext");
  play_button_ = button("播放", "teachingPlay"); accept_ = button("接受 / 移除 (A)", "teachingAccept"); save_selection_ = button("同步精选", "teachingSaveSelection");
  run_ = button("开始标定与独立验证", "teachingRun");
  for (auto *b : {prev, next, play_button_, accept_, save_selection_, run_}) controls->addWidget(b);
  controls->addStretch(); rl->addLayout(controls);
  auto *split = new QSplitter(Qt::Vertical); image_ = new ImageViewport; split->addWidget(image_);
  frame_table_ = new QTableWidget; frame_table_->setObjectName("teachingFrames"); frame_table_->setColumnCount(7);
  frame_table_->setHorizontalHeaderLabels({"精选", "帧 ID", "集合", "角点", "区域 / 距离", "清晰度", "原因"});
  frame_table_->horizontalHeader()->setSectionResizeMode(QHeaderView::ResizeToContents); frame_table_->horizontalHeader()->setStretchLastSection(true);
  frame_table_->setEditTriggers(QAbstractItemView::NoEditTriggers); frame_table_->setSelectionBehavior(QAbstractItemView::SelectRows);
  frame_table_->setSelectionMode(QAbstractItemView::SingleSelection); frame_table_->setMinimumHeight(140); split->addWidget(frame_table_); split->setSizes({420, 180}); rl->addWidget(split, 1);
  frame_info_ = new QLabel("导入数据后，后台将检测图像并固定保留验证集。"); frame_info_->setWordWrap(true); rl->addWidget(frame_info_); pages_->addTab(review, "审帧与精选");
  connect(prev, &QPushButton::clicked, this, [this] { if (current_row_ > 0) frame_table_->setCurrentCell(current_row_ - 1, 1); });
  connect(next, &QPushButton::clicked, this, [this] { if (current_row_ + 1 < frames_.size()) frame_table_->setCurrentCell(current_row_ + 1, 1); });
  connect(play_button_, &QPushButton::clicked, this, [this] { if (play_.isActive()) play_.stop(); else play_.start(); play_button_->setText(play_.isActive() ? "暂停" : "播放"); });
  connect(accept_, &QPushButton::clicked, this, &TeachingWindow::toggleCurrent);
  connect(save_selection_, &QPushButton::clicked, this, [this] { saveSelection(false); });
  connect(run_, &QPushButton::clicked, this, [this] { saveSelection(true); });
  connect(frame_table_, &QTableWidget::currentCellChanged, this, [this](int row, int, int, int) { showFrame(row); });
  connect(frame_table_, &QTableWidget::itemChanged, this, [this](QTableWidgetItem *item) {
    if (item->column() != 0) return;
    const auto frame = frames_.at(item->row()).toObject();
    if (readonly_ || busy_ || !active_job_.isEmpty() || frame.value("split") != "train" || !frame.value("detected").toBool()) {
      QSignalBlocker block(frame_table_); item->setCheckState(selected_.contains(frame.value("id").toInt()) ? Qt::Checked : Qt::Unchecked); return;
    }
    const int id = frame.value("id").toInt(); if (item->checkState() == Qt::Checked) selected_.insert(id); else selected_.remove(id);
    selectionChanged();
  });
  report_panel_ = new CalibReportPanel; pages_->addTab(report_panel_, "标定结果图");
  auto *results = new QWidget; auto *res = new QVBoxLayout(results);
  score_ = new QPlainTextEdit; score_->setReadOnly(true); score_->setMinimumHeight(150); res->addWidget(score_, 1);
  auto *quiz_scroll = new QScrollArea; quiz_scroll->setWidgetResizable(true); quiz_container_ = new QWidget; quiz_layout_ = new QVBoxLayout(quiz_container_); quiz_scroll->setWidget(quiz_container_); res->addWidget(quiz_scroll, 2);
  analysis_ = new QPlainTextEdit; analysis_->setPlaceholderText("补充分析：不足之处、补采思路（供教师点评）"); analysis_->setMaximumHeight(90); res->addWidget(analysis_);
  auto *submission_buttons = new QHBoxLayout;
  answers_save_ = button("保存答案", "teachingSaveAnswers"); submit_ = button("提交实验", "teachingSubmit"); report_button_ = button("查看验收报告", "teachingReport"); retry_ = button("新建补做记录", "teachingRetry");
  for (auto *b : {answers_save_, submit_, report_button_, retry_}) submission_buttons->addWidget(b); res->addLayout(submission_buttons); pages_->addTab(results, "评分、答题与提交");
  connect(answers_save_, &QPushButton::clicked, this, [this] { saveAnswers(false); });
  connect(submit_, &QPushButton::clicked, this, [this] { saveAnswers(true); });
  connect(report_button_, &QPushButton::clicked, this, &TeachingWindow::report);
  connect(retry_, &QPushButton::clicked, this, &TeachingWindow::retry);
  layout->addWidget(workspace_, 1);
  auto *job_line = new QHBoxLayout; job_info_ = new QLabel("任务：空闲"); job_info_->setWordWrap(true); stop_ = button("停止采集并保存", "teachingStop"); cancel_ = button("取消当前任务", "teachingCancel");
  job_line->addWidget(job_info_, 1); job_line->addWidget(stop_); job_line->addWidget(cancel_); layout->addLayout(job_line);
  connect(stop_, &QPushButton::clicked, this, [this] { stopOrCancel(true); }); connect(cancel_, &QPushButton::clicked, this, [this] { stopOrCancel(false); });
  sync_info_ = new QLabel("材料尚未同步"); layout->addWidget(sync_info_); status_ = new QLabel; status_->setObjectName("teachingStatus"); status_->setWordWrap(true); layout->addWidget(status_);
}
void TeachingWindow::message(const QString &text, bool error) {
  status_->setText(text); status_->setStyleSheet(error ? "color:#e46969" : "");
}
void TeachingWindow::loginFromPlatform(const QString &baseUrl, const QString &ticket, int sessionId) {
  if (busy_ || session_id_) return;
  platform_login_ = true; busy_ = true; password_->clear(); username_edit_->clear();
  identity_->setText("正在同步平台登录…"); updateActions();
  auto fail = [this](const QString &error) {
    api_.clearToken(); busy_ = false; identity_->setText("平台登录未完成");
    message(error + " 请回到实验页面重新点击“打开标定工作台”。", true); updateActions();
  };
  QString error;
  if (sessionId <= 0 || ticket.size() < 40 || ticket.size() > 128 || !api_.setBaseUrl(baseUrl, error)) {
    fail(error.isEmpty() ? "平台登录信息无效。" : error); return;
  }
  server_->setText(baseUrl);
  api_.json("POST", "/api/v1/auth/workbench/exchange", {{"ticket", ticket}},
    [this, sessionId, fail](const QJsonValue &value, const QString &error) {
      if (closing_) return;
      if (!error.isEmpty()) { fail(error); return; }
      const auto result = value.toObject(); const auto user = result.value("user").toObject();
      if (result.value("session_id").toInt() != sessionId || user.value("role").toString() != "student" || result.value("access_token").toString().isEmpty()) {
        fail("平台返回的学生或实验不匹配。"); return;
      }
      api_.setToken(result.value("access_token").toString()); username_ = user.value("display_name").toString();
      api_.json("GET", QString("/api/v1/sessions/%1").arg(sessionId), {},
        [this, sessionId, fail](const QJsonValue &value, const QString &error) {
          if (closing_) return;
          const auto session = value.toObject();
          if (!error.isEmpty()) { fail(error); return; }
          if (session.value("id").toInt() != sessionId || session.value("experiment_code").toString() != "EXP04") {
            fail("平台返回的实验不匹配。"); return;
          }
          busy_ = false; bindSession(session); refresh();
          message("已使用平台登录身份进入当前实验，无需再次登录。");
          raise(); activateWindow();
        });
    });
}
void TeachingWindow::login() {
  if (busy_) return;
  QString error; if (!api_.setBaseUrl(server_->text(), error)) { message(error, true); return; }
  busy_ = true; updateActions();
  const QJsonObject credentials{{"username", username_edit_->text().trimmed()}, {"password", password_->text()}};
  password_->clear();
  api_.json("POST", "/api/v1/auth/login", credentials, [this](const QJsonValue &value, const QString &err) {
    if (closing_) return;
    if (!err.isEmpty()) { busy_ = false; message(err, true); updateActions(); return; }
    const auto result = value.toObject(); const auto user = result.value("user").toObject();
    if (user.value("role").toString() != "student") { busy_ = false; message("教学工作台需要学生账号；教师请在 Web 端复核。", true); updateActions(); return; }
    api_.setToken(result.value("access_token").toString()); username_ = user.value("display_name").toString();
    api_.json("POST", "/api/v1/experiments/EXP04/sessions", {}, [this](const QJsonValue &session, const QString &error) {
      if (closing_) return; busy_ = false;
      if (!error.isEmpty()) { message(error, true); updateActions(); return; }
      bindSession(session.toObject()); refresh();
    });
  });
}
void TeachingWindow::bindSession(const QJsonObject &session) {
  editing_ = false; configuration_loaded_ = false; api_.clearEditor(); editor_poll_.stop(); workspace_state_ = {};
  ++generation_; poll_.stop(); play_.stop(); active_job_ = {}; selected_.clear(); frames_ = {}; dataset_.clear(); loaded_report_.clear();
  state_ = {}; score_->clear(); session_id_ = session.value("id").toInt(); current_row_ = -1; dirty_ = false; frame_table_->setRowCount(0);
  image_->clearImage("选择数据集并完成检测后开始审帧"); report_panel_->showPlaceholder("尚无本次实验的标定结果"); renderSession(session); state_poll_.start(); if (!readonly_) takeEditor();
}
void TeachingWindow::renderSession(const QJsonObject &session) {
  session_ = session; const QString status = session.value("status").toString();
  readonly_ = status == "SUBMITTED" || status == "GRADED" || status == "REPORT_READY";
  submission_id_ = session.value("submission_id").toInt();
  identity_->setText(QString("%1 · EXP04 #%2 · %3").arg(username_).arg(session_id_).arg(readonly_ ? "已提交，只读" : statusText(status)));
  setWindowTitle(QString("Kalibr Studio · EXP04 #%1 · %2").arg(session_id_).arg(username_));
  QStringList steps;
  for (const auto &value : session.value("steps").toArray()) { const auto step = value.toObject(); QString title = step.value("step_code").toString();
    for (const auto &definition : course_.value("steps").toArray()) if (definition.toObject().value("code").toString() == title) { title = definition.toObject().value("title").toString(); break; }
    steps << title + "：" + statusText(step.value("status").toString()); }
  steps_->setText(steps.join("  →  ")); updateActions();
}
void TeachingWindow::refresh() {
  if (!session_id_ || closing_) return;
  const int id = session_id_;
  api_.json("GET", path(), {}, [this, id](const QJsonValue &value, const QString &error) {
    if (closing_ || id != session_id_) return;
    if (!error.isEmpty()) { message(error, true); return; } renderState(value.toObject());
  });
  api_.json("GET", sessionPath(), {}, [this, id](const QJsonValue &value, const QString &error) {
    if (!closing_ && id == session_id_ && error.isEmpty()) renderSession(value.toObject());
  });
}
void TeachingWindow::applyCourse(const QJsonObject &course) {
  const bool newCourse = course_ != course; course_ = course;
  duration_->setMaximum(course.value("max_capture_sec").toInt(180));
  if (!newCourse) return;
  cameras_->clear(); for (const auto &v : course.value("cameras").toArray()) { const auto c = v.toObject(); cameras_->addItem(c.value("name").toString(), c.value("id").toString()); }
  while (auto *item = quiz_layout_->takeAt(0)) { delete item->widget(); delete item; } answers_.clear();
  for (const auto &value : course.value("answers").toArray()) {
    const auto q = value.toObject(); if (q.value("kind").toString() != "choice") continue;
    auto *prompt = new QLabel(q.value("prompt").toString()); prompt->setWordWrap(true); quiz_layout_->addWidget(prompt);
    auto *answer = new QComboBox; answer->addItem("请选择…", "");
    for (const auto &o : q.value("options").toArray()) { const auto option = o.toObject(); answer->addItem(option.value("label").toString(), option.value("id").toString()); }
    answer->setObjectName("answer_" + q.value("id").toString()); answers_.insert(q.value("id").toString(), answer); quiz_layout_->addWidget(answer);
  }
  quiz_layout_->addStretch();
  const int id = session_id_;
  api_.json("GET", sessionPath() + "/answers", {}, [this, id](const QJsonValue &value, const QString &error) {
    if (closing_ || id != session_id_ || !error.isEmpty()) return;
    for (const auto &v : value.toArray()) { const auto a = v.toObject(); const auto key = a.value("question_id").toString(); const QString text = a.value("answer_text").toString();
      if (answers_.contains(key)) answers_[key]->setCurrentIndex(std::max(0, answers_[key]->findData(text)));
      else if (key == "analysis") analysis_->setPlainText(text);
    }
  });
}
void TeachingWindow::renderState(const QJsonObject &state) {
  state_ = state; applyCourse(state.value("course").toObject());
  const auto config = state.value("configuration").toObject();
  if (!config.isEmpty() && (!editing_ || !configuration_loaded_)) {
    configuration_loaded_ = true;
    model_->setCurrentText(config.value("model").toString()); const auto board = config.value("board").toObject();
    cols_->setValue(board.value("tagCols").toInt(7)); rows_->setValue(board.value("tagRows").toInt(7));
    size_->setValue(board.value("tagSize").toDouble(.08)); spacing_->setValue(board.value("tagSpacing").toDouble(.3));
  }
  if (!dirty_ && !busy_) applyWorkspace(state.value("workspace").toObject());
  QSignalBlocker block(datasets_); datasets_->clear();
  const auto list = state.value("datasets").toArray(); int active = -1;
  for (const auto &v : list) { const auto d = v.toObject(); datasets_->addItem(d.value("name").toString() + " · " + statusText(d.value("status").toString()), d);
    if (d.value("id").toString() == dataset_) active = datasets_->count() - 1; }
  if (active < 0 && !list.isEmpty() && !workspace_state_.contains("dataset_id")) {
    const QString selectedDataset = workspace_state_.value("dataset_id").toString(state.value("selection").toObject().value("dataset_id").toString());
    active = 0;
    for (int index = 0; index < list.size(); ++index) if (list.at(index).toObject().value("id").toString() == selectedDataset) { active = index; break; }
  }
  datasets_->setCurrentIndex(active);
  if (active >= 0) { datasets_->setCurrentIndex(active); const auto d = datasets_->itemData(active).toJsonObject(); useDataset(d, dataset_ != d.value("id").toString()); }
  const auto result = state.value("latest_result").toObject();
  const auto acceptance = state.value("acceptance").toObject(); const auto score = state.value("score").toObject();
  QStringList lines;
  lines << (acceptance.value("completed").toBool() ? (acceptance.value("passed").toBool() ? "验收完成：通过" : "验收完成：未通过，可提交留档") : "验收尚未完成");
  lines << QString("总分：%1 / %2").arg(score.value("total").toDouble()).arg(score.value("max_score").toDouble(100));
  for (const auto &v : score.value("items").toArray()) { const auto item = v.toObject(); lines << QString("%1：%2 / %3\n  %4").arg(item.value("name").toString()).arg(item.value("score").toDouble()).arg(item.value("max_score").toDouble()).arg(item.value("reason").toString()); }
  for (const auto &reason : acceptance.value("reasons").toArray()) lines << "• " + reason.toString();
  if (!result.isEmpty()) { const auto metrics = result.value("result").toObject().value("metrics").toObject();
    lines << QString("训练 RMS %1 px · 验证 RMS %2 px · 验证 P95 %3 px").arg(number(metrics, "training_rms"), number(metrics, "validation_rms"), number(metrics, "validation_p95"));
    if (loaded_report_ != result.value("id").toString()) loadArtifacts(result);
  } else if (!loaded_report_.isEmpty()) { loaded_report_.clear(); report_panel_->showPlaceholder("输入已变更，请重新标定和验证。"); }
  score_->setPlainText(lines.join("\n\n"));
  if (active_job_.isEmpty()) for (const auto &v : state.value("jobs").toArray()) { const auto j = v.toObject(); if (!terminal(j.value("status").toString())) { trackJob(j); break; } }
  if (!dirty_ && !busy_) sync_info_->setText("材料状态已与平台同步");
  renderSession(session_); updateActions();
}
void TeachingWindow::updateActions() {
  for (QWidget *widget : QList<QWidget *>{server_, username_edit_, password_, login_}) widget->setVisible(!platform_login_ && !session_id_);
  login_->setEnabled(!busy_ && !session_id_); server_->setEnabled(!session_id_ && !busy_); username_edit_->setEnabled(!session_id_ && !busy_); password_->setEnabled(!session_id_ && !busy_);
  workspace_->setEnabled(session_id_ > 0);
  const bool editable = editing_ && session_id_ > 0 && !readonly_ && !busy_ && active_job_.isEmpty();
  editor_button_->setEnabled(session_id_ > 0 && !readonly_ && !busy_); editor_button_->setText(editing_ ? "保存并释放编辑权（回到 Web）" : "领取编辑权");
  configuration_->setEnabled(editable); import_->setEnabled(editable); datasets_->setEnabled(editable); streams_->setEnabled(editable);
  inspect_->setEnabled(editable && !dataset_.isEmpty() && streams_->count() > 0); capture_->setEnabled(editable && cameras_->count() > 0); cameras_->setEnabled(editable); duration_->setEnabled(editable);
  const auto frame = current_row_ >= 0 && current_row_ < frames_.size() ? frames_.at(current_row_).toObject() : QJsonObject{};
  accept_->setEnabled(editable && frame.value("split") == "train" && frame.value("detected").toBool());
  save_selection_->setEnabled(editable && dirty_ && selected_.size() <= course_.value("max_train").toInt(80));
  const auto config = state_.value("configuration").toObject(); const auto board = config.value("board").toObject();
  const bool config_current = config.value("valid").toBool() && config.value("model").toString() == model_->currentText() &&
      board.value("tagCols").toInt() == cols_->value() && board.value("tagRows").toInt() == rows_->value() &&
      qAbs(board.value("tagSize").toDouble() - size_->value()) < 1e-8 && qAbs(board.value("tagSpacing").toDouble() - spacing_->value()) < 1e-8;
  run_->setEnabled(editable && config_current && selected_.size() >= course_.value("min_train").toInt(30) && selected_.size() <= course_.value("max_train").toInt(80));
  answers_save_->setEnabled(editable); quiz_container_->setEnabled(editable); analysis_->setReadOnly(!editable);
  submit_->setEnabled(editable && config_current && !dirty_ && !workspace_state_.value("needs_sync").toBool() && state_.value("selection").toObject().value("dataset_id").toString() == dataset_ && state_.value("acceptance").toObject().value("completed").toBool());
  report_button_->setEnabled(submission_id_ > 0 && !busy_); retry_->setEnabled(readonly_ && !busy_);
  stop_->setEnabled(editing_ && !active_job_.isEmpty() && active_job_.value("kind") == "CAPTURE"); cancel_->setEnabled(editing_ && !active_job_.isEmpty()); play_button_->setEnabled(!frames_.isEmpty() && active_job_.value("kind") != "CAPTURE");
  frame_table_->setEnabled(active_job_.value("kind") != "CAPTURE");
  for (QWidget *widget : QList<QWidget *>{model_, cols_, rows_, size_, spacing_}) widget->setEnabled(editable);
  const QSignalBlocker table_block(frame_table_);
  for (int row = 0; row < frame_table_->rowCount(); ++row) {
    auto *item = frame_table_->item(row, 0); if (!item || row >= frames_.size()) continue;
    const auto f = frames_.at(row).toObject();
    const bool selectable = editable && f.value("split") == "train" && f.value("detected").toBool();
    item->setFlags(Qt::ItemIsEnabled | Qt::ItemIsSelectable | (selectable ? Qt::ItemIsUserCheckable : Qt::NoItemFlags));
  }
}
void TeachingWindow::applyWorkspace(const QJsonObject &value) {
  if (value.isEmpty() || dirty_) return;
  const bool changed = workspace_state_.value("frame_ids") != value.value("frame_ids");
  workspace_state_ = value; api_.setVersion(value.value("version").toInt());
  const QString did = value.value("dataset_id").toString();
  if (did != dataset_) {
    ++generation_; dataset_ = did; frames_ = {}; selected_.clear(); current_row_ = -1;
    frame_table_->setRowCount(0); pose_->reset(); image_->clearImage("等待数据集图像");
    if (!did.isEmpty()) loadFrames();
  }
  else if (changed && !frames_.isEmpty()) setFrames(frames_);
  if (!editing_) sync_info_->setText(value.value("editor_kind").isNull() ? "只读查看，可领取编辑权" : "另一端正在编辑，本端只读");
}
void TeachingWindow::takeEditor() {
  if (!session_id_ || readonly_ || busy_) return;
  api_.json("POST", path("/editor"), {{"kind", "qt"}}, [this](const QJsonValue &value, const QString &error) {
    if (closing_) return;
    if (!error.isEmpty()) { message(error, true); updateActions(); return; }
    const auto w = value.toObject(); editing_ = true; editor_token_ = w.value("editor_token").toString(); api_.setEditor(editor_token_, w.value("version").toInt());
    applyWorkspace(w); editor_poll_.start(); message("已领取客户端编辑权，Web 端可查看；保存并释放后可接续。"); refresh(); updateActions();
    api_.json("GET", sessionPath()+"/answers", {}, [this](const QJsonValue &v, const QString &e) { if (!e.isEmpty()) return; for (const auto &a : v.toArray()) { const auto o=a.toObject(); const auto id=o.value("question_id").toString(), text=o.value("answer_text").toString(); if (answers_.contains(id)) answers_[id]->setCurrentIndex(std::max(0,answers_[id]->findData(text))); else if (id=="analysis") analysis_->setPlainText(text); } });
  });
}
void TeachingWindow::saveDraft(std::function<void(bool)> done) {
  draft_timer_.stop(); if (!editing_ || busy_) { if (done) done(false); return; }
  QJsonArray ids; QList<int> sorted = selected_.values(); std::sort(sorted.begin(), sorted.end()); for (int id : sorted) ids.append(id);
  busy_ = true; updateActions();
  api_.json("PUT", path("/workspace"), {{"dataset_id", dataset_.isEmpty()?QJsonValue::Null:QJsonValue(dataset_)}, {"frame_ids", ids}, {"step", "select"}}, [this,done](const QJsonValue &v, const QString &error) {
    busy_ = false; if (!error.isEmpty()) { message(error,true); updateActions(); if(done)done(false); return; }
    dirty_ = false; workspace_state_ = v.toObject(); sync_info_->setText(QString("草稿已同步：%1 帧，可在 Web 接续").arg(selected_.size())); updateActions(); if(done)done(true);
  });
}
void TeachingWindow::releaseEditor() {
  if (!editing_ || busy_) return;
  auto release = [this](bool ok) { if (!ok) return; api_.json("DELETE", path("/editor"), {}, [this](const QJsonValue &, const QString &error) {
    if (!error.isEmpty()) { message(error,true); return; } editing_ = false; editor_token_.clear(); api_.clearEditor(); editor_poll_.stop(); message("已释放编辑权，可回到 Web 继续"); refresh(); updateActions(); }); };
  if (dirty_) saveDraft(release); else release(true);
}
void TeachingWindow::saveConfiguration() {
  if (readonly_ || busy_) return; busy_ = true; updateActions();
  QJsonObject board{{"tagCols", cols_->value()}, {"tagRows", rows_->value()}, {"tagSize", size_->value()}, {"tagSpacing", spacing_->value()}};
  api_.json("POST", path("/configuration"), {{"model", model_->currentText()}, {"board", board}}, [this](const QJsonValue &, const QString &error) {
    if (closing_) return; busy_ = false; message(error.isEmpty() ? "配置已由平台核对。配置变化会使旧结果失效。" : error, !error.isEmpty()); updateActions(); refresh();
  });
}
void TeachingWindow::pickBag() {
  const QString dir = QFileDialog::getExistingDirectory(this, "选择包含 metadata.yaml 和 .db3 / .mcap 的 Bag 目录");
  if (dir.isEmpty()) return;
  const auto entries = QDir(dir).entryInfoList({"metadata.yaml", "*.db3", "*.mcap"}, QDir::Files | QDir::NoSymLinks, QDir::Name);
  QStringList files; for (const auto &file : entries) files << file.absoluteFilePath();
  if (files.isEmpty()) { message("目录内未找到 metadata.yaml、.db3 或 .mcap 文件。", true); return; }
  importFiles(QFileInfo(dir).fileName(), files);
}
void TeachingWindow::importFiles(const QString &name, const QStringList &files) {
  if (readonly_ || busy_ || files.isEmpty()) return;
  QJsonArray manifest; for (const auto &name : files) { const QFileInfo file(name); if (!file.isFile() || file.isSymLink()) { message("请选择可读取的普通 Bag 文件", true); return; }
    manifest.append(QJsonObject{{"name", file.fileName()}, {"size_bytes", static_cast<double>(file.size())}}); }
  upload_files_ = files; busy_ = true; updateActions(); message("创建托管数据集并上传原始数据…");
  api_.json("POST", path("/datasets"), {{"name", name}, {"files", manifest}}, [this](const QJsonValue &value, const QString &error) {
    if (closing_) return;
    if (!error.isEmpty()) { busy_ = false; message(error, true); updateActions(); return; }
    uploaded_dataset_ = value.toObject().value("id").toString(); uploadNext(0);
  });
}
void TeachingWindow::uploadNext(int index) {
  if (closing_) return;
  if (index == upload_files_.size()) {
    api_.json("POST", path("/datasets/" + uploaded_dataset_ + "/commit"), {}, [this](const QJsonValue &value, const QString &error) {
      if (closing_) return; busy_ = false;
      if (!error.isEmpty()) { message(error, true); updateActions(); return; }
      useDataset(value.toObject(), false); message("上传完成。选择图像流，执行检测以固定训练 / 验证划分。"); refresh(); updateActions();
    }); return;
  }
  api_.upload(path(QString("/datasets/%1/files/%2").arg(uploaded_dataset_).arg(index)), upload_files_.at(index), [this, index](const QJsonValue &, const QString &error) {
    if (closing_) return;
    if (!error.isEmpty()) { busy_ = false; message(error, true); updateActions(); return; } uploadNext(index + 1);
  });
}
void TeachingWindow::useDataset(const QJsonObject &dataset, bool load) {
  const QString id = dataset.value("id").toString(); const bool changed = id != dataset_;
  if (changed) { ++generation_; dataset_ = id; selected_.clear(); frames_ = {}; dirty_ = false; current_row_ = -1; frame_table_->setRowCount(0); pose_->reset(); image_->clearImage("请先检测数据集，然后审阅训练候选帧。"); }
  streams_->clear(); for (const auto &value : dataset.value("streams").toArray()) { const auto stream = value.toObject(); streams_->addItem(QString("%1 · %2 帧").arg(stream.value("name").toString()).arg(stream.value("count").toInt()), stream.value("id").toVariant()); }
  if (!dataset.value("error").toString().isEmpty()) message(dataset.value("error").toString(), true);
  const auto status = dataset.value("status").toString();
  if (load && (status == "READY" || status == "INSPECTED" || status == "SUCCEEDED")) loadFrames();
  updateActions();
}
void TeachingWindow::inspectDataset() {
  if (dataset_.isEmpty() || busy_ || readonly_) return;
  busy_ = true; updateActions();
  api_.json("POST", path("/datasets/" + dataset_ + "/inspect"), {{"stream_id", QJsonValue::fromVariant(streams_->currentData())}}, [this](const QJsonValue &value, const QString &error) {
    if (closing_) return; busy_ = false;
    if (!error.isEmpty()) { message(error, true); updateActions(); return; } trackJob(value.toObject());
  });
}
void TeachingWindow::loadFrames() {
  const QString id = dataset_; const quint64 generation = generation_;
  api_.json("GET", path("/datasets/" + id + "/frames"), {}, [this, id, generation](const QJsonValue &value, const QString &error) {
    if (closing_ || generation != generation_ || id != dataset_) return;
    if (!error.isEmpty()) { message(error, true); return; }
    setFrames(value.toObject().value("frames").toArray()); message("检测已完成。只可精选训练候选帧；验证帧由后台固定保留。");
  });
}
void TeachingWindow::setFrames(const QJsonArray &frames) {
  frames_ = frames; selected_.clear(); const auto selection = workspace_state_.isEmpty() ? state_.value("selection").toObject() : workspace_state_;
  if (selection.value("dataset_id").toString() == dataset_) for (const auto &v : selection.value("frame_ids").toArray()) selected_.insert(v.toInt());
  QSignalBlocker block(frame_table_); frame_table_->setRowCount(frames.size());
  for (int row = 0; row < frames.size(); ++row) { const auto f = frames.at(row).toObject(); const QString split = f.value("split").toString(); const bool selectable = split == "train" && f.value("detected").toBool();
    auto *check = new QTableWidgetItem; check->setFlags(Qt::ItemIsEnabled | Qt::ItemIsSelectable | (selectable ? Qt::ItemIsUserCheckable : Qt::NoItemFlags));
    check->setCheckState(selected_.contains(f.value("id").toInt()) ? Qt::Checked : Qt::Unchecked); frame_table_->setItem(row, 0, check);
    const QStringList values{QString::number(f.value("id").toInt()), split == "train" ? "训练候选" : (split == "validation" ? "验证保留（不可选）" : "排除"), QString::number(f.value("corner_count").toInt()), poseLabel(f.value("screen_zone").toString()) + " / " + poseLabel(f.value("distance").toString()), number(f, "blur"), f.value("reason").toString()};
    for (int col = 0; col < values.size(); ++col) { auto *item = new QTableWidgetItem(values.at(col)); if (!selectable) item->setForeground(QColor("#77808a")); frame_table_->setItem(row, col + 1, item); }
  }
  dirty_ = false;
  sync_info_->setText(QString("后台共 %1 帧 · 已同步精选 %2 帧").arg(frames.size()).arg(selected_.size()));
  block.unblock(); if (!frames.isEmpty()) frame_table_->setCurrentCell(0, 1); updateActions();
}
PoseInfo TeachingWindow::framePose(const QJsonObject &frame) const {
  PoseInfo pose; pose.screen_zone = frame.value("screen_zone").toString().toStdString(); pose.distance = frame.value("distance").toString().toStdString();
  if (!pose.screen_zone.empty()) pose.active_keys.push_back(pose.screen_zone); if (!pose.distance.empty()) pose.active_keys.push_back(pose.distance);
  for (const auto &tilt : frame.value("tilts").toArray()) { pose.tilts.push_back(tilt.toString().toStdString()); pose.active_keys.push_back(tilt.toString().toStdString()); }
  pose.summary = (poseLabel(frame.value("screen_zone").toString()) + " / " + poseLabel(frame.value("distance").toString())).toStdString(); return pose;
}
void TeachingWindow::showFrame(int row) {
  if (row < 0 || row >= frames_.size()) return;
  current_row_ = row; const auto frame = frames_.at(row).toObject(); const int id = frame.value("id").toInt();
  frame_info_->setText(QString("帧 ID %1 · %2 × %3 · %4 · 角点 %5 · %6").arg(id).arg(frame.value("width").toInt()).arg(frame.value("height").toInt()).arg(frame.value("split") == "train" ? "训练候选" : frame.value("split") == "validation" ? "验证保留" : "排除").arg(frame.value("corner_count").toInt()).arg(frame.value("reason").toString()));
  if (image_reply_) image_reply_->abort(); image_busy_ = true;
  const quint64 generation = generation_; image_->clearImage("正在加载原图…");
  image_reply_ = api_.bytes(path(QString("/datasets/%1/frames/%2/image").arg(dataset_).arg(id)), [this, row, generation](const QByteArray &data, const QString &error) {
    if (closing_ || generation != generation_ || current_row_ != row) return;
    image_busy_ = false; if (!error.isEmpty()) { image_->clearImage(error); return; }
    const QImage image = QImage::fromData(data); if (image.isNull()) image_->clearImage("平台返回的图像无法解码"); else image_->setImage(image);
  });
  PoseCoverageTracker tracker; tracker.reset(); for (const auto &v : frames_) if (selected_.contains(v.toObject().value("id").toInt())) tracker.update(framePose(v.toObject()), true);
  const auto current = framePose(frame); pose_->updateFromTracker(tracker, &current); updateActions();
}
void TeachingWindow::toggleCurrent() {
  if (!editing_ || readonly_ || busy_ || !active_job_.isEmpty() || current_row_ < 0) return;
  const auto frame = frames_.at(current_row_).toObject(); if (frame.value("split") != "train" || !frame.value("detected").toBool()) return;
  auto *item = frame_table_->item(current_row_, 0); item->setCheckState(item->checkState() == Qt::Checked ? Qt::Unchecked : Qt::Checked);
}
void TeachingWindow::selectionChanged() {
  if (!editing_ || readonly_ || busy_ || !active_job_.isEmpty()) return;
  draft_timer_.start(); dirty_ = true; PoseCoverageTracker tracker; tracker.reset();
  for (const auto &v : frames_) if (selected_.contains(v.toObject().value("id").toInt())) tracker.update(framePose(v.toObject()), true);
  pose_->updateFromTracker(tracker); sync_info_->setText(QString("本地精选 %1 帧（要求 %2–%3 帧）· 尚未同步；改变精选后需重新标定").arg(selected_.size()).arg(course_.value("min_train").toInt(30)).arg(course_.value("max_train").toInt(80))); updateActions();
}
void TeachingWindow::saveSelection(bool run) {
  if (busy_ || readonly_ || !editing_) return;
  saveDraft([this, run](bool ok) {
    if (!ok || !run) return;
    QJsonArray ids; QList<int> sorted = selected_.values(); std::sort(sorted.begin(), sorted.end()); for (int id : sorted) ids.append(id);
    busy_ = true; updateActions();
    api_.json("POST", path("/selection"), {{"dataset_id", dataset_}, {"frame_ids", ids}}, [this](const QJsonValue &value, const QString &error) {
      busy_ = false; if (!error.isEmpty()) { message(error, true); updateActions(); return; }
      state_["selection"] = value; workspace_state_["needs_sync"] = false; dirty_ = false; startRun();
    });
  });
}
void TeachingWindow::startRun() {
  if (busy_ || readonly_ || dirty_) return;
  busy_ = true; updateActions();
  api_.json("POST", path("/runs"), {{"dataset_id", dataset_}}, [this](const QJsonValue &value, const QString &error) {
    if (closing_) return; busy_ = false; if (!error.isEmpty()) { message(error, true); updateActions(); return; } trackJob(value.toObject());
  });
}
void TeachingWindow::trackJob(const QJsonObject &job) {
  active_job_ = job; busy_ = false;
  if (job.value("kind") == "CAPTURE") { play_.stop(); play_button_->setText("播放"); capture_elapsed_.start(); pages_->setCurrentIndex(0); }
  job_info_->setText(QString("%1 · %2 · %3").arg(kindText(job.value("kind").toString()), statusText(job.value("status").toString()), job.value("stage").toString()));
  poll_.start(); updateActions();
}
void TeachingWindow::pollJob() {
  if (active_job_.isEmpty() || polling_ || closing_) return;
  polling_ = true; const QString id = active_job_.value("id").toString();
  api_.json("GET", path("/jobs/" + id), {}, [this, id](const QJsonValue &value, const QString &error) {
    polling_ = false; if (closing_ || active_job_.value("id").toString() != id) return;
    if (!error.isEmpty()) { message(error + "；正在保留任务并等待连接恢复。", true); return; }
    const auto job = value.toObject(); active_job_ = job;
    job_info_->setText(QString("%1 · %2 · %3").arg(kindText(job.value("kind").toString()), statusText(job.value("status").toString()), job.value("stage").toString()));
    if (terminal(job.value("status").toString())) { finishJob(job); return; }
    if (job.value("kind") == "CAPTURE") {
      const auto result = job.value("result").toObject();
      job_info_->setText(job_info_->text() + QString(" · %1 秒 · %2 帧").arg(result.contains("elapsed_sec") ? static_cast<qint64>(result.value("elapsed_sec").toDouble()) : (capture_elapsed_.isValid() ? capture_elapsed_.elapsed() / 1000 : 0)).arg(result.contains("frame_count") ? QString::number(result.value("frame_count").toInt()) : "等待计数"));
      if (!image_busy_) { image_busy_ = true;
        api_.bytes(path("/jobs/" + id + "/preview"), [this, id](const QByteArray &data, const QString &error) {
          image_busy_ = false; if (closing_ || active_job_.value("id").toString() != id) return;
          if (error.isEmpty()) { const QImage image = QImage::fromData(data); if (!image.isNull()) image_->setImage(image); }
        });
      }
    }
  });
}
void TeachingWindow::finishJob(const QJsonObject &job) {
  poll_.stop(); active_job_ = {}; updateActions();
  const bool success = job.value("status") == "SUCCEEDED";
  message(success ? "任务已完成，正在同步结果。" : job.value("status").toString() + "：" + job.value("error").toString(), !success);
  if (success && job.value("kind") == "CAPTURE") {
    dataset_ = job.value("dataset_id").toString(); selected_.clear(); frames_ = {}; frame_table_->setRowCount(0);
    message("采集已保存。选择图像流并检测数据集后开始精选。");
  }
  if (success && job.value("kind") == "INSPECT") { state_["selection"] = QJsonValue::Null; selected_.clear(); dirty_ = false; dataset_ = job.value("dataset_id").toString(); loadFrames(); }
  if (success && job.value("kind") == "CALIBRATE") { loadArtifacts(job); pages_->setCurrentIndex(2); }
  refresh();
}
void TeachingWindow::capture() {
  if (busy_ || readonly_) return; busy_ = true; updateActions();
  api_.json("POST", path("/captures"), {{"camera_id", cameras_->currentData().toString()}, {"duration_sec", duration_->value()}}, [this](const QJsonValue &value, const QString &error) {
    if (closing_) return; busy_ = false;
    if (!error.isEmpty()) { message(error, true); updateActions(); return; } trackJob(value.toObject());
  });
}
void TeachingWindow::stopOrCancel(bool stop) {
  if (active_job_.isEmpty()) return;
  api_.json("POST", path("/jobs/" + active_job_.value("id").toString() + (stop ? "/stop" : "/cancel")), {}, [this, stop](const QJsonValue &, const QString &error) {
    if (closing_) return; message(error.isEmpty() ? (stop ? "正在正常停止录制并等待 metadata 落盘。" : "已请求取消任务。") : error, !error.isEmpty());
  });
}
void TeachingWindow::loadArtifacts(const QJsonObject &job) {
  const QString id = job.value("id").toString(); if (id.isEmpty() || id == loaded_report_) return;
  loaded_report_ = id;
  if (!cache_.isValid() || !QDir().mkpath(cache_.path() + "/" + id)) { message("无法创建本地报告缓存", true); return; }
  downloadArtifact(id, job.value("result").toObject().value("artifacts").toArray(), 0);
}
void TeachingWindow::downloadArtifact(const QString &job, const QJsonArray &artifacts, int index) {
  if (closing_ || job != loaded_report_) return;
  const QHash<QString, QString> names{{"camchain", "camchain.yaml"}, {"report_data", "report-data.json"}, {"solver_report", "solver-report.pdf"}, {"validation", "validation.json"}};
  if (index == artifacts.size()) {
    CalibReportData data; QString error; const QString dir = cache_.path() + "/" + job;
    if (CalibReportLoader::load(dir + "/report-data.json", data, error)) {
      const auto board = course_.value("board").toObject(); AprilGridConfig target; target.tag_cols = board.value("tagCols").toInt(7); target.tag_rows = board.value("tagRows").toInt(7); target.tag_size = board.value("tagSize").toDouble(.08); target.tag_spacing = board.value("tagSpacing").toDouble(.3);
      report_panel_->loadReport(data, target); report_panel_->setCameraSummary(dir + "/camchain.yaml");
    } else report_panel_->showPlaceholder("本次评分已保存，结果图尚不可用：\n" + error);
    return;
  }
  const auto artifact = artifacts.at(index).toObject(); const QString id = artifact.value("id").toString();
  if (!names.contains(id)) { downloadArtifact(job, artifacts, index + 1); return; }
  api_.download(path("/jobs/" + job + "/artifacts/" + id), cache_.path() + "/" + job + "/" + names.value(id), [this, job, artifacts, index](const QString &error) {
    if (closing_ || job != loaded_report_) return;
    if (!error.isEmpty()) message("报告缓存下载失败：" + error, true);
    downloadArtifact(job, artifacts, index + 1);
  });
}
void TeachingWindow::saveAnswers(bool send) {
  if (busy_ || readonly_) return;
  QJsonArray answers;
  for (auto it = answers_.cbegin(); it != answers_.cend(); ++it) {
    const QString value = it.value()->currentData().toString();
    if (value.isEmpty()) { if (send) { message("请完成全部客观题后提交实验。", true); return; } continue; }
    answers.append(QJsonObject{{"question_id", it.key()}, {"answer_text", value}});
  }
  if (!analysis_->toPlainText().trimmed().isEmpty()) answers.append(QJsonObject{{"question_id", "analysis"}, {"answer_text", analysis_->toPlainText().trimmed()}});
  if (answers.isEmpty()) { message("请先填写答案。", true); return; }
  busy_ = true; updateActions();
  api_.json("PUT", sessionPath() + "/answers", {{"answers", answers}}, [this, send](const QJsonValue &, const QString &error) {
    if (closing_) return; busy_ = false;
    if (!error.isEmpty()) { message(error, true); updateActions(); return; }
    if (send) submit(); else { message("答案已保存。分数由平台计算。"); refresh(); updateActions(); }
  });
}
void TeachingWindow::submit() {
  if (busy_ || readonly_ || dirty_) return;
  busy_ = true; updateActions();
  api_.json("POST", sessionPath() + "/submit", {}, [this](const QJsonValue &, const QString &error) {
    if (closing_) return; busy_ = false;
    message(error.isEmpty() ? "实验已提交，原始材料与成绩已冻结，可查看报告或创建补做记录。" : error, !error.isEmpty()); refresh(); updateActions();
  });
}
void TeachingWindow::report() {
  if (!submission_id_) return;
  busy_ = true; updateActions();
  api_.json("GET", QString("/api/v1/submissions/%1/report").arg(submission_id_), {}, [this](const QJsonValue &value, const QString &error) {
    if (closing_) return;
    if (!error.isEmpty()) { busy_ = false; message(error, true); updateActions(); return; }
    const auto obj = value.toObject(); const bool pdf = !obj.value("pdf_url").isNull() && !obj.value("pdf_url").toString().isEmpty();
    const QString url = obj.value(pdf ? "pdf_url" : "html_url").toString();
    if (!url.startsWith("/api/v1/reports/")) { busy_ = false; message("报告文件尚未生成", true); updateActions(); return; }
    const QString file = cache_.path() + QString("/EXP04-%1-report.%2").arg(session_id_).arg(pdf ? "pdf" : "html");
    api_.download(url, file, [this, file](const QString &err) {
      if (closing_) return; busy_ = false; updateActions();
      if (!err.isEmpty()) { message(err, true); return; }
      if (!QDesktopServices::openUrl(QUrl::fromLocalFile(file))) message("报告已下载至 " + file);
    });
  });
}
void TeachingWindow::retry() {
  if (!readonly_ || busy_) return; busy_ = true; updateActions();
  api_.json("POST", path("/retry"), {}, [this](const QJsonValue &value, const QString &error) {
    if (closing_) return; busy_ = false;
    if (!error.isEmpty()) { message(error, true); updateActions(); return; }
    course_ = {}; analysis_->clear(); bindSession(value.toObject()); refresh(); message("已建立关联的补做记录，原提交仍保留。");
  });
}
bool TeachingWindow::eventFilter(QObject *obj, QEvent *event) {
  if (!isActiveWindow() || event->type() != QEvent::KeyPress || pages_->currentIndex() != 0 || QApplication::activeModalWidget() || QApplication::activePopupWidget()) return QMainWindow::eventFilter(obj, event);
  auto *focus = QApplication::focusWidget();
  if (qobject_cast<QLineEdit *>(focus) || qobject_cast<QAbstractSpinBox *>(focus) || qobject_cast<QComboBox *>(focus)) return QMainWindow::eventFilter(obj, event);
  auto *key = static_cast<QKeyEvent *>(event); if (key->modifiers() != Qt::NoModifier) return QMainWindow::eventFilter(obj, event);
  if (key->key() == Qt::Key_A) { toggleCurrent(); return true; }
  if (key->key() == Qt::Key_Space || key->key() == Qt::Key_Right) { if (current_row_ + 1 < frames_.size()) frame_table_->setCurrentCell(current_row_ + 1, 1); return true; }
  if (key->key() == Qt::Key_Left) { if (current_row_ > 0) frame_table_->setCurrentCell(current_row_ - 1, 1); return true; }
  return QMainWindow::eventFilter(obj, event);
}
void TeachingWindow::closeEvent(QCloseEvent *event) {
  if (!closing_ && editing_ && !busy_) {
    event->ignore();
    auto finish = [this](bool ok) { if (!ok) return; api_.json("DELETE", path("/editor"), {}, [this](const QJsonValue &, const QString &) { editing_ = false; closing_ = true; close(); }); };
    if (dirty_) saveDraft(finish); else finish(true);
    return;
  }
  closing_ = true; ++generation_; poll_.stop(); play_.stop(); editor_poll_.stop(); state_poll_.stop(); draft_timer_.stop(); api_.abortAll(); api_.clearToken(); event->accept();
}
}
