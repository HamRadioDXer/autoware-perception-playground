"""ROS/Kalibr subprocess runtime. Deliberately independent of the web app/ORM.

Execute with system ROS Python, after sourcing ROS and the configured Kalibr
workspace. All input is a server-created request snapshot, never student argv.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from typing import Any


class Cancelled(RuntimeError):
    pass


def write_json(path: Path, value: Any) -> None:
    temporary = path.with_name(path.name + ".partial")
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def file_hashes(root: Path) -> dict[str, str]:
    return {str(path.resolve()): sha256_file(path) for path in sorted(root.rglob("*")) if path.is_file()}


def verify_hashes(hashes: dict[str, str]) -> None:
    if not hashes:
        raise ValueError("Missing authoritative input hashes")
    for name, expected in hashes.items():
        path = Path(name)
        if not path.is_file() or sha256_file(path) != expected:
            raise ValueError("Input integrity check failed: " + path.name)


class Controls:
    def __init__(self, directory: Path):
        self.directory = directory
        self.cancelled = False

    def check(self) -> None:
        if self.cancelled or (self.directory / "cancel").exists():
            raise Cancelled("任务已取消")

    def stop(self) -> bool:
        return (self.directory / "stop").exists()

    def stage(self, name: str, **values: Any) -> None:
        self.check()
        write_json(self.directory / "stage.json", {"stage": name, "updated_at": time.time(), **values})


def pixel_hash(image: Any) -> str:
    import numpy as np
    data = np.ascontiguousarray(image)
    digest = hashlib.sha256()
    digest.update(str((data.shape, data.dtype.str)).encode("ascii"))
    digest.update(data.tobytes())
    return digest.hexdigest()


def assign_splits(frames: list[dict], course: dict) -> None:
    """Reserve complete temporal blocks before the student selects training data.

    Pixel-identical images are never counted twice, including across blocks.
    Failed detections remain visible but cannot inflate sample/validation counts.
    """
    fraction = float(course.get("validation_fraction", .2))
    block_ns = int(float(course.get("split_block_sec", 2.0)) * 1e9)
    if not 0 < fraction < 1 or block_ns <= 0:
        raise ValueError("Invalid validation split policy")
    first = min((int(frame["timestamp_ns"]) for frame in frames), default=0)
    seen: set[str] = set()
    groups: dict[int, list[dict]] = {}
    for frame in frames:
        frame["split"] = "excluded"
        digest = frame["sha256"]
        if digest in seen:
            frame["reason"] = "内容重复，不重复计分或用于验证"
            continue
        seen.add(digest)
        if not frame["detected"]:
            frame["reason"] = frame.get("reason") or "AprilGrid 检测失败"
            continue
        block = (int(frame["timestamp_ns"]) - first) // block_ns
        groups.setdefault(block, []).append(frame)
    if len(groups) < 2:
        for group in groups.values():
            for frame in group:
                frame["reason"] = "独立时间段不足，需补充不同时间和姿态的采集"
        return
    # A stable hash ranks whole groups; no dependence on student selection order.
    ordered = sorted(groups, key=lambda key: hashlib.sha256(
        (str(key) + ":" + groups[key][0]["sha256"]).encode()).digest())
    count = max(1, min(len(groups) - 1, math.ceil(len(groups) * fraction)))
    minimum_validation = int(course.get("min_validation", 10))
    while count < len(groups) - 1 and sum(len(groups[key]) for key in ordered[:count]) < minimum_validation:
        count += 1
    validation_groups = set(ordered[:count])
    for block, group in groups.items():
        for frame in group:
            frame["split"] = "validation" if block in validation_groups else "train"
            frame["split_group"] = int(block)
            frame["reason"] = "系统保留的独立验证帧" if block in validation_groups else "可供训练选帧"
    # Adjacent blocks can still contain nearly identical consecutive frames.
    # Remove training frames within a configured guard interval of any holdout.
    guard_ns = int(float(course.get("split_guard_sec", .5)) * 1e9)
    times = sorted(int(frame["timestamp_ns"]) for frame in frames if frame["split"] == "validation")
    for frame in frames:
        if frame["split"] != "train":
            continue
        timestamp = int(frame["timestamp_ns"])
        index = bisect_left(times, timestamp)
        neighbours = times[max(0, index - 1):index + 1]
        if any(abs(timestamp - other) <= guard_ns for other in neighbours):
            frame["split"] = "excluded"
            frame["reason"] = "与验证帧间隔过近，保留时间隔离带"


def bag_metadata(path: Path) -> dict:
    import yaml
    metadata_path = path / "metadata.yaml"
    if not metadata_path.is_file():
        raise ValueError("Bag metadata.yaml is missing")
    metadata = yaml.safe_load(metadata_path.read_text())
    info = metadata.get("rosbag2_bagfile_information", {})
    if info.get("storage_identifier") not in {"sqlite3", "mcap"}:
        raise ValueError("Only SQLite3/MCAP bags are supported")
    if info.get("compression_format"):
        raise ValueError("Bag file-level compression is not supported")
    relative = info.get("relative_file_paths", [])
    if not relative:
        raise ValueError("Bag has no storage files")
    for name in relative:
        candidate = path / name
        if Path(name).name != name or not candidate.is_file() or candidate.is_symlink():
            raise ValueError("Invalid bag storage file")
    return info


def open_reader(path: Path, topic: str):
    import rosbag2_py
    info = bag_metadata(path)
    reader = rosbag2_py.SequentialReader()
    reader.open(rosbag2_py.StorageOptions(uri=str(path), storage_id=info["storage_identifier"]),
                rosbag2_py.ConverterOptions("cdr", "cdr"))
    topics = {entry.name: entry.type for entry in reader.get_all_topics_and_types()}
    if topics.get(topic) not in {"sensor_msgs/msg/Image", "sensor_msgs/msg/CompressedImage"}:
        raise ValueError("Selected stream is not a supported image topic")
    reader.set_filter(rosbag2_py.StorageFilter(topics=[topic]))
    return reader, topics[topic]


def open_writer(path: Path, topic: str, msg_type: str):
    import rosbag2_py
    if path.exists():
        raise ValueError("Refusing to overwrite bag output")
    writer = rosbag2_py.SequentialWriter()
    writer.open(rosbag2_py.StorageOptions(uri=str(path), storage_id="sqlite3"),
                rosbag2_py.ConverterOptions("cdr", "cdr"))
    writer.create_topic(rosbag2_py.TopicMetadata(name=topic, type=msg_type, serialization_format="cdr"))
    return writer


def decode_image(message: Any, msg_type: str):
    import cv2
    import numpy as np
    if msg_type == "sensor_msgs/msg/CompressedImage":
        image = cv2.imdecode(np.frombuffer(message.data, np.uint8), cv2.IMREAD_UNCHANGED)
    else:
        from cv_bridge import CvBridge
        image = CvBridge().imgmsg_to_cv2(message, desired_encoding="passthrough")
        if message.encoding.lower() == "rgb8":
            image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
        elif message.encoding.lower() == "rgba8":
            image = cv2.cvtColor(image, cv2.COLOR_RGBA2BGRA)
    if image is None or image.size == 0 or image.dtype != np.uint8:
        raise ValueError("Only nonempty 8-bit camera images are supported")
    return image


class AprilDetector:
    def __init__(self, board: dict):
        import aslam_cv as acv
        import aslam_cameras_april as april
        self.acv = acv
        options = april.AprilgridOptions()
        options.minTagsForValidObs = max(int(board["tagRows"]), int(board["tagCols"])) + 1
        options.showExtractionVideo = False
        self.grid = april.GridCalibrationTargetAprilgrid(int(board["tagRows"]), int(board["tagCols"]),
            float(board["tagSize"]), float(board["tagSpacing"]), options)
        detector_options = acv.GridDetectorOptions()
        detector_options.filterCornerOutliers = False
        self.detector = acv.GridDetector(acv.DistortedPinholeCameraGeometry(), self.grid, detector_options)

    def inspect(self, image: Any, timestamp_ns: int) -> dict:
        import cv2
        import numpy as np
        gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        stamp = self.acv.Time(timestamp_ns // 1000000000, timestamp_ns % 1000000000)
        success, observation = self.detector.findTargetNoTransformation(stamp, gray)
        result = {"detected": bool(success), "corner_count": 0,
                  "blur": float(cv2.Laplacian(gray, cv2.CV_64F).var()),
                  "screen_zone": "", "distance": "", "tilts": [], "corners": [], "target_points": []}
        if success:
            pixels = np.asarray(observation.getCornersImageFrame(), dtype=float)
            objects = np.asarray(observation.getCornersTargetFrame(), dtype=float)
            pose = classify_coverage(pixels, objects, image.shape[1], image.shape[0])
            result.update(corner_count=len(pixels), corners=pixels.tolist(), target_points=objects.tolist(),
                          screen_zone=pose.get("screen_zone", ""), distance=pose.get("distance", ""),
                          tilts=pose.get("tilts", []))
        return result


def classify_coverage(pixels: Any, objects: Any, width: int, height: int) -> dict:
    """Match the current C++ workbench's image-based coverage hints."""
    import numpy as np
    zones = ["screen_tl", "screen_tc", "screen_tr", "screen_ml", "screen_center", "screen_mr",
             "screen_bl", "screen_bc", "screen_br"]
    centre = np.mean(pixels, axis=0) / [width, height]
    cell = [0 if value < .33 else 2 if value > .67 else 1 for value in centre]
    area = float(np.prod(np.max(pixels, axis=0) - np.min(pixels, axis=0)) / (width * height))
    distance = "dist_near" if area > .14 else "dist_far" if area < .045 else "dist_mid"
    median = np.sort(objects[:, :2], axis=0)[len(objects) // 2]
    halves = [pixels[objects[:, 0] < median[0]], pixels[objects[:, 0] >= median[0]],
              pixels[objects[:, 1] < median[1]], pixels[objects[:, 1] >= median[1]]]
    left, right, top, bottom = [float(np.linalg.norm(np.ptp(points, axis=0))) if len(points) >= 2 else 0.
                               for points in halves]
    tilts = []
    for a, b, key in [(top, bottom, "tilt_pitch_up"), (bottom, top, "tilt_pitch_down"),
                      (left, right, "tilt_yaw_left"), (right, left, "tilt_yaw_right")]:
        if 0 < a < b * .82:
            tilts.append(key)
    return {"screen_zone": zones[cell[1] * 3 + cell[0]], "distance": distance, "tilts": tilts}


def inspect_bag(request: dict, directory: Path, controls: Controls) -> dict:
    import cv2
    from rclpy.serialization import deserialize_message
    from rosidl_runtime_py.utilities import get_message
    course = request["course"]
    board = request.get("configuration", {}).get("board", course["board"])
    source = Path(request["dataset_path"]).resolve()
    topic = request["stream"]["name"]
    source_hashes = file_hashes(source)
    reader, msg_type = open_reader(source, topic)
    message_class = get_message(msg_type)
    detector = AprilDetector(board)
    images = directory / "frames"
    images.mkdir()
    normalized = directory / "normalized"
    writer = open_writer(normalized, topic, msg_type)
    frames: list[dict] = []
    expected_resolution = tuple(course.get("resolution", [1920, 1080]))
    max_frames = int(course.get("max_inspect_frames", 12000))
    try:
        while reader.has_next():
            controls.check()
            name, serialized, recorded_ns = reader.read_next()
            if len(frames) >= max_frames:
                raise ValueError("Dataset exceeds configured frame limit")
            if shutil.disk_usage(directory).free < 256 * 1024 * 1024:
                raise ValueError("Insufficient disk space for lossless frames")
            message = deserialize_message(serialized, message_class)
            image = decode_image(message, msg_type)
            height, width = image.shape[:2]
            if (width, height) != expected_resolution:
                raise ValueError(f"Image resolution {width}x{height} differs from course {expected_resolution}")
            timestamp = int(message.header.stamp.sec) * 1000000000 + int(message.header.stamp.nanosec)
            if timestamp <= 0:
                raise ValueError("Image header timestamp must be positive")
            frame_id = len(frames)
            image_path = images / f"{frame_id:06d}.png"
            if not cv2.imwrite(str(image_path), image, [cv2.IMWRITE_PNG_COMPRESSION, 3]):
                raise ValueError("Failed to store lossless image")
            frame = {"id": frame_id, "timestamp_ns": timestamp, "recorded_ns": int(recorded_ns),
                     "sha256": pixel_hash(image), "width": width, "height": height,
                     "image_path": str(image_path.resolve()), **detector.inspect(image, timestamp)}
            frames.append(frame)
            writer.write(name, serialized, recorded_ns)
            controls.stage("检测图像与生成原图索引", processed=len(frames))
    finally:
        del writer  # Humble Python writer closes/finalizes metadata in its destructor.
        del reader
    if not frames:
        raise ValueError("Selected stream contains no images")
    verify_hashes(source_hashes)
    assign_splits(frames, course)
    summary = {"width": frames[0]["width"], "height": frames[0]["height"], "total_count": len(frames),
               "train_count": sum(f["split"] == "train" for f in frames),
               "validation_count": sum(f["split"] == "validation" for f in frames),
               "detected_count": sum(f["detected"] for f in frames),
               "excluded_count": sum(f["split"] == "excluded" for f in frames)}
    summary["recommendations"] = []
    if summary["train_count"] < int(course.get("min_train", 30)):
        summary["recommendations"].append("隔离验证帧后训练样本不足，请补采更多不同时间和姿态的有效图像")
    if summary["validation_count"] < int(course.get("min_validation", 10)):
        summary["recommendations"].append("独立验证有效帧不足，请补充采集后重新导入检测")
    summary["ready_for_selection"] = not summary["recommendations"]
    inspection_path = directory / "inspection.json"
    hashes = {**source_hashes, **file_hashes(normalized), **file_hashes(images)}
    result = {"frames": frames, "summary": summary, "stream": {"name": topic, "msg_type": msg_type},
              "board": board, "bag_path": str(normalized.resolve()),
              "inspection_path": str(inspection_path.resolve()), "file_hashes": hashes}
    write_json(inspection_path, result)
    result["file_hashes"] = {**hashes, str(inspection_path.resolve()): sha256_file(inspection_path)}
    return result


def validate_intrinsics(camera: dict, observations: list[dict]) -> dict:
    """Fit only each held-out frame's six pose parameters; K/D are constant."""
    import cv2
    import numpy as np
    if camera.get("camera_model") != "pinhole" or camera.get("distortion_model") != "radtan":
        raise ValueError("Independent validation supports pinhole-radtan only")
    intrinsics = np.asarray(camera["intrinsics"], dtype=np.float64)
    distortion = np.asarray(camera["distortion_coeffs"], dtype=np.float64)
    resolution = camera.get("resolution", [])
    if intrinsics.shape != (4,) or distortion.shape != (4,) or len(resolution) != 2:
        raise ValueError("Invalid intrinsic parameter shape")
    if not np.isfinite(intrinsics).all() or not np.isfinite(distortion).all() or min(intrinsics[:2]) <= 0:
        raise ValueError("Invalid intrinsic parameter values")
    fx, fy, cx, cy = intrinsics
    if not (0 <= cx < resolution[0] and 0 <= cy < resolution[1]):
        raise ValueError("Principal point is outside image bounds")
    matrix = np.array([[fx, 0., cx], [0., fy, cy], [0., 0., 1.]], dtype=np.float64)
    original_matrix, original_distortion = matrix.copy(), distortion.copy()
    results: list[dict] = []
    all_errors: list[float] = []
    for frame in observations:
        record = {"frame_id": frame["id"], "sha256": frame["sha256"], "success": False}
        try:
            objects = np.asarray(frame["target_points"], dtype=np.float64).reshape(-1, 3)
            pixels = np.asarray(frame["corners"], dtype=np.float64).reshape(-1, 2)
            if len(objects) < 6 or len(objects) != len(pixels) or not np.isfinite(objects).all() or not np.isfinite(pixels).all():
                raise ValueError("Insufficient or invalid detected corners")
            solved, rotation, translation = cv2.solvePnP(objects, pixels, matrix, distortion, flags=cv2.SOLVEPNP_ITERATIVE)
            if not solved:
                raise ValueError("Pose initialization failed")
            rotation, translation = cv2.solvePnPRefineLM(objects, pixels, matrix, distortion, rotation, translation)
            transformed = objects @ cv2.Rodrigues(rotation)[0].T + translation.reshape(1, 3)
            if not np.isfinite(transformed).all() or (transformed[:, 2] <= 0).any():
                raise ValueError("Invalid camera-relative target pose")
            projected = cv2.projectPoints(objects, rotation, translation, matrix, distortion)[0].reshape(-1, 2)
            residuals = pixels - projected
            errors = np.linalg.norm(residuals, axis=1)
            if not np.isfinite(errors).all():
                raise ValueError("Non-finite reprojection errors")
            all_errors.extend(errors.tolist())
            record.update(success=True, rms=float(np.sqrt(np.mean(errors ** 2))),
                          p95=float(np.percentile(errors, 95)), corner_count=len(errors),
                          rvec=rotation.reshape(-1).tolist(), tvec=translation.reshape(-1).tolist(),
                          residuals=residuals.tolist())
        except (ValueError, cv2.error) as error:
            record["error"] = str(error)
        results.append(record)
    if not np.array_equal(matrix, original_matrix) or not np.array_equal(distortion, original_distortion):
        raise RuntimeError("Validation unexpectedly modified intrinsics")
    success_count = sum(row["success"] for row in results)
    values = np.asarray(all_errors, dtype=float)
    return {"frames": results, "intrinsics_unchanged": True, "total": len(results),
            "successful": success_count, "success_ratio": success_count / len(results) if results else 0.,
            "rms": float(np.sqrt(np.mean(values ** 2))) if len(values) else None,
            "p95": float(np.percentile(values, 95)) if len(values) else None}


def run_solver(command: list[str], log_path: Path, controls: Controls, timeout: float) -> None:
    started = time.monotonic()
    environment = dict(os.environ, MPLBACKEND="Agg", QT_QPA_PLATFORM="offscreen", PYTHONUNBUFFERED="1")
    environment.pop("QT_PLUGIN_PATH", None)
    environment.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)
    with log_path.open("wb") as logfile:
        process = subprocess.Popen(command, stdout=logfile, stderr=subprocess.STDOUT, env=environment)
        try:
            while process.poll() is None:
                controls.check()
                if time.monotonic() - started > timeout:
                    raise TimeoutError("Kalibr solver timed out")
                time.sleep(.15)
            if process.returncode != 0:
                raise RuntimeError(f"Kalibr failed (exit {process.returncode}); see solver log")
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def calibrate(request: dict, directory: Path, controls: Controls) -> dict:
    import numpy as np
    import yaml
    course = request["course"]
    configuration = request["configuration"]
    if configuration["model"] != "pinhole-radtan":
        raise ValueError("Only the course's pinhole-radtan model is enabled")
    inspection_path = Path(request["inspection_path"])
    if not request.get("inspection_sha256") or sha256_file(inspection_path) != request["inspection_sha256"]:
        raise ValueError("Inspection snapshot changed")
    inspection = json.loads(inspection_path.read_text())
    if inspection["board"] != configuration["board"]:
        raise ValueError("Board configuration differs from inspected data")
    controls.stage("校验原图、分组与标定输入")
    verify_hashes(inspection["file_hashes"])
    ids = request["frame_ids"]
    if len(ids) != len(set(ids)) or not int(course.get("min_train", 30)) <= len(ids) <= int(course.get("max_train", 80)):
        raise ValueError("Training selection must contain 30–80 distinct valid frames")
    by_id = {frame["id"]: frame for frame in inspection["frames"]}
    training = [by_id[index] for index in ids]
    validation = [frame for frame in inspection["frames"] if frame["split"] == "validation"]
    if any(frame["split"] != "train" or not frame["detected"] for frame in training):
        raise ValueError("Selection contains invalid or held-out frames")
    if len(validation) < int(course.get("min_validation", 10)):
        raise ValueError("Insufficient independent validation frames")
    train_hashes = {frame["sha256"] for frame in training}
    validation_hashes = {frame["sha256"] for frame in validation}
    if len(train_hashes) != len(training) or train_hashes & validation_hashes:
        raise ValueError("Duplicate image content contaminates the training/validation split")
    selected_bag = directory / "training"
    stream = inspection["stream"]
    reader, msg_type = open_reader(Path(inspection["bag_path"]), stream["name"])
    writer = open_writer(selected_bag, stream["name"], msg_type)
    selected_ids = set(ids)
    index, written = 0, 0
    try:
        while reader.has_next():
            controls.check()
            topic, serialized, timestamp = reader.read_next()
            if index in selected_ids:
                writer.write(topic, serialized, timestamp)
                written += 1
            index += 1
    finally:
        del writer
        del reader
    if written != len(ids):
        raise ValueError("Selected bag frame count differs from authoritative selection")
    target_path = directory / "target.yaml"
    target_path.write_text(yaml.safe_dump({"target_type": "aprilgrid", **configuration["board"]}))
    executable = shutil.which("kalibr_calibrate_cameras")
    if not executable:
        raise RuntimeError("Kalibr executable is unavailable in configured workspace")
    controls.stage("Kalibr 训练标定")
    run_solver([executable, "--bag", str(selected_bag), "--topics", stream["name"], "--models", "pinhole-radtan",
                "--target", str(target_path), "--dont-show-report", "--mi-tol", "-1", "--single-threaded", "--no-shuffle"],
               directory / "solver.log", controls, float(request.get("timeout_sec", 1800)))
    paths = {"camchain": Path(str(selected_bag) + "-camchain.yaml"),
             "report_data": Path(str(selected_bag) + "-report-data.json"),
             "solver_report": Path(str(selected_bag) + "-report-cam.pdf"),
             "solver_results": Path(str(selected_bag) + "-results-cam.txt"), "solver_log": directory / "solver.log"}
    if any(not path.is_file() or path.stat().st_size == 0 for path in paths.values()):
        raise ValueError("Solver did not generate all required fresh artifacts")
    chain = yaml.safe_load(paths["camchain"].read_text())
    if set(chain) != {"cam0"}:
        raise ValueError("Expected exactly one calibrated camera")
    parameters = chain["cam0"]
    if list(parameters.get("resolution", [])) != list(course["resolution"]) or parameters.get("rostopic") != stream["name"]:
        raise ValueError("Solver camera does not match course/source")
    report = json.loads(paths["report_data"].read_text())
    errors = np.asarray(report["cameras"][0]["reprojection"]["errors"], dtype=float)
    if errors.ndim != 2 or errors.shape[1] != 2 or len(errors) == 0 or not np.isfinite(errors).all():
        raise ValueError("Missing or non-finite training reprojection errors")
    controls.stage("独立留出集固定内参验证")
    verified = validate_intrinsics(parameters, validation)
    controls.check()
    # Low quality is a completed experiment; absent numerical evidence is not.
    if verified["rms"] is None:
        raise ValueError("No validation frame yielded a valid pose")
    paths["validation"] = directory / "validation.json"
    write_json(paths["validation"], verified)
    metrics = {"training_rms": float(np.sqrt(np.mean(np.sum(errors ** 2, axis=1)))),
               "validation_rms": verified["rms"], "validation_p95": verified["p95"],
               "training_count": len(report["cameras"][0].get("poses", [])), "selected_count": len(training),
               "solver_used_count": len(report["cameras"][0].get("poses", [])),
               "validation_count": verified["successful"], "validation_total": verified["total"],
               "validation_success_ratio": verified["success_ratio"],
               "zones": sorted({frame["screen_zone"] for frame in training if frame["screen_zone"]}),
               "distances": sorted({frame["distance"] for frame in training if frame["distance"]}),
               "tilts": sorted({tilt for frame in training for tilt in frame["tilts"]}), "integrity_valid": True}
    paths["selection"] = directory / "selection.json"
    write_json(paths["selection"], {"frame_ids": ids, "training_hashes": sorted(train_hashes),
               "validation_hashes": sorted(validation_hashes), "inspection_sha256": sha256_file(inspection_path)})
    return {"metrics": metrics, "parameters": parameters, "artifacts": {key: str(path.resolve()) for key, path in paths.items()},
            "file_hashes": {str(path.resolve()): sha256_file(path) for path in paths.values()}}


