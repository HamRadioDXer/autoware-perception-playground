#include "kalibr_teaching_cpp/widgets/SettingsDialog.hpp"

#include "kalibr_teaching_cpp/TargetDetector.hpp"

#include <QCheckBox>
#include <QComboBox>
#include <QDialogButtonBox>
#include <QDoubleSpinBox>
#include <QFileDialog>
#include <QFormLayout>
#include <QGroupBox>
#include <QHBoxLayout>
#include <QLabel>
#include <QLineEdit>
#include <QMessageBox>
#include <QPushButton>
#include <QSpinBox>
#include <QVBoxLayout>
#include <QScrollArea>
#include <QGuiApplication>
#include <QScreen>

namespace kalibr_teaching_cpp {

namespace {
class WheelFocusGuard : public QObject {
public:
  using QObject::QObject;
protected:
  bool eventFilter(QObject *object,QEvent *event) override {
    if (event->type()==QEvent::Wheel && !static_cast<QWidget *>(object)->hasFocus()) {
      event->ignore(); return true;
    }
    return QObject::eventFilter(object,event);
  }
};
}

SettingsDialog::SettingsDialog(QWidget* parent) : QDialog(parent) {
  setWindowTitle("工作台设置 · 单目相机");
  setMinimumWidth(500);
  resize(590, std::min(740, QGuiApplication::primaryScreen()->availableGeometry().height() - 60));
  buildUi();
}

void SettingsDialog::buildUi() {
  auto* outer = new QVBoxLayout(this);
  auto* scroll = new QScrollArea;
  scroll->setWidgetResizable(true);
  auto* content = new QWidget;
  auto* root = new QVBoxLayout(content);
  scroll->setWidget(content);
  outer->addWidget(scroll);

  auto* target_group = new QGroupBox("标定板与检测");
  auto* target_form = new QFormLayout(target_group);
  target_yaml_edit_ = new QLineEdit;
  auto* btn_pick_yaml = new QPushButton("浏览…");
  btn_pick_yaml->setProperty("cls", "secondary");
  connect(btn_pick_yaml, &QPushButton::clicked, this, &SettingsDialog::pickTargetYaml);
  auto* yaml_row = new QHBoxLayout;
  yaml_row->addWidget(target_yaml_edit_, 1);
  yaml_row->addWidget(btn_pick_yaml);
  target_form->addRow("标定板 yaml", yaml_row);

  tag_cols_spin_ = new QSpinBox;
  tag_cols_spin_->setRange(2, 32);
  tag_rows_spin_ = new QSpinBox;
  tag_rows_spin_->setRange(2, 32);
  tag_size_spin_ = new QDoubleSpinBox;
  tag_size_spin_->setRange(0.001, 1.0);
  tag_size_spin_->setDecimals(4);
  tag_size_spin_->setSingleStep(0.01);
  tag_size_spin_->setSuffix(" m");
  tag_spacing_spin_ = new QDoubleSpinBox;
  tag_spacing_spin_->setRange(0.01, 2.0);
  tag_spacing_spin_->setDecimals(3);
  tag_spacing_spin_->setSingleStep(0.05);
  tag_spacing_spin_->setToolTip("标签间距与 tagSize 的比值");
  target_form->addRow("标签列数  tagCols", tag_cols_spin_);
  target_form->addRow("标签行数  tagRows", tag_rows_spin_);
  target_form->addRow("标签边长  tagSize", tag_size_spin_);
  target_form->addRow("间距 / 边长  tagSpacing", tag_spacing_spin_);

  auto* btn_load_yaml = new QPushButton("从 yaml 加载");
  btn_load_yaml->setProperty("cls", "secondary");
  connect(btn_load_yaml, &QPushButton::clicked, this, &SettingsDialog::loadYamlToFields);
  auto* btn_save_yaml = new QPushButton("保存到 yaml");
  btn_save_yaml->setProperty("cls", "secondary");
  connect(btn_save_yaml, &QPushButton::clicked, this, &SettingsDialog::saveYamlFromFields);
  auto* yaml_btn_row = new QHBoxLayout;
  yaml_btn_row->addWidget(btn_load_yaml);
  yaml_btn_row->addWidget(btn_save_yaml);
  yaml_btn_row->addStretch();
  target_form->addRow(yaml_btn_row);

  auto_detect_check_ = new QCheckBox("步进/暂停时自动检测");
  target_form->addRow(auto_detect_check_);

  play_interval_spin_ = new QSpinBox;
  play_interval_spin_->setRange(10, 3000);
  play_interval_spin_->setSuffix(" ms");
  target_form->addRow("播放间隔", play_interval_spin_);

  root->addWidget(target_group);

  auto* ui_group = new QGroupBox("界面主题");
  auto* ui_form = new QFormLayout(ui_group);
  theme_combo_ = new QComboBox;
  theme_combo_->addItem("深蓝工作台（默认）", UiTheme::kWorkbench);
  theme_combo_->addItem("浅色经典", UiTheme::kLight);
  theme_combo_->addItem("深色琥珀", UiTheme::kDarkIndustrial);
  ui_form->addRow("主题", theme_combo_);
  root->addWidget(ui_group);

  auto* calib_group = new QGroupBox("标定参数");
  auto* calib_form = new QFormLayout(calib_group);
  camera_model_combo_ = new QComboBox;
  camera_model_combo_->addItems(
      {"pinhole-radtan", "pinhole-equi", "omni-radtan", "omni-equi", "eucm-none"});
  mi_tol_spin_ = new QDoubleSpinBox;
  mi_tol_spin_->setRange(-1.0, 1.0);
  mi_tol_spin_->setSingleStep(0.05);
  mi_tol_spin_->setToolTip("-1 表示使用全部已选帧");
  calib_form->addRow("相机模型", camera_model_combo_);
  calib_form->addRow("mi-tol", mi_tol_spin_);

  no_final_filtering_check_ = new QCheckBox("跳过结束时全量离群过滤 (--no-final-filtering)");
  no_final_filtering_check_->setToolTip("人工审帧后推荐开启，可缩短标定时间");
  single_threaded_check_ = new QCheckBox("单线程角点提取 (--single-threaded)");
  calib_form->addRow(no_final_filtering_check_);
  calib_form->addRow(single_threaded_check_);

  root->addWidget(calib_group);

  auto* hint = new QLabel(
      "「应用」立即生效但不写入磁盘；「保存」写入软件配置。只有「保存到 yaml」会修改标定板文件。"
      "标定使用本次参数快照。取消仅放弃尚未应用的修改。");
  hint->setObjectName("settingsHint");
  hint->setWordWrap(true);
  root->addWidget(hint);

  auto* buttons = new QDialogButtonBox;
  auto* btn_apply = buttons->addButton("应用", QDialogButtonBox::ApplyRole);
  auto* btn_save = buttons->addButton("保存", QDialogButtonBox::AcceptRole);
  auto* btn_cancel = buttons->addButton("取消", QDialogButtonBox::RejectRole);
  btn_apply->setProperty("cls", "secondary");
  btn_save->setProperty("cls", "primary");
  connect(btn_apply, &QPushButton::clicked, this, &SettingsDialog::applyRequested);
  connect(btn_save, &QPushButton::clicked, this, [this]() {
    done(2);  // custom: save
  });
  connect(btn_cancel, &QPushButton::clicked, this, &QDialog::reject);
  outer->addWidget(buttons);
  auto *wheelGuard=new WheelFocusGuard(this);
  for (auto *widget : content->findChildren<QWidget *>()) {
    if (qobject_cast<QAbstractSpinBox *>(widget) || qobject_cast<QComboBox *>(widget)) {
      widget->setFocusPolicy(Qt::StrongFocus); widget->installEventFilter(wheelGuard);
    }
  }
}

void SettingsDialog::pickTargetYaml() {
  QString path = QFileDialog::getOpenFileName(this, "选择标定板 yaml", target_yaml_edit_->text(),
                                                "YAML (*.yaml *.yml)");
  if (!path.isEmpty()) {
    target_yaml_edit_->setText(path);
    loadYamlToFields();
  }
}

void SettingsDialog::loadYamlToFields() {
  const QString path = target_yaml_edit_->text().trimmed();
  if (path.isEmpty()) {
    QMessageBox::warning(this, "标定板 yaml", "请先指定 yaml 文件路径");
    return;
  }
  std::string err;
  const AprilGridConfig cfg = loadAprilGridYaml(path.toStdString(), err);
  if (!err.empty()) {
    QMessageBox::warning(this, "标定板 yaml", QString::fromStdString(err));
    return;
  }
  tag_cols_spin_->setValue(static_cast<int>(cfg.tag_cols));
  tag_rows_spin_->setValue(static_cast<int>(cfg.tag_rows));
  tag_size_spin_->setValue(cfg.tag_size);
  tag_spacing_spin_->setValue(cfg.tag_spacing);
}

void SettingsDialog::saveYamlFromFields() {
  const QString path = target_yaml_edit_->text().trimmed();
  if (path.isEmpty()) {
    QMessageBox::warning(this, "标定板 yaml", "请先指定 yaml 文件路径");
    return;
  }
  AprilGridConfig cfg;
  cfg.tag_cols = static_cast<size_t>(tag_cols_spin_->value());
  cfg.tag_rows = static_cast<size_t>(tag_rows_spin_->value());
  cfg.tag_size = tag_size_spin_->value();
  cfg.tag_spacing = tag_spacing_spin_->value();
  std::string err;
  if (!saveAprilGridYaml(path.toStdString(), cfg, err)) {
    QMessageBox::warning(this, "标定板 yaml", QString::fromStdString(err));
    return;
  }
  QMessageBox::information(this, "标定板 yaml", "已保存到:\n" + path);
}

void SettingsDialog::setSettings(const AppSettings& settings) {
  target_yaml_edit_->setText(settings.target_yaml);
  tag_cols_spin_->setValue(settings.tag_cols);
  tag_rows_spin_->setValue(settings.tag_rows);
  tag_size_spin_->setValue(settings.tag_size);
  tag_spacing_spin_->setValue(settings.tag_spacing);
  const int model_idx = camera_model_combo_->findText(settings.camera_model);
  camera_model_combo_->setCurrentIndex(model_idx >= 0 ? model_idx : 0);
  mi_tol_spin_->setValue(settings.mi_tol);
  play_interval_spin_->setValue(settings.play_interval_ms);
  auto_detect_check_->setChecked(settings.auto_detect);
  no_final_filtering_check_->setChecked(settings.no_final_filtering);
  single_threaded_check_->setChecked(settings.single_threaded);
  const int theme_idx = theme_combo_->findData(settings.ui_theme);
  theme_combo_->setCurrentIndex(theme_idx >= 0 ? theme_idx : 0);
}

AppSettings SettingsDialog::settings() const {
  AppSettings s;
  s.target_yaml = target_yaml_edit_->text().trimmed();
  s.tag_cols = tag_cols_spin_->value();
  s.tag_rows = tag_rows_spin_->value();
  s.tag_size = tag_size_spin_->value();
  s.tag_spacing = tag_spacing_spin_->value();
  s.camera_model = camera_model_combo_->currentText();
  s.mi_tol = mi_tol_spin_->value();
  s.play_interval_ms = play_interval_spin_->value();
  s.auto_detect = auto_detect_check_->isChecked();
  s.no_final_filtering = no_final_filtering_check_->isChecked();
  s.single_threaded = single_threaded_check_->isChecked();
  s.ui_theme = theme_combo_->currentData().toString();
  if (s.ui_theme.isEmpty()) s.ui_theme = UiTheme::kLight;
  return s;
}

}  // namespace kalibr_teaching_cpp
