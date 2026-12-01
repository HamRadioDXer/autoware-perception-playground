#include "kalibr_imucam_teaching_cpp/MainWindow.hpp"

#include "kalibr_imucam_teaching_cpp/PlotWidget.hpp"

#include <QApplication>
#include <QDir>
#include <QFile>
#include <QFileDialog>
#include <QFileInfo>
#include <QFormLayout>
#include <QGridLayout>
#include <QGroupBox>
#include <QHBoxLayout>
#include <QJsonDocument>
#include <QLabel>
#include <QMessageBox>
#include <QProcessEnvironment>
#include <QPushButton>
#include <QRegularExpression>
#include <QSplitter>
#include <QTextStream>
#include <QVBoxLayout>
#include <cmath>
#include <cstdlib>

namespace kalibr_imucam_teaching_cpp {

namespace {

QString defaultTargetPath() {
  for (const char* name : {"APP_KALIBR_WORKSPACE", "KALIBR_WS"}) {
    const QString workspace = qEnvironmentVariable(name);
    const QString target = QDir(workspace).filePath("calib_config/aprilgrid.yaml");
    if (!workspace.isEmpty() && QFileInfo::exists(target))
      return target;
  }
  QDir directory(QApplication::applicationDirPath());
  for (int i = 0; i < 6; ++i) {
    const QString target = directory.filePath("calib_config/aprilgrid.yaml");
    if (QFileInfo::exists(target))
      return target;
    if (!directory.cdUp())
      break;
  }
  return {};
}

LineSeries makeLine(const QString& label, const QColor& color, const QVector<double>& t,
                    const QVector<QVector3D>& v, int axis) {
  LineSeries s;
  s.label = label;
  s.color = color;
  const int n = std::min(t.size(), v.size());
  s.points.reserve(n);
  for (int i = 0; i < n; ++i) {
    double y = axis == 0 ? v[i].x() : (axis == 1 ? v[i].y() : v[i].z());
    s.points.append(QPointF(t[i], y));
  }
  return s;
}

QVector<LineSeries> axisLines(const Vec3Series& series, const QString& prefix) {
  return {makeLine(prefix + " x", QColor(210, 60, 60), series.t, series.v, 0),
          makeLine(prefix + " y", QColor(60, 150, 70), series.t, series.v, 1),
          makeLine(prefix + " z", QColor(70, 90, 210), series.t, series.v, 2)};
}

void addPlot(QVBoxLayout* layout, PlotWidget* plot) {
  plot->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
  layout->addWidget(plot);
}

QColor jetColor(double t) {
  t = std::max(0.0, std::min(1.0, t));
  const double r = std::max(0.0, std::min(1.0, 1.5 - std::abs(4.0 * t - 3.0)));
  const double g = std::max(0.0, std::min(1.0, 1.5 - std::abs(4.0 * t - 2.0)));
  const double b = std::max(0.0, std::min(1.0, 1.5 - std::abs(4.0 * t - 1.0)));
  return QColor(static_cast<int>(r * 255), static_cast<int>(g * 255), static_cast<int>(b * 255), 170);
}

}  // namespace

MainWindow::MainWindow(QWidget* parent) : QMainWindow(parent) {
  setWindowTitle("Kalibr Camera-IMU 标定 C++ UI");
  resize(1320, 880);
  buildUi();
  setupProcess();
}

void MainWindow::buildUi() {
  auto* central = new QWidget(this);
  setCentralWidget(central);
  auto* root = new QHBoxLayout(central);

  auto* splitter = new QSplitter(Qt::Horizontal, central);
  root->addWidget(splitter);

  auto* left = new QWidget(splitter);
  left->setMinimumWidth(420);
  auto* leftLayout = new QVBoxLayout(left);

  auto* dataGroup = new QGroupBox("数据配置", left);
  auto* dataGrid = new QGridLayout(dataGroup);
  bag_edit_ = new QLineEdit;
  camchain_edit_ = new QLineEdit;
  imu_edit_ = new QLineEdit;
  target_edit_ = new QLineEdit(defaultTargetPath());

  auto addFileRow = [&](int row, const QString& label, QLineEdit* edit, const QString& title,
                        const QString& filter) {
    auto* btn = new QPushButton("浏览...");
    dataGrid->addWidget(new QLabel(label), row, 0);
    dataGrid->addWidget(edit, row, 1);
    dataGrid->addWidget(btn, row, 2);
    connect(btn, &QPushButton::clicked, this, [=]() { browseFile(edit, title, filter); });
  };
  auto* bagBtn = new QPushButton("浏览...");
  dataGrid->addWidget(new QLabel("原始 bag"), 0, 0);
  dataGrid->addWidget(bag_edit_, 0, 1);
  dataGrid->addWidget(bagBtn, 0, 2);
  connect(bagBtn, &QPushButton::clicked, this,
          [this]() { browseDirectory(bag_edit_, "选择原始 rosbag2 目录"); });
  addFileRow(1, "camchain.yaml", camchain_edit_, "选择 camchain.yaml", "YAML (*.yaml *.yml)");
  addFileRow(2, "imu.yaml", imu_edit_, "选择 imu.yaml（可多选）", "YAML (*.yaml *.yml)");
  addFileRow(3, "aprilgrid.yaml", target_edit_, "选择 aprilgrid.yaml", "YAML (*.yaml *.yml)");
  leftLayout->addWidget(dataGroup);

  auto* paramGroup = new QGroupBox("标定参数", left);
  auto* form = new QFormLayout(paramGroup);
  bag_freq_spin_ = new QDoubleSpinBox;
  bag_freq_spin_->setRange(0.0, 200.0);
  bag_freq_spin_->setDecimals(2);
  bag_freq_spin_->setSpecialValueText("不限制");
  bag_freq_spin_->setSuffix(" Hz");
  max_iter_spin_ = new QSpinBox;
  max_iter_spin_->setRange(1, 200);
  max_iter_spin_->setValue(30);
  padding_spin_ = new QDoubleSpinBox;
  padding_spin_->setRange(0.0, 1.0);
  padding_spin_->setDecimals(3);
  padding_spin_->setSingleStep(0.005);
  padding_spin_->setValue(0.030);
  padding_spin_->setSuffix(" s");
  no_time_check_ = new QCheckBox("关闭时间标定 (--no-time-calibration)");
  recompute_chain_check_ = new QCheckBox("重算相机链外参 (--recompute-camera-chain-extrinsics)");
  export_poses_check_ = new QCheckBox("导出 poses CSV (--export-poses)");
  form->addRow("bag-freq", bag_freq_spin_);
  form->addRow("max-iter", max_iter_spin_);
  form->addRow("timeoffset-padding", padding_spin_);
  form->addRow(no_time_check_);
  form->addRow(recompute_chain_check_);
  form->addRow(export_poses_check_);
  leftLayout->addWidget(paramGroup);

  auto* actions = new QHBoxLayout;
  auto* checkBtn = new QPushButton("数据检查");
  run_button_ = new QPushButton("运行 Camera-IMU 标定");
  stop_button_ = new QPushButton("停止");
  stop_button_->setEnabled(false);
  actions->addWidget(checkBtn);
  actions->addWidget(run_button_);
  actions->addWidget(stop_button_);
  leftLayout->addLayout(actions);
  connect(checkBtn, &QPushButton::clicked, this, &MainWindow::inspectData);
  connect(run_button_, &QPushButton::clicked, this, &MainWindow::startCalibration);
  connect(stop_button_, &QPushButton::clicked, this, &MainWindow::stopCalibration);

  status_label_ = new QLabel("状态: 等待配置");
  status_label_->setWordWrap(true);
  leftLayout->addWidget(status_label_);
  leftLayout->addStretch();

  tabs_ = new QTabWidget(splitter);
  check_view_ = new QTextEdit;
  check_view_->setReadOnly(true);
  log_view_ = new QTextEdit;
  log_view_->setReadOnly(true);
  result_view_ = new QTextEdit;
  result_view_->setReadOnly(true);
  report_scroll_ = new QScrollArea;
  report_scroll_->setWidgetResizable(true);
  report_host_ = new QWidget;
  auto* reportLay = new QVBoxLayout(report_host_);
  reportLay->addWidget(new QLabel("标定完成后将在此显示 Camera-IMU 自绘报告"));
  reportLay->addStretch();
  report_scroll_->setWidget(report_host_);
  tabs_->addTab(check_view_, "数据检查");
  tabs_->addTab(log_view_, "运行日志");
  tabs_->addTab(result_view_, "结果文件");
  tabs_->addTab(report_scroll_, "报告");

  splitter->addWidget(left);
  splitter->addWidget(tabs_);
  splitter->setSizes({430, 890});
}

void MainWindow::browseDirectory(QLineEdit* edit, const QString& title) {
  const QString dir = QFileDialog::getExistingDirectory(this, title, edit->text().trimmed());
  if (!dir.isEmpty()) edit->setText(dir);
}

void MainWindow::browseFile(QLineEdit* edit, const QString& title, const QString& filter) {
  if (edit == imu_edit_) {
    const QStringList files =
        QFileDialog::getOpenFileNames(this, title, edit->text().trimmed(), filter);
    if (!files.isEmpty()) edit->setText(files.join(";"));
    return;
  }
  const QString file = QFileDialog::getOpenFileName(this, title, edit->text().trimmed(), filter);
  if (!file.isEmpty()) edit->setText(file);
}

QStringList MainWindow::imuYamlFiles() const {
  QStringList files;
  for (const QString& part : imu_edit_->text().split(';', Qt::SkipEmptyParts)) {
    const QString trimmed = part.trimmed();
    if (!trimmed.isEmpty()) files.append(trimmed);
  }
  return files;
}

bool MainWindow::validateInputs(QString& error) const {
  if (bag_edit_->text().trimmed().isEmpty() || !QDir(bag_edit_->text().trimmed()).exists()) {
    error = "原始 bag 目录不存在";
    return false;
  }
  if (!QFile::exists(camchain_edit_->text().trimmed())) {
    error = "camchain.yaml 不存在";
    return false;
  }
  if (imuYamlFiles().isEmpty()) {
    error = "请至少选择一个 imu.yaml";
    return false;
  }
  for (const QString& imu : imuYamlFiles()) {
    if (!QFile::exists(imu)) {
      error = "imu.yaml 不存在: " + imu;
      return false;
    }
  }
  if (!QFile::exists(target_edit_->text().trimmed())) {
    error = "aprilgrid.yaml 不存在";
    return false;
  }
  return true;
}

void MainWindow::inspectData() {
  QString error;
  if (!validateInputs(error)) {
    QMessageBox::warning(this, "数据检查", error);
    return;
  }

  QStringList camTopics = BagInspector::readRosTopicsFromYaml(camchain_edit_->text().trimmed());
  QStringList imuTopics;
  for (const QString& imuYaml : imuYamlFiles()) {
    imuTopics.append(BagInspector::readRosTopicsFromYaml(imuYaml));
  }
  camTopics.removeDuplicates();
  imuTopics.removeDuplicates();

  QStringList requested = camTopics + imuTopics;
  requested.removeDuplicates();
  last_inspection_ = BagInspector::inspect(bag_edit_->text().trimmed(), requested);

  QString text;
  QTextStream out(&text);
  out << "Camera-IMU 数据检查\n";
  out << "====================\n\n";
  out << "Bag: " << bag_edit_->text().trimmed() << "\n";
  out << "Camchain topics:\n";
  for (const QString& t : camTopics) out << "  - " << t << "\n";
  out << "IMU topics:\n";
  for (const QString& t : imuTopics) out << "  - " << t << "\n";
  out << "\n";

  bool allFound = last_inspection_.ok && !requested.isEmpty();
  double camStart = 0.0, camEnd = 0.0, imuStart = 0.0, imuEnd = 0.0;
  bool haveCamRange = false, haveImuRange = false;

  if (!last_inspection_.ok) {
    out << "读取 bag 失败: " << last_inspection_.error << "\n";
    allFound = false;
  } else {
    out << "Requested topics:\n";
    for (const TopicStats& st : last_inspection_.requested_topics) {
      const bool isCam = camTopics.contains(st.name);
      out << (st.exists ? "  [OK] " : "  [缺失] ") << st.name;
      if (st.exists) {
        out << "  type=" << st.type << "  count=" << st.count;
        out << "  duration=" << QString::number(st.duration(), 'f', 3) << "s";
        out << "  freq~" << QString::number(st.frequency(), 'f', 2) << "Hz";
        if (isCam) {
          if (!haveCamRange) {
            camStart = st.start_sec;
            camEnd = st.end_sec;
            haveCamRange = true;
          } else {
            camStart = std::min(camStart, st.start_sec);
            camEnd = std::max(camEnd, st.end_sec);
          }
        } else {
          if (!haveImuRange) {
            imuStart = st.start_sec;
            imuEnd = st.end_sec;
            haveImuRange = true;
          } else {
            imuStart = std::min(imuStart, st.start_sec);
            imuEnd = std::max(imuEnd, st.end_sec);
          }
        }
      } else {
        allFound = false;
      }
      out << "\n";
    }
  }

  out << "\nTime overlap:\n";
  if (haveCamRange && haveImuRange) {
    const double start = std::max(camStart, imuStart);
    const double end = std::min(camEnd, imuEnd);
    const double overlap = std::max(0.0, end - start);
    out << "  camera: " << QString::number(camStart, 'f', 3) << " - "
        << QString::number(camEnd, 'f', 3) << "\n";
    out << "  imu:    " << QString::number(imuStart, 'f', 3) << " - "
        << QString::number(imuEnd, 'f', 3) << "\n";
    out << "  overlap: " << QString::number(overlap, 'f', 3) << " s\n";
    if (overlap <= 0.0) allFound = false;
  } else {
    out << "  无法计算相机/IMU 时间重叠\n";
    allFound = false;
  }

  out << "\n结论: " << (allFound ? "可运行标定" : "请先修正缺失 topic / 时间范围 / YAML") << "\n";
  check_view_->setPlainText(text);
  status_label_->setText(allFound ? "状态: 数据检查通过" : "状态: 数据检查未通过");
  tabs_->setCurrentWidget(check_view_);
}

QStringList MainWindow::prefixPathsFromEnv() const {
  QStringList out;
  const char* keys[] = {"AMENT_PREFIX_PATH", "COLCON_PREFIX_PATH"};
  for (const char* key : keys) {
    const char* value = std::getenv(key);
    if (!value) continue;
    for (const QString& part : QString::fromLocal8Bit(value).split(':', Qt::SkipEmptyParts)) {
      if (!out.contains(part)) out.append(part);
    }
  }
  return out;
}

QString MainWindow::resolveExecutable(const QString& name) const {
  for (const QString& prefix : prefixPathsFromEnv()) {
    const QString candidate = prefix + "/bin/" + name;
    if (QFileInfo::exists(candidate)) return candidate;
  }
  return name;
}

void MainWindow::setupProcess() {
  process_ = new QProcess(this);
  QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
  QDir().mkpath("/tmp/kalibr_mpl");
  env.insert("MPLBACKEND", "Agg");
  env.insert("MPLCONFIGDIR", "/tmp/kalibr_mpl");
  env.insert("QT_QPA_PLATFORM", "offscreen");
  env.remove("QT_PLUGIN_PATH");
  env.remove("QT_QPA_PLATFORM_PLUGIN_PATH");
  process_->setProcessEnvironment(env);
  process_->setProcessChannelMode(QProcess::MergedChannels);
  connect(process_, &QProcess::readyReadStandardOutput, this, &MainWindow::onProcessOutput);
  connect(process_, QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished), this,
          &MainWindow::onProcessFinished);
  connect(process_, &QProcess::errorOccurred, this, &MainWindow::onProcessError);
}

