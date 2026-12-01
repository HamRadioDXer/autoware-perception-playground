"""Numerical and data-boundary tests independent of ROS/application services."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

np = pytest.importorskip("numpy", reason="Numerical runtime tests use system ROS Python with NumPy/OpenCV")

from app.calibration_runtime import (
    Cancelled, Controls, assign_splits, bag_metadata, classify_coverage,
    pixel_hash, run_solver, sha256_file, validate_intrinsics, verify_hashes,
)


def synthetic_observations():
    import cv2
    camera = {"camera_model": "pinhole", "distortion_model": "radtan",
              "intrinsics": [1100., 1120., 960., 540.],
              "distortion_coeffs": [-.18, .035, .002, -.001], "resolution": [1920, 1080]}
    matrix = np.array([[1100., 0., 960.], [0., 1120., 540.], [0., 0., 1.]])
    distortion = np.array(camera["distortion_coeffs"])
    points = np.array([[x * .06 - .21, y * .06 - .18, 0.] for x in range(8) for y in range(7)])
    frames = []
    for index in range(12):
        rotation = np.array([.12 + .07 * index, -.5 + .07 * index, .03 * index])
        translation = np.array([-.32 + .06 * index, -.12 + .02 * index, .9 + .04 * index])
        pixels = cv2.projectPoints(points, rotation, translation, matrix, distortion)[0].reshape(-1, 2)
        frames.append({"id": index, "sha256": str(index), "corners": pixels.tolist(), "target_points": points.tolist()})
    return camera, frames


def test_holdout_refines_only_pose_and_rejects_wrong_intrinsics():
    camera, frames = synthetic_observations()
    frozen = deepcopy(camera)
    correct = validate_intrinsics(camera, frames)
    assert camera == frozen
    assert correct["intrinsics_unchanged"]
    assert correct["successful"] == len(frames)
    assert correct["rms"] < 1e-5
    wrong = deepcopy(camera)
    wrong["intrinsics"][0] *= 1.25
    wrong["distortion_coeffs"] = [0., 0., 0., 0.]
    degraded = validate_intrinsics(wrong, frames)
    assert degraded["rms"] > 2.
    assert degraded["rms"] > correct["rms"] + 1.


def test_validation_missing_corners_does_not_become_zero_error():
    camera, frames = synthetic_observations()
    frames[0]["corners"] = []
    frames[0]["target_points"] = []
    result = validate_intrinsics(camera, frames)
    assert not result["frames"][0]["success"]
    assert result["successful"] == 11
    assert result["success_ratio"] == 11 / 12
    empty = validate_intrinsics(camera, frames[:1])
    assert empty["rms"] is None and empty["p95"] is None
    assert empty["success_ratio"] == 0


@pytest.mark.parametrize("field,value", [("intrinsics", [0., 100., 10., 10.]),
                                        ("intrinsics", [100., 100., float('nan'), 10.]),
                                        ("distortion_model", "equidistant")])
def test_invalid_camera_parameters_rejected(field, value):
    camera, frames = synthetic_observations()
    camera[field] = value
    with pytest.raises(ValueError):
        validate_intrinsics(camera, frames)


def make_frames():
    return [{"id": index, "timestamp_ns": 1000000000 + index * 1000000000,
             "sha256": hashlib.sha256(str(index).encode()).hexdigest(), "detected": True}
            for index in range(100)]


def test_temporal_holdout_is_deterministic_and_duplicate_content_excluded():
    frames = make_frames()
    frames[30]["sha256"] = frames[0]["sha256"]
    frames[40]["detected"] = False
    again = deepcopy(frames)
    course = {"validation_fraction": .2, "split_block_sec": 2}
    assign_splits(frames, course)
    assign_splits(again, course)
    assert frames == again
    assert frames[30]["split"] == frames[40]["split"] == "excluded"
    train = [frame for frame in frames if frame["split"] == "train"]
    validation = [frame for frame in frames if frame["split"] == "validation"]
    assert len(train) >= 30 and len(validation) >= 10
    assert not {frame["split_group"] for frame in train} & {frame["split_group"] for frame in validation}
    assert not {frame["sha256"] for frame in train} & {frame["sha256"] for frame in validation}


def test_single_short_pose_burst_cannot_fake_independent_data():
    frames = make_frames()[:2]
    assign_splits(frames, {})
    assert all(frame["split"] == "excluded" for frame in frames)


def test_neighbouring_blocks_have_a_temporal_guard_band():
    frames = make_frames()
    for frame in frames:
        frame["timestamp_ns"] = 1000000000 + frame["id"] * 100000000
    assign_splits(frames, {"split_guard_sec": .5})
    train = [frame for frame in frames if frame["split"] == "train"]
    validation = [frame for frame in frames if frame["split"] == "validation"]
    assert train and validation
    assert min(abs(a["timestamp_ns"] - b["timestamp_ns"]) for a in train for b in validation) > 500000000


def test_sparse_groups_expand_holdout_to_minimum_without_consuming_all_groups():
    frames = make_frames()[:40]
    for frame in frames:
        frame["timestamp_ns"] = 1000000000 + frame["id"] * 3000000000
    assign_splits(frames, {"validation_fraction": .2, "min_validation": 10})
    assert sum(frame["split"] == "validation" for frame in frames) == 10
    assert sum(frame["split"] == "train" for frame in frames) == 30


def test_pixel_digest_ignores_transport_timestamp_but_keeps_pixels_and_shape():
    original = np.arange(240, dtype=np.uint8).reshape(10, 24)
    assert pixel_hash(original) == pixel_hash(original.copy())
    assert pixel_hash(original) != pixel_hash(original.reshape(20, 12))
    changed = original.copy()
    changed[0, 0] += 1
    assert pixel_hash(original) != pixel_hash(changed)


def test_input_hash_tampering_stops_scoring(tmp_path):
    image = tmp_path / "image.png"
    image.write_bytes(b"original")
    hashes = {str(image): sha256_file(image)}
    verify_hashes(hashes)
    image.write_bytes(b"replaced")
    with pytest.raises(ValueError, match="integrity"):
        verify_hashes(hashes)


def test_cpp_coverage_equivalence_for_centre_board():
    objects = np.array([[x, y, 0] for y in range(7) for x in range(7)])
    pixels = objects[:, :2] * 30 + [870, 450]
    result = classify_coverage(pixels, objects, 1920, 1080)
    assert result == {"screen_zone": "screen_center", "distance": "dist_far", "tilts": []}


def test_metadata_rejects_external_paths(tmp_path):
    import yaml
    info = {"storage_identifier": "sqlite3", "relative_file_paths": ["../foreign.db3"]}
    (tmp_path / "metadata.yaml").write_text(yaml.safe_dump({"rosbag2_bagfile_information": info}))
    with pytest.raises(ValueError, match="storage file"):
        bag_metadata(tmp_path)


def test_solver_cancel_timeout_and_nonzero_exit_are_terminal(tmp_path):
    controls = Controls(tmp_path)
    with pytest.raises(TimeoutError):
        run_solver([sys.executable, "-c", "import time; time.sleep(20)"], tmp_path / "timed.log", controls, .1)
    with pytest.raises(RuntimeError, match="exit 7"):
        run_solver([sys.executable, "-c", "raise SystemExit(7)"], tmp_path / "failed.log", controls, 5)
    (tmp_path / "cancel").touch()
    with pytest.raises(Cancelled):
        run_solver([sys.executable, "-c", "import time; time.sleep(20)"], tmp_path / "cancelled.log", controls, 5)


@pytest.mark.parametrize("storage", ["sqlite3", "mcap"])
def test_real_ros_streaming_import_roundtrip(tmp_path, storage):
    rosbag = pytest.importorskip("rosbag2_py", reason="source ROS Humble to exercise real bags")
    pytest.importorskip("aslam_cv", reason="source Kalibr workspace for real AprilGrid detection")
    import cv2
    from sensor_msgs.msg import Image
    from rclpy.serialization import serialize_message
    from app.calibration_runtime import inspect_bag, open_reader
    source = tmp_path / "source"
    writer = rosbag.SequentialWriter()
    writer.open(rosbag.StorageOptions(uri=str(source), storage_id=storage), rosbag.ConverterOptions("cdr", "cdr"))
    writer.create_topic(rosbag.TopicMetadata(name="/camera/image", type="sensor_msgs/msg/Image", serialization_format="cdr"))
    originals = []
    for index in range(3):
        image = np.zeros((96, 128), dtype=np.uint8)
        image[:, :20 + index] = 80
        originals.append(image)
        message = Image()
        message.header.stamp.sec = 10 + 3 * index
        message.height, message.width, message.encoding, message.step = 96, 128, "mono8", 128
        message.data = image.tobytes()
        writer.write("/camera/image", serialize_message(message), (10 + 3 * index) * 1000000000)
    del writer
    job = tmp_path / "job"
    job.mkdir()
    result = inspect_bag({"course": {"board": {"tagCols": 7, "tagRows": 7, "tagSize": .08, "tagSpacing": .3},
                                    "resolution": [128, 96]}, "dataset_path": str(source),
                          "stream": {"name": "/camera/image"}}, job, Controls(job))
    assert result["summary"]["total_count"] == 3
    assert result["summary"]["detected_count"] == 0
    for frame, original in zip(result["frames"], originals):
        assert np.array_equal(cv2.imread(frame["image_path"], cv2.IMREAD_UNCHANGED), original)
        assert frame["sha256"] == pixel_hash(original)
    assert result["file_hashes"][result["inspection_path"]] == sha256_file(Path(result["inspection_path"]))
    reader, msg_type = open_reader(Path(result["bag_path"]), "/camera/image")
    assert msg_type == "sensor_msgs/msg/Image"
    count = 0
    while reader.has_next():
        reader.read_next()
        count += 1
    assert count == 3


def test_kalibr_report_residual_indices_match_sorted_pose_timestamps(tmp_path):
    import ast
    from types import SimpleNamespace as NS
    workspace = Path(os.environ.get("APP_KALIBR_WORKSPACE", "/home/wk/wk/cali_tools/kalibr-master"))
    source = workspace / "aslam_offline_calibration/kalibr/python/kalibr_camera_calibration/CameraUtils.py"
    if not source.is_file():
        pytest.skip("Configured Kalibr source is not installed")
    tree = ast.parse(source.read_text())
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "exportReportVisualizationData")
    grid = NS(size=lambda: 1, point=lambda i: np.zeros(3), rows=lambda: 1, cols=lambda: 1)
    geometry = NS(projection=lambda: NS(ru=lambda: 1920, rv=lambda: 1080))
    camera = NS(geometry=geometry, ctarget=NS(detector=NS(target=lambda: grid)))
    views = [NS(timestamp=20., dv_T_target_camera=NS(T=lambda: None)),
             NS(timestamp=10., dv_T_target_camera=NS(T=lambda: None))]
    scope = {"np": np, "sm": NS(Transformation=lambda _: NS(t=lambda: np.zeros(3), q=lambda: np.array([0, 0, 0, 1]))),
             "getAllPointStatistics": lambda *_: [],
             "getReprojectionErrors": lambda *_: ([np.array([[1., 2.]]), np.array([[3., 4.]])], None,
                                                   [np.array([[.1, .2]]), np.array([[.3, .4]])])}
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"), scope)
    output = tmp_path / "report.json"
    scope["exportReportVisualizationData"](NS(cameras=[camera], views=views), str(output))
    camera_data = json.loads(output.read_text())["cameras"][0]
    assert [pose["timestamp"] for pose in camera_data["poses"]] == [10., 20.]
    assert camera_data["reprojection"]["view_index"] == [1, 0]
    assert camera_data["reprojection"]["view_timestamp"] == [20., 10.]


@pytest.mark.parametrize("mode,msg_type", [
    ("stop","Image"), ("stop","CompressedImage"), ("cancel","Image"),
    ("no_data","Image"), ("disconnect","Image"), ("wrong_resolution","Image"), ("low_disk","Image"),
])
def test_controlled_live_capture_ros_domain_isolated(tmp_path, monkeypatch, mode, msg_type):
    pytest.importorskip("rclpy", reason="source ROS Humble for isolated live recording test")
    from app.calibration_runtime import capture
    # Dedicated localhost-only domain; never discover or subscribe to the car.
    monkeypatch.setenv("ROS_DOMAIN_ID", str(180 + os.getpid() % 40))
    monkeypatch.setenv("ROS_LOCALHOST_ONLY", "1")
    course = {"resolution": [128, 96], "max_capture_sec": 15, "capture_no_data_timeout_sec": 4}
    request = {"course": course, "topic": "/__exp04_test/image", "msg_type": "sensor_msgs/msg/" + msg_type,
               "duration_sec": 12, "dataset_path": str(tmp_path / "recorded")}
    controls = Controls(tmp_path)
    publisher = None
    trigger_done = threading.Event()
    if mode == "low_disk":
        from types import SimpleNamespace
        monkeypatch.setattr('app.calibration_runtime.shutil.disk_usage',lambda _:SimpleNamespace(free=0))
    if mode == "wrong_resolution": course['resolution']=[1920,1080]
    if mode not in {"no_data","low_disk"}:
        script = """
