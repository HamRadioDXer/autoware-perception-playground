"""Pose / coverage guidance for AprilGrid calibration (checkerboard-style hints)."""

import cv2
import numpy as np

# Screen 3x3 zones (row-major: top-left → bottom-right)
SCREEN_ZONES = [
    "screen_tl", "screen_tc", "screen_tr",
    "screen_ml", "screen_center", "screen_mr",
    "screen_bl", "screen_bc", "screen_br",
]

DISTANCE_KEYS = ["dist_near", "dist_mid", "dist_far"]
TILT_KEYS = ["tilt_pitch_up", "tilt_pitch_down", "tilt_yaw_left", "tilt_yaw_right"]

ALL_POSE_KEYS = SCREEN_ZONES + DISTANCE_KEYS + TILT_KEYS

POSE_LABELS = {
    "screen_tl": "画面左上",
    "screen_tc": "画面上方",
    "screen_tr": "画面右上",
    "screen_ml": "画面左侧",
    "screen_center": "画面正中",
    "screen_mr": "画面右侧",
    "screen_bl": "画面左下",
    "screen_bc": "画面下方",
    "screen_br": "画面右下",
    "dist_near": "近距离",
    "dist_mid": "中距离",
    "dist_far": "远距离",
    "tilt_pitch_up": "俯仰↑（上缘远离）",
    "tilt_pitch_down": "俯仰↓（下缘远离）",
    "tilt_yaw_left": "偏航←（左侧远离）",
    "tilt_yaw_right": "偏航→（右侧远离）",
}

POSE_ACTIONS = {
    "screen_tl": "把标定板移到画面左上角，仍保持完整入画",
    "screen_tc": "把标定板移到画面上方中央",
    "screen_tr": "把标定板移到画面右上角",
    "screen_ml": "把标定板移到画面左侧",
    "screen_center": "标定板居中、正对相机",
    "screen_mr": "把标定板移到画面右侧",
    "screen_bl": "把标定板移到画面左下角",
    "screen_bc": "把标定板移到画面下方",
    "screen_br": "把标定板移到画面右下角",
    "dist_near": "靠近相机（约占画面 1/3 以上），保持清晰",
    "dist_mid": "中等距离，标定板清晰充满画面中部",
    "dist_far": "远离相机（标定板较小但仍可检测）",
    "tilt_pitch_up": "绕水平轴向上倾斜（顶部远离相机）",
    "tilt_pitch_down": "绕水平轴向下倾斜（底部远离相机）",
    "tilt_yaw_left": "向左偏转（左侧远离相机）",
    "tilt_yaw_right": "向右偏转（右侧远离相机）",
}

# Recommended collection order
POSE_PRIORITY = [
    "screen_center",
    "dist_mid",
    "tilt_yaw_left",
    "tilt_yaw_right",
    "tilt_pitch_up",
    "tilt_pitch_down",
    "screen_tl",
    "screen_tr",
    "screen_bl",
    "screen_br",
    "screen_ml",
    "screen_mr",
    "screen_tc",
    "screen_bc",
    "dist_near",
    "dist_far",
]


def _zone_from_point(rx, ry):
    """Map normalized image coords (0..1) to 3x3 screen zone key."""
    col = 0 if rx < 0.33 else (2 if rx > 0.67 else 1)
    row = 0 if ry < 0.33 else (2 if ry > 0.67 else 1)
    return SCREEN_ZONES[row * 3 + col]


def _distance_key(area_ratio):
    if area_ratio > 0.14:
        return "dist_near"
    if area_ratio < 0.045:
        return "dist_far"
    return "dist_mid"


def classify_pose_from_observation(observation, image_width, image_height):
    """
    Classify board pose into screen / distance / tilt bins from detected corners.
    Returns dict with active keys, metrics, and human-readable summary.
    """
    if observation is None or image_width <= 0 or image_height <= 0:
        return {
            "active_keys": [],
            "screen_zone": None,
            "distance": None,
            "tilts": [],
            "summary": "",
            "centroid": None,
            "area_ratio": 0.0,
        }

    try:
        img_pts = np.array(observation.getCornersImageFrame(), dtype=np.float64)
        tgt_pts = np.array(observation.getCornersTargetFrame(), dtype=np.float64)
    except Exception:
        return {
            "active_keys": [],
            "screen_zone": None,
            "distance": None,
            "tilts": [],
            "summary": "",
            "centroid": None,
            "area_ratio": 0.0,
        }

    if img_pts.size == 0 or img_pts.shape[0] < 4:
        return {
            "active_keys": [],
            "screen_zone": None,
            "distance": None,
            "tilts": [],
            "summary": "",
            "centroid": None,
            "area_ratio": 0.0,
        }

    if img_pts.shape[1] > 2:
        img_pts = img_pts[:, :2]
    if tgt_pts.shape[1] > 2:
        tgt_xy = tgt_pts[:, :2]
    else:
        tgt_xy = tgt_pts

    cx = float(np.mean(img_pts[:, 0]))
    cy = float(np.mean(img_pts[:, 1]))
    rx = cx / float(image_width)
    ry = cy / float(image_height)

    xmin, ymax = np.min(img_pts, axis=0)
    xmax, ymax2 = np.max(img_pts, axis=0)
    ymax = max(ymax, ymax2)
    bbox_area = max(1.0, (xmax - xmin) * (ymax - ymin))
    area_ratio = bbox_area / float(image_width * image_height)

    screen_zone = _zone_from_point(rx, ry)
    distance = _distance_key(area_ratio)

    # tilt from target-plane halves
    tilts = []
    tgt_x_med = np.median(tgt_xy[:, 0])
    tgt_y_med = np.median(tgt_xy[:, 1])
    left = img_pts[tgt_xy[:, 0] < tgt_x_med]
    right = img_pts[tgt_xy[:, 0] >= tgt_x_med]
    top = img_pts[tgt_xy[:, 1] < tgt_y_med]
    bottom = img_pts[tgt_xy[:, 1] >= tgt_y_med]

    def _span(pts):
        if len(pts) < 2:
            return 0.0
        return float(np.linalg.norm(np.max(pts, axis=0) - np.min(pts, axis=0)))

    top_span = _span(top)
    bottom_span = _span(bottom)
    left_span = _span(left)
    right_span = _span(right)

    if top_span > 0 and bottom_span > 0:
        if top_span < bottom_span * 0.82:
            tilts.append("tilt_pitch_up")
        if bottom_span < top_span * 0.82:
            tilts.append("tilt_pitch_down")
    if left_span > 0 and right_span > 0:
        if left_span < right_span * 0.82:
            tilts.append("tilt_yaw_left")
        if right_span < left_span * 0.82:
            tilts.append("tilt_yaw_right")

    active_keys = [screen_zone, distance] + tilts
    labels = [POSE_LABELS.get(k, k) for k in active_keys]
    summary = " | ".join(labels)

    return {
        "active_keys": active_keys,
        "screen_zone": screen_zone,
        "distance": distance,
        "tilts": tilts,
        "summary": summary,
        "centroid": (cx, cy),
        "area_ratio": area_ratio,
        "norm_center": (rx, ry),
    }


