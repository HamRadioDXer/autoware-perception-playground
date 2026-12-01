from PyQt5.QtCore import QThread, pyqtSignal, QProcess
from PyQt5.QtGui import QImage, QPixmap

from kalibr_teaching.detection_inspector import build_camera_and_detector, inspect_frame, run_inspection
from kalibr_teaching.job_runner import kalibr_env


class InspectionWorker(QThread):
    progress = pyqtSignal(int, int, dict)
    frame_ready = pyqtSignal(dict, object)
    finished_ok = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, bag, topic, target_yaml, session_dir, model, bag_freq, max_frames, sample_every):
        super().__init__()
        self.bag = bag
        self.topic = topic
        self.target_yaml = target_yaml
        self.session_dir = session_dir
        self.model = model
        self.bag_freq = bag_freq
        self.max_frames = max_frames
        self.sample_every = sample_every
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            summary = run_inspection(
                self.bag,
                self.topic,
                self.target_yaml,
                self.session_dir,
                model_name=self.model,
                bag_freq=self.bag_freq,
                max_frames=self.max_frames,
                sample_every=self.sample_every,
                progress_callback=self._on_progress,
                frame_callback=self._on_frame,
            )
            if not self._cancel:
                self.finished_ok.emit(summary)
        except Exception as e:
            self.failed.emit(str(e))

    def _on_progress(self, done, total, record):
        if not self._cancel:
            self.progress.emit(done, total, record)

    def _on_frame(self, record, bgr):
        if not self._cancel:
            self.frame_ready.emit(record, bgr)


class BagPlayerWorker(QThread):
    started_playback = pyqtSignal(int)
    frame_ready = pyqtSignal(dict, object)
    finished_ok = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, bag, topic, target_yaml, model, bag_freq, interval_ms, max_frames):
        super().__init__()
        self.bag = bag
        self.topic = topic
        self.target_yaml = target_yaml
        self.model = model
        self.bag_freq = bag_freq
        self.interval_ms = interval_ms
        self.max_frames = max_frames
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            _, dataset, detector = build_camera_and_detector(
                self.bag, self.topic, self.target_yaml, self.model, self.bag_freq
            )
            total = dataset.numImages()
            self.started_playback.emit(total)
            count = 0
            for idx, (timestamp, image) in enumerate(dataset.readDataset()):
                if self._cancel:
                    break
                if self.max_frames and count >= self.max_frames:
                    break
                result = inspect_frame(detector, timestamp, image)
                record = {
                    "idx": idx,
                    "timestamp": result["timestamp"],
                    "success": result["success"],
                    "corner_count": result["corner_count"],
                    "blur_var": result["blur_var"],
                    "hint": result["hint"],
                    "pose_summary": result.get("pose_summary", ""),
                    "pose_info": result.get("pose_info", {}),
                }
                self.frame_ready.emit(record, result["overlay_bgr"])
                count += 1
                self.msleep(max(1, int(self.interval_ms)))
            self.finished_ok.emit()
        except Exception as e:
            self.failed.emit(str(e))


class CalibrateProcess(QProcess):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProcessEnvironment(QProcess.systemEnvironment())
        for k, v in kalibr_env().items():
            self.setEnvironmentVariable(k, v)

    def start_cmd(self, cmd):
        self.start(cmd[0], cmd[1:])
