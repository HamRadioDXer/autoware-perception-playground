"""Build kalibr CLI commands and manage calibration jobs."""

import os
import shlex


def kalibr_env():
    env = os.environ.copy()
    env.setdefault("MPLBACKEND", "Agg")
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    return env


def build_calibrate_cameras_cmd(
    bag_path,
    topics,
    models,
    target_yaml,
    bag_from_to=None,
    bag_freq=None,
    mi_tol=None,
    dont_show_report=True,
    single_threaded=True,
):
    cmd = [
        "kalibr_calibrate_cameras",
        "--bag",
        bag_path,
        "--topics",
    ] + list(topics) + [
        "--models",
    ] + list(models) + [
        "--target",
        target_yaml,
    ]
    if bag_from_to:
        cmd += ["--bag-from-to", str(bag_from_to[0]), str(bag_from_to[1])]
    if bag_freq is not None:
        cmd += ["--bag-freq", str(bag_freq)]
    if mi_tol is not None:
        cmd += ["--mi-tol", str(mi_tol)]
    if dont_show_report:
        cmd.append("--dont-show-report")
    if single_threaded:
        cmd.append("--single-threaded")
    return cmd


def build_calibrate_imu_camera_cmd(
    bag_path,
    camchain_yaml,
    imu_yamls,
    target_yaml,
    bag_from_to=None,
    bag_freq=None,
    dont_show_report=True,
):
    cmd = [
        "kalibr_calibrate_imu_camera",
        "--bag",
        bag_path,
        "--cams",
        camchain_yaml,
        "--target",
        target_yaml,
        "--imu",
    ] + list(imu_yamls)
    if bag_from_to:
        cmd += ["--bag-from-to", str(bag_from_to[0]), str(bag_from_to[1])]
    if bag_freq is not None:
        cmd += ["--bag-freq", str(bag_freq)]
    if dont_show_report:
        cmd.append("--dont-show-report")
    return cmd


def build_calibrate_rs_cmd(
    bag_path,
    topic,
    model,
    target_yaml,
    bag_from_to=None,
    bag_freq=None,
):
    cmd = [
        "kalibr_calibrate_rs_cameras",
        "--bag",
        bag_path,
        "--topic",
        topic,
        "--model",
        model,
        "--target",
        target_yaml,
    ]
    if bag_from_to:
        cmd += ["--bag-from-to", str(bag_from_to[0]), str(bag_from_to[1])]
    if bag_freq is not None:
        cmd += ["--bag-freq", str(bag_freq)]
    return cmd


def expected_output_prefix(bag_path):
    return os.path.splitext(os.path.abspath(bag_path))[0]


def calibration_output_files(bag_path):
    prefix = expected_output_prefix(bag_path)
    return {
        "camchain": prefix + "-camchain.yaml",
        "report": prefix + "-report-cam.pdf",
        "results_txt": prefix + "-results-cam.txt",
        "imucam": prefix + "-camchain-imucam.yaml",
    }


def cmd_to_string(cmd):
    return " ".join(shlex.quote(c) for c in cmd)