def capture(request: dict, directory: Path, controls: Controls) -> dict:
    import cv2
    import rclpy
    from rclpy.serialization import serialize_message
    from rclpy.qos import qos_profile_sensor_data
    from rosidl_runtime_py.utilities import get_message
    topic, msg_type = request["topic"], request["msg_type"]
    if msg_type not in {"sensor_msgs/msg/Image", "sensor_msgs/msg/CompressedImage"} or not topic.startswith("/"):
        raise ValueError("Unsupported configured camera stream")
    duration = float(request["duration_sec"])
    if not 0 < duration <= float(request["course"].get("max_capture_sec", 180)):
        raise ValueError("Capture duration exceeds course limit")
    bag_path = Path(request["dataset_path"]).resolve()
    writer = open_writer(bag_path, topic, msg_type)
    count = 0
    last_message = time.monotonic()
    last_preview = 0.
    first_stamp = None
    last_stamp = None
    capture_error = None
    recognition = {"board_detected": False, "corner_count": 0, "marker_count": 0, "recognition_available": False}
    rclpy.init(args=[])
    node = rclpy.create_node("teaching_calibration_capture_" + directory.name.replace("-", "")[:16])

    def receive(message: Any) -> None:
        nonlocal count, last_message, last_preview, first_stamp, last_stamp, capture_error, recognition
        try:
            now = time.monotonic()
            stamp = int(node.get_clock().now().nanoseconds)
            writer.write(topic, serialize_message(message), stamp)
            first_stamp = stamp if first_stamp is None else first_stamp
            last_stamp = stamp
            count += 1
            last_message = now
            if now - last_preview >= .5:
                image = decode_image(message, msg_type)
                resolution = list(request["course"].get("resolution", [1920, 1080]))
                if [image.shape[1], image.shape[0]] != resolution:
                    raise ValueError("Live image resolution differs from frozen course")
                preview_image = image.copy()
                try:
                    aruco = cv2.aruco
                    dictionary = aruco.getPredefinedDictionary(aruco.DICT_APRILTAG_36h11)
                    if hasattr(aruco, 'ArucoDetector'):
                        corners, ids, _ = aruco.ArucoDetector(dictionary, aruco.DetectorParameters()).detectMarkers(preview_image)
                    else:
                        corners, ids, _ = aruco.detectMarkers(preview_image, dictionary)
                    board = request.get('configuration', {}).get('board', {})
                    expected = int(board.get('tagCols', 0)) * int(board.get('tagRows', 0))
                    valid = [] if ids is None else [i for i, value in enumerate(ids.flatten()) if 0 <= int(value) < expected]
                    filtered_corners = [corners[i] for i in valid]
                    filtered_ids = None if ids is None or not valid else ids[valid]
                    marker_count = len(valid)
                    recognition = {"board_detected": marker_count >= max(4, min(expected, 8)),
                                   "corner_count": marker_count * 4, "marker_count": marker_count,
                                   "recognition_available": True}
                    if marker_count:
                        aruco.drawDetectedMarkers(preview_image, filtered_corners, filtered_ids)
                    label = f"AprilGrid: {marker_count}/{expected} tags" if marker_count else "AprilGrid not detected"
                    color = (35, 210, 145) if recognition["board_detected"] else (40, 150, 245)
                    cv2.putText(preview_image, label, (24, 42), cv2.FONT_HERSHEY_SIMPLEX, .85, color, 2, cv2.LINE_AA)
                except (AttributeError, cv2.error, TypeError, ValueError):
                    recognition = {"board_detected": False, "corner_count": 0, "marker_count": 0, "recognition_available": False}
                scale = min(1., 960. / preview_image.shape[1])
                preview = cv2.resize(preview_image, (int(preview_image.shape[1] * scale), int(preview_image.shape[0] * scale)))
                success, data = cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, 85])
                if success:
                    temporary = directory / "preview.partial"
                    temporary.write_bytes(data.tobytes())
                    temporary.replace(directory / "preview.jpg")
                last_preview = now
                controls.stage("采集原图并识别标定板", frame_count=count, **recognition)
        except Exception as error:
            capture_error = error

    subscription = node.create_subscription(get_message(msg_type), topic, receive, qos_profile_sensor_data)
    recording_started = None
    try:
        controls.stage("等待相机原图")
        while not controls.stop():
            controls.check()
            if capture_error:
                raise capture_error
            now = time.monotonic()
            if recording_started is not None and now - recording_started >= duration:
                break
            if now - last_message > float(request["course"].get("capture_no_data_timeout_sec", 10)):
                raise RuntimeError("Camera stream timed out with no new images")
            if shutil.disk_usage(directory).free < 256 * 1024 * 1024:
                raise RuntimeError("Insufficient capture disk space")
            rclpy.spin_once(node, timeout_sec=.1)
            # DDS discovery can take a noticeable part of a short capture.  The
            # requested duration begins with the first received image so a
            # three-second recording contains three seconds of camera data,
            # rather than three seconds minus discovery time.
            if recording_started is None and count:
                recording_started = last_message
    finally:
        node.destroy_subscription(subscription)
        node.destroy_node()
        rclpy.shutdown()
        del writer
    if capture_error:
        raise capture_error
    if count < 2:
        raise ValueError("Capture contains fewer than two images")
    bag_metadata(bag_path)
    return {"bag_path": str(bag_path), "streams": [{"id": "0", "name": topic, "msg_type": msg_type, "count": count}],
            "frame_count": count, "duration_sec": (last_stamp - first_stamp) / 1e9, **recognition,
            "file_hashes": file_hashes(bag_path)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True, type=Path)
    parser.add_argument("--result", required=True, type=Path)
    args = parser.parse_args()
    directory = args.request.resolve().parent
    controls = Controls(directory)
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: setattr(controls, "cancelled", True))
    try:
        request = json.loads(args.request.read_text())
        operation = {"INSPECT": inspect_bag, "CALIBRATE": calibrate, "CAPTURE": capture}[request["kind"]]
        result = operation(request, directory, controls)
        controls.check()
        write_json(args.result, {"ok": True, "result": result})
        return 0
    except Exception as error:
        status = "CANCELLED" if isinstance(error, Cancelled) else "TIMED_OUT" if isinstance(error, TimeoutError) else "FAILED"
        write_json(args.result, {"ok": False, "status": status, "error": str(error)})
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
