"""Qt panel for AprilGrid pose coverage guidance (checkerboard-style hints)."""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QProgressBar,
    QGroupBox,
)

from kalibr_teaching.pose_guidance import (
    ALL_POSE_KEYS,
    SCREEN_ZONES,
    DISTANCE_KEYS,
    TILT_KEYS,
    POSE_LABELS,
    PoseCoverageTracker,
)
from kalibr_teaching_qt.theme import ACCENT, SUCCESS, TEXT_DIM, BG_METRIC


class _PoseCell(QLabel):
    def __init__(self, text, mini=False):
        super().__init__(text)
        self._covered = False
        self._mini = mini
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(22 if mini else 28)
        self._apply_style()

    def set_covered(self, covered):
        self._covered = covered
        self._apply_style()

    def _apply_style(self):
        if self._covered:
            self.setStyleSheet(
                f"background:{SUCCESS}; color:white; border:1px solid #2e7d32; "
                f"border-radius:3px; font-size:{'9px' if self._mini else '10px'}; padding:2px;"
            )
        else:
            self.setStyleSheet(
                "background:#f5f5f5; color:#666; border:1px solid #ccc; "
                f"border-radius:3px; font-size:{'9px' if self._mini else '10px'}; padding:2px;"
            )


class PoseGuidancePanel(QWidget):
    """Shows 3x3 screen zones, distance, tilt coverage and next-pose hint."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tracker = PoseCoverageTracker()
        self._cells = {}
        self._build_ui()

    def reset(self):
        self._tracker.reset()
        self._refresh_all()

    def tracker(self):
        return self._tracker

    def update_frame(self, pose_info, success):
        self._tracker.update(pose_info or {}, success)
        self._refresh_all(pose_info if success else None)

    def apply_tracker(self, tracker):
        self._tracker = tracker
        self._refresh_all()

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        g = QGroupBox("位姿指导 Pose Guide（类似棋盘格 XY/倾斜/远近）")
        gl = QVBoxLayout(g)

        self._hint_title = QLabel("下一步建议")
        self._hint_title.setStyleSheet(f"color:{ACCENT}; font-weight:bold; font-size:12px;")
        gl.addWidget(self._hint_title)

        self._hint_action = QLabel("播放 bag 或实时检测后，这里会提示缺哪种位姿")
        self._hint_action.setWordWrap(True)
        self._hint_action.setStyleSheet(
            f"background:{BG_METRIC}; padding:8px; border-radius:4px; color:#333; font-size:12px;"
        )
        gl.addWidget(self._hint_action)

        self._current_pose = QLabel("当前帧: —")
        self._current_pose.setStyleSheet(f"color:{TEXT_DIM}; font-size:11px;")
        gl.addWidget(self._current_pose)

        grid_wrap = QGridLayout()
        grid_wrap.setSpacing(3)
        for i, key in enumerate(SCREEN_ZONES):
            cell = _PoseCell(POSE_LABELS[key].replace("画面", ""))
            self._cells[key] = cell
            grid_wrap.addWidget(cell, i // 3, i % 3)
        gl.addLayout(grid_wrap)

        dist_row = QHBoxLayout()
        for key in DISTANCE_KEYS:
            cell = _PoseCell(POSE_LABELS[key], mini=True)
            self._cells[key] = cell
            dist_row.addWidget(cell)
        gl.addLayout(dist_row)

        tilt_row = QHBoxLayout()
        for key in TILT_KEYS:
            cell = _PoseCell(POSE_LABELS[key].split("（")[0], mini=True)
            self._cells[key] = cell
            tilt_row.addWidget(cell)
        gl.addLayout(tilt_row)

        self._coverage_bar = QProgressBar()
        self._coverage_bar.setRange(0, 100)
        self._coverage_bar.setFormat("位姿覆盖 %p%")
        gl.addWidget(self._coverage_bar)

        self._coverage_label = QLabel("0/16 类位姿已采集")
        self._coverage_label.setStyleSheet(f"color:{TEXT_DIM}; font-size:11px;")
        gl.addWidget(self._coverage_label)

        lay.addWidget(g)

    def _refresh_all(self, current_pose_info=None):
        covered = self._tracker._covered
        for key, cell in self._cells.items():
            cell.set_covered(covered.get(key, 0) > 0)

        hint = self._tracker.next_hint()
        self._hint_title.setText(
            "下一步建议" if hint.get("key") else "位姿覆盖完成"
        )
        self._hint_action.setText(hint.get("action", ""))

        ratio = int(self._tracker.coverage_ratio() * 100)
        self._coverage_bar.setValue(ratio)
        n_cov = len(self._tracker.covered_keys())
        self._coverage_label.setText(
            "{0}/{1} 类位姿已采集（绿=已有，灰=缺少）".format(
                n_cov, len(ALL_POSE_KEYS)
            )
        )

        if current_pose_info and current_pose_info.get("summary"):
            self._current_pose.setText("当前帧: " + current_pose_info["summary"])
        elif current_pose_info is None and self._tracker._total_frames == 0:
            self._current_pose.setText("当前帧: —")