class PoseCoverageTracker:
    """Track which pose bins have been seen during bag playback / scan."""
    def __init__(self):
        self._covered = {k: 0 for k in ALL_POSE_KEYS}
        self._total_frames = 0
        self._success_frames = 0

    def reset(self):
        self._covered = {k: 0 for k in ALL_POSE_KEYS}
        self._total_frames = 0
        self._success_frames = 0

    def update(self, pose_info, success):
        self._total_frames += 1
        if not success:
            return
        self._success_frames += 1
        for key in pose_info.get("active_keys", []):
            if key in self._covered:
                self._covered[key] += 1

    def covered_keys(self):
        return [k for k, n in self._covered.items() if n > 0]

    def coverage_ratio(self):
        n = sum(1 for v in self._covered.values() if v > 0)
        return n / float(len(ALL_POSE_KEYS))

    def next_hint(self):
        for key in POSE_PRIORITY:
            if self._covered[key] == 0:
                return {
                    "key": key,
                    "label": POSE_LABELS.get(key, key),
                    "action": POSE_ACTIONS.get(key, ""),
                }
        return {
            "key": None,
            "label": "位姿覆盖充分",
            "action": "可停止采集或再补充少量随机姿态",
        }

    def checklist_html(self):
        lines = ["<b>位姿覆盖清单</b>（绿=已采集）<br/>"]
        for key in POSE_PRIORITY:
            mark = "✅" if self._covered[key] > 0 else "⬜"
            lines.append(f"{mark} {POSE_LABELS.get(key, key)}<br/>")
        ratio = self.coverage_ratio() * 100
        lines.append(f"<br/>覆盖 {len(self.covered_keys())}/{len(ALL_POSE_KEYS)} ({ratio:.0f}%)")
        return "".join(lines)

    def summary_text(self):
        hint = self.next_hint()
        ratio = self.coverage_ratio() * 100
        return (
            "位姿覆盖 {0}/{1} ({2:.0f}%)  |  下一步: {3} — {4}".format(
                len(self.covered_keys()),
                len(ALL_POSE_KEYS),
                ratio,
                hint["label"],
                hint["action"],
            )
        )

    def to_dict(self):
        return {
            "covered": dict(self._covered),
            "total_frames": self._total_frames,
            "success_frames": self._success_frames,
            "coverage_ratio": self.coverage_ratio(),
            "next_hint": self.next_hint(),
        }


def draw_pose_guides_on_image(vis, pose_info, accent_bgr=(194, 24, 91)):
    """Draw 3x3 screen grid, centroid, and pose labels on BGR preview image."""
    if vis is None:
        return vis
    h, w = vis.shape[:2]
    for i in range(1, 3):
        x = int(w * i / 3)
        y = int(h * i / 3)
        cv2.line(vis, (x, 0), (x, h), (70, 70, 70), 1)
        cv2.line(vis, (0, y), (w, y), (70, 70, 70), 1)

    zone = pose_info.get("screen_zone")
    if zone and zone in SCREEN_ZONES:
        zi = SCREEN_ZONES.index(zone)
        row, col = divmod(zi, 3)
        x0 = int(col * w / 3)
        y0 = int(row * h / 3)
        x1 = int((col + 1) * w / 3)
        y1 = int((row + 1) * h / 3)
        overlay = vis.copy()
        cv2.rectangle(overlay, (x0, y0), (x1, y1), accent_bgr, -1)
        cv2.addWeighted(overlay, 0.18, vis, 0.82, 0, vis)
        cv2.rectangle(vis, (x0, y0), (x1, y1), accent_bgr, 2)

    norm = pose_info.get("norm_center")
    if norm:
        cx = int(norm[0] * w)
        cy = int(norm[1] * h)
        cv2.drawMarker(vis, (cx, cy), (0, 255, 255), cv2.MARKER_CROSS, 14, 2)

    summary = pose_info.get("summary") or ""
    if summary:
        cv2.rectangle(vis, (0, 0), (w, 36), (0, 0, 0), -1)
        cv2.putText(
            vis,
            summary[:90],
            (8, 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )
    return vis