void MainWindow::startCalibration() {
  QString error;
  if (!validateInputs(error)) {
    QMessageBox::warning(this, "标定", error);
    return;
  }
  if (process_->state() != QProcess::NotRunning) {
    QMessageBox::warning(this, "标定", "标定进程正在运行");
    return;
  }

  const QString exe = resolveExecutable("kalibr_calibrate_imu_camera");
  if (!QFileInfo::exists(exe)) {
    QMessageBox::critical(this, "标定", "找不到 kalibr_calibrate_imu_camera，请先 source install/setup.bash\n" + exe);
    return;
  }

  QStringList args;
  args << "--bag" << bag_edit_->text().trimmed();
  args << "--cams" << camchain_edit_->text().trimmed();
  args << "--imu";
  for (const QString& imu : imuYamlFiles()) args << imu;
  args << "--target" << target_edit_->text().trimmed();
  args << "--dont-show-report";
  args << "--max-iter" << QString::number(max_iter_spin_->value());
  args << "--timeoffset-padding" << QString::number(padding_spin_->value(), 'f', 3);
  if (bag_freq_spin_->value() > 0.0) args << "--bag-freq" << QString::number(bag_freq_spin_->value(), 'f', 2);
  if (no_time_check_->isChecked()) args << "--no-time-calibration";
  if (recompute_chain_check_->isChecked()) args << "--recompute-camera-chain-extrinsics";
  if (export_poses_check_->isChecked()) args << "--export-poses";

  log_view_->clear();
  result_view_->clear();
  output_tail_.clear();
  appendLog("启动: " + exe + " " + args.join(" "));
  tabs_->setCurrentWidget(log_view_);
  setBusy(true);
  process_->start(exe, args);
}

