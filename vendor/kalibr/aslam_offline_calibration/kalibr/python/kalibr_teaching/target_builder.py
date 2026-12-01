"""Build target yaml files from UI form values."""

import os

try:
    import yaml
except ImportError:
    yaml = None


def write_aprilgrid_yaml(
    path,
    tag_cols=7,
    tag_rows=7,
    tag_size_m=0.08,
    tag_spacing_ratio=0.3,
):
    if yaml is None:
        raise RuntimeError("PyYAML is required")
    data = {
        "target_type": "aprilgrid",
        "tagCols": int(tag_cols),
        "tagRows": int(tag_rows),
        "tagSize": float(tag_size_m),
        "tagSpacing": float(tag_spacing_ratio),
    }
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(data, f, default_flow_style=False, allow_unicode=True)
    return path


def write_checkerboard_yaml(
    path,
    target_cols=8,
    target_rows=6,
    row_spacing_m=0.024,
    col_spacing_m=0.024,
):
    if yaml is None:
        raise RuntimeError("PyYAML is required")
    data = {
        "target_type": "checkerboard",
        "targetCols": int(target_cols),
        "targetRows": int(target_rows),
        "rowSpacingMeters": float(row_spacing_m),
        "colSpacingMeters": float(col_spacing_m),
    }
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(data, f, default_flow_style=False, allow_unicode=True)
    return path


def write_imu_yaml(
    path,
    accel_noise_density=0.006,
    accel_random_walk=0.0002,
    gyro_noise_density=0.0004,
    gyro_random_walk=4.0e-6,
    update_rate=200.0,
):
    if yaml is None:
        raise RuntimeError("PyYAML is required")
    data = {
        "accelerometer_noise_density": float(accel_noise_density),
        "accelerometer_random_walk": float(accel_random_walk),
        "gyroscope_noise_density": float(gyro_noise_density),
        "gyroscope_random_walk": float(gyro_random_walk),
        "update_rate": float(update_rate),
    }
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(data, f, default_flow_style=False, allow_unicode=True)
    return path


def default_target_path(workspace):
    return os.path.join(workspace, "target.yaml")