import time,rclpy,sys,cv2,numpy as np
from sensor_msgs.msg import Image,CompressedImage
from rclpy.qos import qos_profile_sensor_data
rclpy.init(args=[])
n=rclpy.create_node('exp04_test_only_publisher')
cls=CompressedImage if sys.argv[1]=='CompressedImage' else Image
p=n.create_publisher(cls,'/__exp04_test/image',qos_profile_sensor_data)
for i in range(100 if sys.argv[2]=='disconnect' else 400):
    m=cls();m.header.stamp=n.get_clock().now().to_msg()
    if cls is Image:
        m.height=96;m.width=128;m.step=128;m.encoding='mono8';m.data=bytes([i%255])*12288
    else:
        m.format='jpeg';m.data=cv2.imencode('.jpg',np.full((96,128),i%255,np.uint8))[1].tobytes()
    p.publish(m);rclpy.spin_once(n,timeout_sec=.03)
n.destroy_node();rclpy.shutdown()
"""
        publisher = subprocess.Popen(["/usr/bin/python3", "-c", script, msg_type, mode], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def trigger():
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and not trigger_done.is_set():
                if mode in {"stop","cancel"} and (tmp_path / "preview.jpg").exists():
                    time.sleep(.2)
                    (tmp_path / ("stop" if mode == "stop" else "cancel")).touch()
                    return
                time.sleep(.05)

        thread = threading.Thread(target=trigger, daemon=True)
        thread.start()
    try:
        if mode == "stop":
            result = capture(request, tmp_path, controls)
            assert result["frame_count"] >= 2
            assert result["duration_sec"] < request["duration_sec"]
            assert (tmp_path / "recorded" / "metadata.yaml").is_file()
            assert (tmp_path / "preview.jpg").stat().st_size > 0
            assert result["streams"][0]["name"] == request["topic"]
        elif mode == "cancel":
            with pytest.raises(Cancelled):
                capture(request, tmp_path, controls)
            assert (tmp_path / "recorded" / "metadata.yaml").is_file()
        elif mode == "wrong_resolution":
            with pytest.raises(ValueError, match="resolution"):
                capture(request, tmp_path, controls)
        elif mode == "low_disk":
            with pytest.raises(RuntimeError, match="disk space"):
                capture(request, tmp_path, controls)
        else:
            with pytest.raises(RuntimeError, match="timed out"):
                capture(request, tmp_path, controls)
    finally:
        trigger_done.set()
        if publisher:
            if publisher.poll() is None: publisher.terminate()
            publisher.wait(timeout=5)
            thread.join(timeout=2)