void MainWindow::stopCalibration() {
  if (process_ && process_->state() != QProcess::NotRunning) {
    process_->terminate();
    if (!process_->waitForFinished(2000)) process_->kill();
  }
}

void MainWindow::setBusy(bool busy) {
  run_button_->setEnabled(!busy);
  stop_button_->setEnabled(busy);
  status_label_->setText(busy ? "状态: Camera-IMU 标定运行中" : "状态: 空闲");
}

void MainWindow::appendLog(const QString& text) {
  log_view_->append(text);
  output_tail_ += text + "\n";
  if (output_tail_.size() > 12000) output_tail_ = output_tail_.right(12000);
}

void MainWindow::onProcessOutput() {
  const QString data = QString::fromUtf8(process_->readAllStandardOutput());
  for (const QString& line : data.split('\n', Qt::SkipEmptyParts)) appendLog(line);
}

void MainWindow::onProcessFinished(int code, QProcess::ExitStatus status) {
  setBusy(false);
  appendLog(QString("标定结束: %1").arg(status == QProcess::CrashExit ? "进程崩溃" : "code=" + QString::number(code)));
  loadResults();
  if (code != 0 || status == QProcess::CrashExit) {
    QMessageBox::warning(this, "标定", "Camera-IMU 标定未成功完成。\n\n最近输出:\n" + output_tail_.right(1800));
  }
}

