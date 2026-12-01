"""
Kalibr Teaching UI — main window (fourwd_mapping_gui style).
"""

import os
import sys
import tempfile
import time

from PyQt5.QtCore import Qt, QProcess, QUrl
from PyQt5.QtGui import QPixmap, QDesktopServices, QIcon
from PyQt5.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QTabWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QTextEdit,
    QComboBox,
    QCheckBox,
    QFrame,
    QFileDialog,
    QMessageBox,
    QProgressBar,
    QListWidget,
    QListWidgetItem,
    QStatusBar,
    QSplitter,
)

from kalibr_teaching.bag_inspector import run_ros2_bag_info, list_image_topics
from kalibr_teaching.job_runner import (
    build_calibrate_cameras_cmd,
    build_calibrate_imu_camera_cmd,
    build_calibrate_rs_cmd,
    calibration_output_files,
    cmd_to_string,
)
from kalibr_teaching.result_parser import (
    format_results_summary,
    parse_camchain,
    to_ros_camera_yaml,
)
from kalibr_teaching.target_builder import (
    write_aprilgrid_yaml,
    write_imu_yaml,
    default_target_path,
)

from kalibr_teaching_qt.theme import GLOBAL_STYLE, BG_METRIC, ACCENT, SUCCESS, ERROR, TEXT_DIM
from kalibr_teaching_qt.widgets import label, primary_btn, secondary_btn, dspin, ispin
from kalibr_teaching_qt.pose_widget import PoseGuidancePanel

try:
    import yaml
except ImportError:
    yaml = None

CONTENT_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "kalibr_teaching", "content"
)
ASSETS_DIR = os.path.join(
    os.path.dirname(__file__), "..", "..", "teaching_assets"
)


def _read_md(name):
    path = os.path.join(CONTENT_DIR, name)
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    return ""


def _bgr_thumbnail(bgr, w=120, h=68):
    from kalibr_teaching.overlay_draw import numpy_bgr_to_qimage
    if bgr is None:
        return QPixmap()
    import cv2
    thumb = cv2.resize(bgr, (w, h))
    return QPixmap.fromImage(numpy_bgr_to_qimage(thumb))


