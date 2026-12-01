#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FAST-Calib2 GUI — PyQt5 visualization tool for LiDAR-camera extrinsic calibration.

Features:
  - Parameter configuration with Load/Save YAML and Camera YAML import
  - Interactive LiDAR ROI selection via Open3D (reads rosbag2 bags)
  - Single-scene and multi-scene calibration execution via ros2 run
  - Detected image viewer, point-cloud-onto-image overlay, 3D cloud viewer
  - Calibration results in 4×4 matrix, Euler angles, quaternion, and 4 ROS formats

Usage:
  python3 fast_calib_gui.py [/path/to/qr_params.yaml]
"""

import os
import re
import shlex
import struct
import subprocess
import tempfile
import sys
from datetime import datetime
from html import escape as html_escape
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# PyQt5 must be imported before cv2. opencv-python sets QT_QPA_PLATFORM_PLUGIN_PATH
# to its own (incompatible) Qt plugins on import, which breaks PyQt5's xcb plugin.
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QSize, QSettings, QTimer, QPoint, QRectF, QPointF
from PyQt5.QtGui import QPixmap, QImage, QFont, QColor, QPalette, QPainter, QPen, QPolygon, QIcon
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QFormLayout, QGroupBox, QLabel, QPushButton,
    QDoubleSpinBox, QLineEdit, QCheckBox, QTabWidget, QScrollArea,
    QSpinBox,
    QPlainTextEdit, QSplitter, QFileDialog, QTableWidget,
    QTableWidgetItem, QProgressBar, QSizePolicy, QMessageBox,
    QAction, QActionGroup, QFrame, QComboBox, QRadioButton, QButtonGroup,
    QDialog, QDial, QToolButton, QHeaderView, QAbstractItemView,
)

import numpy as np
import yaml
import cv2
from ui_theme import (
    THEMES, THEME_KEYS, apply_app_theme, theme_color, set_state, icon,
    CommitSpinBox, PathEdit, CollapsibleSection, ResponsiveFields, PreviewLabel, InstrumentDial,
)


def _fix_qt_plugin_path_after_cv2():
    """Restore PyQt5 platform plugins after opencv-python hijacks the path."""
    cv2_path = os.environ.get("QT_QPA_PLATFORM_PLUGIN_PATH", "")
    if "cv2" in cv2_path.replace("\\", "/"):
        os.environ.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)

    # Prefer PyQt5-bundled plugins; fall back to system Qt plugin path from QLibraryInfo.
    plugin_candidates = []
    try:
        import PyQt5
        plugin_candidates.append(
            os.path.join(os.path.dirname(PyQt5.__file__), "Qt5", "plugins")
        )
    except ImportError:
        pass
    try:
        from PyQt5.QtCore import QLibraryInfo
        plugin_candidates.append(QLibraryInfo.location(QLibraryInfo.PluginsPath))
    except Exception:
        pass

    for plugins_dir in plugin_candidates:
        if plugins_dir and os.path.isdir(plugins_dir):
            os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = plugins_dir
            break


_fix_qt_plugin_path_after_cv2()

# ── optional dependencies (graceful fallback) ─────────────────────────────────
try:
    import open3d as o3d
    HAS_OPEN3D = True
except ImportError:
    HAS_OPEN3D = False

try:
    from scipy.spatial.transform import Rotation
    HAS_SCIPY = True
except ImportError:
    HAS_SCIPY = False

try:
    import rosbag2_py
    from rclpy.serialization import deserialize_message
    from rosidl_runtime_py.utilities import get_message
    HAS_ROSBAG2 = True
except ImportError:
    HAS_ROSBAG2 = False

# ── default parameter values ──────────────────────────────────────────────────
PARAM_DEFAULTS: Dict = {
    # camera intrinsics
    'fx': 1215.318, 'fy': 1214.730, 'cx': 1047.866, 'cy': 745.068,
    'k1': -0.336,   'k2': 0.110,    'p1': 0.000157, 'p2': 0.000545,
    # target geometry
    'marker_size': 0.20,
    'delta_width_qr_center':  0.55,  'delta_height_qr_center':  0.35,
    'delta_width_circles':    0.50,  'delta_height_circles':    0.40,
    'circle_radius':          0.12,  'annulus_half_width':      0.025,
    'board_width':            1.40,  'board_height':            1.00,
    'board_roi_margin':       0.08,  'board_roi_depth':         0.12,
    'auto_roi_voxel_leaf':    0.01,  'annulus_voxel_leaf':      0.005,
    'min_detected_markers':   3,
    # ROI
    'x_min': 2.6,  'x_max': 3.0,
    'y_min': -1.0, 'y_max': 0.8,
    'z_min': -0.3, 'z_max': 1.1,
    'use_auto_lidar_roi': True,
    'lidar_camera_yaw_deg': 0.0,
    'keep_alive': False,
    'lidar_topic': '/livox/lidar',
    # paths
    'bag_path': '', 'image_path': '', 'output_path': '',
}

# Calibration-board (target) parameter keys — restored from target_factory_defaults.yaml
TARGET_PARAM_KEYS = [
    'marker_size',
    'delta_width_qr_center', 'delta_height_qr_center',
    'delta_width_circles', 'delta_height_circles',
    'circle_radius', 'annulus_half_width',
    'board_width', 'board_height',
    'board_roi_margin', 'board_roi_depth',
    'auto_roi_voxel_leaf', 'annulus_voxel_leaf',
]

TARGET_PARAM_SPECS = [
    ('marker_size',            '标记尺寸 (Marker m)'),
    ('delta_width_qr_center',  'QR横向半距 (Delta W QR m)'),
    ('delta_height_qr_center', 'QR纵向半距 (Delta H QR m)'),
    ('delta_width_circles',    '圆环横向间距 (Delta W circ m)'),
    ('delta_height_circles',   '圆环纵向间距 (Delta H circ m)'),
    ('circle_radius',          '圆环半径 (Radius m)'),
    ('annulus_half_width',     '环带半宽 (Ann half-w)'),
    ('board_width',            '标定板宽 (Board W m)'),
    ('board_height',           '标定板高 (Board H m)'),
    ('board_roi_margin',       '板ROI边距 (ROI margin)'),
    ('board_roi_depth',        '板ROI深度 (ROI depth)'),
    ('auto_roi_voxel_leaf',    '自动ROI体素 (Auto voxel)'),
    ('annulus_voxel_leaf',     '环带体素 (Ann voxel)'),
]

SCRIPT_PATH = Path(__file__).resolve()
SOURCE_PACKAGE_ROOT = SCRIPT_PATH.parent.parent
INSTALL_PREFIX_CANDIDATE = SCRIPT_PATH.parents[2]
INSTALLED_SHARE_CANDIDATE = INSTALL_PREFIX_CANDIDATE / "share" / "fast_calib"
if (SOURCE_PACKAGE_ROOT / "package.xml").is_file():
    PACKAGE_ROOT: Optional[Path] = SOURCE_PACKAGE_ROOT
    PACKAGE_PREFIX: Optional[Path] = None
    PACKAGE_SHARE = SOURCE_PACKAGE_ROOT
elif (INSTALLED_SHARE_CANDIDATE / "package.xml").is_file():
    PACKAGE_ROOT = None
    PACKAGE_PREFIX = INSTALL_PREFIX_CANDIDATE
    PACKAGE_SHARE = INSTALLED_SHARE_CANDIDATE
else:
    PACKAGE_ROOT = None
    PACKAGE_PREFIX = None
    PACKAGE_SHARE = SOURCE_PACKAGE_ROOT

TARGET_FACTORY_YAML = PACKAGE_SHARE / "config" / "target_factory_defaults.yaml"
COMMERCIAL_PROFILE_YAML = PACKAGE_SHARE / "config" / "commercial_profiles.yaml"
FIND_PKG_TOKEN = "$(find fast_calib)"

QUALITY_DEFAULTS = {
    "rmse_pass_m": 0.030,
    "rmse_warn_m": 0.060,
    "geometry_rmse_pass_mm": 20.0,
    "geometry_rmse_warn_mm": 40.0,
    "geometry_max_error_pass_mm": 30.0,
    "geometry_max_error_warn_mm": 60.0,
    "required_center_count": 4,
}

REPORT_DEFAULTS = {
    "output_dir_name": "calibration_report",
    "machine_yaml": "report.yaml",
    "human_html": "report.html",
    "overlay_image": "overlay.png",
}

class FastCalibLocator:
    """Auto-detect fast_calib workspace install dir and executables."""

    def __init__(self):
        self.package_root = PACKAGE_ROOT
        self.package_prefix = PACKAGE_PREFIX
        self.install_dir = self._find_workspace_install()
        self.setup_bash = (
            self.install_dir / "setup.bash" if self.install_dir else None
        )
        self.share_dir = self._find_share_dir()

    def _search_roots(self) -> List[Path]:
        roots: List[Path] = []
        if self.package_root:
            roots.append(self.package_root)
        cwd = Path.cwd()
        if cwd not in roots:
            roots.append(cwd)
        if self.package_prefix and self.package_prefix not in roots:
            roots.append(self.package_prefix)
        return roots

    def _find_workspace_install(self) -> Optional[Path]:
        seen: set = set()
        for root in self._search_roots():
            for parent in [root] + list(root.parents):
                if parent in seen:
                    continue
                seen.add(parent)
                install = parent / "install"
                if (install / "setup.bash").is_file():
                    return install
        return None

    def _find_share_dir(self) -> Optional[Path]:
        if self.package_prefix:
            share = self.package_prefix / "share" / "fast_calib"
            if share.is_dir():
                return share
        if self.install_dir:
            share = self.install_dir / "fast_calib" / "share" / "fast_calib"
            if share.is_dir():
                return share
        if self.package_root:
            return self.package_root
        return None

    def find_executable(self, name: str) -> Optional[Path]:
        candidates: List[Path] = []
        if self.package_prefix:
            candidates.append(self.package_prefix / "lib" / "fast_calib" / name)
        if self.install_dir:
            candidates.append(
                self.install_dir / "fast_calib" / "lib" / "fast_calib" / name
            )
        if self.package_root:
            candidates.extend([
                self.package_root / "install" / "fast_calib" / "lib" / "fast_calib" / name,
                self.package_root / "build" / "fast_calib" / name,
            ])
        for path in candidates:
            if path.is_file():
                return path.resolve()
        return None

    def resolve_params_paths(self, params: Dict) -> Dict:
        share = str(self.share_dir or self.package_root or "")
        out = dict(params)
        for key in ("bag_path", "image_path", "output_path"):
            val = out.get(key, "")
            if isinstance(val, str):
                out[key] = re.sub(r"\$\(find\s+fast_calib\)", share, val)
        return out

    def build_run_command(self, exe_name: str, params_file: str) -> Tuple[List[str], str]:
        """Return (Popen argv, log header describing how the binary was resolved)."""
        params_q = shlex.quote(params_file)

        direct = self.find_executable(exe_name)
        if direct and self.setup_bash and self.setup_bash.is_file():
            setup_q = shlex.quote(str(self.setup_bash))
            exe_q = shlex.quote(str(direct))
            shell = (
                f"source {setup_q} && exec {exe_q} --ros-args --params-file {params_q}"
            )
            ws = self.install_dir.parent if self.install_dir else direct.parent
            return ["bash", "-lc", shell], (
                f"[GUI] Workspace: {ws}\n[GUI] Executable: {direct}"
            )

        if self.setup_bash and self.setup_bash.is_file():
            setup_q = shlex.quote(str(self.setup_bash))
            shell = (
                f"source {setup_q} && ros2 run fast_calib {exe_name} "
                f"--ros-args --params-file {params_q}"
            )
            ws = self.install_dir.parent if self.install_dir else "?"
            return ["bash", "-lc", shell], (
                f"[GUI] Workspace: {ws} (ros2 run fast_calib {exe_name})"
            )

        # Current shell already sourced ROS2 workspace
        try:
            result = subprocess.run(
                ["ros2", "pkg", "prefix", "fast_calib"],
                capture_output=True,
                text=True,
                timeout=8,
            )
            if result.returncode == 0 and result.stdout.strip():
                prefix = Path(result.stdout.strip())
                exe = prefix / "lib" / "fast_calib" / exe_name
                if exe.is_file():
                    exe_q = shlex.quote(str(exe))
                    shell = f"exec {exe_q} --ros-args --params-file {params_q}"
                    return ["bash", "-lc", shell], (
                        f"[GUI] ROS2 prefix: {prefix}\n[GUI] Executable: {exe}"
                    )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

        if direct:
            return (
                [str(direct), "--ros-args", "--params-file", params_file],
                f"[GUI] Executable: {direct}",
            )

        raise FileNotFoundError(
            "找不到 fast_calib 包或可执行文件。\n"
            "请在工作空间执行: colcon build --packages-select fast_calib\n"
            "或先 source install/setup.bash 再启动 GUI。"
        )

    def status_summary(self) -> str:
        if self.package_prefix:
            return f"已识别安装目录: {self.package_prefix}"
        if self.install_dir:
            exe = self.find_executable("fast_calib")
            if exe:
                return f"已识别工作空间: {self.install_dir.parent}"
            return f"已找到 install，但未找到 fast_calib 可执行文件 — 请先 colcon build"
        if self.package_root:
            return "未找到 install/setup.bash — 将在已 source 的 ROS2 环境中查找 fast_calib"
        return "未识别 fast_calib 源码包路径"


LOCATOR = FastCalibLocator()

# ── pure helper functions ─────────────────────────────────────────────────────

def cv2_to_qpixmap(img_bgr: np.ndarray) -> QPixmap:
    """Convert an OpenCV BGR image to QPixmap."""
    rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    return QPixmap.fromImage(QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888))


def read_image_bgr(path: str) -> Optional[np.ndarray]:
    """Read a complete image snapshot, including non-ASCII paths."""
    try:
        raw = np.fromfile(path, dtype=np.uint8)
        if raw.size == 0:
            return None
        if raw.size >= 8 and raw[:8].tobytes() == b'\x89PNG\r\n\x1a\n':
            png_end = b'\x00\x00\x00\x00IEND\xaeB`\x82'
            if raw.size < len(png_end) or raw[-len(png_end):].tobytes() != png_end:
                return None
        return cv2.imdecode(raw, cv2.IMREAD_COLOR)
    except Exception:
        return None


def depth_colormap(depths: np.ndarray) -> np.ndarray:
    """Map depth values to BGR uint8 colors (near=warm red, far=cool blue)."""
    d_min, d_max = depths.min(), depths.max()
    t = (depths - d_min) / (d_max - d_min + 1e-9)
    t = np.clip(t, 0.0, 1.0)
    r = np.clip(1.5 - np.abs(4 * t - 3), 0, 1)
    g = np.clip(1.5 - np.abs(4 * t - 2), 0, 1)
    b = np.clip(1.5 - np.abs(4 * t - 1), 0, 1)
    return (np.stack([b, g, r], axis=1) * 255).astype(np.uint8)


POINTFIELD_STRUCT_FORMATS = {
    1: "b",   # INT8
    2: "B",   # UINT8
    3: "h",   # INT16
    4: "H",   # UINT16
    5: "i",   # INT32
    6: "I",   # UINT32
    7: "f",   # FLOAT32
    8: "d",   # FLOAT64
}


def resolve_ros_msg_class(msg_type_str: str):
    try:
        return get_message(msg_type_str)
    except ModuleNotFoundError as exc:
        if 'CustomMsg' in msg_type_str and 'livox_ros_driver' in msg_type_str:
            try:
                return get_message('livox_ros_driver2/msg/CustomMsg')
            except Exception as fallback_exc:
                raise RuntimeError(
                    "bag 使用 Livox CustomMsg，但当前 Python 环境缺少对应消息包。\n"
                    f"原始类型: {msg_type_str}\n"
                    "请确认已安装并 source livox_ros_driver2，或将 bag 转成 sensor_msgs/msg/PointCloud2。\n"
                    f"底层错误: {fallback_exc}"
                ) from fallback_exc
        raise RuntimeError(
            f"无法加载消息类型 {msg_type_str}。\n"
            "请确认已 source 录包时使用的 ROS2 消息包，或将数据转换为 PointCloud2。\n"
            f"底层错误: {exc}"
        ) from exc


def _read_point_field(raw: bytes, base: int, field, endian: str) -> Optional[float]:
    fmt = POINTFIELD_STRUCT_FORMATS.get(int(field.datatype))
    if fmt is None:
        return None
    try:
        return float(struct.unpack_from(endian + fmt, raw, base + int(field.offset))[0])
    except (struct.error, ValueError):
        return None


def read_bag_point_cloud_sample(
    bag_path: str,
    topic: str,
    max_points: int = 130000,
) -> Tuple[np.ndarray, Optional[np.ndarray], Dict]:
    """Read a bounded raw LiDAR point sample from Livox CustomMsg or PointCloud2."""
    if not HAS_ROSBAG2:
        raise RuntimeError("rosbag2_py 不可用，请先 source ROS2 工作空间。")
    if not bag_path or not os.path.exists(bag_path):
        raise RuntimeError("bag 路径不存在。")
    if not topic:
        raise RuntimeError("LiDAR topic 为空。")

    storage_opts = rosbag2_py.StorageOptions(uri=bag_path, storage_id='')
    conv_opts = rosbag2_py.ConverterOptions(
        input_serialization_format='cdr',
        output_serialization_format='cdr',
    )
    reader = rosbag2_py.SequentialReader()
    reader.open(storage_opts, conv_opts)

    type_map = {info.name: info.type for info in reader.get_all_topics_and_types()}
    msg_type_str = type_map.get(topic, '')
    if not msg_type_str:
        raise RuntimeError(f"未找到 topic: {topic}")

    is_livox = 'CustomMsg' in msg_type_str
    MsgCls = resolve_ros_msg_class(msg_type_str)
    read_limit = max(1000, int(max_points))
    raw_limit = min(max(read_limit * 3, read_limit), 600000)
    all_xyz: List[List[float]] = []
    all_i: List[float] = []
    msg_count = 0
    skipped = 0

    while reader.has_next() and len(all_xyz) < raw_limit:
        msg_topic, data, _ = reader.read_next()
        if msg_topic != topic:
            continue
        msg_count += 1
        msg = deserialize_message(data, MsgCls)
        if is_livox:
            for pt in msg.points:
                x, y, z = float(pt.x), float(pt.y), float(pt.z)
                if not np.isfinite([x, y, z]).all():
                    skipped += 1
                    continue
                all_xyz.append([x, y, z])
                all_i.append(float(getattr(pt, 'reflectivity', 0.0)))
                if len(all_xyz) >= raw_limit:
                    break
        else:
            fields = {f.name: f for f in msg.fields}
            if not all(k in fields for k in ('x', 'y', 'z')):
                raise RuntimeError("PointCloud2 缺少 x/y/z 字段。")
            intensity_field = fields.get('intensity') or fields.get('reflectivity')
            endian = '>' if getattr(msg, 'is_bigendian', False) else '<'
            raw = bytes(msg.data)
            step = int(msg.point_step)
            n = int(msg.width) * int(msg.height)
            for idx in range(n):
                base = idx * step
                x = _read_point_field(raw, base, fields['x'], endian)
                y = _read_point_field(raw, base, fields['y'], endian)
                z = _read_point_field(raw, base, fields['z'], endian)
                if x is None or y is None or z is None or not np.isfinite([x, y, z]).all():
                    skipped += 1
                    continue
                inten = 0.0
                if intensity_field is not None:
                    val = _read_point_field(raw, base, intensity_field, endian)
                    inten = float(val) if val is not None else 0.0
                all_xyz.append([x, y, z])
                all_i.append(inten)
                if len(all_xyz) >= raw_limit:
                    break

    if not all_xyz:
        raise RuntimeError("没有从 bag 中读取到有效点云。")

    points = np.asarray(all_xyz, dtype=np.float32)
    intensities = np.asarray(all_i, dtype=np.float32) if all_i else None
    sampled = len(points)
    if len(points) > read_limit:
        indices = np.linspace(0, len(points) - 1, read_limit).astype(np.int64)
        points = points[indices]
        intensities = intensities[indices] if intensities is not None else None
        sampled = len(points)
    info = {
        "topic": topic,
        "message_type": msg_type_str,
        "messages_read": msg_count,
        "raw_points_read": len(all_xyz),
        "sampled_points": sampled,
        "skipped_points": skipped,
        "truncated": len(all_xyz) >= raw_limit,
    }
    return points, intensities, info


def import_camera_yaml(path: str) -> Optional[Dict[str, float]]:
    """
    Parse camera intrinsics from a YAML file.
    Supports:
      - qr_params style: direct keys fx/fy/cx/cy/k1/k2/p1/p2
      - ROS camera_info style: camera_matrix.data + distortion_coefficients.data
    """
    with open(path) as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        return None
    # Format 1: direct keys
    if 'fx' in data:
        keys = ['fx', 'fy', 'cx', 'cy', 'k1', 'k2', 'p1', 'p2']
        result = {k: float(data[k]) for k in keys if k in data}
        return result if 'fx' in result and 'fy' in result else None
    # Format 2: ROS camera_info
    if 'camera_matrix' in data:
        K = data['camera_matrix']['data']          # 9-element row-major
        D = data.get('distortion_coefficients', {}).get('data', [0] * 5)
        return {
            'fx': float(K[0]), 'fy': float(K[4]),
            'cx': float(K[2]), 'cy': float(K[5]),
            'k1': float(D[0]) if len(D) > 0 else 0.0,
            'k2': float(D[1]) if len(D) > 1 else 0.0,
            'p1': float(D[2]) if len(D) > 2 else 0.0,
            'p2': float(D[3]) if len(D) > 3 else 0.0,
        }
    return None


def load_target_factory_defaults(path: Optional[Path] = None) -> Dict[str, float]:
    """Load calibration-board factory defaults from YAML."""
    yaml_path = path or TARGET_FACTORY_YAML
    if not yaml_path.is_file():
        return {k: float(PARAM_DEFAULTS[k]) for k in TARGET_PARAM_KEYS}
    with open(yaml_path) as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        return {k: float(PARAM_DEFAULTS[k]) for k in TARGET_PARAM_KEYS}
    out: Dict[str, float] = {}
    for key in TARGET_PARAM_KEYS:
        if key in data:
            out[key] = float(data[key])
    return out


def unwrap_ros2_params(data: Dict) -> Dict:
    """Flatten ROS2 parameter YAML (ros__parameters) into a plain dict."""
    if not isinstance(data, dict):
        return {}
    if "ros__parameters" in data and isinstance(data["ros__parameters"], dict):
        return dict(data["ros__parameters"])
    if any(k in data for k in ("fx", "bag_path", "marker_size", "lidar_topic")):
        return dict(data)
    for val in data.values():
        if isinstance(val, dict) and "ros__parameters" in val:
            return dict(val["ros__parameters"])
    return dict(data)


def wrap_ros2_params(params: Dict) -> Dict:
    """Wrap flat params for ROS2 --params-file (/** matches any node name)."""
    ros_params = {
        k: v for k, v in dict(params).items()
        if k not in (
            "device_profile", "target_profile", "quality_thresholds",
            "report", "scene_records", "scene_name", "run_mode_label",
        )
    }
    return {"/**": {"ros__parameters": ros_params}}


def load_commercial_profile(path: Optional[Path] = None) -> Dict:
    """Load GUI-only commercial teaching-tool defaults."""
    yaml_path = path or COMMERCIAL_PROFILE_YAML
    profile = {
        "device_profile": {},
        "target_profile": {},
        "quality_thresholds": dict(QUALITY_DEFAULTS),
        "report": dict(REPORT_DEFAULTS),
    }
    if not yaml_path.is_file():
        return profile
    try:
        with open(yaml_path) as f:
            data = yaml.safe_load(f) or {}
    except Exception:
        return profile
    if not isinstance(data, dict):
        return profile
    for key in ("device_profile", "target_profile", "report"):
        if isinstance(data.get(key), dict):
            profile[key].update(data[key])
    if isinstance(data.get("quality_thresholds"), dict):
        profile["quality_thresholds"].update(data["quality_thresholds"])
    return profile


COMMERCIAL_PROFILE = load_commercial_profile()


def strip_ansi(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", text or "")


def list_bag_topics(bag_path: str) -> Tuple[List[Tuple[str, str]], Optional[str]]:
    """Return rosbag2 topics as (name, type), or an error message."""
    if not HAS_ROSBAG2:
        return [], "rosbag2_py 不可用，请先 source ROS2 工作空间。"
    if not bag_path or not os.path.exists(bag_path):
        return [], "bag 路径不存在。"
    try:
        storage_opts = rosbag2_py.StorageOptions(uri=bag_path, storage_id='')
        conv_opts = rosbag2_py.ConverterOptions(
            input_serialization_format='cdr',
            output_serialization_format='cdr',
        )
        reader = rosbag2_py.SequentialReader()
        reader.open(storage_opts, conv_opts)
        return [(t.name, t.type) for t in reader.get_all_topics_and_types()], None
    except Exception as exc:
        return [], f"无法读取 rosbag2 元信息: {exc}"


def detect_pointcloud_topic(bag_path: str) -> Tuple[Optional[str], str]:
    topics, error = list_bag_topics(bag_path)
    if error:
        return None, error
    preferred = []
    fallback = []
    for name, type_name in topics:
        if "livox" in type_name.lower() or "custommsg" in type_name.lower():
            preferred.append(name)
        if "pointcloud2" in type_name.lower() or "custommsg" in type_name.lower():
            fallback.append(name)
    if preferred:
        return preferred[0], f"自动选择 LiDAR topic: {preferred[0]}"
    if fallback:
        return fallback[0], f"自动选择 PointCloud topic: {fallback[0]}"
    return None, "bag 中没有找到 PointCloud2 或 Livox CustomMsg topic。"


def preflight_check(params: Dict, mode: str = "single") -> Dict:
    """Validate operator inputs before starting calibration."""
    errors: List[str] = []
    warnings: List[str] = []
    details: Dict = {"mode": mode}

    bag = str(params.get("bag_path", "")).strip()
    image = str(params.get("image_path", "")).strip()
    out = str(params.get("output_path", "")).strip()
    topic = str(params.get("lidar_topic", "")).strip()

    if not bag:
        errors.append("请先选择 rosbag2 数据目录或 .db3/.mcap 文件。")
    elif not os.path.exists(bag):
        errors.append(f"bag 路径不存在: {bag}")
    else:
        topics, topic_error = list_bag_topics(bag)
        details["bag_topics"] = topics
        if topic_error:
            warnings.append(topic_error)
        elif topic not in [name for name, _ in topics]:
            names = ", ".join(name for name, _ in topics[:8])
            errors.append(f"未找到 {topic}，请选择 bag 中存在的 LiDAR topic。可选: {names}")

    if mode == "single":
        if not image:
            errors.append("请先选择与 bag 对应的图像文件。")
        elif not os.path.isfile(image):
            errors.append(f"图像文件不存在: {image}")
        elif cv2.imread(image, cv2.IMREAD_COLOR) is None:
            errors.append(f"图像无法读取，请检查格式或文件损坏: {image}")

    if not out:
        errors.append("请设置输出目录。")
    else:
        parent = out if os.path.isdir(out) else os.path.dirname(out) or "."
        if not os.path.exists(parent):
            errors.append(f"输出目录的父目录不存在: {parent}")
        elif not os.access(parent, os.W_OK):
            errors.append(f"输出目录不可写: {parent}")

    if not topic:
        errors.append("请填写 LiDAR topic。")
    for key in ("fx", "fy", "cx", "cy", "marker_size", "circle_radius"):
        try:
            if float(params.get(key, 0.0)) <= 0.0:
                errors.append(f"参数 {key} 必须大于 0。")
        except (TypeError, ValueError):
            errors.append(f"参数 {key} 不是有效数字。")

    if mode == "multi":
        records = params.get("scene_records", [])
        if len(records) < 3:
            warnings.append("当前锁定场景不足 3 个，将回退到输出目录中的 circle_center_record.txt。")

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "details": details,
    }


def parse_quality_from_log(log_text: str) -> Dict:
    """Extract known quality metrics from C++ stdout."""
    clean = strip_ansi(log_text)
    metrics: Dict = {}
    rmse_vals = [float(v) for v in re.findall(r"\[Result\]\s*RMSE:\s*([0-9.eE+-]+)\s*m", clean)]
    if rmse_vals:
        metrics["rmse_m"] = rmse_vals[-1]
    geometry = {}
    for label, max_err, rmse in re.findall(
        r"\[Geometry\]\[(.*?)\]\s*max error =\s*([0-9.eE+-]+)\s*mm,\s*RMSE =\s*([0-9.eE+-]+)\s*mm",
        clean,
    ):
        geometry[label] = {
            "max_error_mm": float(max_err),
            "rmse_mm": float(rmse),
        }
    if geometry:
        metrics["geometry"] = geometry
    metrics["qr_center_count"] = len(re.findall(r"qr_centers:\s*(.*)", clean))
    metrics["lidar_center_count"] = len(re.findall(r"lidar_centers:\s*(.*)", clean))
    return metrics


def assess_quality(metrics: Dict, thresholds: Optional[Dict] = None) -> Dict:
    thresholds = {**QUALITY_DEFAULTS, **(thresholds or {})}
    status = "失败"
    reasons: List[str] = []
    warnings: List[str] = []

    rmse = metrics.get("rmse_m")
    if rmse is None:
        warnings.append("未从日志中解析到外参 RMSE。")
        status = "警告"
    elif rmse <= float(thresholds["rmse_pass_m"]):
        status = "通过"
    elif rmse <= float(thresholds["rmse_warn_m"]):
        status = "警告"
        warnings.append(f"RMSE {rmse:.4f} m 高于通过阈值。")
    else:
        reasons.append(f"RMSE {rmse:.4f} m 超过失败阈值。")

    for label, vals in metrics.get("geometry", {}).items():
        geom_rmse = vals.get("rmse_mm", 0.0)
        geom_max = vals.get("max_error_mm", 0.0)
        if geom_rmse > float(thresholds["geometry_rmse_warn_mm"]):
            reasons.append(f"{label} 几何 RMSE {geom_rmse:.1f} mm 超限。")
        elif geom_rmse > float(thresholds["geometry_rmse_pass_mm"]):
            warnings.append(f"{label} 几何 RMSE {geom_rmse:.1f} mm 偏高。")
        if geom_max > float(thresholds["geometry_max_error_warn_mm"]):
            reasons.append(f"{label} 最大几何误差 {geom_max:.1f} mm 超限。")
        elif geom_max > float(thresholds["geometry_max_error_pass_mm"]):
            warnings.append(f"{label} 最大几何误差 {geom_max:.1f} mm 偏高。")

    if reasons:
        status = "失败"
    elif warnings and status == "通过":
        status = "警告"
    return {
        "status": status,
        "reasons": reasons,
        "warnings": warnings,
        "thresholds": thresholds,
    }


def latest_center_record_block(output_path: str) -> Optional[str]:
    record = Path(output_path).expanduser() / "circle_center_record.txt"
    if not record.is_file():
        return None
    lines = [line.strip() for line in record.read_text(errors="ignore").splitlines() if line.strip()]
    for i in range(len(lines) - 3, -1, -1):
        if (
            lines[i].startswith("time:")
            and i + 2 < len(lines)
            and lines[i + 1].startswith("lidar_centers:")
            and lines[i + 2].startswith("qr_centers:")
        ):
            return "\n".join(lines[i:i + 3]) + "\n"
    return None


def write_scene_records(output_path: str, records: List[Dict]) -> Optional[Path]:
    locked = [r for r in records if r.get("locked") and r.get("record_block")]
    if len(locked) < 3:
        return None
    out_dir = Path(output_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    record_path = out_dir / "circle_center_record.txt"
    with open(record_path, "w") as f:
        for item in locked[:3]:
            f.write(item["record_block"].strip() + "\n")
    return record_path


def generate_calibration_report(
    params: Dict,
    parsed_result: Optional[Dict],
    quality: Dict,
    metrics: Dict,
    mode: str,
    log_text: str,
    overlay_image: Optional[np.ndarray] = None,
) -> Optional[Path]:
    out = Path(params.get("output_path", "")).expanduser()
    if not out:
        return None
    report_cfg = {**REPORT_DEFAULTS, **COMMERCIAL_PROFILE.get("report", {})}
    report_dir = out / report_cfg["output_dir_name"]
    report_dir.mkdir(parents=True, exist_ok=True)

    overlay_name = report_cfg["overlay_image"]
    overlay_path = report_dir / overlay_name
    if overlay_image is not None:
        cv2.imwrite(str(overlay_path), overlay_image)
    elif overlay_path.exists():
        overlay_path.unlink()

    result_formats = None
    if parsed_result:
        result_formats = build_result_formats(parsed_result["R"], parsed_result["t"])

    report_data = {
        "software": {
            "name": "FAST-Calib2 Commercial Teaching Tool",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "mode": mode,
            "package_license": "GPLv2",
        },
        "device_profile": COMMERCIAL_PROFILE.get("device_profile", {}),
        "target_profile": {
            key: params.get(key)
            for key in TARGET_PARAM_KEYS
            if key in params
        },
        "inputs": {
            "bag_path": params.get("bag_path", ""),
            "image_path": params.get("image_path", ""),
            "lidar_topic": params.get("lidar_topic", ""),
            "output_path": params.get("output_path", ""),
        },
        "quality": {
            "status": quality.get("status"),
            "warnings": quality.get("warnings", []),
            "reasons": quality.get("reasons", []),
            "metrics": metrics,
            "thresholds": quality.get("thresholds", {}),
        },
        "result": {},
        "artifacts": {
            "single_result": "single_calib_result.txt",
            "multi_result": "multi_calib_result.txt",
            "qr_detect_image": "qr_detect.png",
            "colored_cloud": "colored_cloud.pcd",
            "overlay_image": str(overlay_path.name) if overlay_path.is_file() else "",
        },
        "log_tail": strip_ansi(log_text)[-6000:],
    }
    if result_formats:
        quat = result_formats["quat"].tolist() if result_formats["quat"] is not None else [0, 0, 0, 1]
        report_data["result"] = {
            "Rcl": [round(v, 8) for v in result_formats["r_flat"]],
            "Pcl": [round(v, 8) for v in result_formats["t"].tolist()],
            "quaternion": {
                "qx": round(quat[0], 8),
                "qy": round(quat[1], 8),
                "qz": round(quat[2], 8),
                "qw": round(quat[3], 8),
            },
            "matrix4x4": [[round(float(v), 8) for v in row] for row in result_formats["T4"]],
        }
    yaml_path = report_dir / report_cfg["machine_yaml"]
    with open(yaml_path, "w") as f:
        yaml.dump(report_data, f, allow_unicode=True, sort_keys=False)

    html_path = report_dir / report_cfg["human_html"]
    status = html_escape(str(quality.get("status", "未知")))
    result_rows = ""
    for key, val in report_data.get("result", {}).items():
        result_rows += f"<tr><th>{html_escape(str(key))}</th><td><pre>{html_escape(str(val))}</pre></td></tr>\n"
    issue_items = "".join(
        f"<li>{html_escape(x)}</li>" for x in quality.get("reasons", []) + quality.get("warnings", [])
    ) or "<li>未发现阻断项。</li>"
    overlay_html = f"<img src='{html_escape(overlay_name)}' alt='overlay'>" if overlay_path.is_file() else "<p>未生成 overlay 图。</p>"
    html = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>FAST-Calib2 标定报告</title>
  <style>
    body {{ font-family: sans-serif; margin: 28px; color: #222; }}
    h1 {{ margin-bottom: 4px; }}
    .status {{ display: inline-block; padding: 6px 12px; border-radius: 4px; background: #eee; font-weight: bold; }}
    table {{ border-collapse: collapse; width: 100%; margin: 16px 0; }}
    th, td {{ border: 1px solid #ccc; padding: 8px; text-align: left; vertical-align: top; }}
    th {{ width: 180px; background: #f5f5f5; }}
    pre {{ white-space: pre-wrap; margin: 0; }}
    img {{ max-width: 100%; border: 1px solid #ccc; }}
  </style>
</head>
<body>
  <h1>FAST-Calib2 商用标定报告</h1>
  <p>生成时间: {html_escape(report_data['software']['generated_at'])}</p>
  <p>质量结论: <span class="status">{status}</span></p>
  <h2>输入数据</h2>
  <table>
    <tr><th>Bag</th><td>{html_escape(str(params.get('bag_path', '')))}</td></tr>
    <tr><th>Image</th><td>{html_escape(str(params.get('image_path', '')))}</td></tr>
    <tr><th>Topic</th><td>{html_escape(str(params.get('lidar_topic', '')))}</td></tr>
    <tr><th>Mode</th><td>{html_escape(mode)}</td></tr>
  </table>
  <h2>质量提示</h2>
  <ul>{issue_items}</ul>
  <h2>外参结果</h2>
  <table>{result_rows}</table>
  <h2>点云投影检查</h2>
  {overlay_html}
  <h2>日志摘要</h2>
  <pre>{html_escape(report_data['log_tail'])}</pre>
</body>
</html>
"""
    html_path.write_text(html)
    return report_dir


def load_point_cloud_sample(
    pcd_path: str,
    max_points: int = 130000,
) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """Read and uniformly sample a PCD for responsive GUI rendering."""
    if not HAS_OPEN3D:
        raise RuntimeError("open3d is not installed")
    if not os.path.isfile(pcd_path):
        raise FileNotFoundError(pcd_path)
    pcd = o3d.io.read_point_cloud(pcd_path)
    points = np.asarray(pcd.points, dtype=np.float32)
    if points.size == 0:
        raise RuntimeError("empty point cloud")
    finite = np.isfinite(points).all(axis=1)
    points = points[finite]
    colors = np.asarray(pcd.colors, dtype=np.float32)
    colors = colors[finite] if len(colors) == len(finite) else None
    if len(points) > max_points:
        indices = np.linspace(0, len(points) - 1, max_points).astype(np.int64)
        points = points[indices]
        colors = colors[indices] if colors is not None else None
    return points, colors


def render_cloud_overlay(
    image_path: str,
    pcd_path: str,
    K_mat: np.ndarray,
    D_vec: np.ndarray,
    undistort: bool = True,
    dot_radius: int = 3,
    points: Optional[np.ndarray] = None,
) -> Optional[np.ndarray]:
    """
    Project colored_cloud.pcd (already in camera frame) onto the input image.
    Points are colored by depth (near=warm, far=cool).
    Returns BGR overlay image or None on any error.
    """
    if not os.path.isfile(image_path):
        return None
    if points is None and not os.path.isfile(pcd_path):
        return None

    img = read_image_bgr(image_path)
    if img is None:
        return None

    if undistort:
        img = cv2.undistort(img, K_mat, D_vec)
        D_proj = np.zeros(5, dtype=np.float64)
    else:
        D_proj = D_vec.copy()

    if points is None:
        try:
            points, _ = load_point_cloud_sample(pcd_path)
        except Exception:
            return None
    pts = np.asarray(points, dtype=np.float32)
    if len(pts) == 0:
        return img

    # Keep only points in front of the camera
    front_mask = pts[:, 2] > 0.01
    pts_front = pts[front_mask]
    if len(pts_front) == 0:
        return img

    # Project to 2-D
    rvec = np.zeros(3, dtype=np.float64)
    tvec = np.zeros(3, dtype=np.float64)
    pts_2d, _ = cv2.projectPoints(
        pts_front.astype(np.float64), rvec, tvec, K_mat, D_proj
    )
    pts_2d = pts_2d.reshape(-1, 2).astype(int)

    colors = depth_colormap(pts_front[:, 2])
    h, w = img.shape[:2]
    overlay = img.copy()
    u, v = pts_2d[:, 0], pts_2d[:, 1]
    inside = (u >= 0) & (u < w) & (v >= 0) & (v < h)
    u, v, colors = u[inside], v[inside], colors[inside]
    radius = max(0, int(dot_radius))
    offsets = [(dx, dy) for dy in range(-radius, radius + 1)
               for dx in range(-radius, radius + 1)
               if dx * dx + dy * dy <= radius * radius]
    for dx, dy in offsets or [(0, 0)]:
        shifted_u = u + dx
        shifted_v = v + dy
        valid = (shifted_u >= 0) & (shifted_u < w) & (shifted_v >= 0) & (shifted_v < h)
        overlay[shifted_v[valid], shifted_u[valid]] = colors[valid]
    return overlay


def rpy_to_matrix(roll_rad: float, pitch_rad: float, yaw_rad: float) -> np.ndarray:
    """Return fixed-axis XYZ roll/pitch/yaw rotation matrix."""
    if HAS_SCIPY:
        return Rotation.from_euler('xyz', [roll_rad, pitch_rad, yaw_rad]).as_matrix()
    cr, sr = np.cos(roll_rad), np.sin(roll_rad)
    cp, sp = np.cos(pitch_rad), np.sin(pitch_rad)
    cy, sy = np.cos(yaw_rad), np.sin(yaw_rad)
    Rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]], dtype=np.float64)
    Ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]], dtype=np.float64)
    Rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]], dtype=np.float64)
    return Rz @ Ry @ Rx


def cam_lidar_from_lidar_camera_flu(
    R_lidar_flu: np.ndarray,
    t_lidar_flu: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray]:
    """Convert camera-FLU pose in LiDAR frame into T_camera_optical_lidar."""
    R_lidar_flu = np.asarray(R_lidar_flu, dtype=np.float64).reshape(3, 3)
    t_lidar_flu = np.asarray(t_lidar_flu, dtype=np.float64).reshape(3)
    R_flu_lidar = R_lidar_flu.T
    t_flu_lidar = -(R_flu_lidar @ t_lidar_flu)
    R_opt_flu = optical_from_camera_flu_matrix()
    R_cam_lidar = R_opt_flu @ R_flu_lidar
    t_cam_lidar = R_opt_flu @ t_flu_lidar
    return R_cam_lidar, t_cam_lidar


def matrix4_text(R: np.ndarray, t: np.ndarray, precision: int = 6) -> str:
    T = np.eye(4, dtype=np.float64)
    T[:3, :3] = np.asarray(R, dtype=np.float64).reshape(3, 3)
    T[:3, 3] = np.asarray(t, dtype=np.float64).reshape(3)
    return "\n".join(
        " ".join(f"{float(v):+.{precision}f}" for v in row)
        for row in T
    )


def render_manual_extrinsic_overlay(
    image_path: str,
    lidar_points: np.ndarray,
    K_mat: np.ndarray,
    D_vec: np.ndarray,
    R_cam_lidar: np.ndarray,
    t_cam_lidar: np.ndarray,
    undistort: bool = True,
    dot_radius: int = 3,
    prepared_image: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, Dict]:
    """Project raw LiDAR-frame points through a manual T_cam_lidar."""
    if not os.path.isfile(image_path):
        raise RuntimeError("图片路径不存在。")
    img = prepared_image if prepared_image is not None else read_image_bgr(image_path)
    if img is None:
        raise RuntimeError("图片无法读取，可能文件未写完整或格式不支持。")
    K_mat = np.asarray(K_mat, dtype=np.float64).reshape(3, 3)
    D_vec = np.asarray(D_vec, dtype=np.float64).reshape(-1)
    if not np.isfinite(K_mat).all() or abs(K_mat[0, 0]) < 1e-9 or abs(K_mat[1, 1]) < 1e-9:
        raise RuntimeError("相机内参非法，请检查 fx/fy/cx/cy。")
    if len(D_vec) < 4:
        D_vec = np.pad(D_vec, (0, 4 - len(D_vec)))
    if len(D_vec) == 4:
        D_vec = np.concatenate([D_vec, np.zeros(1, dtype=np.float64)])

    pts = np.asarray(lidar_points, dtype=np.float64).reshape(-1, 3)
    finite = np.isfinite(pts).all(axis=1)
    pts = pts[finite]
    if len(pts) == 0:
        raise RuntimeError("点云为空或全部为非法点。")

    R = np.asarray(R_cam_lidar, dtype=np.float64).reshape(3, 3)
    t = np.asarray(t_cam_lidar, dtype=np.float64).reshape(3)
    pts_cam = (R @ pts.T).T + t
    front_mask = pts_cam[:, 2] > 0.01
    pts_front = pts_cam[front_mask]
    if len(pts_front) == 0:
        raise RuntimeError("外参导致没有点位于相机前方，请检查方向和 yaw/pitch/roll。")

    if undistort:
        if prepared_image is None:
            img = cv2.undistort(img, K_mat, D_vec)
        D_proj = np.zeros(5, dtype=np.float64)
    else:
        D_proj = D_vec

    pts_2d, _ = cv2.projectPoints(
        pts_front.astype(np.float64),
        np.zeros(3, dtype=np.float64),
        np.zeros(3, dtype=np.float64),
        K_mat,
        D_proj,
    )
    pts_2d = pts_2d.reshape(-1, 2).astype(np.int32)
    h, w = img.shape[:2]
    u, v = pts_2d[:, 0], pts_2d[:, 1]
    inside = (u >= 0) & (u < w) & (v >= 0) & (v < h)
    inside_count = int(np.count_nonzero(inside))
    if inside_count == 0:
        raise RuntimeError("没有点投影到图像范围内，请检查外参、内参或图像是否匹配。")

    colors = depth_colormap(pts_front[:, 2])
    u, v, colors = u[inside], v[inside], colors[inside]
    overlay = img.copy()
    radius = max(0, int(dot_radius))
    offsets = [(dx, dy) for dy in range(-radius, radius + 1)
               for dx in range(-radius, radius + 1)
               if dx * dx + dy * dy <= radius * radius]
    for dx, dy in offsets or [(0, 0)]:
        shifted_u = u + dx
        shifted_v = v + dy
        valid = (shifted_u >= 0) & (shifted_u < w) & (shifted_v >= 0) & (shifted_v < h)
        overlay[shifted_v[valid], shifted_u[valid]] = colors[valid]

    stats = {
        "input_points": int(len(lidar_points)),
        "finite_points": int(len(pts)),
        "front_points": int(len(pts_front)),
        "inside_points": inside_count,
    }
    return overlay, stats


def render_point_cloud_preview(
    pcd_path: str,
    view: str = "iso",
    width: int = 1100,
    height: int = 760,
    max_points: int = 120000,
) -> Optional[np.ndarray]:
    """Render a point cloud into a 2-D BGR preview image for embedded UI display."""
    if not HAS_OPEN3D or not os.path.isfile(pcd_path):
        return None
    pcd = o3d.io.read_point_cloud(pcd_path)
    pts = np.asarray(pcd.points)
    if pts.size == 0:
        return None
    mask = np.isfinite(pts).all(axis=1)
    pts = pts[mask]
    if pts.size == 0:
        return None
    if len(pts) > max_points:
        idx = np.linspace(0, len(pts) - 1, max_points).astype(np.int64)
        pts = pts[idx]
        colors = np.asarray(pcd.colors)[mask][idx] if len(pcd.colors) else None
    else:
        colors = np.asarray(pcd.colors)[mask] if len(pcd.colors) else None

    if view == "top":
        xy = pts[:, [0, 1]]
        depth = pts[:, 2]
    elif view == "front":
        xy = pts[:, [0, 2]]
        depth = pts[:, 1]
    elif view == "side":
        xy = pts[:, [1, 2]]
        depth = pts[:, 0]
    else:
        # Simple isometric projection, camera-like enough for quick inspection.
        xy = np.column_stack((pts[:, 0] - 0.55 * pts[:, 1], pts[:, 2] + 0.35 * pts[:, 1]))
        depth = pts[:, 0]

    lo = np.percentile(xy, 1, axis=0)
    hi = np.percentile(xy, 99, axis=0)
    span = np.maximum(hi - lo, 1e-6)
    pad = 28
    uv = (xy - lo) / span
    u = (uv[:, 0] * (width - 2 * pad) + pad).astype(np.int32)
    v = ((1.0 - uv[:, 1]) * (height - 2 * pad) + pad).astype(np.int32)
    inside = (u >= 0) & (u < width) & (v >= 0) & (v < height)
    u, v, depth = u[inside], v[inside], depth[inside]
    if colors is not None:
        colors = colors[inside]

    img = np.full((height, width, 3), 250, dtype=np.uint8)
    if len(u) == 0:
        return img

    order = np.argsort(depth)
    u, v = u[order], v[order]
    if colors is not None and len(colors) == len(order):
        bgr = np.clip(colors[order][:, ::-1] * 255, 0, 255).astype(np.uint8)
    else:
        d = depth[order]
        bgr = depth_colormap(d)
    img[v, u] = bgr

    # Add a restrained frame and view label.
    cv2.rectangle(img, (pad, pad), (width - pad, height - pad), (210, 210, 210), 1)
    cv2.putText(
        img,
        f"Point cloud preview: {view}",
        (pad + 8, pad + 24),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65,
        (60, 60, 60),
        1,
        cv2.LINE_AA,
    )
    return img


def parse_calib_result(txt_path: str) -> Optional[Dict]:
    """
    Parse single_calib_result.txt or multi_calib_result.txt.
    Returns {'R': ndarray(3,3), 't': ndarray(3), 'raw': str} or None.
    """
    if not os.path.isfile(txt_path):
        return None
    try:
        with open(txt_path) as f:
            content = f.read()
    except (OSError, UnicodeError):
        return None
    rcl_m = re.search(r'Rcl:\s*\[(.*?)\]', content, re.DOTALL)
    pcl_m = re.search(r'Pcl:\s*\[(.*?)\]', content, re.DOTALL)
    if not rcl_m or not pcl_m:
        return None
    try:
        rcl = [float(v) for v in re.findall(r'[-\d.eE+]+', rcl_m.group(1))]
        pcl = [float(v) for v in re.findall(r'[-\d.eE+]+', pcl_m.group(1))]
    except ValueError:
        return None
    if len(rcl) != 9 or len(pcl) != 3 or not np.isfinite(rcl + pcl).all():
        return None
    return {'R': np.array(rcl[:9]).reshape(3, 3), 't': np.array(pcl[:3]), 'raw': content}


def build_result_formats(R: np.ndarray, t: np.ndarray) -> Dict:
    """Compute all derived representations from rotation matrix R and translation t."""
    T4 = np.eye(4)
    T4[:3, :3] = R
    T4[:3, 3] = t
    r_flat = R.flatten().tolist()
    tx, ty, tz = t.tolist()

    euler_deg = euler_rad = quat = None
    if HAS_SCIPY:
        rot = Rotation.from_matrix(R)
        euler_deg = rot.as_euler('xyz', degrees=True)   # [roll, pitch, yaw]
        euler_rad = rot.as_euler('xyz', degrees=False)
        quat = rot.as_quat()                            # [qx, qy, qz, qw]

    qx, qy, qz, qw = (quat.tolist() if quat is not None else [0.0, 0.0, 0.0, 1.0])

    def fmt6(v): return f'{v:.6f}'

    fmt1 = (
        "# ── Format 1: FAST-LIVO2 / FAST-Calib2 ──\n"
        f"Rcl: [ {fmt6(r_flat[0])}, {fmt6(r_flat[1])}, {fmt6(r_flat[2])},\n"
        f"       {fmt6(r_flat[3])}, {fmt6(r_flat[4])}, {fmt6(r_flat[5])},\n"
        f"       {fmt6(r_flat[6])}, {fmt6(r_flat[7])}, {fmt6(r_flat[8])} ]\n"
        f"Pcl: [ {fmt6(tx)}, {fmt6(ty)}, {fmt6(tz)} ]\n"
    )
    fmt2 = (
        "# ── Format 2: tf2 static_transform_publisher ──\n"
        f"ros2 run tf2_ros static_transform_publisher \\\n"
        f"  {fmt6(tx)} {fmt6(ty)} {fmt6(tz)} \\\n"
        f"  {fmt6(qx)} {fmt6(qy)} {fmt6(qz)} {fmt6(qw)} \\\n"
        f"  lidar_frame  camera_frame\n"
    )
    fmt3 = (
        "# ── Format 3: LIO-SAM / LOAM ──\n"
        f"extrinsicRot:   [{', '.join(fmt6(v) for v in r_flat)}]\n"
        f"extrinsicTrans: [{fmt6(tx)}, {fmt6(ty)}, {fmt6(tz)}]\n"
    )
    fmt4 = (
        "// ── Format 4: Eigen C++ ──\n"
        "Eigen::Matrix4d T;\n"
        f"T << {fmt6(r_flat[0])}, {fmt6(r_flat[1])}, {fmt6(r_flat[2])}, {fmt6(tx)},\n"
        f"     {fmt6(r_flat[3])}, {fmt6(r_flat[4])}, {fmt6(r_flat[5])}, {fmt6(ty)},\n"
        f"     {fmt6(r_flat[6])}, {fmt6(r_flat[7])}, {fmt6(r_flat[8])}, {fmt6(tz)},\n"
        f"     0.000000, 0.000000, 0.000000, 1.000000;\n"
    )
    return {
        'T4': T4, 'R': R, 'r_flat': r_flat, 't': t,
        'euler_deg': euler_deg, 'euler_rad': euler_rad, 'quat': quat,
        'qx': qx, 'qy': qy, 'qz': qz, 'qw': qw,
        'tx': tx, 'ty': ty, 'tz': tz,
        'ros_yaml': '\n'.join([fmt1, fmt2, fmt3, fmt4]),
        'fmt1': fmt1, 'fmt2': fmt2, 'fmt3': fmt3, 'fmt4': fmt4,
    }


def rotation_to_rpy(R: np.ndarray) -> np.ndarray:
    """Return standard fixed-axis roll, pitch, yaw in radians."""
    if HAS_SCIPY:
        return Rotation.from_matrix(R).as_euler('xyz', degrees=False)
    pitch = np.arcsin(np.clip(-R[2, 0], -1.0, 1.0))
    if abs(np.cos(pitch)) > 1e-8:
        roll = np.arctan2(R[2, 1], R[2, 2])
        yaw = np.arctan2(R[1, 0], R[0, 0])
    else:
        roll = np.arctan2(-R[1, 2], R[1, 1])
        yaw = 0.0
    return np.array([roll, pitch, yaw], dtype=np.float64)


def optical_from_camera_flu_matrix() -> np.ndarray:
    """Return R_optical_flu for camera FLU: X forward, Y left, Z up."""
    return np.array(
        [
            [0.0, -1.0, 0.0],
            [0.0, 0.0, -1.0],
            [1.0, 0.0, 0.0],
        ],
        dtype=np.float64,
    )


def camera_flu_transforms(R_cam_lidar: np.ndarray, t_cam_lidar: np.ndarray) -> Dict[str, np.ndarray]:
    """Convert T_camera_optical_lidar into camera-FLU transforms."""
    R_opt_lidar = np.asarray(R_cam_lidar, dtype=np.float64).reshape(3, 3)
    t_opt_lidar = np.asarray(t_cam_lidar, dtype=np.float64).reshape(3)
    R_opt_flu = optical_from_camera_flu_matrix()
    R_flu_opt = R_opt_flu.T
    R_flu_lidar = R_flu_opt @ R_opt_lidar
    t_flu_lidar = R_flu_opt @ t_opt_lidar
    R_lidar_flu = R_flu_lidar.T
    t_lidar_flu = -(R_lidar_flu @ t_flu_lidar)
    return {
        "R_flu_lidar": R_flu_lidar,
        "t_flu_lidar": t_flu_lidar,
        "R_lidar_flu": R_lidar_flu,
        "t_lidar_flu": t_lidar_flu,
        "R_opt_flu": R_opt_flu,
        "R_flu_opt": R_flu_opt,
    }


def build_autoware_extrinsic(
    R_cam_lidar: np.ndarray,
    t_cam_lidar: np.ndarray,
    parent_frame: str = "sensor_kit_base_link",
    child_frame: str = "camera0/camera_link",
    invert: bool = True,
) -> Tuple[Dict, str]:
    """Build Autoware individual-parameter YAML from T_cam_lidar."""
    if invert:
        rotation = R_cam_lidar.T
        translation = -(rotation @ t_cam_lidar)
    else:
        rotation = R_cam_lidar
        translation = t_cam_lidar
    roll, pitch, yaw = rotation_to_rpy(rotation)
    values = {
        'x': round(float(translation[0]), 8),
        'y': round(float(translation[1]), 8),
        'z': round(float(translation[2]), 8),
        'roll': round(float(roll), 8),
        'pitch': round(float(pitch), 8),
        'yaw': round(float(yaw), 8),
    }
    data = {parent_frame.strip(): {child_frame.strip(): values}}
    text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    return data, text


def transform_representations(R: np.ndarray, t: np.ndarray, name: str) -> Dict:
    """Return a transform in all common matrix, Euler, and quaternion forms."""
    T = np.eye(4, dtype=np.float64)
    T[:3, :3] = R
    T[:3, 3] = t
    rpy_rad = rotation_to_rpy(R)
    rpy_deg = np.degrees(rpy_rad)
    if HAS_SCIPY:
        qx, qy, qz, qw = Rotation.from_matrix(R).as_quat()
    else:
        qx, qy, qz, qw = 0.0, 0.0, 0.0, 1.0

    def rounded(values, digits=10):
        return [round(float(v), digits) for v in values]

    return {
        'name': name,
        'matrix4x4': [rounded(row) for row in T],
        'rotation_matrix': [rounded(row) for row in R],
        'rotation_matrix_flat_row_major': rounded(R.flatten()),
        'translation_m': {
            'x': round(float(t[0]), 10),
            'y': round(float(t[1]), 10),
            'z': round(float(t[2]), 10),
        },
        'euler_rpy_rad': dict(zip(('roll', 'pitch', 'yaw'), rounded(rpy_rad))),
        'euler_rpy_deg': dict(zip(('roll', 'pitch', 'yaw'), rounded(rpy_deg))),
        'quaternion_xyzw': dict(zip(('qx', 'qy', 'qz', 'qw'), rounded((qx, qy, qz, qw)))),
        'quaternion_wxyz': dict(zip(('qw', 'qx', 'qy', 'qz'), rounded((qw, qx, qy, qz)))),
    }


def format_tf_numeric_summary(
    R_cam_lidar: np.ndarray,
    t_cam_lidar: np.ndarray,
    source: str = "",
) -> str:
    """Human-readable transform summary for TF inspection."""
    R_cl = np.asarray(R_cam_lidar, dtype=np.float64).reshape(3, 3)
    t_cl = np.asarray(t_cam_lidar, dtype=np.float64).reshape(3)
    R_lc = R_cl.T
    t_lc = -(R_lc @ t_cl)
    flu = camera_flu_transforms(R_cl, t_cl)
    rpy_cl = np.degrees(rotation_to_rpy(R_cl))
    rpy_lc = np.degrees(rotation_to_rpy(R_lc))
    rpy_lidar_flu = np.degrees(rotation_to_rpy(flu["R_lidar_flu"]))
    rpy_flu_lidar = np.degrees(rotation_to_rpy(flu["R_flu_lidar"]))

    def xyz_line(label: str, t: np.ndarray) -> str:
        return (
            f"{label}: "
            f"X={t[0]:+.4f} m   Y={t[1]:+.4f} m   Z={t[2]:+.4f} m"
        )

    def rpy_line(label: str, rpy: np.ndarray) -> str:
        return (
            f"{label}: "
            f"Roll={rpy[0]:+.2f} deg   Pitch={rpy[1]:+.2f} deg   Yaw={rpy[2]:+.2f} deg"
        )

    lines = []
    if source:
        lines.append(f"Result file: {source}")
    lines.extend([
        "World frame: LiDAR/MID360.",
        "Human camera frame: X forward / Y left / Z up. Optical frame: X right / Y down / Z forward.",
        xyz_line("Camera-FLU origin in LiDAR/MID360 frame", flu["t_lidar_flu"]),
        rpy_line("Camera-FLU axes in LiDAR/MID360 frame", rpy_lidar_flu),
        xyz_line("LiDAR origin in Camera-FLU frame", flu["t_flu_lidar"]),
        rpy_line("LiDAR axes in Camera-FLU frame", rpy_flu_lidar),
        "",
        xyz_line("Camera optical origin in LiDAR/MID360 frame", t_lc),
        rpy_line("Camera optical axes in LiDAR/MID360 frame", rpy_lc),
        xyz_line("LiDAR origin in Camera optical frame", t_cl),
        rpy_line("LiDAR axes in Camera optical frame", rpy_cl),
    ])
    return "\n".join(lines)


def build_complete_export_data(
    result: Dict,
    parent_frame: str,
    child_frame: str,
    autoware_invert: bool,
) -> Dict:
    """Build a self-describing calibration export with all supported formats."""
    R = np.asarray(result['R'], dtype=np.float64)
    t = np.asarray(result['t'], dtype=np.float64)
    R_inv = R.T
    t_inv = -(R_inv @ t)
    flu = camera_flu_transforms(R, t)
    autoware, _ = build_autoware_extrinsic(
        R, t, parent_frame, child_frame, autoware_invert
    )
    cam_lidar = transform_representations(R, t, 'LiDAR frame -> camera frame point transform')
    lidar_cam = transform_representations(R_inv, t_inv, 'Camera frame -> LiDAR frame inverse transform')
    cam_flu_lidar = transform_representations(
        flu["R_flu_lidar"],
        flu["t_flu_lidar"],
        'LiDAR frame -> camera-FLU frame point transform (X forward, Y left, Z up)',
    )
    lidar_cam_flu = transform_representations(
        flu["R_lidar_flu"],
        flu["t_lidar_flu"],
        'Camera-FLU frame -> LiDAR frame inverse transform (camera pose in LiDAR frame)',
    )

    def tf2_command(transform: Dict, parent: str, child: str) -> str:
        xyz = transform['translation_m']
        quat = transform['quaternion_xyzw']
        return (
            "ros2 run tf2_ros static_transform_publisher "
            f"{xyz['x']} {xyz['y']} {xyz['z']} "
            f"{quat['qx']} {quat['qy']} {quat['qz']} {quat['qw']} "
            f"{parent} {child}"
        )

    return {
        'metadata': {
            'software': 'FAST-Calib2',
            'generated_at': datetime.now().isoformat(timespec='seconds'),
            'length_unit': 'meter',
            'angle_unit_notes': 'Euler angles are exported in both radians and degrees.',
            'source_result': 'T_cam_lidar maps LiDAR points into the camera optical frame.',
            'camera_frame_notes': {
                'camera_optical': 'X right, Y down, Z forward',
                'camera_flu': 'X forward, Y left, Z up',
            },
        },
        'T_cam_lidar': cam_lidar,
        'T_lidar_cam': lidar_cam,
        'T_camera_flu_lidar': cam_flu_lidar,
        'T_lidar_camera_flu': lidar_cam_flu,
        'fast_livo2': {
            'Rcl': [round(float(v), 10) for v in R.flatten()],
            'Pcl': [round(float(v), 10) for v in t],
        },
        'lio_sam_loam': {
            'extrinsicRot': [round(float(v), 10) for v in R.flatten()],
            'extrinsicTrans': [round(float(v), 10) for v in t],
        },
        'tf2': {
            'camera_parent_lidar_child': tf2_command(cam_lidar, 'camera_frame', 'lidar_frame'),
            'lidar_parent_camera_child': tf2_command(lidar_cam, 'lidar_frame', 'camera_frame'),
            'camera_flu_parent_lidar_child': tf2_command(cam_flu_lidar, 'camera_flu_frame', 'lidar_frame'),
            'lidar_parent_camera_flu_child': tf2_command(lidar_cam_flu, 'lidar_frame', 'camera_flu_frame'),
        },
        'configuration_snippets': {
            'fast_livo2_fast_calib2': result['fmt1'],
            'lio_sam_loam': result['fmt3'],
            'eigen_cpp': result['fmt4'],
        },
        'autoware': {
            'parent_frame': parent_frame,
            'child_frame': child_frame,
            'source_transform_inverted': bool(autoware_invert),
            'extrinsic': autoware,
        },
    }


def build_complete_text(data: Dict, snippets: str) -> str:
    return (
        "FAST-Calib2 complete calibration result\n"
        "=======================================\n\n"
        + yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
        + "\nSupported configuration snippets\n"
        + "--------------------------------\n"
        + snippets
    )


def build_complete_csv(data: Dict) -> str:
    rows = ["group,key,value"]
    for transform_key in ('T_cam_lidar', 'T_lidar_cam', 'T_camera_flu_lidar', 'T_lidar_camera_flu'):
        transform = data[transform_key]
        for row_index, row in enumerate(transform['matrix4x4']):
            for col_index, value in enumerate(row):
                rows.append(f"{transform_key},matrix4x4_r{row_index}c{col_index},{value}")
        for key, value in transform['translation_m'].items():
            rows.append(f"{transform_key},translation_{key}_m,{value}")
        for index, value in enumerate(transform['rotation_matrix_flat_row_major']):
            rows.append(f"{transform_key},rotation_matrix_r{index // 3}c{index % 3},{value}")
        for key, value in transform['euler_rpy_rad'].items():
            rows.append(f"{transform_key},{key}_rad,{value}")
        for key, value in transform['euler_rpy_deg'].items():
            rows.append(f"{transform_key},{key}_deg,{value}")
        for key, value in transform['quaternion_xyzw'].items():
            rows.append(f"{transform_key},quaternion_xyzw_{key},{value}")
        for key, value in transform['quaternion_wxyz'].items():
            rows.append(f"{transform_key},quaternion_wxyz_{key},{value}")
    autoware = data['autoware']['extrinsic']
    for parent, children in autoware.items():
        for child, values in children.items():
            for key, value in values.items():
                rows.append(f"autoware:{parent}->{child},{key},{value}")
    return '\n'.join(rows) + '\n'


# ── RoiPickerWorker ──────────────────────────────────────────────────────────

class RoiPickerWorker(QThread):
    """
    Background thread: reads point cloud from rosbag2, opens Open3D interactive
    picker, emits the bounding box of the selected corner points.
    """
    roi_ready = pyqtSignal(float, float, float, float, float, float)
    log_msg   = pyqtSignal(str)
    error     = pyqtSignal(str)

    def __init__(self, bag_path: str, topic: str, parent=None):
        super().__init__(parent)
        self.bag_path = bag_path
        self.topic    = topic

    def run(self):
        if not HAS_ROSBAG2:
            self.error.emit("rosbag2_py is not available. Source your ROS2 workspace.")
            return
        if not HAS_OPEN3D:
            self.error.emit("open3d is not installed.")
            return

        self.log_msg.emit(f"[ROI] Reading bag: {self.bag_path}, topic: {self.topic}")
        try:
            pts, intensities = self._load_cloud()
        except Exception as exc:
            self.error.emit(f"[ROI] 读取 bag 失败: {exc}")
            return

        self.log_msg.emit(f"[ROI] Loaded {len(pts)} points. Opening 3-D viewer …")
        pcd = o3d.geometry.PointCloud()
        pcd.points = o3d.utility.Vector3dVector(pts)

        # Color by intensity for better visibility
        inten = intensities
        i_range = inten.max() - inten.min() + 1e-9
        t = np.clip((inten - inten.min()) / i_range, 0, 1)
        cols = np.stack([t, 0.5 * t, 1.0 - t], axis=1)
        pcd.colors = o3d.utility.Vector3dVector(cols)

        vis = o3d.visualization.VisualizerWithEditing()
        vis.create_window(
            window_name="Shift+Click to select ≥4 ROI corner points, then press Q"
        )
        vis.add_geometry(pcd)
        vis.run()
        vis.destroy_window()

        picked = list(vis.get_picked_points())
        if len(picked) < 4:
            self.error.emit(f"[ROI] Need ≥4 selected points, got {len(picked)}.")
            return

        sel = pts[picked[:4]]
        margin = 0.20
        self.roi_ready.emit(
            float(sel[:, 0].min() - margin), float(sel[:, 0].max() + margin),
            float(sel[:, 1].min() - margin), float(sel[:, 1].max() + margin),
            float(sel[:, 2].min() - margin), float(sel[:, 2].max() + margin),
        )
        self.log_msg.emit("[ROI] ROI updated.")

    def _load_cloud(self) -> Tuple[np.ndarray, np.ndarray]:
        storage_opts = rosbag2_py.StorageOptions(uri=self.bag_path, storage_id='')
        conv_opts    = rosbag2_py.ConverterOptions(
            input_serialization_format='cdr', output_serialization_format='cdr'
        )
        reader = rosbag2_py.SequentialReader()
        reader.open(storage_opts, conv_opts)

        type_map = {info.name: info.type for info in reader.get_all_topics_and_types()}
        msg_type_str = type_map.get(self.topic, '')
        if not msg_type_str:
            raise RuntimeError(f"Topic '{self.topic}' not found in bag.")

        is_livox = 'CustomMsg' in msg_type_str
        MsgCls   = self._resolve_msg_class(msg_type_str)

        all_xyz, all_i = [], []
        while reader.has_next():
            topic, data, _ = reader.read_next()
            if topic != self.topic:
                continue
            msg = deserialize_message(data, MsgCls)
            if is_livox:
                for pt in msg.points:
                    all_xyz.append([pt.x, pt.y, pt.z])
                    all_i.append(float(pt.reflectivity))
            else:
                raw  = bytes(msg.data)
                step = msg.point_step
                n    = msg.width * msg.height
                xo   = next((f.offset for f in msg.fields if f.name == 'x'), None)
                yo   = next((f.offset for f in msg.fields if f.name == 'y'), None)
                zo   = next((f.offset for f in msg.fields if f.name == 'z'), None)
                io_  = next((f.offset for f in msg.fields
                             if f.name in ('intensity', 'reflectivity')), None)
                if xo is None:
                    continue
                for idx in range(n):
                    base = idx * step
                    x, y, z = struct.unpack_from('fff', raw, base + xo)
                    if x != x or y != y or z != z:   # NaN
                        continue
                    inten = struct.unpack_from('f', raw, base + io_)[0] if io_ is not None else 0.0
                    all_xyz.append([x, y, z])
                    all_i.append(inten)

        if not all_xyz:
            raise RuntimeError("No points loaded from bag.")
        return np.array(all_xyz, dtype=np.float32), np.array(all_i, dtype=np.float32)

    @staticmethod
    def _resolve_msg_class(msg_type_str: str):
        try:
            return get_message(msg_type_str)
        except ModuleNotFoundError as exc:
            if 'CustomMsg' in msg_type_str and 'livox_ros_driver' in msg_type_str:
                try:
                    return get_message('livox_ros_driver2/msg/CustomMsg')
                except Exception as fallback_exc:
                    raise RuntimeError(
                        "bag 使用 Livox CustomMsg，但当前 Python 环境缺少对应消息包。\n"
                        f"原始类型: {msg_type_str}\n"
                        "请确认已安装并 source livox_ros_driver2，或将 bag 转成 sensor_msgs/msg/PointCloud2。\n"
                        f"底层错误: {fallback_exc}"
                    ) from fallback_exc
            raise RuntimeError(
                f"无法加载消息类型 {msg_type_str}。\n"
                "请确认已 source 录包时使用的 ROS2 消息包，或将数据转换为 PointCloud2。\n"
                f"底层错误: {exc}"
            ) from exc


# ── CalibWorker ───────────────────────────────────────────────────────────────

class CalibWorker(QThread):
    """Background thread: writes params YAML, runs ros2 executable, streams log."""
    log_line = pyqtSignal(str)
    completed = pyqtSignal(int)

    def __init__(self, params: Dict, mode: str = 'single'):
        super().__init__()
        self.params   = params
        self.mode     = mode          # 'single' | 'multi'
        self._process: Optional[subprocess.Popen] = None
        self._aborted = False

    def abort(self):
        self._aborted = True
        if self._process:
            try:
                self._process.kill()
            except Exception:
                pass

    def run(self):
        if self._aborted:
            self.completed.emit(-2)
            return
        resolved = LOCATOR.resolve_params_paths(self.params)

        # Write params to a temporary YAML file
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.yaml', prefix='fast_calib_', delete=False
        ) as tmp:
            yaml.dump(wrap_ros2_params(resolved), tmp, default_flow_style=False)
            tmp_path = tmp.name

        exe = 'fast_calib' if self.mode == 'single' else 'multi_fast_calib'
        rc = -1
        try:
            cmd, info = LOCATOR.build_run_command(exe, tmp_path)
            self.log_line.emit(info)
            self.log_line.emit(f"[GUI] Command: {' '.join(cmd)}")
            self._process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                env=os.environ.copy(),
                bufsize=1,
            )
            if self._aborted:
                self._process.kill()
            for line in iter(self._process.stdout.readline, ''):
                if self._aborted:
                    break
                self.log_line.emit(line.rstrip())
            self._process.wait()
            rc = self._process.returncode if not self._aborted else -2
        except FileNotFoundError as exc:
            self.log_line.emit(f"[GUI] ERROR: {exc}")
        except Exception as exc:
            self.log_line.emit(f"[GUI] ERROR: {exc}")
        finally:
            if self._process is not None and self._process.stdout is not None:
                self._process.stdout.close()
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        self.completed.emit(rc)


# ── ImageViewer ───────────────────────────────────────────────────────────────

class ImageViewer(QScrollArea):
    """Scrollable, zoomable QLabel-based image display."""

    def __init__(self, placeholder: str = "No image loaded", parent=None):
        super().__init__(parent)
        self._label = PreviewLabel(placeholder)
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setWidget(self._label)
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignCenter)
        self._pixmap_orig: Optional[QPixmap] = None
        self._scale = 1.0
        self.setFrameShape(QFrame.NoFrame)
        self._label.resize(self.viewport().size())

    def set_image(self, img_bgr: np.ndarray, preserve_view: bool = False):
        self._pixmap_orig = cv2_to_qpixmap(img_bgr)
        if not preserve_view:
            self._scale = 1.0
        self._refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._pixmap_orig is None:
            self._label.resize(self.viewport().size())

    def set_placeholder(self, text: str):
        self._pixmap_orig = None
        self._label.clear()
        self._label.setText(text)
        self._label.resize(self.viewport().size())

    def load_file(self, path: str) -> bool:
        img = read_image_bgr(path)
        if img is not None:
            self.set_image(img)
            return True
        return False

    def fit(self):
        if self._pixmap_orig is None:
            return
        vp = self.viewport().size()
        pm = self._pixmap_orig.size()
        self._scale = min(vp.width() / pm.width(), vp.height() / pm.height())
        self._refresh()

    def zoom_in(self):
        self._scale = min(self._scale * 1.25, 12.0)
        self._refresh()

    def zoom_out(self):
        self._scale = max(self._scale / 1.25, 0.04)
        self._refresh()

    def _refresh(self):
        if self._pixmap_orig is None:
            return
        w = int(self._pixmap_orig.width()  * self._scale)
        h = int(self._pixmap_orig.height() * self._scale)
        pm = self._pixmap_orig.scaled(
            w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        self._label.setPixmap(pm)
        self._label.resize(pm.size())

    def wheelEvent(self, event):
        if event.angleDelta().y() > 0:
            self.zoom_in()
        else:
            self.zoom_out()


class PointCloudLoadWorker(QThread):
    loaded = pyqtSignal(object, object, str)
    failed = pyqtSignal(str, str)

    def __init__(self, pcd_path: str, max_points: int = 130000, parent=None):
        super().__init__(parent)
        self.pcd_path = pcd_path
        self.max_points = max_points
        try:
            stat = os.stat(pcd_path)
            self.signature = (stat.st_size, stat.st_mtime_ns)
        except OSError:
            self.signature = None

    def run(self):
        try:
            points, colors = load_point_cloud_sample(self.pcd_path, self.max_points)
            self.loaded.emit(points, colors, self.pcd_path)
        except Exception as exc:
            self.failed.emit(str(exc), self.pcd_path)


class OverlayRenderWorker(QThread):
    rendered = pyqtSignal(int, object, str)

    def __init__(self, revision, params, points, undistort, parent=None):
        super().__init__(parent)
        self.revision, self.params = revision, dict(params)
        self.points, self.undistort = points, undistort

    def run(self):
        p = self.params
        try:
            K = np.array([[p['fx'], 0, p['cx']], [0, p['fy'], p['cy']], [0, 0, 1]], dtype=np.float64)
            D = np.array([p['k1'], p['k2'], p['p1'], p['p2'], 0.0], dtype=np.float64)
            overlay = render_cloud_overlay(p['image_path'], '', K, D,
                                           undistort=self.undistort, points=self.points)
            self.rendered.emit(self.revision, overlay, '' if overlay is not None else '图像或点云无法读取')
        except Exception as exc:
            self.rendered.emit(self.revision, None, str(exc))


def preview_file_signature(path):
    """Capture both standalone files and split rosbag2 storage files."""
    root = Path(path)
    if root.is_dir():
        paths = sorted(p for p in root.iterdir() if p.suffix.lower() in (".yaml", ".db3", ".mcap"))
    else:
        paths = [root]
    return tuple((str(p.resolve()), p.stat().st_mtime_ns, p.stat().st_size) for p in paths)


class ManualExtrinsicPreviewWorker(QThread):
    rendered = pyqtSignal(object)

    def __init__(self, request, cache, parent=None):
        super().__init__(parent)
        self.request = request
        self.cache = dict(cache)

    def run(self):
        req, cache = self.request, self.cache
        result = {"revision": req["revision"], "source_revision": req["source_revision"], "cache": cache, "overlay": None, "error": None}
        try:
            cloud_key = (preview_file_signature(req["bag"]), req["topic"], req["max_points"])
            if cloud_key != cache.get("cloud_key"):
                points, _, info = read_bag_point_cloud_sample(req["bag"], req["topic"], req["max_points"])
                cache.update(cloud_key=cloud_key, points=points, bag_info=info)
            raw_key = preview_file_signature(req["image"])
            if raw_key != cache.get("raw_key"):
                raw_image = read_image_bgr(req["image"])
                if raw_image is None:
                    raise RuntimeError("图片无法读取。")
                cache.update(raw_key=raw_key, raw_image=raw_image)
            image_key = (raw_key, req["K"].tobytes(), req["D"].tobytes(), req["undistort"])
            if image_key != cache.get("image_key"):
                base = cache["raw_image"]
                if req["undistort"]:
                    base = cv2.undistort(base, req["K"], req["D"])
                cache.update(image_key=image_key, base_image=base)
            if self.isInterruptionRequested():
                return
            overlay, stats = render_manual_extrinsic_overlay(
                req["image"], cache["points"], req["K"], req["D"], req["R"], req["t"],
                undistort=req["undistort"], dot_radius=req["radius"], prepared_image=cache["base_image"])
            result.update(overlay=overlay, stats={**cache["bag_info"], **stats},
                          matrix=matrix4_text(req["R"], req["t"]), image_key=image_key)
        except Exception as exc:
            result["error"] = str(exc)
        finally:
            self.rendered.emit(result)


class ManualExtrinsicPreviewDialog(QDialog):
    """Incremental six-axis controls with one cached, latest-request renderer."""

    def __init__(self, params, current_result=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("手动外参调节 · Camera-FLU in LiDAR")
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1240, available.width()-24), min(760, available.height()-48))
        self._current_result = current_result
        self._worker = None
        self._topic_worker = None
        self._cache = {}
        self._revision = 0
        self._source_revision = 0
        self._displayed_revision = -1
        self._pending_render = False
        self._controls_ready = False
        self._closing = False
        self._last_rendered_image_key = None
        self._render_result = None
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(100)
        self._preview_timer.timeout.connect(self._render_preview)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        heading = QHBoxLayout()
        title = QLabel("手动外参调节")
        title.setObjectName("sectionTitle")
        heading.addWidget(title)
        heading.addStretch()
        badge = QLabel("人工预览 · 不参与自动质量判定")
        badge.setObjectName("statusBadge")
        heading.addWidget(badge)
        root.addLayout(heading)
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(12)
        root.addWidget(split, 1)
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 2, 0)
        left_lay.setSpacing(10)
        left_scroll.setWidget(left)
        left_scroll.setMinimumWidth(355)
        split.addWidget(left_scroll)
        self._ext_spins = {}
        self._dial_configs = {}
        for kind, title, keys, unit, steps in (
            ("translation", "平移 · XYZ", ("x", "y", "z"), "m", (0.001, 0.01, 0.1)),
            ("rotation", "旋转 · RPY", ("roll", "pitch", "yaw"), "°", (0.01, 0.1, 1.0)),
        ):
            left_lay.addWidget(self._create_axis_dial(title, kind, keys, unit, steps))
        hint = QLabel("Camera-FLU：X 前 / Y 左 / Z 上\n旋钮增量调节当前轴，数值框可精确输入。")
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        left_lay.addWidget(hint)
        self._load_result_btn = QPushButton("恢复当前标定结果")
        self._load_result_btn.clicked.connect(lambda: self._load_current_result())
        self._render_btn = QPushButton("刷新投影")
        self._render_btn.setObjectName("primaryActionBtn")
        self._render_btn.clicked.connect(self._refresh_requested)
        self._copy_btn = QPushButton("复制 T_cam_lidar")
        self._copy_btn.clicked.connect(self._copy_matrix)
        left_lay.addStretch()

        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        split.addWidget(right)
        tabs = QTabWidget()
        right_lay.addWidget(tabs, 1)
        preview = QWidget()
        preview_lay = QVBoxLayout(preview)
        preview_lay.setContentsMargins(0, 8, 0, 0)
        controls = QHBoxLayout()
        self._max_points_spin = QSpinBox()
        self._max_points_spin.setRange(1000, 1000000)
        self._max_points_spin.setSingleStep(10000)
        self._max_points_spin.setValue(130000)
        self._dot_radius_spin = QSpinBox()
        self._dot_radius_spin.setRange(0, 10)
        self._dot_radius_spin.setValue(2)
        self._undistort_cb = QCheckBox("去畸变")
        self._undistort_cb.setChecked(True)
        controls.addWidget(QLabel("采样点数"))
        controls.addWidget(self._max_points_spin)
        controls.addWidget(QLabel("点半径"))
        controls.addWidget(self._dot_radius_spin)
        controls.addWidget(self._undistort_cb)
        controls.addStretch()
        fit_btn = QPushButton("适应")
        fit_btn.clicked.connect(lambda: self._viewer.fit())
        controls.addWidget(fit_btn)
        preview_lay.addLayout(controls)
        self._viewer = ImageViewer("观察六轴调节效果\n准备数据后转动旋钮，投影会自动更新")
        preview_lay.addWidget(self._viewer, 1)
        tabs.addTab(preview, "投影预览")

        data_page = QWidget()
        data_lay = QVBoxLayout(data_page)
        data_form = QFormLayout()
        self._bag_edit = PathEdit("bag")
        self._image_edit = PathEdit("image")
        self._bag_edit.setText(str(params.get("bag_path", "")))
        self._image_edit.setText(str(params.get("image_path", "")))
        self._topic_combo = QComboBox()
        self._topic_combo.setEditable(True)
        self._topic_combo.addItem(str(params.get("lidar_topic", "")))
        self._topic_edit = self._topic_combo.lineEdit()
        for caption, edit, callback in (("Bag", self._bag_edit, self._browse_bag), ("图像", self._image_edit, self._browse_image)):
            btn = QPushButton("选择")
            btn.clicked.connect(callback)
            data_form.addRow(caption, self._path_row(edit, btn))
        self._auto_topic_btn = QPushButton("识别")
        self._auto_topic_btn.clicked.connect(self._auto_topic)
        data_form.addRow("Topic", self._path_row(self._topic_combo, self._auto_topic_btn))
        data_lay.addLayout(data_form)
        intr_grp = QGroupBox("相机内参 · 从主界面加载")
        intr_layout = QGridLayout(intr_grp)
        self._intrinsic_edits = {}
        for index, key in enumerate(("fx", "fy", "cx", "cy", "k1", "k2", "p1", "p2")):
            row, col = divmod(index, 2)
            edit = QLineEdit(f"{float(params.get(key, 0)):.9f}")
            edit.setReadOnly(True)
            self._intrinsic_edits[key] = edit
            intr_layout.addWidget(QLabel(key), row, col*2)
            intr_layout.addWidget(edit, row, col*2+1)
        data_lay.addWidget(intr_grp)
        data_lay.addStretch()
        data_scroll = QScrollArea()
        data_scroll.setWidgetResizable(True)
        data_scroll.setWidget(data_page)
        tabs.addTab(data_scroll, "数据与内参")
        self._status = QPlainTextEdit()
        self._status.setReadOnly(True)
        self._status.setMaximumHeight(106)
        self._status.setObjectName("logOutput")
        self._status.setPlainText("内部投影：LiDAR 点 → camera optical frame。\n请先核对数据，或加载自动标定结果进行微调。")
        right_lay.addWidget(self._status)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.reject)
        footer = QHBoxLayout()
        footer.addWidget(self._load_result_btn)
        footer.addWidget(self._copy_btn)
        footer.addWidget(self._render_btn)
        footer.addStretch()
        footer.addWidget(close_btn)
        root.addLayout(footer)
        split.setSizes([365, 830])

        for edit in (self._bag_edit, self._image_edit, self._topic_edit):
            edit.textChanged.connect(self._source_changed)
        for control in (self._max_points_spin, self._dot_radius_spin):
            control.valueChanged.connect(self._source_changed)
        self._undistort_cb.toggled.connect(self._source_changed)
        if current_result:
            self._load_current_result(silent=True)
        self._controls_ready = True

    def _create_axis_dial(self, title, kind, keys, unit, steps):
        card = QGroupBox(title)
        layout = QVBoxLayout(card)
        layout.setSpacing(8)
        selector = QButtonGroup(card)
        selector.setExclusive(True)
        row = QHBoxLayout()
        buttons = {}
        for index, key in enumerate(keys):
            button = QPushButton(key.upper())
            button.setToolTip("使能 " + key.upper() + " 轴")
            button.setObjectName("axisEnableButton")
            button.setCheckable(True)
            button.setChecked(index == 0)
            selector.addButton(button)
            button.toggled.connect(lambda checked, k=key, group=kind: self._on_dial_axis_selected(group, k, checked))
            row.addWidget(button)
            buttons[key] = button
        layout.addLayout(row)
        control_row = QHBoxLayout()
        dial = InstrumentDial()
        dial.setRange(0, 119)
        dial.setWrapping(True)
        dial.setNotchesVisible(True)
        dial.setFixedSize(100, 100)
        dial.setSingleStep(1)
        dial.setPageStep(10)
        control_row.addWidget(dial)
        fields = QFormLayout()
        for key in keys:
            spin = CommitSpinBox()
            spin.setDecimals(6)
            spin.setRange(-100, 100) if kind == "translation" else spin.setRange(-360, 360)
            spin.setSingleStep(steps[1])
            spin.setMinimumWidth(130)
            self._ext_spins[key] = spin
            spin.valueChanged.connect(lambda _v, group=kind: self._on_extrinsic_changed(group))
            fields.addRow(key.upper(), spin)
        control_row.addLayout(fields, 1)
        layout.addLayout(control_row)
        step_row = QHBoxLayout()
        label = QLabel()
        label.setObjectName("hintLabel")
        step_row.addWidget(label, 1)
        step_combo = QComboBox()
        for value in steps:
            step_combo.addItem(f"{value:g} {unit} / 格", value)
        step_combo.setCurrentIndex(1)
        step_combo.currentIndexChanged.connect(lambda _i, group=kind: self._on_step_changed(group))
        step_row.addWidget(step_combo)
        layout.addLayout(step_row)
        self._dial_configs[kind] = {"active": keys[0], "keys": keys, "dial": dial,
            "last": dial.value(), "label": label, "buttons": buttons, "group": selector,
            "step": step_combo, "unit": unit}
        dial.valueChanged.connect(lambda value, group=kind: self._on_dial_value_changed(group, value))
        dial.sliderReleased.connect(self._release_dial)
        self._update_dial_label(kind)
        return card

    def _on_step_changed(self, kind):
        config = self._dial_configs[kind]
        for key in config["keys"]:
            self._ext_spins[key].setSingleStep(config["step"].currentData())

    def _on_dial_axis_selected(self, kind, key, checked):
        if not checked or kind not in self._dial_configs:
            return
        config = self._dial_configs[kind]
        config["active"] = key
        config["last"] = config["dial"].value()
        self._update_dial_label(kind)

    def _on_dial_value_changed(self, kind, value):
        config = self._dial_configs[kind]
        delta = value - config["last"]
        if delta > 60:
            delta -= 120
        elif delta < -60:
            delta += 120
        config["last"] = value
        spin = self._ext_spins[config["active"]]
        spin.setValue(spin.value() + delta * config["step"].currentData())

    def _on_extrinsic_changed(self, kind):
        if kind in self._dial_configs:
            self._update_dial_label(kind)
        self._schedule_preview()

    def _update_dial_label(self, kind):
        config = self._dial_configs[kind]
        key = config["active"]
        config["label"].setText(f'{key.upper()} {self._ext_spins[key].value():+.4f} {config["unit"]}')

    def _schedule_preview(self, *_args):
        if not self._controls_ready or self._closing:
            return
        self._revision += 1
        self._pending_render = True
        # Throttle, not debounce: continuous dragging still produces frames.
        if not self._preview_timer.isActive() and self._worker is None:
            self._preview_timer.start()

    def _source_changed(self, *_args):
        self._source_revision += 1
        self._schedule_preview()

    def _release_dial(self):
        if self._pending_render and self._worker is None and not self._preview_timer.isActive():
            self._preview_timer.start()

    def _refresh_requested(self):
        self._schedule_preview()

    @staticmethod
    def _path_row(edit, button):
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(edit, 1)
        layout.addWidget(button)
        return widget

    def _browse_bag(self):
        path = QFileDialog.getExistingDirectory(self, "选择 rosbag2 目录")
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "选择 rosbag2 文件", "", "Rosbag2 (*.db3 *.mcap)")
        if path:
            self._bag_edit.setText(path)

    def _browse_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择对应图像", "", "Images (*.png *.jpg *.jpeg *.bmp)")
        if path:
            self._image_edit.setText(path)

    def _auto_topic(self):
        if self._topic_worker:
            return
        self._auto_topic_btn.setEnabled(False)
        worker = TopicScanWorker(self._bag_edit.text().strip(), self)
        self._topic_worker = worker
        worker.topics_ready.connect(self._topics_ready)
        worker.finished.connect(self._topics_finished)
        worker.start()

    def _topics_ready(self, topics, error):
        if self._closing or self._topic_worker.bag != self._bag_edit.text().strip():
            return
        if error:
            self._set_status(error)
            return
        names = [name for name, kind in topics if "PointCloud2" in kind or "CustomMsg" in kind]
        if names:
            current = self._topic_edit.text()
            self._topic_combo.clear()
            self._topic_combo.addItems(names)
            self._topic_combo.setCurrentText(current if current in names else names[0])
            self._set_status(f"识别到 {len(names)} 个点云话题。")
        else:
            self._set_status("没有可用的点云话题。")

    def _topics_finished(self):
        self._topic_worker.deleteLater()
        self._topic_worker = None
        self._auto_topic_btn.setEnabled(True)

    def _intrinsics(self):
        vals = {key: float(edit.text()) for key, edit in self._intrinsic_edits.items()}
        K = np.array([[vals["fx"], 0, vals["cx"]], [0, vals["fy"], vals["cy"]], [0, 0, 1]], dtype=np.float64)
        D = np.array([vals["k1"], vals["k2"], vals["p1"], vals["p2"], 0.0])
        return K, D

    def _manual_transform(self):
        t = np.array([self._ext_spins[k].value() for k in ("x", "y", "z")])
        angles = np.deg2rad([self._ext_spins[k].value() for k in ("roll", "pitch", "yaw")])
        R = rpy_to_matrix(*angles)
        Rc, tc = cam_lidar_from_lidar_camera_flu(R, t)
        return Rc, tc, R, t

    def _load_current_result(self, silent=False):
        if not self._current_result:
            if not silent:
                self._set_status("尚无自动标定结果。可以直接输入初始位姿。")
            return
        flu = camera_flu_transforms(self._current_result["R"], self._current_result["t"])
        values = [*flu["t_lidar_flu"], *np.rad2deg(rotation_to_rpy(flu["R_lidar_flu"]))]
        for key, value in zip(("x", "y", "z", "roll", "pitch", "yaw"), values):
            self._ext_spins[key].setValue(float(value))
        self._set_status("已恢复当前标定结果。")
        self._schedule_preview()

    def _copy_matrix(self):
        R, t, _, _ = self._manual_transform()
        QApplication.clipboard().setText(matrix4_text(R, t, precision=8))
        self._set_status("已复制 T_cam_lidar 4×4 矩阵。")

    def _render_preview(self):
        if self._closing or self._worker is not None:
            return
        self._pending_render = False
        bag, image, topic = (self._bag_edit.text().strip(), self._image_edit.text().strip(), self._topic_edit.text().strip())
        if not os.path.exists(bag) or not os.path.isfile(image) or not topic:
            self._set_status("请在「数据与内参」中设置有效的 bag、图像和点云话题。")
            return
        try:
            K, D = self._intrinsics()
            R, t, _, _ = self._manual_transform()
            if not np.isfinite(K).all() or not np.isfinite(D).all() or K[0, 0] <= 0 or K[1, 1] <= 0:
                raise ValueError("相机内参无效。")
        except (ValueError, TypeError) as exc:
            self._set_status(str(exc))
            return
        req = dict(revision=self._revision, source_revision=self._source_revision,
                   bag=bag, image=image, topic=topic, K=K, D=D, R=R, t=t,
                   max_points=self._max_points_spin.value(), radius=self._dot_radius_spin.value(),
                   undistort=self._undistort_cb.isChecked())
        self._render_result = None
        worker = ManualExtrinsicPreviewWorker(req, self._cache, self)
        self._worker = worker
        worker.rendered.connect(self._on_render_result)
        worker.finished.connect(self._on_render_thread_finished)
        worker.start()

    def _on_render_result(self, result):
        self._render_result = result

    def _on_render_thread_finished(self):
        worker = self._worker
        self._worker = None
        worker.deleteLater()
        result = self._render_result
        if self._closing:
            return
        if result:
            # Assets belong to their captured file signatures, even after a failed projection.
            self._cache = result["cache"]
            if result["source_revision"] == self._source_revision and result["revision"] > self._displayed_revision:
                self._displayed_revision = result["revision"]
                if result["error"]:
                    self._set_status("暂无法投影：" + result["error"] + "\n可继续调节外参或检查数据。")
                else:
                    same_image = result["image_key"] == self._last_rendered_image_key
                    self._viewer.set_image(result["overlay"], preserve_view=same_image)
                    if not same_image:
                        self._viewer.fit()
                    self._last_rendered_image_key = result["image_key"]
                    stats = result["stats"]
                    state = "投影更新中" if self._pending_render else "投影已更新"
                    self._set_status(
                        f'{state} · 采样 {stats.get("sampled_points", 0):,} 点 · 图像内 {stats["inside_points"]:,} 点\n'
                        + "T_cam_lidar:\n" + result["matrix"])
        if self._pending_render:
            self._preview_timer.start()

    def _set_status(self, text):
        self._status.setPlainText(text)

    def done(self, result):
        self._closing = True
        self._preview_timer.stop()
        for worker in (self._worker, self._topic_worker):
            if worker is not None:
                worker.requestInterruption()
        if self._worker or self._topic_worker:
            self._set_status("正在结束后台任务…")
            QTimer.singleShot(100, lambda: self.done(result))
            return
        super().done(result)

    def closeEvent(self, event):
        self.reject()
        event.ignore() if self._worker or self._topic_worker else event.accept()


class InteractivePointCloudWidget(QWidget):
    """Embedded point-cloud viewer with mouse rotate/pan/zoom."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(300, 120)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self._points: Optional[np.ndarray] = None
        self._colors: Optional[np.ndarray] = None
        self._pixmap: Optional[QPixmap] = None
        self._render_bg = None
        self._last_pos = None
        self._rotation = np.eye(3, dtype=np.float32)
        self._zoom = 1.0
        self._point_size = 2
        self._pan = np.array([0.0, 0.0], dtype=np.float64)
        self._status = "运行或加载结果后查看三维点云"

    def load_pcd(self, pcd_path: str, max_points: int = 130000) -> bool:
        try:
            points, colors = load_point_cloud_sample(pcd_path, max_points)
            self.set_cloud_data(points, colors, pcd_path)
            return True
        except Exception as exc:
            self._status = f"Failed to load point cloud: {exc}"
            self._points = None
            self._pixmap = None
            self.update()
            return False

    def set_status(self, status: str):
        self._status = status
        self.update()

    def clear(self, status="当前结果暂无三维点云"):
        self._points = self._colors = self._pixmap = None
        self._render_bg = None
        self.set_status(status)

    def set_cloud_data(
        self,
        points: np.ndarray,
        colors: Optional[np.ndarray],
        source: str,
    ):
        points = np.asarray(points, dtype=np.float32)
        center = np.median(points, axis=0)
        points = points - center
        radius = float(np.percentile(np.linalg.norm(points, axis=1), 96))
        if radius <= 1e-6:
            radius = 1.0
        self._points = points / radius
        self._colors = (
            np.clip(colors[:, ::-1] * 255, 0, 255).astype(np.uint8)
            if colors is not None else None
        )
        self._status = f"{source}  ·  {len(self._points):,} 个采样点"
        self.reset_view()

    def reset_view(self):
        self._rotation = self._rotation_y(-0.75) @ self._rotation_x(0.35)
        self._zoom = 1.0
        self._pan[:] = 0.0
        self._render()
        self.update()

    def front_view(self):
        self._rotation = self._rotation_x(np.pi)
        self._zoom = 1.0
        self._pan[:] = 0.0
        self._render()
        self.update()

    def back_view(self):
        self._rotation = np.eye(3, dtype=np.float32)
        self._zoom = 1.0
        self._pan[:] = 0.0
        self._render()
        self.update()

    def zoom_in(self):
        self._zoom = min(self._zoom * 1.18, 25.0)
        self._render()
        self.update()

    def zoom_out(self):
        self._zoom = max(self._zoom / 1.18, 0.05)
        self._render()
        self.update()

    def set_point_size(self, size: int):
        self._point_size = int(np.clip(size, 1, 6))
        self._render()
        self.update()

    def fit(self):
        self.reset_view()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._render()

    def paintEvent(self, event):
        if self._render_bg != theme_color("input").name():
            self._render()
        painter = QPainter(self)
        painter.fillRect(self.rect(), theme_color("input"))
        if self._pixmap is not None:
            painter.drawPixmap(0, 0, self._pixmap)
        painter.setPen(theme_color("muted"))
        painter.drawText(
            12,
            22,
            "左键旋转 · 右键/中键平移 · 滚轮缩放",
        )
        painter.setPen(theme_color("muted"))
        painter.drawText(12, self.height() - 12, painter.fontMetrics().elidedText(
            self._status, Qt.ElideMiddle, max(1, self.width() - 24)))

    def mousePressEvent(self, event):
        self._last_pos = event.pos()

    def mouseMoveEvent(self, event):
        if self._last_pos is None:
            self._last_pos = event.pos()
            return
        dx = event.x() - self._last_pos.x()
        dy = event.y() - self._last_pos.y()
        if event.buttons() & Qt.LeftButton:
            delta = self._rotation_x(dy * 0.008) @ self._rotation_y(dx * 0.008)
            self._rotation = delta @ self._rotation
            # Re-orthogonalize occasionally to prevent drag accumulation drift.
            u, _, vh = np.linalg.svd(self._rotation)
            self._rotation = (u @ vh).astype(np.float32)
        elif event.buttons() & (Qt.RightButton | Qt.MiddleButton):
            self._pan += np.array([dx, dy], dtype=np.float64)
        self._last_pos = event.pos()
        self._render()
        self.update()

    def mouseReleaseEvent(self, event):
        self._last_pos = None

    def wheelEvent(self, event):
        if event.angleDelta().y() > 0:
            self.zoom_in()
        else:
            self.zoom_out()

    def _render(self):
        w = max(32, self.width())
        h = max(32, self.height())
        background = theme_color("input")
        self._render_bg = background.name()
        img = np.empty((h, w, 3), dtype=np.uint8)
        img[:] = (background.blue(), background.green(), background.red())
        if self._points is None or len(self._points) == 0:
            self._pixmap = cv2_to_qpixmap(img)
            return

        pts = self._points @ self._rotation.T

        scale = min(w, h) * 0.42 * self._zoom
        u = (pts[:, 0] * scale + w * 0.5 + self._pan[0]).astype(np.int32)
        v = (-pts[:, 1] * scale + h * 0.5 + self._pan[1]).astype(np.int32)
        inside = (u >= 0) & (u < w) & (v >= 0) & (v < h)
        if not inside.any():
            self._pixmap = cv2_to_qpixmap(img)
            return
        u, v, z = u[inside], v[inside], pts[:, 2][inside]
        # Viewer looks along +Z: draw far points first so near points remain visible.
        order = np.argsort(z)[::-1]
        u, v, z = u[order], v[order], z[order]
        if self._colors is not None:
            bgr = self._colors[inside][order]
        else:
            bgr = depth_colormap(z)
        offset_start = -((self._point_size - 1) // 2)
        offset_end = self._point_size // 2
        for dy in range(offset_start, offset_end + 1):
            for dx in range(offset_start, offset_end + 1):
                shifted_u = u + dx
                shifted_v = v + dy
                valid = (
                    (shifted_u >= 0) & (shifted_u < w)
                    & (shifted_v >= 0) & (shifted_v < h)
                )
                img[shifted_v[valid], shifted_u[valid]] = bgr[valid]
        self._pixmap = cv2_to_qpixmap(img)

    @staticmethod
    def _rotation_x(angle: float) -> np.ndarray:
        c, s = np.cos(angle), np.sin(angle)
        return np.array(
            [[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]],
            dtype=np.float32,
        )

    @staticmethod
    def _rotation_y(angle: float) -> np.ndarray:
        c, s = np.cos(angle), np.sin(angle)
        return np.array(
            [[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]],
            dtype=np.float32,
        )


class TransformFrameWidget(QWidget):
    """RViz-like TF preview: LiDAR frame as world, camera frame from calibration."""

    AXIS_COLORS = {
        "x": QColor(244, 94, 94),
        "y": QColor(73, 192, 116),
        "z": QColor(82, 148, 235),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(300, 120)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self._rotation = self._rotation_y(-0.85) @ self._rotation_x(0.45)
        self._zoom = 1.0
        self._pan = np.array([0.0, 0.0], dtype=np.float64)
        self._last_pos = None
        self._R_lidar_camera: Optional[np.ndarray] = None
        self._R_lidar_camera_flu: Optional[np.ndarray] = None
        self._t_lidar_camera: Optional[np.ndarray] = None
        self._axis_len = 0.35
        self._status = "Load calibration result to view LiDAR and camera TF"
        self._numeric_summary = ""
        self._details = False

    def set_details(self, enabled):
        self._details = bool(enabled)
        self.update()

    def set_transform(self, R_cam_lidar: np.ndarray, t_cam_lidar: np.ndarray, source: str = ""):
        R = np.asarray(R_cam_lidar, dtype=np.float64).reshape(3, 3)
        t = np.asarray(t_cam_lidar, dtype=np.float64).reshape(3)
        self._R_lidar_camera = R.T
        flu = camera_flu_transforms(R, t)
        self._R_lidar_camera_flu = flu["R_lidar_flu"]
        self._t_lidar_camera = -(R.T @ t)
        baseline = float(np.linalg.norm(self._t_lidar_camera))
        self._axis_len = max(0.18, min(0.8, baseline * 0.65 if baseline > 1e-6 else 0.35))
        xyz = self._t_lidar_camera
        self._status = (
            f"相机原点在 LiDAR 中："
            f"x={xyz[0]:+.3f} m, y={xyz[1]:+.3f} m, z={xyz[2]:+.3f} m"
        )
        if source:
            self._status += f"    ({source})"
        self._numeric_summary = format_tf_numeric_summary(R, t, source)
        self.fit()

    def clear(self, status: str = "Load calibration result to view LiDAR and camera TF"):
        self._R_lidar_camera = None
        self._R_lidar_camera_flu = None
        self._t_lidar_camera = None
        self._status = status
        self._numeric_summary = ""
        self.update()

    def numeric_summary(self) -> str:
        return self._numeric_summary or self._status

    def fit(self):
        self._rotation = self._rotation_y(-0.85) @ self._rotation_x(0.45)
        self._zoom = 1.0
        self._pan[:] = 0.0
        self.update()

    def zoom_in(self):
        self._zoom = min(self._zoom * 1.18, 25.0)
        self.update()

    def zoom_out(self):
        self._zoom = max(self._zoom / 1.18, 0.05)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), theme_color("input"))
        painter.setPen(theme_color("muted"))
        painter.drawText(
            12,
            22,
            "左键旋转 · 右键/中键平移 · 滚轮缩放",
        )
        if self._R_lidar_camera is None or self._R_lidar_camera_flu is None or self._t_lidar_camera is None:
            painter.drawText(self.rect(), Qt.AlignCenter, "运行或加载结果后查看坐标关系")
            painter.drawText(12, self.height() - 12, self._status)
            return

        self._draw_lidar_block(painter)
        self._draw_camera_cone(painter)
        self._draw_connection(painter)
        if self._details:
            self._draw_orthogonal_dimension_lines(painter)
            self._draw_orientation_angle_guides(painter)
        self._draw_frame(painter, np.eye(3), np.zeros(3), "LiDAR/MID360", label_offset=-10)
        self._draw_frame(painter, self._R_lidar_camera_flu, self._t_lidar_camera, "Camera-FLU", label_offset=14)
        self._draw_legend(painter)
        painter.setPen(theme_color("muted"))
        painter.drawText(12, self.height() - 12, painter.fontMetrics().elidedText(
            self._status, Qt.ElideMiddle, max(1, self.width() - 24)))

    def mousePressEvent(self, event):
        self._last_pos = event.pos()

    def mouseMoveEvent(self, event):
        if self._last_pos is None:
            self._last_pos = event.pos()
            return
        dx = event.x() - self._last_pos.x()
        dy = event.y() - self._last_pos.y()
        if event.buttons() & Qt.LeftButton:
            delta = self._rotation_x(dy * 0.008) @ self._rotation_y(dx * 0.008)
            self._rotation = delta @ self._rotation
            u, _, vh = np.linalg.svd(self._rotation)
            self._rotation = (u @ vh).astype(np.float32)
        elif event.buttons() & (Qt.RightButton | Qt.MiddleButton):
            self._pan += np.array([dx, dy], dtype=np.float64)
        self._last_pos = event.pos()
        self.update()

    def mouseReleaseEvent(self, event):
        self._last_pos = None

    def wheelEvent(self, event):
        if event.angleDelta().y() > 0:
            self.zoom_in()
        else:
            self.zoom_out()

    def _draw_frame(self, painter: QPainter, R: np.ndarray, origin: np.ndarray, name: str, label_offset: int):
        origin_2d = self._project_one(origin)
        painter.setPen(QPen(theme_color("text"), 2))
        painter.drawEllipse(origin_2d[0] - 4, origin_2d[1] - 4, 8, 8)
        painter.drawText(origin_2d[0] + 8, origin_2d[1] + label_offset, name)
        for idx, axis in enumerate(("x", "y", "z")):
            end = origin + R[:, idx] * self._axis_len
            end_2d = self._project_one(end)
            color = self.AXIS_COLORS[axis]
            painter.setPen(QPen(color, 3))
            painter.drawLine(origin_2d[0], origin_2d[1], end_2d[0], end_2d[1])
            self._draw_arrow_head(painter, origin_2d, end_2d, color)
            painter.drawText(end_2d[0] + 4, end_2d[1] - 4, f"{name[0]}-{axis.upper()}")

    def _draw_connection(self, painter: QPainter):
        lidar = self._project_one(np.zeros(3))
        cam = self._project_one(self._t_lidar_camera)
        painter.setPen(QPen(theme_color("muted"), 1, Qt.DashLine))
        painter.drawLine(lidar[0], lidar[1], cam[0], cam[1])

    def _draw_lidar_block(self, painter: QPainter):
        s = self._axis_len * 0.22
        sx, sy, sz = s * 1.20, s * 0.95, s * 0.75
        corners = np.array(
            [
                [x, y, z]
                for x in (-sx, sx)
                for y in (-sy, sy)
                for z in (-sz, sz)
            ],
            dtype=np.float64,
        )
        projected = [self._project_one(p) for p in corners]
        edge_pairs = [
            (0, 1), (0, 2), (0, 4), (3, 1), (3, 2), (3, 7),
            (5, 1), (5, 4), (5, 7), (6, 2), (6, 4), (6, 7),
        ]
        painter.setPen(QPen(theme_color("accent"), 2))
        fill = theme_color("accent")
        fill.setAlpha(70)
        painter.setBrush(fill)
        front_face = QPolygon([QPoint(*projected[i]) for i in (4, 5, 7, 6)])
        painter.drawPolygon(front_face)
        for a, b in edge_pairs:
            painter.drawLine(projected[a][0], projected[a][1], projected[b][0], projected[b][1])

    def _draw_camera_cone(self, painter: QPainter):
        if self._R_lidar_camera_flu is None or self._t_lidar_camera is None:
            return
        R = self._R_lidar_camera_flu
        origin = self._t_lidar_camera
        length = self._axis_len * 0.86
        radius = self._axis_len * 0.26
        apex = origin + R[:, 0] * length
        base_center = origin - R[:, 0] * length * 0.28
        ring = []
        for i in range(18):
            a = 2.0 * np.pi * i / 18.0
            ring.append(base_center + R[:, 1] * radius * np.cos(a) + R[:, 2] * radius * np.sin(a))
        apex_2d = self._project_one(apex)
        ring_2d = [self._project_one(p) for p in ring]

        painter.setPen(QPen(QColor(28, 125, 72), 2))
        painter.setBrush(QColor(47, 171, 96, 72))
        for i in range(0, len(ring_2d), 2):
            tri = QPolygon([
                QPoint(apex_2d[0], apex_2d[1]),
                QPoint(ring_2d[i][0], ring_2d[i][1]),
                QPoint(ring_2d[(i + 1) % len(ring_2d)][0], ring_2d[(i + 1) % len(ring_2d)][1]),
            ])
            painter.drawPolygon(tri)
        painter.setBrush(QColor(47, 171, 96, 40))
        painter.drawPolygon(QPolygon([QPoint(x, y) for x, y in ring_2d]))
        painter.setPen(QPen(QColor(22, 110, 62), 2))
        for p in ring_2d[::3]:
            painter.drawLine(apex_2d[0], apex_2d[1], p[0], p[1])

    def _draw_numeric_annotations(self, painter: QPainter):
        if self._R_lidar_camera_flu is None or self._t_lidar_camera is None:
            return
        for idx, axis in enumerate(("x", "y", "z")):
            end = self._t_lidar_camera + self._R_lidar_camera_flu[:, idx] * self._axis_len
            end_2d = self._project_one(end)
            self._draw_axis_value_label(
                painter,
                end_2d[0] + 4,
                end_2d[1] + 14,
                f"C-{axis.upper()}",
                self.AXIS_COLORS[axis],
            )

    def _draw_orientation_angle_guides(self, painter: QPainter):
        if self._R_lidar_camera_flu is None or self._t_lidar_camera is None:
            return
        R = self._R_lidar_camera_flu
        origin = self._t_lidar_camera
        rpy = np.degrees(rotation_to_rpy(R))
        radius = self._axis_len * 0.52

        x_axis = self._unit(R[:, 0])
        heading = np.array([x_axis[0], x_axis[1], 0.0], dtype=np.float64)
        if np.linalg.norm(heading) < 1e-6:
            heading = np.array([1.0, 0.0, 0.0], dtype=np.float64)
        heading = self._unit(heading)

        self._draw_angle_arc(
            painter,
            origin,
            np.array([1.0, 0.0, 0.0], dtype=np.float64),
            np.array([0.0, 1.0, 0.0], dtype=np.float64),
            rpy[2],
            radius * 1.16,
            self.AXIS_COLORS["z"],
            f"Yaw {rpy[2]:+.1f}°",
        )
        self._draw_angle_arc(
            painter,
            origin + np.array([0.0, 0.0, radius * 0.18], dtype=np.float64),
            heading,
            np.array([0.0, 0.0, 1.0], dtype=np.float64),
            rpy[1],
            radius * 0.94,
            self.AXIS_COLORS["y"],
            f"Pitch {rpy[1]:+.1f}°",
        )

        roll_center = origin + x_axis * radius * 0.62
        y0 = np.cross(np.array([0.0, 0.0, 1.0], dtype=np.float64), x_axis)
        if np.linalg.norm(y0) < 1e-6:
            y0 = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        y0 = self._unit(y0)
        z0 = self._unit(np.cross(x_axis, y0))
        self._draw_angle_arc(
            painter,
            roll_center,
            y0,
            z0,
            rpy[0],
            radius * 0.55,
            self.AXIS_COLORS["x"],
            f"Roll {rpy[0]:+.1f}°",
        )

    def _draw_angle_arc(
        self,
        painter: QPainter,
        center: np.ndarray,
        basis_a: np.ndarray,
        basis_b: np.ndarray,
        angle_deg: float,
        radius: float,
        color: QColor,
        label: str,
    ):
        basis_a = self._unit(basis_a)
        basis_b = self._unit(basis_b)
        span = np.deg2rad(float(angle_deg))
        steps = max(10, min(80, int(abs(angle_deg) / 4.0) + 10))
        arc_pts = []
        for a in np.linspace(0.0, span, steps):
            p = center + radius * (np.cos(a) * basis_a + np.sin(a) * basis_b)
            arc_pts.append(self._project_one(p))
        painter.setPen(QPen(color, 2, Qt.DashLine))
        for p0, p1 in zip(arc_pts[:-1], arc_pts[1:]):
            painter.drawLine(p0[0], p0[1], p1[0], p1[1])
        if len(arc_pts) >= 2:
            self._draw_arrow_head(painter, arc_pts[-2], arc_pts[-1], color)
        mid_angle = span * 0.55
        label_point = center + radius * 1.16 * (
            np.cos(mid_angle) * basis_a + np.sin(mid_angle) * basis_b
        )
        label_2d = self._project_one(label_point)
        self._draw_dimension_label(painter, label_2d[0] + 5, label_2d[1] - 5, label, color)

    @staticmethod
    def _unit(v: np.ndarray) -> np.ndarray:
        v = np.asarray(v, dtype=np.float64)
        n = float(np.linalg.norm(v))
        if n < 1e-9:
            return v
        return v / n

    def _draw_orthogonal_dimension_lines(self, painter: QPainter):
        if self._t_lidar_camera is None:
            return
        cam = self._t_lidar_camera
        waypoints = [
            np.array([0.0, 0.0, 0.0], dtype=np.float64),
            np.array([cam[0], 0.0, 0.0], dtype=np.float64),
            np.array([cam[0], cam[1], 0.0], dtype=np.float64),
            np.array([cam[0], cam[1], cam[2]], dtype=np.float64),
        ]
        segments = [
            ("X", cam[0], self.AXIS_COLORS["x"], waypoints[0], waypoints[1]),
            ("Y", cam[1], self.AXIS_COLORS["y"], waypoints[1], waypoints[2]),
            ("Z", cam[2], self.AXIS_COLORS["z"], waypoints[2], waypoints[3]),
        ]
        for axis, value, color, start, end in segments:
            start_2d = self._project_one(start)
            end_2d = self._project_one(end)
            painter.setPen(QPen(color, 2, Qt.DashLine))
            painter.drawLine(start_2d[0], start_2d[1], end_2d[0], end_2d[1])
            self._draw_dimension_endpoint(painter, start_2d, color)
            self._draw_dimension_endpoint(painter, end_2d, color)
            mid = ((start_2d[0] + end_2d[0]) // 2, (start_2d[1] + end_2d[1]) // 2)
            self._draw_dimension_label(
                painter,
                mid[0] + 6,
                mid[1] - 6,
                f"{axis} {value:+.3f} m",
                color,
            )
        cam_2d = self._project_one(cam)
        painter.setPen(QPen(theme_color("text"), 1, Qt.DotLine))
        painter.drawText(cam_2d[0] + 8, cam_2d[1] - 18, "Camera origin")

    def _draw_dimension_endpoint(self, painter: QPainter, pt: Tuple[int, int], color: QColor):
        painter.setPen(QPen(color, 2))
        painter.drawLine(pt[0] - 4, pt[1] - 4, pt[0] + 4, pt[1] + 4)
        painter.drawLine(pt[0] - 4, pt[1] + 4, pt[0] + 4, pt[1] - 4)

    def _draw_dimension_label(self, painter: QPainter, x: int, y: int, text: str, color: QColor):
        metrics = painter.fontMetrics()
        width = metrics.horizontalAdvance(text) + 10
        height = metrics.height() + 6
        x = max(8, min(int(x), self.width() - width - 8))
        y = max(34, min(int(y), self.height() - height - 26))
        painter.fillRect(x, y, width, height, theme_color("panel"))
        painter.setPen(QPen(color, 1))
        painter.drawRect(x, y, width, height)
        painter.setPen(color)
        painter.drawText(x + 5, y + 3 + metrics.ascent(), text)

    def _draw_axis_value_label(self, painter: QPainter, x: int, y: int, text: str, color: QColor):
        painter.setPen(color)
        painter.drawText(x, y, text)

    def _draw_label_box(
        self,
        painter: QPainter,
        x: int,
        y: int,
        lines: List[str],
        bg: QColor,
    ):
        metrics = painter.fontMetrics()
        width = max(metrics.horizontalAdvance(line) for line in lines) + 16
        height = metrics.height() * len(lines) + 12
        x = max(8, min(int(x), self.width() - width - 8))
        y = max(34, min(int(y), self.height() - height - 26))
        painter.fillRect(x, y, width, height, theme_color("panel"))
        painter.setPen(QPen(theme_color("border"), 1))
        painter.drawRect(x, y, width, height)
        for i, line in enumerate(lines):
            painter.setPen(theme_color("text"))
            painter.drawText(x + 8, y + 8 + metrics.ascent() + i * metrics.height(), line)

    def _draw_arrow_head(self, painter: QPainter, start, end, color: QColor):
        vec = np.array([end[0] - start[0], end[1] - start[1]], dtype=np.float64)
        norm = float(np.linalg.norm(vec))
        if norm < 1e-6:
            return
        unit = vec / norm
        perp = np.array([-unit[1], unit[0]])
        p1 = np.array(end) - unit * 11 + perp * 5
        p2 = np.array(end) - unit * 11 - perp * 5
        painter.setPen(QPen(color, 2))
        painter.drawLine(end[0], end[1], int(p1[0]), int(p1[1]))
        painter.drawLine(end[0], end[1], int(p2[0]), int(p2[1]))

    def _draw_legend(self, painter: QPainter):
        x0 = self.width() - 170
        y0 = 22
        labels = [("X", self.AXIS_COLORS["x"]), ("Y", self.AXIS_COLORS["y"]), ("Z", self.AXIS_COLORS["z"])]
        painter.setPen(theme_color("muted"))
        painter.drawText(x0, y0, "坐标轴")
        for i, (label, color) in enumerate(labels):
            y = y0 + 18 + i * 18
            painter.setPen(QPen(color, 3))
            painter.drawLine(x0, y, x0 + 28, y)
            painter.setPen(theme_color("muted"))
            painter.drawText(x0 + 36, y + 4, label)

    def _bounds_points(self) -> np.ndarray:
        if self._R_lidar_camera is None or self._R_lidar_camera_flu is None or self._t_lidar_camera is None:
            return np.zeros((0, 3), dtype=np.float64)
        pts = [np.zeros(3), self._t_lidar_camera]
        for R, origin in ((np.eye(3), np.zeros(3)), (self._R_lidar_camera_flu, self._t_lidar_camera)):
            for i in range(3):
                pts.append(origin + R[:, i] * self._axis_len)
        return np.asarray(pts, dtype=np.float64)

    def _project(self, points: np.ndarray) -> np.ndarray:
        if len(points) == 0:
            return np.zeros((0, 2), dtype=np.int32)
        center = np.mean(self._bounds_points(), axis=0)
        radius = np.max(np.linalg.norm(self._bounds_points() - center, axis=1))
        radius = max(float(radius), 0.2)
        pts = ((points - center) / radius) @ self._rotation.T
        scale = min(max(32, self.width()), max(32, self.height())) * 0.36 * self._zoom
        u = pts[:, 0] * scale + self.width() * 0.5 + self._pan[0]
        v = -pts[:, 1] * scale + self.height() * 0.5 + self._pan[1]
        return np.column_stack([u, v]).astype(np.int32)

    def _project_one(self, point: np.ndarray) -> Tuple[int, int]:
        p = self._project(np.asarray([point], dtype=np.float64))[0]
        return int(p[0]), int(p[1])

    @staticmethod
    def _rotation_x(angle: float) -> np.ndarray:
        c, s = np.cos(angle), np.sin(angle)
        return np.array(
            [[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]],
            dtype=np.float32,
        )

    @staticmethod
    def _rotation_y(angle: float) -> np.ndarray:
        c, s = np.cos(angle), np.sin(angle)
        return np.array(
            [[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]],
            dtype=np.float32,
        )


# ── ParameterPanel ────────────────────────────────────────────────────────────

class TopicScanWorker(QThread):
    topics_ready = pyqtSignal(object, object)

    def __init__(self, bag, parent=None):
        super().__init__(parent)
        self.bag = bag

    def run(self):
        topics, error = list_bag_topics(self.bag)
        self.topics_ready.emit(topics, error)


class ParameterPanel(QScrollArea):
    """Scrollable single-column inspector; values keep their ROS parameter keys."""

    params_changed = pyqtSignal()
    notice = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loading = True
        self._topic_worker = None
        self._roi_worker = None
        self.setWidgetResizable(True)
        self.setMinimumWidth(310)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        root = QWidget()
        root.setObjectName("workbench")
        root_lay = QVBoxLayout(root)
        root_lay.setContentsMargins(0, 0, 4, 0)
        root_lay.setSpacing(10)
        self._sections = {}
        for key, title, expanded in (
            ("data", "01   数据与输出", True),
            ("camera", "02   设备与相机", False),
            ("roi", "03   点云区域", True),
            ("scenes", "04   多场景管理", False),
        ):
            section = CollapsibleSection(title, expanded)
            self._sections[key] = section
            root_lay.addWidget(section)

        paths_lay = self._sections["data"].content
        self._bag_edit = PathEdit("bag", "选择或拖入 rosbag2 数据")
        self._img_edit = PathEdit("image", "选择或拖入对应图像")
        self._out_edit = PathEdit("output", "选择结果输出目录")
        for label, edit, slot in (
            ("点云数据  ·  Bag", self._bag_edit, self._browse_bag),
            ("相机图像", self._img_edit, self._browse_image),
            ("输出目录", self._out_edit, self._browse_output),
        ):
            paths_lay.addWidget(QLabel(label))
            button = QPushButton()
            button.setIcon(icon("folder"))
            button.setFixedWidth(36)
            button.setToolTip("选择" + label.split(" ")[0])
            button.clicked.connect(slot)
            paths_lay.addWidget(self._make_path_row(edit, button))
            edit.editingFinished.connect(self._emit_changed)
            edit.path_dropped.connect(self._emit_changed)
        hint = QLabel("使用同一场景的静态图像与点云。\n图像导入后可立即查看原图。")
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        paths_lay.addWidget(hint)

        camera_lay = self._sections["camera"].content
        device_form = QFormLayout()
        device_form.setSpacing(8)
        self._device_combo = QComboBox()
        for name, topic, lidar in (
            ("Livox / CustomMsg", "/livox/lidar", "Livox / Solid-state"),
            ("Generic PointCloud2", "/points", "Generic PointCloud2"),
            ("Ouster / Hesai", "/ouster/points", "Mechanical Multi-line"),
        ):
            self._device_combo.addItem(name, {"topic": topic, "camera": "Pinhole", "lidar": lidar})
        self._camera_model_combo = QComboBox()
        self._camera_model_combo.addItems(["Pinhole", "Fisheye", "Omnidirectional"])
        self._camera_model_combo.setToolTip("当前求解核心支持针孔模型；其他模型需先转换为针孔图像与内参。")
        self._lidar_model_combo = QComboBox()
        self._lidar_model_combo.addItems(["Livox / Solid-state", "Generic PointCloud2",
                                         "Mechanical Multi-line", "Ouster", "Hesai"])
        default_topic = COMMERCIAL_PROFILE.get("device_profile", {}).get("lidar_topic", PARAM_DEFAULTS["lidar_topic"])
        for i in range(self._device_combo.count()):
            if self._device_combo.itemData(i)["topic"] == default_topic:
                self._device_combo.setCurrentIndex(i)
        device_form.addRow("设备预设", self._device_combo)
        device_form.addRow("相机模型", self._camera_model_combo)
        device_form.addRow("LiDAR 类型", self._lidar_model_combo)
        camera_lay.addLayout(device_form)
        import_btn = QPushButton("导入相机内参 YAML")
        import_btn.setIcon(icon("folder"))
        import_btn.clicked.connect(self._import_camera_yaml)
        camera_lay.addWidget(import_btn)
        self._cam_spins = {}
        camera_lay.addLayout(self._make_param_grid(
            [(k, k) for k in ("fx", "fy", "cx", "cy", "k1", "k2", "p1", "p2")],
            self._cam_spins, (-1e6, 1e6), 9, 0.001))
        for key, spin in self._cam_spins.items():
            spin.setToolTip(("像素单位；必须对应当前图像分辨率。" if key in ("fx", "fy", "cx", "cy") else "相机畸变系数。") + "\n完整值可直接选中复制。")
        self._target_params = {key: float(PARAM_DEFAULTS[key]) for key in TARGET_PARAM_KEYS}

        roi_lay = self._sections["roi"].content
        topic_row = QHBoxLayout()
        self._topic_combo = QComboBox()
        self._topic_combo.setEditable(True)
        self._topic_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self._topic_combo.setMinimumContentsLength(8)
        self._topic_combo.addItem(str(default_topic))
        self._topic_edit = self._topic_combo.lineEdit()
        self._topic_edit.setPlaceholderText("点云 Topic")
        self._auto_topic_btn = QPushButton("识别")
        self._auto_topic_btn.setToolTip("后台读取 bag 中的点云话题；识别后可以展开列表选择")
        self._auto_topic_btn.clicked.connect(self._auto_detect_topic)
        topic_row.addWidget(self._topic_combo, 1)
        topic_row.addWidget(self._auto_topic_btn)
        roi_lay.addLayout(topic_row)
        self._auto_roi_cb = QCheckBox("自动定位标定板")
        self._auto_roi_cb.setToolTip("关闭后使用下方 XYZ 范围裁剪点云。")
        self._auto_roi_cb.setChecked(PARAM_DEFAULTS["use_auto_lidar_roi"])
        roi_lay.addWidget(self._auto_roi_cb)
        yaw_row = QHBoxLayout()
        yaw_row.addWidget(QLabel("相机朝向提示"))
        self._lidar_camera_yaw_spin = CommitSpinBox()
        self._lidar_camera_yaw_spin.setRange(-360, 360)
        self._lidar_camera_yaw_spin.setDecimals(1)
        self._lidar_camera_yaw_spin.setSuffix(" °")
        self._lidar_camera_yaw_spin.setSingleStep(10)
        self._lidar_camera_yaw_spin.setValue(PARAM_DEFAULTS["lidar_camera_yaw_deg"])
        self._lidar_camera_yaw_spin.setToolTip("相机光轴相对 LiDAR +X 的近似水平朝向。\n0° 同向，180° 朝后；用于圆心排序，不是最终外参。")
        yaw_row.addWidget(self._lidar_camera_yaw_spin, 1)
        roi_lay.addLayout(yaw_row)
        self._roi_spins = {}
        roi_lay.addLayout(self._make_param_grid(
            [(k, label) for k, label in (("x_min", "X 最小"), ("x_max", "X 最大"),
             ("y_min", "Y 最小"), ("y_max", "Y 最大"), ("z_min", "Z 最小"), ("z_max", "Z 最大"))],
            self._roi_spins, (-200, 200), 2, 0.1))
        for spin in self._roi_spins.values():
            spin.setSuffix(" m")
        pick_btn = QPushButton("从点云选择 ROI")
        pick_btn.setIcon(icon("tune"))
        pick_btn.clicked.connect(self._pick_roi)
        roi_lay.addWidget(pick_btn)

        scene_lay = self._sections["scenes"].content
        self._scene_rows = []
        for i in range(3):
            card = QFrame()
            card_lay = QVBoxLayout(card)
            card_lay.setContentsMargins(0, 2, 0, 6)
            title_row = QHBoxLayout()
            cb = QCheckBox(f"场景 {i + 1}")
            cb.setToolTip("勾选的有效场景参与多场景标定")
            status = QLabel("未记录")
            status.setObjectName("hintLabel")
            status.setWordWrap(True)
            status.setMinimumWidth(0)
            title_row.addWidget(cb)
            title_row.addWidget(status, 1)
            card_lay.addLayout(title_row)
            buttons = QHBoxLayout()
            for text, slot in (("保存当前", self.capture_scene), ("应用", self.apply_scene), ("清除", self.clear_scene)):
                button = QPushButton(text)
                button.clicked.connect(lambda _=False, idx=i, callback=slot: callback(idx))
                buttons.addWidget(button)
            card_lay.addLayout(buttons)
            scene_lay.addWidget(card)
            self._scene_rows.append({"locked": cb, "status": status, "data": None})
            cb.toggled.connect(self._emit_changed)
        scene_hint = QLabel("单场景成功后保存记录，勾选锁定后参与联合标定。\n锁定不足 3 个时，预检会说明历史记录回退来源。")
        scene_hint.setObjectName("hintLabel")
        scene_hint.setWordWrap(True)
        scene_lay.addWidget(scene_hint)
        root_lay.addStretch()
        self.setWidget(root)

        self._device_combo.currentIndexChanged.connect(self._apply_device_profile)
        self._camera_model_combo.currentIndexChanged.connect(self._emit_changed)
        self._lidar_model_combo.currentIndexChanged.connect(self._emit_changed)
        self._topic_combo.currentTextChanged.connect(self._emit_changed)
        self._auto_roi_cb.toggled.connect(self._update_roi_enabled)
        self._lidar_camera_yaw_spin.valueChanged.connect(self._emit_changed)
        self._update_roi_enabled()
        self._loading = False

    def _emit_changed(self, *_args):
        if not self._loading:
            self.params_changed.emit()

    def _update_roi_enabled(self, *_args):
        for spin in self._roi_spins.values():
            spin.setEnabled(not self._auto_roi_cb.isChecked())
        self._emit_changed()

    def reveal(self, key):
        self._sections[key].set_expanded(True)
        self.ensureWidgetVisible(self._sections[key], 0, 12)

    def _make_param_grid(self, items, spins_dict, spin_range, decimals, step, **_kwargs):
        fields = []
        for key, label in items:
            cell = QWidget()
            cell_lay = QHBoxLayout(cell)
            cell_lay.setContentsMargins(0, 0, 0, 0)
            cell_lay.setSpacing(8)
            lbl = QLabel(label)
            lbl.setMinimumWidth(28)
            spin = CommitSpinBox()
            spin.setMinimumWidth(120)
            spin.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            spin.setRange(*spin_range)
            spin.setDecimals(decimals)
            spin.setSingleStep(step)
            spin.setValue(PARAM_DEFAULTS.get(key, spin_range[0]))
            spin.valueChanged.connect(self._emit_changed)
            spins_dict[key] = spin
            cell_lay.addWidget(lbl)
            cell_lay.addWidget(spin, 1)
            fields.append(cell)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(ResponsiveFields(fields))
        return grid

    # ── private helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _set_combo_text(combo: QComboBox, text: str):
        idx = combo.findText(text)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _apply_device_profile(self):
        profile = self._device_combo.currentData() or {}
        topic = profile.get("topic")
        if topic:
            self._topic_edit.setText(str(topic))
        if profile.get("camera"):
            self._set_combo_text(self._camera_model_combo, str(profile["camera"]))
        if profile.get("lidar"):
            self._set_combo_text(self._lidar_model_combo, str(profile["lidar"]))
        self.params_changed.emit()

    def _select_device_by_topic(self, topic: str):
        for i in range(self._device_combo.count()):
            data = self._device_combo.itemData(i) or {}
            if data.get("topic") == topic:
                self._device_combo.setCurrentIndex(i)
                return

    def _auto_detect_topic(self):
        if self._topic_worker is not None:
            return
        self._auto_topic_btn.setEnabled(False)
        self.notice.emit("正在读取点云话题…")
        worker = TopicScanWorker(self._bag_edit.text().strip(), self)
        self._topic_worker = worker
        worker.topics_ready.connect(self._on_topics_ready)
        worker.finished.connect(self._on_topics_finished)
        worker.start()

    def _on_topics_ready(self, topics, error):
        if self._topic_worker.bag != self._bag_edit.text().strip():
            return
        if error:
            self.notice.emit(error)
            return
        names = [name for name, kind in topics if "PointCloud2" in kind or "CustomMsg" in kind]
        if not names:
            self.notice.emit("bag 中未找到 PointCloud2 / Livox 点云话题。")
            return
        current = self._topic_combo.currentText()
        self._topic_combo.blockSignals(True)
        self._topic_combo.clear()
        self._topic_combo.addItems(names)
        self._topic_combo.setCurrentText(current if current in names else names[0])
        self._topic_combo.blockSignals(False)
        self.notice.emit(f"识别到 {len(names)} 个点云话题，可在列表中选择。")
        self._emit_changed()

    def _on_topics_finished(self):
        self._topic_worker.deleteLater()
        self._topic_worker = None
        self._auto_topic_btn.setEnabled(True)

    @staticmethod
    def _make_path_row(edit: QLineEdit, btn: QPushButton) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(edit)
        h.addWidget(btn)
        return w

    def _import_camera_yaml(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "导入相机内参", "", "YAML (*.yaml *.yml)"
        )
        if not path:
            return
        try:
            intrinsics = import_camera_yaml(path)
        except (OSError, yaml.YAMLError, ValueError, KeyError, TypeError, IndexError) as exc:
            self.notice.emit(f"相机内参导入失败：{exc}")
            return
        if intrinsics is None:
            self.notice.emit("无法解析内参：需要 fx/fy/cx/cy 或 ROS camera_info 格式。")
            return
        for k, spin in self._cam_spins.items():
            if k in intrinsics:
                spin.setValue(intrinsics[k])
        self.params_changed.emit()

    def _restore_target_factory_defaults(self):
        defaults = load_target_factory_defaults()
        if not defaults:
            QMessageBox.warning(
                self, "恢复出厂参数",
                f"出厂参数文件不存在或无效:\n{TARGET_FACTORY_YAML}"
            )
            return
        self.set_target_params(defaults)
        self.params_changed.emit()

    def _browse_bag(self):
        # rosbag2 bags are directories; also accept single .db3/.mcap files
        path = QFileDialog.getExistingDirectory(self, "选择 rosbag2 目录（取消后可选择单文件）")
        if not path:
            path, _ = QFileDialog.getOpenFileName(
                self, "选择 Bag 文件", "", "Bag files (*.db3 *.mcap)"
            )
        if path:
            self._bag_edit.setText(path)
            self.params_changed.emit()

    def _browse_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择场景图像", "",
            "Images (*.png *.bmp *.jpg *.jpeg *.tiff *.tif)"
        )
        if path:
            self._img_edit.setText(path)
            self.params_changed.emit()

    def _browse_output(self):
        path = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if path:
            self._out_edit.setText(path)
            self.params_changed.emit()

    def _pick_roi(self):
        if self._roi_worker:
            self.notice.emit("ROI 选取窗口已打开，请先完成或关闭该窗口。")
            return
        bag   = self._bag_edit.text().strip()
        topic = self._topic_edit.text().strip()
        if not bag or not os.path.exists(bag):
            self.notice.emit("请先选择有效的 Bag 路径。")
            return
        if not HAS_ROSBAG2:
            self.notice.emit("rosbag2_py 不可用，请先加载 ROS2 工作空间环境。")
            return
        self._roi_worker = RoiPickerWorker(bag, topic, self)
        self._roi_worker.roi_ready.connect(self._on_roi_ready)
        self._roi_worker.log_msg.connect(self.notice)
        self._roi_worker.error.connect(self.notice)
        self._roi_worker.finished.connect(self._on_roi_finished)
        self._roi_worker.start()

    def _on_roi_finished(self):
        self._roi_worker.deleteLater()
        self._roi_worker = None

    def _on_roi_ready(self, xmin, xmax, ymin, ymax, zmin, zmax):
        self._auto_roi_cb.setChecked(False)
        self._roi_spins['x_min'].setValue(xmin)
        self._roi_spins['x_max'].setValue(xmax)
        self._roi_spins['y_min'].setValue(ymin)
        self._roi_spins['y_max'].setValue(ymax)
        self._roi_spins['z_min'].setValue(zmin)
        self._roi_spins['z_max'].setValue(zmax)
        self.params_changed.emit()

    def _scene_data_from_current(self, record_block: Optional[str] = None) -> Dict:
        return {
            "bag_path": self._bag_edit.text().strip(),
            "image_path": self._img_edit.text().strip(),
            "output_path": self._out_edit.text().strip(),
            "lidar_topic": self._topic_edit.text().strip(),
            "roi": {k: s.value() for k, s in self._roi_spins.items()},
            "record_block": record_block,
            "captured_at": datetime.now().isoformat(timespec="seconds"),
            "locked": True,
        }

    def capture_scene(self, index: int, record_block: Optional[str] = None) -> bool:
        if not (0 <= index < len(self._scene_rows)):
            return False
        out = self._out_edit.text().strip()
        block = record_block or latest_center_record_block(out)
        data = self._scene_data_from_current(block)
        self._scene_rows[index]["data"] = data
        self._scene_rows[index]["locked"].setChecked(bool(block))
        status = "已锁定" if block else "无中心点记录"
        short_bag = os.path.basename(data["bag_path"].rstrip("/")) or data["bag_path"]
        self._scene_rows[index]["status"].setText(f"{status}: {short_bag}")
        self.params_changed.emit()
        return bool(block)

    def apply_scene(self, index: int):
        data = self._scene_rows[index].get("data") if 0 <= index < len(self._scene_rows) else None
        if not data:
            QMessageBox.information(self, "应用场景", f"Scene {index + 1} 尚未保存。")
            return
        self._bag_edit.setText(data.get("bag_path", ""))
        self._img_edit.setText(data.get("image_path", ""))
        self._out_edit.setText(data.get("output_path", ""))
        self._topic_edit.setText(data.get("lidar_topic", ""))
        for k, v in data.get("roi", {}).items():
            if k in self._roi_spins:
                self._roi_spins[k].setValue(float(v))
        self.params_changed.emit()

    def clear_scene(self, index: int):
        if not (0 <= index < len(self._scene_rows)):
            return
        self._scene_rows[index]["data"] = None
        self._scene_rows[index]["locked"].setChecked(False)
        self._scene_rows[index]["status"].setText("未记录")
        self.params_changed.emit()

    def locked_scene_records(self) -> List[Dict]:
        records = []
        for row in self._scene_rows:
            data = row.get("data")
            if data and row["locked"].isChecked() and data.get("record_block"):
                item = dict(data)
                item["locked"] = True
                records.append(item)
        return records

    # ── public API ────────────────────────────────────────────────────────────

    def get_params(self) -> Dict:
        p: Dict = dict(self._target_params)
        for k, s in {**self._cam_spins, **self._roi_spins}.items():
            p[k] = s.value()
        p['lidar_topic']       = self._topic_edit.text().strip()
        p['use_auto_lidar_roi'] = self._auto_roi_cb.isChecked()
        p['lidar_camera_yaw_deg'] = self._lidar_camera_yaw_spin.value()
        p['keep_alive']          = False
        p['bag_path']           = self._bag_edit.text().strip()
        p['image_path']         = self._img_edit.text().strip()
        p['output_path']        = self._out_edit.text().strip()
        p['min_detected_markers'] = 3
        p['device_profile'] = {
            'preset': self._device_combo.currentText(),
            'camera_model': self._camera_model_combo.currentText(),
            'lidar_model': self._lidar_model_combo.currentText(),
        }
        p['quality_thresholds'] = COMMERCIAL_PROFILE.get("quality_thresholds", QUALITY_DEFAULTS)
        return p

    def set_params(self, data: Dict):
        self._loading = True
        try:
            self._apply_params(data)
            self._update_roi_enabled()
        finally:
            self._loading = False
        self._emit_changed()

    def _apply_params(self, data: Dict):
        all_spins = {**self._cam_spins, **self._roi_spins}
        for k, spin in all_spins.items():
            if k in data:
                try:
                    spin.setValue(float(data[k]))
                except (TypeError, ValueError):
                    pass
        self.set_target_params(data)
        if 'lidar_topic' in data:
            self._topic_edit.setText(str(data['lidar_topic']))
            self._select_device_by_topic(str(data['lidar_topic']))
        if 'use_auto_lidar_roi' in data:
            self._auto_roi_cb.setChecked(bool(data['use_auto_lidar_roi']))
        if 'lidar_camera_yaw_deg' in data:
            try:
                self._lidar_camera_yaw_spin.setValue(float(data['lidar_camera_yaw_deg']))
            except (TypeError, ValueError):
                pass
        if isinstance(data.get('device_profile'), dict):
            profile = data['device_profile']
            self._set_combo_text(
                self._camera_model_combo,
                str(profile.get('camera_model', self._camera_model_combo.currentText())),
            )
            self._set_combo_text(
                self._lidar_model_combo,
                str(profile.get('lidar_model', self._lidar_model_combo.currentText())),
            )

        def _clean_path(v: str) -> str:
            # Strip ROS1 $(find ...) placeholders
            v = re.sub(r'\$\(find[^)]*\)', '', str(v))
            return v.strip()

        for key, edit in [
            ('bag_path',    self._bag_edit),
            ('image_path',  self._img_edit),
            ('output_path', self._out_edit),
        ]:
            if key in data:
                edit.setText(_clean_path(str(data[key])))

    def target_params(self) -> Dict[str, float]:
        return dict(self._target_params)

    def set_target_params(self, data: Dict):
        for key in TARGET_PARAM_KEYS:
            if key in data:
                try:
                    self._target_params[key] = float(data[key])
                except (TypeError, ValueError):
                    pass

    def load_yaml(self, path: str):
        with open(path) as f:
            data = yaml.safe_load(f)
        if isinstance(data, dict):
            self.set_params(unwrap_ros2_params(data))

    def save_yaml(self, path: str):
        with open(path, 'w') as f:
            yaml.dump(self.get_params(), f, default_flow_style=False, allow_unicode=True)


# ── VisualizationPanel ────────────────────────────────────────────────────────

class VisualizationPanel(QWidget):
    """Four native views sharing the same loaded result and sampled cloud."""

    overlay_ready = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._closing = False
        self.setObjectName("surface")
        self.setAttribute(Qt.WA_StyledBackground, True)
        vlay = QVBoxLayout(self)
        vlay.setContentsMargins(12, 10, 12, 10)
        vlay.setSpacing(8)

        # ── control bar ───────────────────────────────────────────────────────
        ctrl = QHBoxLayout()
        title = QLabel("视图工作区")
        title.setObjectName("sectionTitle")
        ctrl.addWidget(title)
        ctrl.addStretch()
        self._undistort_cb = QCheckBox("去畸变显示")
        self._undistort_cb.setChecked(True)
        self._undistort_cb.stateChanged.connect(self._on_undistort_toggled)
        ctrl.addWidget(self._undistort_cb)
        for label, slot in [('+', '_zoom_in'), ('−', '_zoom_out'), ('适应', '_fit')]:
            btn = QPushButton(label)
            btn.setFixedWidth(54 if label == '适应' else 34)
            btn.setToolTip({'_zoom_in': '放大当前视图', '_zoom_out': '缩小当前视图', '_fit': '当前视图适应窗口'}[slot])
            btn.clicked.connect(getattr(self, slot))
            ctrl.addWidget(btn)
        vlay.addLayout(ctrl)
        self._source_hint = QLabel("等待数据  ·  图像与点云须来自同一静态场景")
        self._source_hint.setObjectName("hintLabel")
        self._source_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        vlay.addWidget(self._source_hint)

        # ── tabs ──────────────────────────────────────────────────────────────
        self._tabs = QTabWidget()
        vlay.addWidget(self._tabs, 1)

        # Tab 1: Detected Image
        self._det_viewer = ImageViewer("开始一次精确标定\n在左侧导入图像和点云，检查参数后点击「单场景标定」")
        self._det_viewer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._tabs.addTab(self._det_viewer, "图像检测")

        # Tab 2: Cloud Overlay
        self._overlay_viewer = ImageViewer("检查空间对齐\n标定完成后，查看点云投影与图像中的目标是否一致")
        overlay_w = QWidget()
        ol = QVBoxLayout(overlay_w)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.addWidget(self._overlay_viewer)
        self._rerender_btn = QPushButton("刷新点云投影")
        self._rerender_btn.clicked.connect(self._rerender_overlay)
        ol.addWidget(self._rerender_btn)
        self._tabs.addTab(overlay_w, "点云投影")

        # Tab 3: TF frame preview
        tf_w = QWidget()
        tf_lay = QVBoxLayout(tf_w)
        tf_lay.setContentsMargins(0, 0, 0, 0)
        tf_ctrl = QHBoxLayout()
        tf_hint = QLabel("LiDAR 为基准 · Camera-FLU：X 前 / Y 左 / Z 上")
        tf_hint.setObjectName("hintLabel")
        tf_hint.setWordWrap(True)
        tf_ctrl.addWidget(tf_hint, 1)
        self._tf_details_cb = QCheckBox("详细标注")
        self._tf_details_cb.setToolTip("显示 XYZ 尺寸线与 RPY 角度，建议放大视图后查看")
        tf_ctrl.addWidget(self._tf_details_cb)
        tf_lay.addLayout(tf_ctrl)
        self._tf_viewer = TransformFrameWidget()
        self._tf_details_cb.toggled.connect(self._tf_viewer.set_details)
        tf_lay.addWidget(self._tf_viewer, 1)
        self._tabs.addTab(tf_w, "坐标关系 · TF")

        # Tab 4: Embedded point-cloud preview
        cloud_w = QWidget()
        cl = QVBoxLayout(cloud_w)
        cl.setContentsMargins(0, 0, 0, 0)
        cloud_ctrl = QHBoxLayout()
        reset_cloud_btn = QPushButton("复位")
        reset_cloud_btn.clicked.connect(lambda: self._cloud_viewer.fit())
        cloud_ctrl.addWidget(reset_cloud_btn)
        front_cloud_btn = QPushButton("正面")
        front_cloud_btn.setToolTip("标定板正面视图")
        front_cloud_btn.clicked.connect(lambda: self._cloud_viewer.front_view())
        cloud_ctrl.addWidget(front_cloud_btn)
        back_cloud_btn = QPushButton("背面")
        back_cloud_btn.setToolTip("标定板背面视图")
        back_cloud_btn.clicked.connect(lambda: self._cloud_viewer.back_view())
        cloud_ctrl.addWidget(back_cloud_btn)
        cloud_ctrl.addSpacing(8)
        cloud_ctrl.addWidget(QLabel("点大小:"))
        self._point_size_spin = QSpinBox()
        self._point_size_spin.setRange(1, 6)
        self._point_size_spin.setValue(2)
        self._point_size_spin.setSuffix(" px")
        self._point_size_spin.setToolTip("设置 3D 点云预览中的点大小")
        self._point_size_spin.valueChanged.connect(
            lambda value: self._cloud_viewer.set_point_size(value)
        )
        cloud_ctrl.addWidget(self._point_size_spin)
        cloud_ctrl.addStretch()
        cl.addLayout(cloud_ctrl)
        self._cloud_viewer = InteractivePointCloudWidget()
        cl.addWidget(self._cloud_viewer, 1)
        self._pcd_hint_lbl = QLabel("")
        self._pcd_hint_lbl.setObjectName("hintLabel")
        self._pcd_hint_lbl.setAlignment(Qt.AlignCenter)
        cl.addWidget(self._pcd_hint_lbl)
        self._tabs.addTab(cloud_w, "三维点云")

        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._tabs.setCurrentIndex(0)
        self._tabs.currentChanged.connect(self._on_tab_changed)

        # Internal state
        self._params: Optional[Dict] = None
        self._cloud_worker: Optional[PointCloudLoadWorker] = None
        self._cloud_points: Optional[np.ndarray] = None
        self._cloud_colors: Optional[np.ndarray] = None
        self._cloud_path = ""
        self._cloud_signature = None
        self._overlay_image: Optional[np.ndarray] = None
        self._overlay_worker = None
        self._overlay_revision = 0
        self._overlay_pending = False
        self._overlay_view_source = None
        self._selected_result = None
        self._det_image_retry_count = 0

    def refresh_after_calib(self, params: Dict, parsed=None, source=""):
        self._params = dict(params)
        self._selected_result = (parsed, source) if parsed else None
        self._overlay_revision += 1
        out = params.get('output_path', '').rstrip('/') + '/'
        self._source_hint.setText("标定结果  ·  " + out)
        self._source_hint.setToolTip(out)
        self._det_viewer.set_placeholder("当前结果尚无检测图\n等待 qr_detect.png")
        self._overlay_viewer.set_placeholder("正在准备当前结果的投影\n需要原图与 colored_cloud.pcd")
        self._overlay_view_source = None

        # Tab 1
        self._det_image_retry_count = 0
        self._refresh_detected_image()

        # Load the PCD once in a worker. Overlay and 3-D tabs reuse the sample.
        pcd = out + 'colored_cloud.pcd'
        self._pcd_hint_lbl.setText(
            pcd if os.path.isfile(pcd) else "尚未生成 colored_cloud.pcd"
        )
        self._overlay_image = None
        signature = self._pcd_signature(pcd)
        if pcd != self._cloud_path or signature != self._cloud_signature:
            self._cloud_points = None
            self._cloud_colors = None
            self._cloud_viewer.clear()
        self._refresh_tf_view()
        self._start_cloud_load(pcd)
        if self._cloud_points is not None:
            self._rerender_overlay()

    def _refresh_detected_image(self):
        if self._closing or not self._params:
            return
        det = self._params.get('output_path', '').rstrip('/') + '/qr_detect.png'
        if os.path.isfile(det) and self._det_viewer.load_file(det):
            self._det_viewer.fit()
            self._det_image_retry_count = 0
            return
        self._det_image_retry_count += 1
        if self._det_image_retry_count <= 40:
            QTimer.singleShot(250, self._refresh_detected_image)

    def _rerender_overlay(self):
        if self._closing or not self._params:
            return
        self._overlay_revision += 1
        self._overlay_pending = True
        out = self._params.get('output_path', '').rstrip('/') + '/'
        pcd_path = out + 'colored_cloud.pcd'
        if (self._cloud_points is None or self._cloud_path != pcd_path
                or self._cloud_signature != self._pcd_signature(pcd_path)):
            self._overlay_viewer.set_placeholder("正在后台读取点云…")
            self._start_cloud_load(pcd_path)
            return
        if self._overlay_worker:
            return
        self._overlay_pending = False
        self._rerender_btn.setText("正在后台更新投影…")
        worker = OverlayRenderWorker(self._overlay_revision, self._params, self._cloud_points,
                                     self._undistort_cb.isChecked(), self)
        self._overlay_worker = worker
        worker.rendered.connect(self._on_overlay_rendered)
        worker.finished.connect(self._on_overlay_finished)
        worker.start()

    def _on_overlay_rendered(self, revision, overlay, error):
        if self._closing or revision != self._overlay_revision:
            return
        if overlay is None:
            self._rerender_btn.setText("投影未更新 · 点击重试")
            self._rerender_btn.setToolTip(error)
            return
        source = self._params.get('image_path', '')
        preserve = source == self._overlay_view_source
        self._overlay_image = overlay
        self._overlay_viewer.set_image(overlay, preserve_view=preserve)
        if not preserve:
            self._overlay_viewer.fit()
        self._overlay_view_source = source
        self._rerender_btn.setText("刷新点云投影")
        self._rerender_btn.setToolTip("后台刷新，保留当前缩放位置")
        self.overlay_ready.emit()

    def _on_overlay_finished(self):
        worker = self.sender()
        if worker is self._overlay_worker:
            self._overlay_worker = None
        worker.deleteLater()
        if self._overlay_pending and not self._closing:
            self._rerender_overlay()

    def _on_undistort_toggled(self, _state):
        self._rerender_overlay()

    def _load_cloud_preview(self):
        if not self._params:
            return
        out = self._params.get('output_path', '').rstrip('/') + '/'
        pcd_path = out + 'colored_cloud.pcd'
        if self._cloud_points is not None and self._cloud_path == pcd_path:
            return
        self._start_cloud_load(pcd_path)
        self._pcd_hint_lbl.setText(pcd_path if os.path.isfile(pcd_path) else "尚未生成 colored_cloud.pcd")

    def _start_cloud_load(self, pcd_path: str):
        if self._closing:
            return
        signature = self._pcd_signature(pcd_path)
        if (self._cloud_points is not None and self._cloud_path == pcd_path
                and self._cloud_signature == signature):
            return
        if self._cloud_worker and self._cloud_worker.isRunning():
            return
        if not os.path.isfile(pcd_path):
            self._cloud_viewer.set_status("尚未生成 colored_cloud.pcd")
            return
        self._cloud_viewer.set_status("正在后台读取并采样点云…")
        worker = PointCloudLoadWorker(pcd_path, parent=self)
        self._cloud_worker = worker
        worker.loaded.connect(self._on_cloud_loaded)
        worker.failed.connect(self._on_cloud_failed)
        worker.finished.connect(self._on_cloud_worker_finished)
        worker.start()

    def _on_cloud_loaded(self, points, colors, pcd_path: str):
        if self._closing or not self._params:
            return
        expected = self._params.get('output_path', '').rstrip('/') + '/colored_cloud.pcd'
        worker = self.sender()
        if pcd_path != expected or worker.signature != self._pcd_signature(pcd_path):
            return
        self._cloud_points = points
        self._cloud_colors = colors
        self._cloud_path = pcd_path
        self._cloud_signature = self._pcd_signature(pcd_path)
        self._cloud_viewer.set_cloud_data(points, colors, pcd_path)
        self._pcd_hint_lbl.setText(f"已加载 {len(points):,} 个采样点")
        self._rerender_overlay()

    def _on_cloud_failed(self, error: str, pcd_path: str):
        if self._closing or not self._params or pcd_path != os.path.join(self._params['output_path'], 'colored_cloud.pcd'):
            return
        self._cloud_viewer.set_status(f"点云读取失败：{error}")
        self._pcd_hint_lbl.setText(f"点云读取失败：{error}")
        self._rerender_btn.setText("点云未就绪 · 点击重试")

    def _on_cloud_worker_finished(self):
        worker = self.sender()
        if worker is self._cloud_worker:
            self._cloud_worker = None
        worker.deleteLater()
        if self._params and not self._closing:
            expected = os.path.join(self._params['output_path'], 'colored_cloud.pcd')
            if worker.pcd_path != expected or worker.signature != self._pcd_signature(expected):
                self._start_cloud_load(expected)

    def _on_tab_changed(self, index: int):
        if index == 1:
            self._rerender_overlay()
        elif index == 3:
            self._load_cloud_preview()

    def _refresh_tf_view(self):
        if not self._selected_result:
            self._tf_viewer.clear()
            return
        parsed, source = self._selected_result
        self._tf_viewer.set_transform(parsed['R'], parsed['t'], source)

    @staticmethod
    def _pcd_signature(pcd_path: str):
        try:
            stat = os.stat(pcd_path)
            return stat.st_size, stat.st_mtime_ns
        except OSError:
            return None

    def overlay_image(self) -> Optional[np.ndarray]:
        return self._overlay_image

    # ── zoom helpers ──────────────────────────────────────────────────────────
    def _active_viewer(self) -> ImageViewer:
        idx = self._tabs.currentIndex()
        if idx == 0:
            return self._det_viewer
        if idx == 1:
            return self._overlay_viewer
        if idx == 2:
            return self._tf_viewer
        return self._cloud_viewer

    def _zoom_in(self):  self._active_viewer().zoom_in()
    def _zoom_out(self): self._active_viewer().zoom_out()
    def _fit(self):      self._active_viewer().fit()


# ── ResultPanel ───────────────────────────────────────────────────────────────

class ResultPanel(QWidget):
    """Bottom panel with matrix, ROS, Autoware, quality, and export results."""

    load_requested = pyqtSignal()
    report_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("surface")
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(6)

        header = QHBoxLayout()
        hdr = QLabel("标定结果")
        hdr.setObjectName("sectionTitle")
        header.addWidget(hdr)
        header.addStretch()
        self._result_badge = QLabel("尚未运行")
        self._result_badge.setObjectName("statusBadge")
        header.addWidget(self._result_badge)
        load_button = QPushButton("加载结果")
        load_button.clicked.connect(self.load_requested)
        report_button = QPushButton("导出报告")
        report_button.clicked.connect(self.report_requested)
        header.addWidget(load_button)
        header.addWidget(report_button)
        lay.addLayout(header)

        self._tabs = QTabWidget()
        lay.addWidget(self._tabs, 1)
        overview = QWidget()
        overview_lay = QVBoxLayout(overview)
        overview_lay.setContentsMargins(2, 10, 2, 2)
        overview_lay.setSpacing(10)
        metric_row = QHBoxLayout()
        self._metric_labels = {}
        for key, label, tooltip in (
            ("quality", "质量结论", "综合 RMSE 和几何误差；仍需人工检查投影与安装关系。"),
            ("rmse", "外参 RMSE · mm", "圆心配准的均方根误差，越小表示几何对齐越好。"),
            ("geometry", "最大几何误差 · mm", "来自相机和 LiDAR 的已解析几何检查。"),
        ):
            cell = QWidget()
            box = QVBoxLayout(cell)
            box.setContentsMargins(0, 0, 12, 0)
            value = QLabel("—")
            value.setObjectName("metricValue")
            caption = QLabel(label)
            caption.setObjectName("hintLabel")
            cell.setToolTip(tooltip)
            box.addWidget(value)
            box.addWidget(caption)
            metric_row.addWidget(cell, 1)
            self._metric_labels[key] = value
        overview_lay.addLayout(metric_row)
        self._pose_summary = QLabel("Camera-FLU 位姿将在标定完成后显示")
        self._pose_summary.setObjectName("codeLabel")
        self._pose_summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._pose_summary.setWordWrap(True)
        self._pose_summary.setToolTip("相机在 LiDAR 坐标系下的位置和姿态：X 前、Y 左、Z 上。与 optical frame 的 RPY 定义不同。")
        overview_lay.addWidget(self._pose_summary)
        self._result_source = QLabel("导入已有结果或运行标定后，可检查质量并导出。")
        self._result_source.setObjectName("hintLabel")
        self._result_source.setWordWrap(True)
        overview_lay.addWidget(self._result_source)
        overview_lay.addStretch()
        self._tabs.addTab(overview, "概览")

        # ── Tab 1: 4×4 Matrix ─────────────────────────────────────────────────
        self._mat_table = QTableWidget(4, 4)
        self._mat_table.setHorizontalHeaderLabels(['col 0', 'col 1', 'col 2', 'col 3'])
        self._mat_table.setVerticalHeaderLabels(['row 0', 'row 1', 'row 2', 'row 3'])
        self._mat_table.horizontalHeader().setDefaultSectionSize(95)
        self._mat_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._mat_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for i in range(4):
            for j in range(4):
                item = QTableWidgetItem("─")
                item.setTextAlignment(Qt.AlignCenter)
                self._mat_table.setItem(i, j, item)
        self._tabs.addTab(self._mat_table, "4×4 Matrix")

        # ── Tab 2: Euler + Quat ───────────────────────────────────────────────
        euler_w = QWidget()
        euler_f = QFormLayout(euler_w)
        euler_f.setHorizontalSpacing(10)
        euler_f.setVerticalSpacing(4)
        self._euler_vals: Dict[str, QLabel] = {}
        euler_fields = [
            ('roll_deg',  'Roll  (deg)'), ('pitch_deg', 'Pitch (deg)'), ('yaw_deg',  'Yaw   (deg)'),
            ('roll_rad',  'Roll  (rad)'), ('pitch_rad', 'Pitch (rad)'), ('yaw_rad',  'Yaw   (rad)'),
            ('sep', None),
            ('qx', 'qx'), ('qy', 'qy'), ('qz', 'qz'), ('qw', 'qw'),
            ('sep2', None),
            ('tx', 'tx (m)'), ('ty', 'ty (m)'), ('tz', 'tz (m)'),
        ]
        for key, label in euler_fields:
            if label is None:
                line = QFrame()
                line.setFrameShape(QFrame.HLine)
                euler_f.addRow(line)
                continue
            lbl = QLabel("─")
            lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lbl.setStyleSheet("font-family: monospace;")
            self._euler_vals[key] = lbl
            euler_f.addRow(label + ':', lbl)
        self._tabs.addTab(euler_w, "Euler + Quat")

        # ── Tab 3: ROS YAML ───────────────────────────────────────────────────
        yaml_w = QWidget()
        yaml_lay = QVBoxLayout(yaml_w)
        yaml_lay.setSpacing(3)
        copy_btn = QPushButton("复制 ROS 外参")
        copy_btn.clicked.connect(self._copy_yaml)
        yaml_lay.addWidget(copy_btn)
        self._yaml_edit = QPlainTextEdit()
        self._yaml_edit.setReadOnly(True)
        self._yaml_edit.setFont(QFont("Monospace", 9))
        yaml_lay.addWidget(self._yaml_edit)
        self._tabs.addTab(yaml_w, "ROS YAML")

        # ── Tab 4: Autoware YAML ──────────────────────────────────────────────
        autoware_w = QWidget()
        autoware_lay = QVBoxLayout(autoware_w)
        autoware_form = QFormLayout()
        self._autoware_parent_edit = QLineEdit("sensor_kit_base_link")
        self._autoware_child_edit = QLineEdit("camera0/camera_link")
        self._autoware_invert_cb = QCheckBox("输出相机在父坐标系下的位姿（对 T_cam_lidar 取逆）")
        self._autoware_invert_cb.setChecked(True)
        self._autoware_invert_cb.setToolTip(
            "FAST-Calib2 输出雷达到相机的点变换；Autoware 通常需要相机在父坐标系下的位姿。"
        )
        autoware_form.addRow("Parent frame:", self._autoware_parent_edit)
        autoware_form.addRow("Child frame:", self._autoware_child_edit)
        autoware_form.addRow("变换方向:", self._autoware_invert_cb)
        autoware_lay.addLayout(autoware_form)
        autoware_buttons = QHBoxLayout()
        copy_autoware_btn = QPushButton("复制")
        copy_autoware_btn.clicked.connect(self._copy_autoware)
        export_autoware_btn = QPushButton("导出 Autoware YAML")
        export_autoware_btn.clicked.connect(self._export_autoware)
        autoware_buttons.addWidget(copy_autoware_btn)
        autoware_buttons.addWidget(export_autoware_btn)
        autoware_buttons.addStretch()
        autoware_lay.addLayout(autoware_buttons)
        self._autoware_edit = QPlainTextEdit()
        self._autoware_edit.setReadOnly(True)
        self._autoware_edit.setFont(QFont("Monospace", 9))
        self._autoware_edit.setPlainText("运行标定后生成 Autoware 外参。")
        autoware_lay.addWidget(self._autoware_edit)
        self._autoware_parent_edit.textChanged.connect(self._refresh_autoware)
        self._autoware_child_edit.textChanged.connect(self._refresh_autoware)
        self._autoware_invert_cb.stateChanged.connect(self._refresh_autoware)
        self._tabs.addTab(autoware_w, "Autoware")

        # ── Tab 5: Camera FLU ──────────────────────────────────────────────────
        flu_w = QWidget()
        flu_lay = QVBoxLayout(flu_w)
        flu_lay.setSpacing(3)
        self._camera_flu_edit = QPlainTextEdit()
        self._camera_flu_edit.setReadOnly(True)
        self._camera_flu_edit.setFont(QFont("Monospace", 9))
        self._camera_flu_edit.setPlainText(
            "运行标定后显示 Camera-FLU 输出：X forward, Y left, Z up。"
        )
        flu_lay.addWidget(self._camera_flu_edit)
        self._tabs.addTab(flu_w, "Camera FLU")

        # ── Tab 6: Quality ────────────────────────────────────────────────────
        quality_w = QWidget()
        quality_lay = QVBoxLayout(quality_w)
        quality_lay.setSpacing(3)
        self._quality_edit = QPlainTextEdit()
        self._quality_edit.setReadOnly(True)
        self._quality_edit.setFont(QFont("Monospace", 9))
        self._quality_edit.setPlainText("运行标定后显示质量结论、RMSE 和几何误差。")
        quality_lay.addWidget(self._quality_edit)
        self._tabs.addTab(quality_w, "质量详情")

        # ── Tab 7: Export ─────────────────────────────────────────────────────
        exp_w = QWidget()
        exp_lay = QVBoxLayout(exp_w)
        exp_lay.setAlignment(Qt.AlignTop)
        exp_lay.setSpacing(6)
        for label, suf in [
            ("导出完整 YAML  (.yaml)", ".yaml"),
            ("导出完整文本  (.txt)",  ".txt"),
            ("导出完整 CSV   (.csv)",  ".csv"),
        ]:
            btn = QPushButton(label)
            btn.setProperty("suffix", suf)
            btn.clicked.connect(self._export)
            exp_lay.addWidget(btn)
        autoware_export_btn = QPushButton("导出 Autoware 外参  (.yaml)")
        autoware_export_btn.clicked.connect(self._export_autoware)
        exp_lay.addWidget(autoware_export_btn)
        all_export_btn = QPushButton("一次导出全部格式")
        all_export_btn.clicked.connect(self._export_all)
        exp_lay.addWidget(all_export_btn)
        self._tabs.addTab(exp_w, "导出")

        # Scroll individual pages instead of letting long forms force window height.
        for index in range(self._tabs.count()):
            page = self._tabs.widget(index)
            if isinstance(page, QTableWidget):
                continue
            title = self._tabs.tabText(index)
            self._tabs.removeTab(index)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidget(page)
            self._tabs.insertTab(index, scroll, title)
        self._tabs.setCurrentIndex(0)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self._results: Optional[Dict] = None

    def update_results(self, R: np.ndarray, t: np.ndarray):
        res = build_result_formats(R, t)
        self._results = res
        flu = camera_flu_transforms(R, t)
        xyz = flu["t_lidar_flu"]
        rpy = np.rad2deg(rotation_to_rpy(flu["R_lidar_flu"]))
        self._pose_summary.setText(
            "Camera-FLU in LiDAR  |  " + "  ".join(f"{k} {v:+.4f} m" for k, v in zip("XYZ", xyz))
            + "\n" + "  ".join(f"{k} {v:+.2f}°" for k, v in zip(("Roll", "Pitch", "Yaw"), rpy))
        )
        set_state(self._result_badge, "结果已加载", "ready")

        # Matrix
        T4 = res['T4']
        for i in range(4):
            for j in range(4):
                self._mat_table.item(i, j).setText(f"{T4[i, j]:.6f}")

        # Euler + Quat
        if res['euler_deg'] is not None:
            e, er, q = res['euler_deg'], res['euler_rad'], res['quat']
            mapping = {
                'roll_deg': e[0],  'pitch_deg': e[1],  'yaw_deg': e[2],
                'roll_rad': er[0], 'pitch_rad': er[1], 'yaw_rad': er[2],
                'qx': q[0], 'qy': q[1], 'qz': q[2], 'qw': q[3],
                'tx': res['tx'], 'ty': res['ty'], 'tz': res['tz'],
            }
            for k, lbl in self._euler_vals.items():
                lbl.setText(f"{mapping[k]:+.8f}")

        # ROS YAML
        self._yaml_edit.setPlainText(res['ros_yaml'])
        self._camera_flu_edit.setPlainText(
            format_tf_numeric_summary(res['R'], res['t'], "current result")
        )
        self._refresh_autoware()

    def update_quality(self, quality: Dict, metrics: Dict):
        if not hasattr(self, "_quality_edit"):
            return
        lines = [f"质量结论: {quality.get('status', '未知')}"]
        rmse = metrics.get("rmse_m")
        status = quality.get("status", "未获取")
        self._metric_labels["quality"].setText(status)
        self._metric_labels["rmse"].setText(f"{rmse * 1000:.2f}" if rmse is not None else "未获取")
        geometry = [v["max_error_mm"] for v in metrics.get("geometry", {}).values() if "max_error_mm" in v]
        self._metric_labels["geometry"].setText(f"{max(geometry):.2f}" if geometry else "未获取")
        set_state(self._result_badge, "质量" + status, {"通过": "success", "警告": "warning", "失败": "error"}.get(status, "idle"))
        if rmse is not None:
            lines.append(f"外参 RMSE: {rmse:.6f} m")
        for label, vals in metrics.get("geometry", {}).items():
            lines.append(
                f"{label} 几何: RMSE={vals.get('rmse_mm', 0.0):.2f} mm, "
                f"max={vals.get('max_error_mm', 0.0):.2f} mm"
            )
        if quality.get("reasons"):
            lines.append("\n失败原因:")
            lines.extend(f"- {x}" for x in quality["reasons"])
        if quality.get("warnings"):
            lines.append("\n警告:")
            lines.extend(f"- {x}" for x in quality["warnings"])
        self._quality_edit.setPlainText("\n".join(lines))

    def _copy_yaml(self):
        QApplication.clipboard().setText(self._yaml_edit.toPlainText())

    def _refresh_autoware(self, *_args):
        if not self._results:
            return
        parent = self._autoware_parent_edit.text().strip()
        child = self._autoware_child_edit.text().strip()
        if not parent or not child:
            self._autoware_edit.setPlainText("Parent frame 和 Child frame 不能为空。")
            return
        _, text = build_autoware_extrinsic(
            self._results['R'],
            self._results['t'],
            parent,
            child,
            self._autoware_invert_cb.isChecked(),
        )
        self._autoware_edit.setPlainText(text)

    def _copy_autoware(self):
        if not self._results:
            QMessageBox.information(self, "Autoware", "No calibration results yet.")
            return
        QApplication.clipboard().setText(self._autoware_edit.toPlainText())

    def _export_autoware(self):
        if not self._results:
            QMessageBox.information(self, "Autoware", "No calibration results yet.")
            return
        parent = self._autoware_parent_edit.text().strip()
        child = self._autoware_child_edit.text().strip()
        if not parent or not child:
            QMessageBox.warning(self, "Autoware", "Parent frame 和 Child frame 不能为空。")
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Autoware Extrinsics",
            "autoware_extrinsics.yaml",
            "YAML (*.yaml *.yml)",
        )
        if path:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(self._autoware_edit.toPlainText())

    def _complete_export_data(self) -> Optional[Dict]:
        if not self._results:
            return None
        parent = self._autoware_parent_edit.text().strip()
        child = self._autoware_child_edit.text().strip()
        if not parent or not child:
            return None
        return build_complete_export_data(
            self._results,
            parent,
            child,
            self._autoware_invert_cb.isChecked(),
        )

    def _export_all(self):
        data = self._complete_export_data()
        if data is None:
            QMessageBox.information(self, "Export", "请先完成标定并填写有效的 frame 名称。")
            return
        directory = QFileDialog.getExistingDirectory(self, "选择完整结果导出目录")
        if not directory:
            return
        output_dir = Path(directory)
        yaml_text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
        text = build_complete_text(data, self._results['ros_yaml'])
        csv_text = build_complete_csv(data)
        files = {
            'calib_result_complete.yaml': yaml_text,
            'calib_result_complete.txt': text,
            'calib_result_complete.csv': csv_text,
            'autoware_extrinsics.yaml': self._autoware_edit.toPlainText(),
        }
        for name, content in files.items():
            (output_dir / name).write_text(content, encoding='utf-8')
        QMessageBox.information(
            self,
            "Export",
            "已导出完整结果:\n" + "\n".join(str(output_dir / name) for name in files),
        )

    def _export(self):
        suf = self.sender().property("suffix")
        if not self._results:
            QMessageBox.information(self, "Export", "No calibration results yet.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Results", f"calib_result{suf}", f"(*{suf})"
        )
        if not path:
            return
        res = self._results
        data = self._complete_export_data()
        if data is None:
            QMessageBox.warning(self, "Export", "Parent frame 和 Child frame 不能为空。")
            return
        if suf == '.yaml':
            with open(path, 'w', encoding='utf-8') as f:
                yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
        elif suf == '.csv':
            with open(path, 'w', encoding='utf-8') as f:
                f.write(build_complete_csv(data))
        else:  # .txt
            with open(path, 'w', encoding='utf-8') as f:
                f.write(build_complete_text(data, res['ros_yaml']))


# ── Shared UI theme and settings ──────────────────────────────────────────────

class TargetSettingsDialog(QDialog):
    """Edit calibration-board parameters outside the main work area."""

    def __init__(self, parameter_panel: ParameterPanel, save_callback, parent=None):
        super().__init__(parent)
        self._parameter_panel = parameter_panel
        self._save_callback = save_callback
        self.setWindowTitle("标定板参数设置")
        self.setModal(True)
        self.setMinimumWidth(520)
        self.resize(580, 630)

        layout = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        form = QFormLayout(body)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(6)
        self._spins: Dict[str, QDoubleSpinBox] = {}
        values = parameter_panel.target_params()
        for key, label in TARGET_PARAM_SPECS:
            spin = CommitSpinBox()
            spin.setRange(0.0, 100.0)
            spin.setDecimals(4)
            spin.setSingleStep(0.01)
            spin.setValue(values.get(key, PARAM_DEFAULTS[key]))
            spin.setMinimumWidth(180)
            self._spins[key] = spin
            form.addRow(label + ":", spin)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)

        buttons = QHBoxLayout()
        factory_btn = QPushButton("恢复出厂参数")
        factory_btn.clicked.connect(self._restore_factory_defaults)
        buttons.addWidget(factory_btn)
        buttons.addStretch()
        apply_btn = QPushButton("应用")
        apply_btn.clicked.connect(self._apply)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("保存")
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._save)
        buttons.addWidget(apply_btn)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(save_btn)
        layout.addLayout(buttons)

    def _values(self) -> Dict[str, float]:
        return {key: spin.value() for key, spin in self._spins.items()}

    def _apply(self):
        self._parameter_panel.set_target_params(self._values())
        self._parameter_panel.params_changed.emit()

    def _save(self):
        self._apply()
        self._save_callback()
        self.accept()

    def _restore_factory_defaults(self):
        defaults = load_target_factory_defaults()
        if not defaults:
            QMessageBox.warning(
                self,
                "恢复出厂参数",
                f"出厂参数文件不存在或无效:\n{TARGET_FACTORY_YAML}",
            )
            return
        for key, spin in self._spins.items():
            if key in defaults:
                spin.setValue(defaults[key])


# ── MainWindow ────────────────────────────────────────────────────────────────

class PreflightWorker(QThread):
    checked = pyqtSignal(object)

    def __init__(self, params, mode, parent=None):
        super().__init__(parent)
        self.params, self.mode = params, mode

    def run(self):
        try:
            result = preflight_check(self.params, self.mode)
        except Exception as exc:
            result = {"ok": False, "errors": [str(exc)], "warnings": [], "details": {}}
        self.checked.emit(result)


class InputImageWorker(QThread):
    loaded = pyqtSignal(str, object)

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.path = path

    def run(self):
        self.loaded.emit(self.path, read_image_bgr(self.path))


class MainWindow(QMainWindow):
    def __init__(self, yaml_path: Optional[str] = None):
        super().__init__()
        self.setWindowTitle("FAST-Calib2 · LiDAR–Camera 标定工作台")
        self.resize(1440, 900)
        self._worker = None
        self._check_worker = None
        self._image_worker = None
        self._previewed_input = None
        self._layout_initialized = False
        self._closing = False
        self._last_mode = "single"
        self._run_log_lines = []
        self._last_parsed_result = None
        self._last_quality = {}
        self._last_metrics = {}
        self._report_waiting_overlay = False
        self._results_loaded_for_run = False
        self._active_run_params = None
        self._loaded_params = None
        self._loaded_log_text = ""
        self._loaded_mode = "single"
        self._result_file_signatures = {}
        self._settings = QSettings("FAST-Calib2", "fast_calib_gui")
        self._theme_name = str(self._settings.value("ui_v2/theme", "dark"))
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(450)
        self._save_timer.timeout.connect(self._save_last_params)
        self._image_timer = QTimer(self)
        self._image_timer.setSingleShot(True)
        self._image_timer.setInterval(250)
        self._image_timer.timeout.connect(self._preview_input_image)
        self._run_clock = QTimer(self)
        self._run_clock.setInterval(1000)
        self._run_clock.timeout.connect(self._refresh_elapsed)
        self._run_started = None
        self._run_stage = ""

        file_menu = self.menuBar().addMenu("文件")
        for label, slot, shortcut in (
            ("加载配置…", self._load_yaml, "Ctrl+O"),
            ("保存配置…", self._save_yaml, "Ctrl+S"),
            ("加载已有结果", self._load_results, "Ctrl+L"),
            ("导出报告", self._export_report, "Ctrl+E"),
        ):
            action = QAction(label, self)
            action.setShortcut(shortcut)
            action.triggered.connect(slot)
            file_menu.addAction(action)

        settings_menu = self.menuBar().addMenu("设置")
        target_action = settings_menu.addAction("标定板参数…")
        target_action.triggered.connect(self._open_target_settings)
        theme_menu = settings_menu.addMenu("界面主题")
        theme_group = QActionGroup(self)
        theme_group.setExclusive(True)
        self._theme_actions = {}
        for key in THEME_KEYS:
            action = QAction(THEMES[key]["label"], self)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked, name=key: self._set_theme(name))
            theme_group.addAction(action)
            theme_menu.addAction(action)
            self._theme_actions[key] = action
        reset_layout = settings_menu.addAction("恢复默认布局")
        reset_layout.triggered.connect(self._apply_default_splitter_sizes)
        tools_menu = self.menuBar().addMenu("工具")
        manual_action = QAction(icon("tune"), "手动调节", self)
        manual_action.triggered.connect(self._open_manual_extrinsic_preview)
        tools_menu.addAction(manual_action)
        teaching_action = tools_menu.addAction("教学实验 · EXP05")
        teaching_action.triggered.connect(self._open_teaching)


        tb = self.addToolBar("工作台")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        brand = QWidget()
        brand_lay = QVBoxLayout(brand)
        brand_lay.setContentsMargins(0, 0, 20, 0)
        brand_lay.setSpacing(0)
        title = QLabel("FAST-Calib2")
        title.setObjectName("productTitle")
        subtitle = QLabel("LiDAR–Camera  /  标定工作台")
        subtitle.setObjectName("hintLabel")
        brand_lay.addWidget(title)
        brand_lay.addWidget(subtitle)
        tb.addWidget(brand)
        self._status_badge = QLabel("未检查")
        self._status_badge.setObjectName("statusBadge")
        tb.addWidget(self._status_badge)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        self._act_preflight = QAction(icon("check"), "数据检查", self)
        self._act_preflight.triggered.connect(lambda: self._preflight())
        tb.addAction(self._act_preflight)
        tb.addAction(manual_action)
        tb.addSeparator()
        self._act_single = QAction(icon("play"), "单场景标定", self)
        self._act_single.triggered.connect(lambda: self._run("single"))
        tb.addAction(self._act_single)
        tb.widgetForAction(self._act_single).setObjectName("primaryCommand")
        self._act_multi = QAction(icon("layers"), "多场景标定", self)
        self._act_multi.triggered.connect(lambda: self._run("multi"))
        tb.addAction(self._act_multi)
        self._act_stop = QAction(icon("stop"), "停止", self)
        self._act_stop.triggered.connect(self._stop)
        self._act_stop.setEnabled(False)
        tb.addAction(self._act_stop)

        central = QWidget()
        central.setObjectName("workbench")
        self.setCentralWidget(central)
        main_lay = QVBoxLayout(central)
        main_lay.setContentsMargins(16, 12, 16, 8)
        main_lay.setSpacing(8)
        self._progress = QProgressBar()
        self._progress.setRange(0, 0)
        self._progress.setTextVisible(False)
        self._progress.hide()
        main_lay.addWidget(self._progress)

        inspector = QWidget()
        inspector_lay = QVBoxLayout(inspector)
        inspector_lay.setContentsMargins(0, 0, 0, 0)
        inspector_lay.setSpacing(10)
        inspector_header = QHBoxLayout()
        label = QLabel("标定配置")
        label.setObjectName("sectionTitle")
        inspector_header.addWidget(label)
        inspector_header.addStretch()
        load_btn = QPushButton("加载")
        load_btn.setToolTip("加载参数 YAML · Ctrl+O")
        load_btn.clicked.connect(self._load_yaml)
        save_btn = QPushButton("保存")
        save_btn.setToolTip("保存参数 YAML · Ctrl+S")
        save_btn.clicked.connect(self._save_yaml)
        inspector_header.addWidget(load_btn)
        inspector_header.addWidget(save_btn)
        inspector_lay.addLayout(inspector_header)
        self._params = ParameterPanel()
        inspector_lay.addWidget(self._params, 1)
        self._check_notice = QLabel("准备数据后执行检查，确认图像、话题和内参。")
        self._check_notice.setObjectName("notice")
        self._check_notice.setWordWrap(True)
        self._check_notice.setTextFormat(Qt.RichText)
        self._check_notice.setTextInteractionFlags(Qt.LinksAccessibleByMouse)
        self._check_notice.linkActivated.connect(self._reveal_check_issue)
        inspector_lay.addWidget(self._check_notice)
        self._params.notice.connect(self._show_notice)
        self._params.params_changed.connect(self._on_params_changed)

        self._viz = VisualizationPanel()
        self._viz.overlay_ready.connect(self._finish_report_overlay)
        self._results = ResultPanel()
        self._results.load_requested.connect(self._load_results)
        self._results.report_requested.connect(self._export_report)
        self._workspace_split = QSplitter(Qt.Vertical)
        self._workspace_split.setChildrenCollapsible(False)
        self._workspace_split.setHandleWidth(10)
        self._workspace_split.addWidget(self._viz)
        self._workspace_split.addWidget(self._results)
        self._workspace_split.setStretchFactor(0, 3)
        self._workspace_split.setStretchFactor(1, 1)
        self._main_horiz = QSplitter(Qt.Horizontal)
        self._main_horiz.setChildrenCollapsible(False)
        self._main_horiz.setHandleWidth(12)
        self._main_horiz.addWidget(inspector)
        self._main_horiz.addWidget(self._workspace_split)
        self._main_horiz.setStretchFactor(0, 0)
        self._main_horiz.setStretchFactor(1, 1)
        main_lay.addWidget(self._main_horiz, 1)

        self._log_section = CollapsibleSection("运行日志", False)
        self._log = QPlainTextEdit()
        self._log.setObjectName("logOutput")
        self._log.setReadOnly(True)
        self._log.setMaximumBlockCount(3000)
        self._log.setMinimumHeight(80)
        self._log.setMaximumHeight(140)
        self._log_section.content.addWidget(self._log)
        main_lay.addWidget(self._log_section)
        self.statusBar().showMessage("离线标定工作台 · 就绪")
        self._elapsed_label = QLabel("")
        self.statusBar().addPermanentWidget(self._elapsed_label)

        if yaml_path and os.path.isfile(yaml_path):
            self._params.load_yaml(yaml_path)
        else:
            self._load_last_params()
        for key, section in self._params._sections.items():
            expanded = self._settings.value("ui_v2/section_" + key, key in ("data", "roi"), type=bool)
            section.set_expanded(expanded)
            section.toggle.toggled.connect(lambda checked, name=key: self._settings.setValue("ui_v2/section_" + name, checked))
        self.apply_theme(self._theme_name)
        self._image_timer.start()

    def _open_teaching(self):
        # Independent launch keeps ordinary mode and its files intact.
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--teaching'],
                         start_new_session=True)

    def _show_notice(self, message):
        self._check_notice.setText(html_escape(str(message)))
        self.statusBar().showMessage(str(message), 7000)

    def _reveal_check_issue(self, target):
        self._params.reveal(target)

    def _on_params_changed(self):
        self._save_timer.start()
        self._image_timer.start()
        if self._worker or self._check_worker:
            return
        set_state(self._status_badge, "未检查")
        if self._loaded_params is not None and self._params.get_params() != self._loaded_params:
            set_state(self._results._result_badge, "对应上次配置", "warning")
            self._viz._source_hint.setText("当前视图对应上次配置 · 重新标定后更新")
        self._check_notice.setText("参数已更新，请重新执行数据检查。")

    def _preview_input_image(self):
        path = self._params._img_edit.text().strip()
        if self._image_worker or not os.path.isfile(path) or path == self._previewed_input:
            return
        worker = InputImageWorker(path, self)
        self._image_worker = worker
        worker.loaded.connect(self._on_input_image)
        worker.finished.connect(self._on_input_image_finished)
        worker.start()

    def _on_input_image(self, path, image):
        if self._closing or path != self._params._img_edit.text().strip():
            return
        if self._loaded_params == self._params.get_params():
            return
        self._previewed_input = path
        if image is not None:
            self._viz._det_viewer.set_image(image)
            self._viz._det_viewer.fit()
            self._viz._tabs.setCurrentIndex(0)
            self._viz._source_hint.setText(f"原始图像 · {os.path.basename(path)} · {image.shape[1]} × {image.shape[0]} · 尚未检测")
            self._viz._source_hint.setToolTip(path)
        else:
            self._show_notice("图像无法读取，请检查文件格式或完整性。")

    def _on_input_image_finished(self):
        self._image_worker.deleteLater()
        self._image_worker = None
        if not self._closing:
            self._image_timer.start()

    def _refresh_elapsed(self):
        if self._run_started is not None:
            seconds = (datetime.now() - self._run_started).total_seconds()
            self._elapsed_label.setText(f"{self._run_stage}  ·  {seconds:.0f} s")

    def _open_manual_extrinsic_preview(self):
        current_result = self._last_parsed_result
        if current_result is None:
            out = self._params.get_params().get("output_path", "")
            candidates = [
                os.path.join(out, "single_calib_result.txt"),
                os.path.join(out, "multi_calib_result.txt"),
            ] if out else []
            existing = [p for p in candidates if os.path.isfile(p)]
            existing.sort(key=lambda p: os.path.getmtime(p), reverse=True)
            for path in existing:
                parsed = parse_calib_result(path)
                if parsed:
                    current_result = parsed
                    break
        dlg = ManualExtrinsicPreviewDialog(
            self._params.get_params(),
            current_result=current_result,
            parent=self,
        )
        dlg.exec_()

    def apply_theme(self, theme_name: str):
        app = QApplication.instance()
        if app is None:
            return
        self._theme_name = apply_app_theme(app, theme_name)
        for key, action in self._theme_actions.items():
            action.setChecked(key == self._theme_name)

    def _set_theme(self, key: str):
        if key not in THEMES or key == self._theme_name:
            return
        self._settings.setValue("ui_v2/theme", key)
        self.apply_theme(key)

    def _open_target_settings(self):
        if self._worker or self._check_worker:
            self._show_notice("当前任务结束后可修改标定板参数。")
            return
        dialog = TargetSettingsDialog(
            self._params,
            self._save_last_params,
            self,
        )
        dialog.exec_()

    def _load_last_params(self):
        raw = self._settings.value("last_params", "")
        if not raw:
            return
        try:
            data = yaml.safe_load(str(raw)) or {}
        except Exception as exc:
            self._log_line(f"[GUI] 上次参数恢复失败: {exc}")
            return
        if isinstance(data, dict):
            self._params.set_params(data)
            self._log_line("[GUI] 已恢复上次关闭时的 bag/image/output/topic 参数。")
            self.statusBar().showMessage("已恢复上次使用的参数和路径。")

    def _save_last_params(self):
        try:
            self._settings.setValue(
                "last_params",
                yaml.dump(self._params.get_params(), default_flow_style=False, allow_unicode=True),
            )
            self._settings.sync()
        except Exception as exc:
            self._log_line(f"[GUI] 保存上次参数失败: {exc}")

    def showEvent(self, event):
        super().showEvent(event)
        if not self._layout_initialized:
            self._layout_initialized = True
            self._apply_default_splitter_sizes()
            for key, splitter in (("main_split", self._main_horiz), ("workspace_split", self._workspace_split)):
                state = self._settings.value("ui_v2/" + key)
                if state is not None:
                    splitter.restoreState(state)

    def closeEvent(self, event):
        self._closing = True
        self._viz._closing = True
        self._image_timer.stop()
        self._save_timer.stop()
        self._run_clock.stop()
        if self._worker and self._worker.isRunning():
            self._worker.abort()
        threads = self.findChildren(QThread) + ([self._worker] if self._worker else [])
        if any(thread.isRunning() for thread in threads):
            self.statusBar().showMessage("正在结束后台任务…")
            event.ignore()
            QTimer.singleShot(100, self.close)
            return
        self._settings.setValue("ui_v2/main_split", self._main_horiz.saveState())
        self._settings.setValue("ui_v2/workspace_split", self._workspace_split.saveState())
        self._save_last_params()
        super().closeEvent(event)

    def _apply_default_splitter_sizes(self):
        """Keep the inspector narrow and the active visualization dominant."""
        if self._main_horiz and self._main_horiz.width() > 100:
            w = self._main_horiz.width()
            left = 400 if w >= 1400 else 350
            self._main_horiz.setSizes([left, w - left])
        h = self._workspace_split.height()
        self._workspace_split.setSizes([max(230, h - 250), 250])

    # ── toolbar actions ───────────────────────────────────────────────────────
    def _load_yaml(self):
        if self._worker or self._check_worker:
            self._show_notice("任务运行中，结束后可更换配置。")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "加载参数配置", "", "YAML (*.yaml *.yml)"
        )
        if path:
            try:
                self._params.load_yaml(path)
            except (OSError, yaml.YAMLError) as exc:
                self._show_notice(f"配置加载失败：{exc}")
                return
            self._save_last_params()
            self._log_line(f"[GUI] 已加载配置：{path}")
            self.statusBar().showMessage(f"已加载：{path}")

    def _save_yaml(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "保存参数配置", "qr_params.yaml", "YAML (*.yaml *.yml)"
        )
        if path:
            try:
                self._params.save_yaml(path)
            except OSError as exc:
                self._show_notice(f"配置保存失败：{exc}")
                return
            self._save_last_params()
            self._log_line(f"[GUI] 已保存配置：{path}")
            self.statusBar().showMessage(f"已保存：{path}")

    def _set_busy(self, busy, running=False):
        self._params.setEnabled(not busy)
        self._act_single.setEnabled(not busy)
        self._act_multi.setEnabled(not busy)
        self._act_preflight.setEnabled(not busy)
        self._act_stop.setEnabled(running)
        self._progress.setVisible(busy)

    def _preflight(self, mode="single", run_after=False):
        if self._worker or self._check_worker or self._closing:
            return
        self._save_last_params()
        params = self._params.get_params()
        params["scene_records"] = self._params.locked_scene_records()
        self._pending_run = run_after
        self._checked_result = None
        self._set_busy(True)
        set_state(self._status_badge, "检查中", "running")
        self._check_notice.setText("正在检查文件、图像、点云话题与参数…")
        worker = PreflightWorker(params, mode, self)
        self._check_worker = worker
        worker.checked.connect(self._on_preflight_checked)
        worker.finished.connect(self._on_preflight_finished)
        worker.start()

    def _on_preflight_checked(self, result):
        self._checked_result = result
        messages = result["errors"] + result["warnings"]
        fields = {"bag": self._params._bag_edit, "图像": self._params._img_edit,
                  "输出": self._params._out_edit, "topic": self._params._topic_edit,
                  **self._params._cam_spins}
        for key, field in fields.items():
            invalid = any(key.lower() in message.lower() for message in result["errors"])
            field.setProperty("invalid", invalid)
            field.style().unpolish(field)
            field.style().polish(field)
        for message in messages:
            self._log_line("[预检] " + message)
        if not messages:
            self._check_notice.setText("检查通过。数据与参数已就绪，可以开始标定。")
        else:
            links = []
            for message in messages[:3]:
                section = ("camera" if any(k in message for k in ("fx", "fy", "cx", "cy", "内参", "marker", "radius"))
                           else "roi" if "topic" in message.lower() else "scenes" if "场景" in message else "data")
                links.append(f'<a style="color:{theme_color("warning").name()}" href="{section}">{html_escape(message)}</a>')
            if len(messages) > 3:
                links.append(f"另有 {len(messages)-3} 项，请展开运行日志。")
            self._check_notice.setText("<br/>".join(links))
        state = "ready" if result["ok"] and not result["warnings"] else "warning" if result["ok"] else "error"
        set_state(self._status_badge, "可运行" if result["ok"] else "需要处理", state)

    def _on_preflight_finished(self):
        worker = self._check_worker
        self._check_worker = None
        self._set_busy(False)
        result = self._checked_result
        params, mode = worker.params, worker.mode
        worker.deleteLater()
        if not self._closing and result and result["ok"] and self._pending_run:
            self._start_calibration(params, mode)

    def _run(self, mode):
        self._preflight(mode, run_after=True)

    @staticmethod
    def _file_signature(path):
        try:
            st = os.stat(path)
            return st.st_mtime_ns, st.st_size
        except OSError:
            return None

    def _start_calibration(self, params, mode):
        out = params.get("output_path", "").strip()
        try:
            os.makedirs(out, exist_ok=True)
            if mode == "multi":
                record = write_scene_records(out, params["scene_records"])
                if record:
                    self._log_line("[场景] 已从锁定场景生成 " + str(record))
                else:
                    self._log_line("[场景] 使用历史记录：" + os.path.join(out, "circle_center_record.txt"))
        except OSError as exc:
            set_state(self._status_badge, "运行失败", "error")
            self._show_notice(f"无法准备输出目录：{exc}")
            return
        self._active_run_params = params
        self._last_mode = mode
        self._run_log_lines = []
        self._results_loaded_for_run = False
        self._result_file_signatures = {
            name: self._file_signature(os.path.join(out, name))
            for name in ("single_calib_result.txt", "multi_calib_result.txt")
        }
        self._run_started = datetime.now()
        self._run_stage = "启动标定"
        self._run_rc = -1
        self._run_clock.start()
        set_state(self._status_badge, "运行中", "running")
        if self._last_parsed_result:
            set_state(self._results._result_badge, "上次结果 · 本次运行中", "warning")
        self._set_busy(True, running=True)
        self._check_notice.setText("使用启动时的参数进行标定。可以查看视图、日志，或停止运行。")
        self._worker = CalibWorker(params, mode)
        self._worker.log_line.connect(self._log_line)
        self._worker.completed.connect(self._on_finished)
        self._worker.finished.connect(self._on_calib_thread_finished)
        self._worker.start()

    def _stop(self):
        if self._worker:
            self._worker.abort()
            self._run_stage = "正在停止"
            self._log_line("[GUI] 已请求停止标定。")

    def _on_finished(self, rc):
        self._run_rc = rc

    def _on_calib_thread_finished(self):
        worker = self._worker
        self._worker = None
        worker.deleteLater()
        self._run_clock.stop()
        self._refresh_elapsed()
        self._set_busy(False)
        if self._closing:
            return
        rc = self._run_rc
        if rc == 0:
            self._load_results(from_run=True)
        else:
            set_state(self._status_badge, "已停止" if rc == -2 else "运行失败", "warning" if rc == -2 else "error")
            self._show_notice("标定已停止。" if rc == -2 else f"标定退出码 {rc}，请查看运行日志。")
            if self._last_parsed_result:
                set_state(self._results._result_badge, "上次结果 · 本次未完成", "warning")

    def _load_results(self, _checked=False, from_run=False):
        if self._worker or self._check_worker:
            self._show_notice("请等待当前任务结束后加载已有结果。")
            return
        p = self._active_run_params if from_run else self._params.get_params()
        out = p.get('output_path', '').rstrip('/') + '/'
        loaded = None
        result_files = (
            ('multi_calib_result.txt', 'single_calib_result.txt')
            if self._last_mode == "multi"
            else ('single_calib_result.txt', 'multi_calib_result.txt')
        )
        for fname in result_files:
            if from_run and (fname != result_files[0] or self._file_signature(out + fname) == self._result_file_signatures.get(fname)):
                continue
            parsed = parse_calib_result(out + fname)
            if parsed:
                self._results.update_results(parsed['R'], parsed['t'])
                loaded = parsed
                self._results._result_source.setText("来源：" + out + fname)
                self._log_line(f"[GUI] 已加载结果：{out + fname}")
                break
        if loaded is None:
            self._log_line(f"[GUI] 当前输出目录未找到可解析的标定结果: {out}")
            self._show_notice("未找到本次生成的有效外参。已有显示不代表本次成功。" if from_run else "输出目录中没有可解析的标定结果。")
            set_state(self._status_badge, "未获取结果", "warning")
            return
        self._last_parsed_result = loaded
        self._loaded_params = {k: v for k, v in p.items() if k != "scene_records"}
        self._loaded_mode = self._last_mode if from_run else ("multi" if fname.startswith("multi") else "single")
        self._results_loaded_for_run = True
        self._report_waiting_overlay = True
        self._viz.refresh_after_calib(p, loaded, fname)
        if from_run and self._last_mode == "single":
            ok = self._params.capture_scene(0)
            if ok:
                self._log_line("[场景] 已自动把本次单场景记录保存到 Scene 1，可手动保存到其他 Scene。")
        log_text = "\n".join(self._run_log_lines) if from_run else ""
        self._loaded_log_text = log_text
        self._last_metrics = parse_quality_from_log(log_text)
        self._last_quality = assess_quality(
            self._last_metrics,
            COMMERCIAL_PROFILE.get("quality_thresholds", QUALITY_DEFAULTS),
        )
        self._results.update_quality(self._last_quality, self._last_metrics)
        set_state(self._status_badge, "已完成" if from_run else "已加载结果", "success" if self._last_quality.get("status") == "通过" else "warning")
        self._check_notice.setText("结果已加载。请检查投影对齐、坐标关系与质量详情。")
        self._log_line(f"[质量] 结论: {self._last_quality.get('status', '未知')}")
        report_dir = generate_calibration_report(
            p,
            self._last_parsed_result,
            self._last_quality,
            self._last_metrics,
            self._loaded_mode,
            log_text,
            self._viz.overlay_image(),
        )
        if report_dir:
            self._log_line(f"[报告] 已生成: {report_dir}")

    def _finish_report_overlay(self):
        if self._report_waiting_overlay and not self._closing:
            self._report_waiting_overlay = False
            self._export_report()

    def _export_report(self):
        if not self._last_quality:
            self._show_notice("尚无可导出的报告，请先运行标定或加载结果。")
            return
        p = self._loaded_params or self._params.get_params()
        report_dir = generate_calibration_report(
            p,
            self._last_parsed_result,
            self._last_quality,
            self._last_metrics,
            self._loaded_mode,
            self._loaded_log_text,
            self._viz.overlay_image(),
        )
        if report_dir:
            self._show_notice(f"报告已导出：{report_dir}")
            self._log_line(f"[报告] 已重新导出: {report_dir}")

    def _log_line(self, text: str):
        self._log.appendPlainText(text)
        if self._worker:
            self._run_log_lines.append(text)
            clean = strip_ansi(text)
            for token, stage in (
                ("bag", "读取数据"), ("[LiDAR]", "检测点云特征"),
                ("[QR]", "检测图像特征"), ("[Geometry]", "检查特征几何"),
                ("[Result]", "求解与保存结果"), ("Saved", "保存结果"),
            ):
                if token in clean:
                    self._run_stage = stage
                    break
            self._refresh_elapsed()
        self._log.verticalScrollBar().setValue(self._log.verticalScrollBar().maximum())


# ── entry point ───────────────────────────────────────────────────────────────

def main():
    if '--teaching' in sys.argv:
        from teaching_mode import main as teaching_main
        return teaching_main()
    yaml_arg = sys.argv[1] if len(sys.argv) > 1 else None
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    app.setStyle('Fusion')

    settings = QSettings("FAST-Calib2", "fast_calib_gui")
    theme = str(settings.value("ui_v2/theme", "dark"))
    apply_app_theme(app, theme)

    win = MainWindow(yaml_arg)
    available = app.primaryScreen().availableGeometry()
    win.resize(min(1440, available.width() - 24), min(900, available.height() - 48))
    win.show()
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