void MainWindow::onProcessError(QProcess::ProcessError error) {
  if (error == QProcess::FailedToStart) {
    setBusy(false);
    QMessageBox::critical(this, "标定", "无法启动标定进程:\n" + process_->errorString());
  }
}

QString MainWindow::outputBase() const {
  const QString bag = bag_edit_->text().trimmed();
  QFileInfo info(bag);
  if (!info.suffix().isEmpty()) return info.path() + "/" + info.completeBaseName();
  return bag;
}

void MainWindow::loadResults() {
  const QString base = outputBase();
  const QString camchain = base + "-camchain-imucam.yaml";
  const QString imu = base + "-imu.yaml";
  const QString txt = base + "-results-imucam.txt";
  const QString pdf = base + "-report-imucam.pdf";
  const QString json = base + "-report-imucam.json";
  const QString poses = base + "-poses-imucam-imu0.csv";

  QString text;
  QTextStream out(&text);
  out << "Camera-IMU 输出文件\n";
  out << "===================\n\n";
  const QStringList files = {camchain, imu, txt, pdf, json, poses};
  for (const QString& file : files) {
    out << (QFile::exists(file) ? "[OK] " : "[缺失] ") << file << "\n";
  }
  if (QFile::exists(txt)) {
    QFile f(txt);
    if (f.open(QIODevice::ReadOnly)) {
      out << "\nresults-imucam.txt\n";
      out << "------------------\n";
      out << QString::fromUtf8(f.readAll());
    }
  } else {
    out << "\n最近输出:\n" << output_tail_.right(4000) << "\n";
  }
  result_view_->setPlainText(text);
  tabs_->setCurrentWidget(result_view_);

  if (QFile::exists(json)) loadReport(json);
  else {
    ImucamReport empty;
    empty.summary = "未找到自绘报告 JSON: " + json + "\n如果 yaml/txt 已生成，标定结果仍可能有效。";
    renderReport(empty);
  }
}