def _thumb_icon(bgr, w=120, h=68):
    pix = _bgr_thumbnail(bgr).scaled(w, h)
    return QIcon(pix) if not pix.isNull() else QIcon()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Kalibr 标定教具 — Camera Calibration Teaching Kit")
        self.resize(1280, 860)
        self._session_dir = os.path.join(
            tempfile.gettempdir(), "kalibr_teaching_" + str(int(time.time()))
        )
        os.makedirs(self._session_dir, exist_ok=True)
        self._inspection_records = []
        self._inspect_worker = None
        self._player_worker = None
        self._calib_proc = None
        self._build_ui()
        self.statusBar().showMessage(f"会话目录: {self._session_dir}")

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(460)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(0, 0, 0, 0)
        self._mode_tabs = QTabWidget()
        self._mode_tabs.addTab(self._build_guide_tab(), "向导 Guide")
        self._mode_tabs.addTab(self._build_target_tab(), "标定板 Target")
        self._mode_tabs.addTab(self._build_inspect_tab(), "质检 Inspect")
        self._mode_tabs.addTab(self._build_calib_tab(), "相机标定 Calibrate")
        self._mode_tabs.addTab(self._build_imu_tab(), "相机-IMU")
        self._mode_tabs.addTab(self._build_rs_tab(), "卷帘 RS")
        sb_lay.addWidget(self._mode_tabs)
        root.addWidget(sidebar)

        right = QWidget()
        right.setObjectName("rightPanel")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(12, 10, 12, 8)

        self._metric_success = QLabel("成功率: —")
        self._metric_success.setStyleSheet(
            f"background:{BG_METRIC}; padding:8px 12px; border-radius:4px; color:{ACCENT}; font-weight:bold;"
        )
        rl.addWidget(self._metric_success)

        splitter = QSplitter(Qt.Horizontal)
        self._preview = QLabel("检测预览 / Detection Preview")
        self._preview.setAlignment(Qt.AlignCenter)
        self._preview.setMinimumSize(480, 360)
        self._preview.setStyleSheet("background:#222; color:#aaa; border:1px solid #ccc;")
        self._thumb_list = QListWidget()
        self._thumb_list.setMaximumWidth(200)
        self._thumb_list.currentRowChanged.connect(self._on_thumb_selected)
        splitter.addWidget(self._preview)
        splitter.addWidget(self._thumb_list)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        rl.addWidget(splitter, 3)

        self._meta_label = QLabel("")
        self._meta_label.setStyleSheet(f"color:{TEXT_DIM}; font-size:12px;")
        rl.addWidget(self._meta_label)

        self._result_view = QTextEdit()
        self._result_view.setReadOnly(True)
        self._result_view.setPlaceholderText("标定结果将显示在此处…")
        rl.addWidget(self._result_view, 1)

        self._log = QTextEdit()
        self._log.setReadOnly(True)
        self._log.setMaximumHeight(140)
        self._log.setPlaceholderText("日志…")
        rl.addWidget(self._log)

        root.addWidget(right, 1)

    def _log_line(self, msg):
        self._log.append(msg)
        self._log.verticalScrollBar().setValue(self._log.verticalScrollBar().maximum())

    def _build_guide_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        browser = QTextEdit()
        browser.setReadOnly(True)
        browser.setHtml(
            "<h3>标定流程</h3><ol>"
            "<li>配置标定板参数并保存 yaml</li>"
            "<li><b>数据质检</b>：播放 bag，看位姿指导面板（XY/倾斜/远近）</li>"
            "<li>相机标定：设置 bag-freq / mi-tol</li>"
            "<li>在右侧查看结果并导出 ROS yaml</li></ol>"
            + _read_md("capture_guide.md").replace("\n", "<br>")
        )
        lay.addWidget(browser)
        return w

    def _build_target_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("AprilGrid 参数")
        gl = QGridLayout(g)
        self._tag_cols = ispin(3, 20, 7)
        self._tag_rows = ispin(3, 20, 7)
        self._tag_size = dspin(0.01, 1.0, 0.08, dec=4, step=0.001)
        self._tag_spacing = dspin(0.05, 1.0, 0.3, dec=3, step=0.05)
        gl.addWidget(label("tagCols"), 0, 0)
        gl.addWidget(self._tag_cols, 0, 1)
        gl.addWidget(label("tagRows"), 1, 0)
        gl.addWidget(self._tag_rows, 1, 1)
        gl.addWidget(label("tagSize (m)"), 2, 0)
        gl.addWidget(self._tag_size, 2, 1)
        gl.addWidget(label("tagSpacing"), 3, 0)
        gl.addWidget(self._tag_spacing, 3, 1)
        lay.addWidget(g)
        self._target_path = QLineEdit(default_target_path(self._session_dir))
        lay.addWidget(self._target_path)
        btn_save_target = secondary_btn("保存标定板 yaml")
        btn_save_target.clicked.connect(self._save_target_yaml)
        lay.addWidget(btn_save_target)
        lay.addStretch()
        return w

    def _build_inspect_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("数据源 Data")
        gl = QGridLayout(g)
        self._bag_path = QLineEdit()
        btn_bag = secondary_btn("选择 bag 目录")
        btn_bag.clicked.connect(self._pick_bag)
        gl.addWidget(label("Bag"), 0, 0)
        gl.addWidget(self._bag_path, 0, 1)
        gl.addWidget(btn_bag, 0, 2)
        self._topic_combo = QComboBox()
        btn_info = secondary_btn("读取 topic")
        btn_info.clicked.connect(self._load_bag_info)
        gl.addWidget(label("Topic"), 1, 0)
        gl.addWidget(self._topic_combo, 1, 1)
        gl.addWidget(btn_info, 1, 2)
        lay.addWidget(g)

        g2 = QGroupBox("播放与扫描 Playback")
        g2l = QGridLayout(g2)
        self._play_interval = ispin(10, 3000, 200)
        self._play_interval.setSuffix(" ms")
        self._bag_freq_spin = dspin(0.0, 30.0, 0.0, dec=1, step=0.5)
        self._sample_every = ispin(1, 50, 1)
        g2l.addWidget(label("播放间隔"), 0, 0)
        g2l.addWidget(self._play_interval, 0, 1)
        g2l.addWidget(label("bag-freq (0=全帧)"), 1, 0)
        g2l.addWidget(self._bag_freq_spin, 1, 1)
        g2l.addWidget(label("抽样 every"), 2, 0)
        g2l.addWidget(self._sample_every, 2, 1)
        lay.addWidget(g2)

        self._pose_panel = PoseGuidancePanel()
        lay.addWidget(self._pose_panel)

        self._inspect_progress = QProgressBar()
        lay.addWidget(self._inspect_progress)

        btn_play = primary_btn("▶ 播放检测 Play")
        btn_play.clicked.connect(self._start_playback)
        lay.addWidget(btn_play)
        btn_stop = secondary_btn("⏹ 停止 Stop")
        btn_stop.clicked.connect(self._stop_workers)
        lay.addWidget(btn_stop)
        btn_scan = primary_btn("扫描全部并保存 Scan All")
        btn_scan.clicked.connect(self._start_full_scan)
        lay.addWidget(btn_scan)

        self._filter_combo = QComboBox()
        self._filter_combo.addItems(["全部", "仅成功", "仅失败"])
        self._filter_combo.currentIndexChanged.connect(self._apply_filter)
        lay.addWidget(self._filter_combo)
        lay.addStretch()
        return w

    def _build_calib_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("相机标定 Camera Calibration")
        gl = QGridLayout(g)
        self._topics_edit = QLineEdit("/sensing/camera/camera1/image_raw")
        self._model_combo = QComboBox()
        self._model_combo.addItems(
            ["pinhole-radtan", "pinhole-equi", "pinhole-fov", "omni-radtan", "ds-none"]
        )
        self._mi_tol = dspin(-1.0, 1.0, 0.2, dec=2, step=0.05)
        self._single_threaded = QCheckBox("单线程角点提取（大 bag 推荐）")
        self._single_threaded.setChecked(True)
        gl.addWidget(label("Topics (空格分隔)"), 0, 0)
        gl.addWidget(self._topics_edit, 0, 1)
        gl.addWidget(label("Model"), 1, 0)
        gl.addWidget(self._model_combo, 1, 1)
        gl.addWidget(label("mi-tol (-1=全用)"), 2, 0)
        gl.addWidget(self._mi_tol, 2, 1)
        gl.addWidget(self._single_threaded, 3, 0, 1, 2)
        lay.addWidget(g)
        btn_calib = primary_btn("开始标定 Run Calibration")
        btn_calib.clicked.connect(self._start_camera_calib)
        lay.addWidget(btn_calib)
        btn_open = secondary_btn("打开结果文件")
        btn_open.clicked.connect(self._open_results)
        lay.addWidget(btn_open)
        lay.addStretch()
        return w

    def _build_imu_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self._camchain_path = QLineEdit()
        self._imu_yaml_path = QLineEdit(os.path.join(self._session_dir, "imu.yaml"))
        lay.addWidget(label("camchain.yaml"))
        lay.addWidget(self._camchain_path)
        lay.addWidget(label("imu.yaml"))
        lay.addWidget(self._imu_yaml_path)
        btn_imu_tpl = secondary_btn("生成 IMU 模板")
        btn_imu_tpl.clicked.connect(self._gen_imu_yaml)
        lay.addWidget(btn_imu_tpl)
        btn_imu = primary_btn("相机-IMU 标定")
        btn_imu.clicked.connect(self._start_imu_calib)
        lay.addWidget(btn_imu)
        lay.addStretch()
        return w

    def _build_rs_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self._rs_topic = QLineEdit()
        lay.addWidget(label("Topic"))
        lay.addWidget(self._rs_topic)
        btn_rs = primary_btn("卷帘快门标定")
        btn_rs.clicked.connect(self._start_rs_calib)
        lay.addWidget(btn_rs)
        lay.addStretch()
        return w

    def _save_target_yaml(self):
        path = self._target_path.text().strip()
        write_aprilgrid_yaml(
            path,
            self._tag_cols.value(),
            self._tag_rows.value(),
            self._tag_size.value(),
            self._tag_spacing.value(),
        )
        self._log_line(f"已保存标定板: {path}")

    def _pick_bag(self):
        d = QFileDialog.getExistingDirectory(self, "选择 rosbag2 目录")
        if d:
            self._bag_path.setText(d)

    def _load_bag_info(self):
        bag = self._bag_path.text().strip()
        if not bag:
            QMessageBox.warning(self, "Bag Info", "请先选择 bag 目录")
            return
        try:
            info = run_ros2_bag_info(bag)
            topics = list_image_topics(info)
            if not topics:
                from kalibr_teaching.bag_inspector import list_all_topics
                all_topics = list_all_topics(info)
                if all_topics:
                    topics = all_topics
                    self._log_line(
                        "未找到 Image 类型 topic，已列出全部 topic: " + ", ".join(all_topics)
                    )
            self._topic_combo.clear()
            self._topic_combo.addItems(topics)
            if topics:
                self._log_line("已读取 topic: " + ", ".join(topics))
            else:
                QMessageBox.warning(
                    self,
                    "Bag Info",
                    "未在 bag 中找到 topic。\n请确认路径完整（例如 /home/wk/Downloads/rosbag2_...）",
                )
            raw = info.get("raw", "")
            if raw:
                self._log_line(raw[:800])
        except Exception as e:
            QMessageBox.warning(self, "Bag Info", str(e))

    def _bag_freq_value(self):
        v = self._bag_freq_spin.value()
        return None if v <= 0.0 else v

    def _start_playback(self):
        from kalibr_teaching_qt.workers import BagPlayerWorker
        self._stop_workers()
        self._thumb_list.clear()
        self._inspection_records = []
        try:
            self._pose_panel.reset()
        except Exception as e:
            self._log_line(f"位姿面板重置警告: {e}")
        bag = self._bag_path.text().strip()
        topic = self._topic_combo.currentText().strip()
        target = self._target_path.text().strip()
        if not bag or not topic:
            QMessageBox.warning(self, "参数", "请填写 bag 与 topic")
            return
        self._inspect_progress.setMaximum(500)
        self._inspect_progress.setValue(0)
        self._inspect_progress.setFormat("加载 bag…")
        self._player_worker = BagPlayerWorker(
            bag, topic, target, self._model_combo.currentText(),
            self._bag_freq_value(), self._play_interval.value(), 500,
        )
        self._player_worker.started_playback.connect(self._on_playback_started)
        self._player_worker.frame_ready.connect(self._on_frame)
        self._player_worker.failed.connect(self._on_playback_failed)
        self._player_worker.start()
        self._log_line("正在打开 bag 并加载图像（大 bag 可能需要数十秒）…")

    def _on_playback_started(self, total):
        self._inspect_progress.setMaximum(max(total, 1))
        self._inspect_progress.setValue(0)
        self._inspect_progress.setFormat("播放 %v / %m")
        self._log_line(f"开始播放检测，共 {total} 帧")

    def _on_playback_failed(self, err):
        self._inspect_progress.setFormat("失败")
        QMessageBox.critical(self, "播放", err)

    def _start_full_scan(self):
        from kalibr_teaching_qt.workers import InspectionWorker
        self._stop_workers()
        self._thumb_list.clear()
        self._inspection_records = []
        self._pose_panel.reset()
        bag = self._bag_path.text().strip()
        topic = self._topic_combo.currentText().strip()
        target = self._target_path.text().strip()
        if not bag or not topic:
            QMessageBox.warning(self, "参数", "请填写 bag 与 topic")
            return
        out_dir = os.path.join(self._session_dir, "inspection")
        self._inspect_worker = InspectionWorker(
            bag, topic, target, out_dir, self._model_combo.currentText(),
            self._bag_freq_value(), None, self._sample_every.value(),
        )
        self._inspect_worker.progress.connect(self._on_inspect_progress)
        self._inspect_worker.frame_ready.connect(self._on_frame)
        self._inspect_worker.finished_ok.connect(self._on_inspect_done)
        self._inspect_worker.failed.connect(lambda e: QMessageBox.critical(self, "扫描", e))
        self._inspect_progress.setValue(0)
        self._inspect_worker.start()
        self._log_line("开始全量扫描…")

    def _stop_workers(self):
        if self._inspect_worker and self._inspect_worker.isRunning():
            self._inspect_worker.cancel()
            self._inspect_worker.wait(3000)
        if self._player_worker and self._player_worker.isRunning():
            self._player_worker.cancel()
            self._player_worker.wait(3000)
        if self._calib_proc and self._calib_proc.state() != QProcess.NotRunning:
            self._calib_proc.kill()

    def _on_inspect_progress(self, done, total, record):
        self._inspect_progress.setMaximum(max(total, 1))
        self._inspect_progress.setValue(done)

    def _on_inspect_done(self, summary):
        self._inspection_records = summary.get("records", [])
        rate = summary.get("success_rate", 0) * 100
        self._metric_success.setText(
            f"成功率: {rate:.1f}%  ({summary.get('success_count')}/{summary.get('processed_frames')})"
        )
        self._log_line(
            f"扫描完成 success={summary.get('success_count')}/{summary.get('processed_frames')}"
        )
        json_path = os.path.join(self._session_dir, "inspection", "inspection_report.json")
        self._log_line(f"报告: {json_path}")

    def _on_frame(self, record, bgr):
        self._inspection_records.append(record)
        if self._filter_active(record):
            item = QListWidgetItem(
                f"{'OK' if record['success'] else 'FAIL'} #{record['idx']} c={record['corner_count']}"
            )
            item.setData(Qt.UserRole, len(self._inspection_records) - 1)
            item.setIcon(_thumb_icon(bgr))
            color = SUCCESS if record["success"] else ERROR
            item.setForeground(Qt.green if record["success"] else Qt.red)
            self._thumb_list.addItem(item)
        if bgr is not None:
            from kalibr_teaching.overlay_draw import numpy_bgr_to_qimage
            pix = QPixmap.fromImage(numpy_bgr_to_qimage(bgr))
            self._preview.setPixmap(
                pix.scaled(self._preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
        self._meta_label.setText(
            f"t={record['timestamp']:.3f}s  corners={record['corner_count']}  "
            f"blur={record['blur_var']:.1f}  {record.get('pose_summary', '')}  {record['hint']}"
        )
        self._pose_panel.update_frame(
            record.get("pose_info", {}), record.get("success", False)
        )
        ok = sum(1 for r in self._inspection_records if r["success"])
        n = len(self._inspection_records)
        if n:
            self._metric_success.setText(f"成功率: {100*ok/n:.1f}%  ({ok}/{n})")
            self._inspect_progress.setValue(n)

    def _filter_active(self, record):
        f = self._filter_combo.currentIndex()
        if f == 1:
            return record["success"]
        if f == 2:
            return not record["success"]
        return True

    def _apply_filter(self):
        self._thumb_list.clear()
        for i, record in enumerate(self._inspection_records):
            if not self._filter_active(record):
                continue
            path = record.get("image_path")
            bgr = None
            if path and os.path.isfile(path):
                import cv2
                bgr = cv2.imread(path)
            item = QListWidgetItem(
                f"{'OK' if record['success'] else 'FAIL'} #{record['idx']}"
            )
            item.setData(Qt.UserRole, i)
            if bgr is not None:
                item.setIcon(_thumb_icon(bgr))
            self._thumb_list.addItem(item)

    def _on_thumb_selected(self, row):
        if row < 0:
            return
        item = self._thumb_list.item(row)
        idx = item.data(Qt.UserRole)
        record = self._inspection_records[idx]
        path = record.get("image_path")
        if path and os.path.isfile(path):
            import cv2
            from kalibr_teaching.overlay_draw import numpy_bgr_to_qimage
            bgr = cv2.imread(path)
            if bgr is not None:
                pix = QPixmap.fromImage(numpy_bgr_to_qimage(bgr))
                self._preview.setPixmap(
                    pix.scaled(self._preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                )
        self._meta_label.setText(
            record.get("pose_summary", "") + "  " + record.get("hint", "")
        )

    def _start_camera_calib(self):
        bag = self._bag_path.text().strip()
        topics = self._topics_edit.text().split()
        models = [self._model_combo.currentText()] * len(topics)
        target = self._target_path.text().strip()
        if len(topics) != len(models):
            QMessageBox.warning(self, "参数", "topics 与 models 数量需一致")
            return
        cmd = build_calibrate_cameras_cmd(
            bag, topics, models, target,
            bag_freq=self._bag_freq_value(),
            mi_tol=self._mi_tol.value(),
            single_threaded=self._single_threaded.isChecked(),
        )
        self._run_calib_cmd(cmd)

    def _start_imu_calib(self):
        bag = self._bag_path.text().strip()
        cmd = build_calibrate_imu_camera_cmd(
            bag,
            self._camchain_path.text().strip(),
            [self._imu_yaml_path.text().strip()],
            self._target_path.text().strip(),
            bag_freq=self._bag_freq_value(),
        )
        self._run_calib_cmd(cmd)

    def _start_rs_calib(self):
        bag = self._bag_path.text().strip()
        cmd = build_calibrate_rs_cmd(
            bag,
            self._rs_topic.text().strip(),
            self._model_combo.currentText(),
            self._target_path.text().strip(),
            bag_freq=self._bag_freq_value(),
        )
        self._run_calib_cmd(cmd)

    def _run_calib_cmd(self, cmd):
        from kalibr_teaching_qt.workers import CalibrateProcess
        self._log_line("执行: " + cmd_to_string(cmd))
        if self._calib_proc and self._calib_proc.state() != QProcess.NotRunning:
            QMessageBox.warning(self, "标定", "已有标定任务在运行")
            return
        self._calib_proc = CalibrateProcess(self)
        self._calib_proc.setProcessChannelMode(QProcess.MergedChannels)
        self._calib_proc.readyReadStandardOutput.connect(self._on_calib_output)
        self._calib_proc.finished.connect(self._on_calib_finished)
        self._calib_proc.start_cmd(cmd)

    def _on_calib_output(self):
        if self._calib_proc:
            data = bytes(self._calib_proc.readAllStandardOutput()).decode("utf-8", errors="replace")
            for line in data.splitlines():
                self._log_line(line)

    def _on_calib_finished(self, code, status):
        self._log_line(f"标定进程结束 code={code}")
        self._show_calibration_results()

    def _show_calibration_results(self):
        bag = self._bag_path.text().strip()
        outs = calibration_output_files(bag)
        camchain = outs["camchain"]
        results_txt = outs["results_txt"]
        if os.path.isfile(camchain):
            self._camchain_path.setText(camchain)
            text = format_results_summary(camchain, results_txt)
            self._result_view.setPlainText(text)
            try:
                ros_yaml = to_ros_camera_yaml(parse_camchain(camchain)[0], "camera1")
                if yaml:
                    self._result_view.append("\n--- ROS camera.yaml ---\n")
                    self._result_view.append(yaml.dump(ros_yaml, default_flow_style=False))
            except Exception:
                pass
        else:
            self._result_view.setPlainText("未找到 camchain 输出，请查看日志。")

    def _open_results(self):
        bag = self._bag_path.text().strip()
        outs = calibration_output_files(bag)
        for key in ("camchain", "report", "results_txt"):
            p = outs.get(key)
            if p and os.path.isfile(p):
                QDesktopServices.openUrl(QUrl.fromLocalFile(p))

    def _gen_imu_yaml(self):
        p = self._imu_yaml_path.text().strip()
        write_imu_yaml(p)
        self._log_line(f"已生成 IMU yaml: {p}")


def main():
    from kalibr_teaching_qt.main import main as _run
    _run()


if __name__ == "__main__":
    main()
