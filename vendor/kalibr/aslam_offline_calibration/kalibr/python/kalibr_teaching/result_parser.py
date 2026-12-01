"""Parse Kalibr calibration outputs."""

import os
import re

try:
    import yaml
except ImportError:
    yaml = None


def load_yaml(path):
    if yaml is None:
        raise RuntimeError("PyYAML is required")
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def parse_camchain(path):
    data = load_yaml(path)
    cameras = []
    for key in sorted(data.keys()):
        if not key.startswith("cam"):
            continue
        cam = data[key]
        intr = cam.get("intrinsics", [])
        dist = cam.get("distortion_coeffs", [])
        cameras.append(
            {
                "name": key,
                "topic": cam.get("rostopic", ""),
                "model": cam.get("camera_model", ""),
                "distortion_model": cam.get("distortion_model", ""),
                "fx": intr[0] if len(intr) > 0 else None,
                "fy": intr[1] if len(intr) > 1 else None,
                "cx": intr[2] if len(intr) > 2 else None,
                "cy": intr[3] if len(intr) > 3 else None,
                "distortion": dist,
                "resolution": cam.get("resolution", []),
            }
        )
    return cameras


def parse_results_txt(path):
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    reproj = re.search(
        r"reprojection error:\s*\[([^\]]+)\]\s*\+\-\s*\[([^\]]+)\]",
        text,
    )
    out = {"raw": text}
    if reproj:
        out["reproj_mean"] = reproj.group(1)
        out["reproj_std"] = reproj.group(2)
    return out


def to_ros_camera_yaml(cam_info, camera_name="camera1"):
    """Convert parsed camchain entry to ROS camera_calibration style dict."""
    w = cam_info.get("resolution", [0, 0])[0]
    h = cam_info.get("resolution", [0, 0])[1]
    fx = cam_info.get("fx", 0)
    fy = cam_info.get("fy", 0)
    cx = cam_info.get("cx", 0)
    cy = cam_info.get("cy", 0)
    dist = list(cam_info.get("distortion", []))
    while len(dist) < 5:
        dist.append(0.0)
    return {
        "image_width": int(w),
        "image_height": int(h),
        "camera_name": camera_name,
        "camera_matrix": {
            "rows": 3,
            "cols": 3,
            "data": [fx, 0.0, cx, 0.0, fy, cy, 0.0, 0.0, 1.0],
        },
        "distortion_model": "plumb_bob",
        "distortion_coefficients": {
            "rows": 1,
            "cols": 5,
            "data": dist[:5],
        },
        "rectification_matrix": {
            "rows": 3,
            "cols": 3,
            "data": [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
        },
        "projection_matrix": {
            "rows": 3,
            "cols": 4,
            "data": [fx, 0.0, cx, 0.0, 0.0, fy, cy, 0.0, 0.0, 0.0, 1.0, 0.0],
        },
    }


def format_results_summary(camchain_path, results_txt_path=None):
    lines = []
    if os.path.isfile(camchain_path):
        for cam in parse_camchain(camchain_path):
            lines.append(f"[{cam['name']}] {cam['topic']}")
            lines.append(
                f"  fx={cam['fx']:.4f} fy={cam['fy']:.4f} "
                f"cx={cam['cx']:.4f} cy={cam['cy']:.4f}"
            )
            lines.append(f"  distortion={cam['distortion']}")
            lines.append(f"  resolution={cam['resolution']}")
    if results_txt_path and os.path.isfile(results_txt_path):
        parsed = parse_results_txt(results_txt_path)
        if "reproj_mean" in parsed:
            lines.append(f"reprojection mean: {parsed['reproj_mean']}")
            lines.append(f"reprojection std:  {parsed['reproj_std']}")
    return "\n".join(lines)