void MainWindow::loadReport(const QString& jsonPath) {
  ImucamReport report;
  QString error;
  if (!ReportDataLoader::load(jsonPath, report, error)) {
    report.summary = "报告 JSON 解析失败: " + error;
  }
  renderReport(report);
}

void MainWindow::renderReport(const ImucamReport& report) {
  auto* old = report_scroll_->takeWidget();
  if (old) old->deleteLater();
  report_host_ = new QWidget;
  auto* layout = new QVBoxLayout(report_host_);

  auto* summary = new QTextEdit;
  summary->setReadOnly(true);
  summary->setMinimumHeight(160);
  summary->setPlainText(report.summary.isEmpty() ? "报告数据为空" : report.summary);
  layout->addWidget(summary);

  if (!report.trajectory.t.isEmpty()) {
    auto* p = new PlotWidget;
    p->setTitle("imu0: estimated trajectory position");
    p->setAxisLabels("time (s)", "position (m)");
    p->setLines(axisLines(report.trajectory, "p"));
    addPlot(layout, p);
  }

  for (const ImuReport& imu : report.imus) {
    auto* title = new QLabel(QString("IMU%1  %2").arg(imu.imu_id).arg(imu.topic));
    QFont font = title->font();
    font.setBold(true);
    title->setFont(font);
    layout->addWidget(title);

    auto* rate = new PlotWidget;
    rate->setTitle(QString("imu%1: sample interval").arg(imu.imu_id));
    rate->setAxisLabels("time (s)", "dt (ms)");
    rate->setScatter(imu.sample_dt_ms);
    addPlot(layout, rate);

    auto* gyro = new PlotWidget;
    gyro->setTitle(QString("imu%1: angular velocity measured vs predicted").arg(imu.imu_id));
    gyro->setAxisLabels("time (s)", "rad/s");
    QVector<LineSeries> gyroLines = axisLines(imu.gyro_predicted, "pred");
    QVector<LineSeries> gyroMeas = axisLines(imu.gyro_measured, "meas");
    gyroLines += gyroMeas;
    addPlot(layout, gyro);
    gyro->setLines(gyroLines);

    auto* gyroErr = new PlotWidget;
    gyroErr->setTitle(QString("imu%1: gyro residual").arg(imu.imu_id));
    gyroErr->setAxisLabels("time (s)", "rad/s");
    gyroErr->setLines(axisLines(imu.gyro_error, "err"));
    addPlot(layout, gyroErr);

    auto* gyroBias = new PlotWidget;
    gyroBias->setTitle(QString("imu%1: gyro bias").arg(imu.imu_id));
    gyroBias->setAxisLabels("time (s)", "rad/s");
    gyroBias->setLines(axisLines(imu.gyro_bias, "bias"));
    addPlot(layout, gyroBias);

    auto* accel = new PlotWidget;
    accel->setTitle(QString("imu%1: acceleration measured vs predicted").arg(imu.imu_id));
    accel->setAxisLabels("time (s)", "m/s^2");
    QVector<LineSeries> accelLines = axisLines(imu.accel_predicted, "pred");
    QVector<LineSeries> accelMeas = axisLines(imu.accel_measured, "meas");
    accelLines += accelMeas;
    accel->setLines(accelLines);
    addPlot(layout, accel);

    auto* accelErr = new PlotWidget;
    accelErr->setTitle(QString("imu%1: acceleration residual").arg(imu.imu_id));
    accelErr->setAxisLabels("time (s)", "m/s^2");
    accelErr->setLines(axisLines(imu.accel_error, "err"));
    addPlot(layout, accelErr);

    auto* accelBias = new PlotWidget;
    accelBias->setTitle(QString("imu%1: accelerometer bias").arg(imu.imu_id));
    accelBias->setAxisLabels("time (s)", "m/s^2");
    accelBias->setLines(axisLines(imu.accel_bias, "bias"));
    addPlot(layout, accelBias);
  }

  for (const CameraReport& cam : report.cameras) {
    QVector<QColor> colors;
    int maxIdx = 1;
    for (int idx : cam.view_index) maxIdx = std::max(maxIdx, idx);
    for (int idx : cam.view_index) colors.append(jetColor(static_cast<double>(idx) / maxIdx));
    auto* reproj = new PlotWidget;
    reproj->setTitle(QString("cam%1: reprojection errors").arg(cam.cam_id));
    reproj->setAxisLabels("error x (px)", "error y (px)");
    reproj->setEqualAspect(true);
    reproj->setScatter(cam.reprojection_errors, colors);
    addPlot(layout, reproj);
  }

  layout->addStretch();
  report_scroll_->setWidget(report_host_);
}

}  // namespace kalibr_imucam_teaching_cpp
