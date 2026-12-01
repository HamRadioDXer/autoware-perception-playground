"""Server-only ROS/Autoware runner; all outputs are matched by exact stamp.
Model input is native PointXYZIRC, not arbitrary PointCloud2 byte storage.
"""

from __future__ import annotations
import argparse, copy, fcntl, hashlib, json, math, os, shutil, subprocess, time
from contextlib import contextmanager
from pathlib import Path
import numpy as np
from .calibration_runtime import Controls, write_json, sha256_file, verify_hashes
from .perception_metrics import evaluate, validate_box

LABELS = {
    0: "UNKNOWN",
    1: "CAR",
    2: "TRUCK",
    3: "BUS",
    4: "TRAILER",
    5: "MOTORCYCLE",
    6: "BICYCLE",
    7: "PEDESTRIAN",
}


def configuration_fingerprint(package, config):
    """Freeze the pipeline, excluding only the declared student parameters and cache paths."""
    fixed = copy.deepcopy(config)
    if package == "autoware_ground_segmentation":
        fixed["min_height_threshold"] = "course_parameter"
    elif package == "teaching_perception_adapter":
        for key in ("min_points", "voxel_size", "tolerance"):
            fixed[key] = "course_parameter"
    elif package == "autoware_lidar_centerpoint":
        for key in (
            "encoder_onnx_path",
            "head_onnx_path",
            "encoder_engine_path",
            "head_engine_path",
        ):
            fixed.pop(key, None)
        fixed["post_process_params"]["iou_nms_threshold"] = "course_parameter"
        scores = fixed["model_params"]["detection_score_thresholds"][
            "min_confidence_scores"
        ]
        for key, values in scores.items():
            scores[key] = ["course_parameter"] * len(values)
    return hashlib.sha256(json.dumps(fixed, sort_keys=True).encode()).hexdigest()


@contextmanager
def native_resource(control):
    """Serialize GPU and the private ROS graph across deployment/test/admin workers."""
    path = Path("/tmp") / f"autonomous-teaching-exp06-native-{os.getuid()}.lock"
    with path.open("a+") as lock:
        while True:
            control.check()
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                control.stage("等待本机感知计算资源", progress=0)
                time.sleep(0.25)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def decode_points(msg, msg_type="sensor_msgs/msg/PointCloud2"):
    if msg_type == "livox_ros_driver2/msg/CustomMsg":
        if len(msg.points) != msg.point_num:
            raise ValueError("POINT_COUNT_MISMATCH: Livox 消息点数错误")
        values = np.asarray(
            [(p.x, p.y, p.z, p.reflectivity) for p in msg.points], dtype="<f4"
        ).reshape(-1, 4)
    else:
        formats = {
            1: "i1",
            2: "u1",
            3: "i2",
            4: "u2",
            5: "i4",
            6: "u4",
            7: "f4",
            8: "f8",
        }
        fields = {f.name: f for f in msg.fields}
        names = ["x", "y", "z"]
        intensity = next(
            (n for n in ("intensity", "reflectivity") if n in fields), None
        )
        if intensity:
            names.append(intensity)
        if (
            msg.point_step <= 0
            or msg.row_step < msg.width * msg.point_step
            or len(msg.data) != msg.row_step * msg.height
        ):
            raise ValueError("POINT_LAYOUT_INVALID: 消息长度或步长错误")
        for n in names:
            f = fields.get(n)
            if (
                not f
                or f.count != 1
                or f.datatype not in formats
                or f.offset < 0
                or f.offset + np.dtype(formats[f.datatype]).itemsize > msg.point_step
            ):
                raise ValueError("POINT_FIELDS_INVALID: xyz/强度字段损坏")
        endian = ">" if msg.is_bigendian else "<"
        dtype = np.dtype(
            {
                "names": names,
                "formats": [endian + formats[fields[n].datatype] for n in names],
                "offsets": [fields[n].offset for n in names],
                "itemsize": msg.point_step,
            }
        )
        raw = np.ndarray(
            (msg.height, msg.width),
            dtype=dtype,
            buffer=bytes(msg.data),
            strides=(msg.row_step, msg.point_step),
        ).reshape(-1)
        values = np.column_stack(
            [raw[n] for n in names] + ([] if intensity else [np.zeros(len(raw))])
        ).astype("<f4")
    return np.ascontiguousarray(values[np.isfinite(values).all(axis=1)], dtype="<f4")


def native_cloud(points, stamp):
    from sensor_msgs.msg import PointCloud2, PointField
    from std_msgs.msg import Header
    from builtin_interfaces.msg import Time

    dtype = np.dtype(
        [
            ("x", "<f4"),
            ("y", "<f4"),
            ("z", "<f4"),
            ("intensity", "u1"),
            ("return_type", "u1"),
            ("channel", "<u2"),
        ]
    )
    data = np.zeros(len(points), dtype=dtype)
    for i, k in enumerate(("x", "y", "z")):
        data[k] = points[:, i]
    data["intensity"] = np.clip(points[:, 3], 0, 255).astype("u1")
    fields = [
        PointField(name=n, offset=i * 4, datatype=7, count=1)
        for i, n in enumerate(("x", "y", "z"))
    ] + [
        PointField(name="intensity", offset=12, datatype=2, count=1),
        PointField(name="return_type", offset=13, datatype=2, count=1),
        PointField(name="channel", offset=14, datatype=4, count=1),
    ]
    return PointCloud2(
        header=Header(
            stamp=Time(sec=int(stamp // 10**9), nanosec=int(stamp % 10**9)),
            frame_id="base_link",
        ),
        height=1,
        width=len(data),
        fields=fields,
        is_bigendian=False,
        point_step=16,
        row_step=16 * len(data),
        data=data.tobytes(),
        is_dense=True,
    )


def rotation(q):
    w, x, y, z = map(float, q)
    norm = math.sqrt(w * w + x * x + y * y + z * z)
    if not math.isfinite(norm) or norm < 1e-8:
        raise ValueError("INVALID_ROTATION")
    w, x, y, z = [v / norm for v in (w, x, y, z)]
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def crop(points, roi):
    return points[
        np.all(points[:, :3] >= np.array(roi[:3]), axis=1)
        & np.all(points[:, :3] <= np.array(roi[3:]), axis=1)
    ]


def box_roi(box, roi):
    return all(roi[i] <= box["center"][i] <= roi[i + 3] for i in range(3))


def inspect_bag(req, directory, control):
    from .lidar_camera_runtime import reader, bag_uri, LIDAR_TYPES

    verify_hashes(req["file_hashes"])
    uri = bag_uri(req["upload_path"])
    rd, types = reader(uri)
    streams = [
        {"id": str(i), "name": t, "msg_type": typ}
        for i, (t, typ) in enumerate(sorted(types.items()))
        if typ in LIDAR_TYPES
    ]
    if not streams:
        raise ValueError(
            "UNSUPPORTED_POINT_STREAM: 需要 PointCloud2 或 Livox CustomMsg；原始 VelodyneScan 需先解码"
        )
    return {
        "manifest": {"streams": streams, "file_hashes": req["file_hashes"]},
        "file_hashes": req["file_hashes"],
    }


def import_bag(req, directory, control):
    import rclpy
    from rclpy.serialization import deserialize_message
    from rosidl_runtime_py.utilities import get_message
    from tf2_ros import Buffer
    from rclpy.duration import Duration
    from rclpy.time import Time
    from .lidar_camera_runtime import reader, bag_uri

    verify_hashes(req["file_hashes"])
    uri = bag_uri(req["upload_path"])
    stream = req["stream"]
    limit = req["course"]["max_import_frames"]
    rclpy.init()
    buffer = Buffer(cache_time=Duration(seconds=86400))
    rd, types = reader(uri)
    # Static TF is valid even if recorded after the first point cloud; read it first.
    tf_type = get_message("tf2_msgs/msg/TFMessage")
    while rd.has_next():
        control.check()
        topic, raw, stamp = rd.read_next()
        if topic in ("/tf_static", "/tf"):
            for tr in deserialize_message(raw, tf_type).transforms:
                if topic == "/tf_static":
                    buffer.set_transform_static(tr, "bag")
                else:
                    buffer.set_transform(tr, "bag")
    rd, types = reader(uri)
    frames = []
    seen = set()
    cls = get_message(stream["msg_type"])
    last = -1
    transform_sources = set()
    while rd.has_next() and len(frames) < limit:
        control.check()
        topic, raw, stamp = rd.read_next()
        if topic != stream["name"] or stamp - last < 200000000:
            continue
        msg = deserialize_message(raw, cls)
        points = decode_points(msg, stream["msg_type"])
        source = msg.header.frame_id.lstrip("/")
        if source != "base_link":
            if msg.header.stamp.sec == 0 and msg.header.stamp.nanosec == 0:
                raise ValueError(
                    "TRANSFORM_TIME_MISSING: 点云缺少有效时间戳，不能使用最新动态变换代替对应时刻"
                )
            try:
                tr = buffer.lookup_transform(
                    "base_link", source, Time.from_msg(msg.header.stamp)
                )
            except Exception as e:
                raise ValueError(
                    f"TRANSFORM_MISSING: {source} 到 base_link 的可信变换缺失，不能假设坐标对齐"
                ) from e
            t, q = tr.transform.translation, tr.transform.rotation
            points[:, :3] = points[:, :3] @ rotation([q.w, q.x, q.y, q.z]).T + np.array(
                [t.x, t.y, t.z]
            )
        transform_sources.add(source)
        if not len(points):
            raise ValueError("EMPTY_POINT_CLOUD: 点云没有有效点")
        digest = hashlib.sha256(points.tobytes()).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        last = stamp
        if shutil.disk_usage(directory).free < points.nbytes + 536870912:
            raise ValueError("DISK_SPACE_LOW: 解析点云时空间不足")
        path = directory / f"cloud-{len(frames):04d}.npy"
        np.save(path, points, allow_pickle=False)
        frames.append(
            {
                "id": f"f{len(frames):04d}",
                "scene": "imported",
                "timestamp_ns": int(stamp),
                "point_count": len(points),
                "path": str(path),
                "sha256": sha256_file(path),
                "content_sha256": digest,
                "split": "practice",
            }
        )
        control.stage(
            f"解析点云 {len(frames)}/{limit} 帧",
            progress=min(95, len(frames) * 95 // limit),
        )
    rclpy.shutdown()
    if not frames:
        raise ValueError("EMPTY_BAG: 没有有效点云")
    hashes = {**req["file_hashes"], **{f["path"]: f["sha256"] for f in frames}}
    return {
        "manifest": {
            "frames": frames,
            "labelled": False,
            "coordinate_frame": "base_link",
            "transform_sources": sorted(transform_sources),
            "file_hashes": hashes,
            "import_limit": limit,
        },
        "file_hashes": hashes,
    }


def object_dict(obj, index, count=None):
    p = obj.kinematics.pose_with_covariance.pose
    d = obj.shape.dimensions
    q = p.orientation
    label = (
        max(obj.classification, key=lambda c: c.probability).label
        if obj.classification
        else 0
    )
    value = {
        "id": str(index),
        "center": [p.position.x, p.position.y, p.position.z],
        "size": [d.x, d.y, d.z],
        "yaw": math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z)),
        "label": LABELS.get(label, "UNKNOWN"),
        "confidence": float(obj.existence_probability),
        "point_count": count,
    }
    validate_box(value)
    return value


class NativePipeline:
    @classmethod
    def create(cls, *args):
        pipeline = cls.__new__(cls)
        try:
            pipeline.__init__(*args)
            return pipeline
        except BaseException:
            pipeline.close()
            raise

    def __init__(self, algorithm, params, req, directory, control):
        import rclpy, yaml
        from sensor_msgs.msg import PointCloud2
        from rclpy.qos import qos_profile_sensor_data
        from autoware_perception_msgs.msg import DetectedObjects
        from tier4_perception_msgs.msg import DetectedObjectsWithFeature
        from ament_index_python.packages import (
            get_package_prefix,
            get_package_share_directory,
        )

        job_key = hashlib.sha256(str(directory.resolve()).encode()).hexdigest()[:12]
        self.topic = lambda suffix: f"/exp06/job_{job_key}/{suffix}"
        self.node = rclpy.create_node("exp06_result_collector_" + job_key)
        self.algorithm = algorithm
        self.processes = []
        self.logs = []
        self.messages = {}
        self.clouds = {}
        self.control = control
        self.runtime_identity = {}
        self.pending_stamp = None
        self.pub = self.node.create_publisher(
            PointCloud2, self.topic("input"), qos_profile_sensor_data
        )

        def stamp(m):
            return m.header.stamp.sec * 10**9 + m.header.stamp.nanosec

        self.sub = self.node.create_subscription(
            (
                DetectedObjects
                if algorithm == "centerpoint"
                else DetectedObjectsWithFeature
            ),
            (
                self.topic("objects")
                if algorithm == "centerpoint"
                else self.topic("clusters")
            ),
            lambda m: (
                self.messages.__setitem__(stamp(m), m)
                if stamp(m) == self.pending_stamp
                else None
            ),
            10,
        )
        self.cloud_sub = (
            self.node.create_subscription(
                PointCloud2,
                self.topic("nonground"),
                lambda m: (
                    self.clouds.__setitem__(stamp(m), m)
                    if stamp(m) == self.pending_stamp
                    else None
                ),
                qos_profile_sensor_data,
            )
            if algorithm == "cluster"
            else None
        )

        def launch(package, exe, config, remaps):
            path = directory / f"{algorithm}-{len(self.processes)}.yaml"
            path.write_text(yaml.safe_dump({"/**": {"ros__parameters": config}}))
            executable = Path(get_package_prefix(package)) / "lib" / package / exe
            if not executable.is_file():
                raise ValueError("ALGORITHM_MISSING: 请先构建教学感知 overlay")
            log = (directory / f"{algorithm}-{len(self.processes)}.log").open("wb")
            self.logs.append(log)
            args = [str(executable), "--ros-args", "--params-file", str(path)]
            for a, b in remaps:
                args.extend(["-r", a + ":=" + b])
            self.processes.append(
                subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
            )
            self.runtime_identity[package] = sha256_file(executable)
            self.runtime_identity[package + ".configuration"] = (
                configuration_fingerprint(package, config)
            )
            self.runtime_identity["runner_sha256"] = sha256_file(Path(__file__))
            self.runtime_identity["metrics_sha256"] = sha256_file(
                Path(__file__).with_name("perception_metrics.py")
            )
            for library in sorted(
                (Path(get_package_prefix(package)) / "lib").glob(
                    "lib" + package + "*.so"
                )
            ):
                self.runtime_identity[library.name] = sha256_file(library)
            if package == "teaching_perception_adapter":
                for dependency in (
                    "autoware_euclidean_cluster",
                    "autoware_shape_estimation",
                ):
                    for library in sorted(
                        (Path(get_package_prefix(dependency)) / "lib").glob(
                            "lib" + dependency + "*.so"
                        )
                    ):
                        self.runtime_identity[library.name] = sha256_file(library)

        if algorithm == "cluster":
            ground = yaml.safe_load(
                (
                    Path(get_package_share_directory("autoware_ground_segmentation"))
                    / "config/ray_ground_filter.param.yaml"
                ).read_text()
            )["/**"]["ros__parameters"]
            ground["min_height_threshold"] = float(params["ground_height"])
            ground["input_frame"] = "base_link"
            ground["output_frame"] = "base_link"
            launch(
                "autoware_ground_segmentation",
                "ray_ground_filter_node",
                ground,
                [("input", self.topic("input")), ("output", self.topic("nonground"))],
            )
            launch(
                "teaching_perception_adapter",
                "cluster_adapter",
                {
                    "min_points": int(params["min_points"]),
                    "voxel_size": float(params["voxel_size"]),
                    "tolerance": float(params["tolerance"]),
                },
                [
                    ("/exp06/nonground", self.topic("nonground")),
                    ("/exp06/clusters", self.topic("clusters")),
                ],
            )
        else:
            share = Path(get_package_share_directory("autoware_lidar_centerpoint"))
            model = Path(req["model_root"])
            model_files = [
                model / f"{part}_centerpoint_tiny.onnx"
                for part in ("pts_voxel_encoder", "pts_backbone_neck_head")
            ]
            if not all(p.is_file() for p in model_files):
                raise ValueError("MODEL_MISSING: 缺少固定课程模型")
            model_hashes = {p.name: sha256_file(p) for p in model_files}
            frozen_model = (req["course"].get("release") or {}).get("model_hashes")
            if frozen_model and frozen_model != model_hashes:
                raise ValueError("MODEL_CHANGED: 模型与冻结课程版本不一致")
            gpu = subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=name,driver_version",
                    "--format=csv,noheader",
                ],
                text=True,
            ).strip()
            trt = subprocess.check_output(
                ["dpkg-query", "-W", "-f=${Version}", "libnvinfer10"], text=True
            ).strip()
            key = hashlib.sha256(
                json.dumps([model_hashes, gpu, trt, "fp16"], sort_keys=True).encode()
            ).hexdigest()
            cache = Path(req["cache_root"]) / key
            cache.mkdir(parents=True, exist_ok=True)
            config = {}
            for path in [
                share / "config/centerpoint_tiny.param.yaml",
                model / "centerpoint_tiny_ml_package.param.yaml",
                model / "detection_class_remapper.param.yaml",
                share / "config/centerpoint_common.param.yaml",
            ]:
                config.update(
                    yaml.safe_load(path.read_text())["/**"]["ros__parameters"]
                )
            for part, prefix in zip(model_files, ("encoder", "head")):
                config[prefix + "_onnx_path"] = str(part)
                config[prefix + "_engine_path"] = str(cache / (prefix + ".engine"))
            config["densification_params"]["num_past_frames"] = 0
            config["post_process_params"]["iou_nms_threshold"] = float(
                params["nms_iou"]
            )
            for k in config["model_params"]["detection_score_thresholds"][
                "min_confidence_scores"
            ]:
                config["model_params"]["detection_score_thresholds"][
                    "min_confidence_scores"
                ][k] = [float(params["confidence"])] * 4
            # Preserve the five training labels; geometric heuristics must not invent TRAILER.
            config["allow_remapping_by_area_matrix"] = [0] * 64
            config["build_only"] = False
            config["logger_name"] = "exp06_centerpoint"
            self.runtime_identity.update(
                {
                    "model_hashes": model_hashes,
                    "engine_cache_key": key,
                    "tensorrt": trt,
                    "gpu": gpu,
                    "precision": "fp16",
                    "num_past_frames": 0,
                    "feature_semantics": "XYZ + time_lag; intensity is not a trained input for this model",
                }
            )
            launch(
                "autoware_lidar_centerpoint",
                "autoware_lidar_centerpoint_node",
                config,
                [
                    ("~/input/pointcloud", self.topic("input")),
                    ("~/input/pointcloud/cuda", self.topic("input/cuda")),
                    ("~/output/objects", self.topic("objects")),
                ],
            )

    def check(self):
        self.control.check()
        if any(p.poll() is not None for p in self.processes):
            raise RuntimeError(
                "ALGORITHM_EXITED: 算法进程退出（模型初始化、CUDA 内存或参数错误），请检查本任务算法日志"
            )

    def infer(self, points, stamp, warmup=False):
        import rclpy

        deadline = time.monotonic() + 300
        while self.pub.get_subscription_count() == 0:
            self.check()
            rclpy.spin_once(self.node, timeout_sec=0.05)
            if time.monotonic() > deadline:
                raise TimeoutError("ALGORITHM_INIT_TIMEOUT: 等待算法订阅超时")
        # Discovery of collector on the native output must precede first publication.
        while (
            self.node.count_publishers(
                self.topic("objects")
                if self.algorithm == "centerpoint"
                else self.topic("clusters")
            )
            == 0
        ):
            self.check()
            rclpy.spin_once(self.node, timeout_sec=0.05)
            if time.monotonic() > deadline:
                raise TimeoutError("ALGORITHM_INIT_TIMEOUT")
        base_stamp = stamp
        attempt = 1
        self.pending_stamp = stamp
        msg = native_cloud(points, stamp)
        t = time.perf_counter()
        self.pub.publish(msg)
        deadline = time.monotonic() + 60
        last_publish = time.monotonic()
        while stamp not in self.messages or (
            self.algorithm == "cluster" and stamp not in self.clouds
        ):
            self.check()
            rclpy.spin_once(self.node, timeout_sec=0.01)
            # Native sensor QoS can drop a large cloud. Only a missing response may
            # retry; an empty detection is a completed result and never retried.
            # Each attempt has its own stamp, so no outputs from attempts are mixed.
            ready = stamp in self.messages and (
                self.algorithm != "cluster" or stamp in self.clouds
            )
            if (
                not ready
                and time.monotonic() - last_publish > (1 if warmup else 5)
                and (warmup or attempt < 3)
            ):
                attempt += 1
                stamp = base_stamp + (attempt - 1) * 1000000
                self.pending_stamp = stamp
                self.messages.clear()
                self.clouds.clear()
                msg = native_cloud(points, stamp)
                self.pub.publish(msg)
                last_publish = time.monotonic()
            if time.monotonic() > deadline:
                missing = [
                    name
                    for name, present in (
                        ("目标结果", stamp in self.messages),
                        (
                            "非地面点云",
                            self.algorithm != "cluster" or stamp in self.clouds,
                        ),
                    )
                    if not present
                ]
                raise TimeoutError(
                    "FRAME_TIMEOUT: 缺少" + "、".join(missing) + "，不能静默跳帧"
                )
        elapsed = (time.perf_counter() - t) * 1000
        out = self.messages.pop(stamp)
        cloud = self.clouds.pop(stamp, None)
        self.pending_stamp = None
        objects = (
            [object_dict(o, i) for i, o in enumerate(out.objects)]
            if self.algorithm == "centerpoint"
            else [
                object_dict(
                    o.object, i, o.feature.cluster.width * o.feature.cluster.height
                )
                for i, o in enumerate(out.feature_objects)
            ]
        )
        cluster_cloud = None
        if self.algorithm == "cluster":
            pieces = []
            for i, item in enumerate(out.feature_objects):
                piece = decode_points(item.feature.cluster)
                piece[:, 3] = i
                pieces.append(piece)
            cluster_cloud = (
                np.concatenate(pieces) if pieces else np.empty((0, 4), dtype="<f4")
            )
        return (
            objects,
            elapsed,
            decode_points(cloud) if cloud else None,
            cluster_cloud,
            attempt,
        )

    def close(self):
        for p in getattr(self, "processes", []):
            if p.poll() is None:
                p.terminate()
        for p in getattr(self, "processes", []):
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        for log in getattr(self, "logs", []):
            log.close()
        if getattr(self, "node", None) is not None:
            self.node.destroy_node()


def representative_views(frames, outputs, metrics, algorithms, roi):
    import base64, cv2
    from .perception_metrics import corners

    ranked = {f["id"]: 0 for f in frames}
    for metric in metrics.values():
        for item in metric.get("frames", []):
            ranked[item["frame_id"]] += len(item["false_positives"]) + len(
                item["false_negatives"]
            )
    ids = sorted(ranked, key=lambda fid: (-ranked[fid], fid))[:2]
    views = []
    for fid in ids:
        frame = next(f for f in frames if f["id"] == fid)
        points = np.load(frame["path"], allow_pickle=False)
        for algorithm in algorithms:
            canvas = np.full((540, 540, 3), (31, 22, 15), np.uint8)

            def xy(x, y):
                return (int(270 - y * 4.5), int(270 - x * 4.5))

            for k in range(-50, 51, 10):
                cv2.line(canvas, xy(-50, k), xy(50, k), (58, 47, 34), 1)
                cv2.line(canvas, xy(k, -50), xy(k, 50), (58, 47, 34), 1)
            for x, y, z, _ in points[:: max(1, len(points) // 35000)]:
                u, v = xy(x, y)
                if 0 <= u < 540 and 0 <= v < 540:
                    canvas[v, u] = (94, 86, 60)
            for truth in frame.get("truth", []):
                if box_roi(truth, roi):
                    cv2.polylines(
                        canvas,
                        [
                            np.array(
                                [xy(x, y) for x, y in corners(truth)], dtype=np.int32
                            )
                        ],
                        True,
                        (165, 151, 132),
                        1,
                        cv2.LINE_AA,
                    )
            for obj in outputs[fid][algorithm]["objects"]:
                cv2.polylines(
                    canvas,
                    [np.array([xy(x, y) for x, y in corners(obj)], dtype=np.int32)],
                    True,
                    (117, 222, 151) if algorithm == "centerpoint" else (95, 182, 240),
                    1,
                    cv2.LINE_AA,
                )
            cv2.putText(
                canvas,
                f"{algorithm} | {fid}",
                (12, 23),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.46,
                (223, 230, 236),
                1,
                cv2.LINE_AA,
            )
            cv2.putText(
                canvas,
                "BEV | +X up, +Y left | gray: human GT",
                (12, 522),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.4,
                (175, 172, 153),
                1,
                cv2.LINE_AA,
            )
            ok, blob = cv2.imencode(".png", canvas)
            if not ok:
                raise ValueError("REPORT_IMAGE_FAILED")
            views.append(
                {
                    "frame_id": fid,
                    "algorithm": algorithm,
                    "selection": "highest aggregate FP+FN, stable frame-ID tie break",
                    "image": "data:image/png;base64," + base64.b64encode(blob).decode(),
                }
            )
    return views


def execute(req, directory, control):
    import rclpy

    verify_hashes(req["file_hashes"])
    c = req["course"]
    frames = req["frames"]
    outputs = {f["id"]: {} for f in frames}
    metrics = {}
    runtime = {}
    hashes = dict(req["file_hashes"])
    algorithms = (
        ["cluster", "centerpoint"] if req["kind"] == "ASSESS" else [req["algorithm"]]
    )
    rclpy.init()
    try:
        for ai, a in enumerate(algorithms):
            control.stage(
                "初始化 " + a + "（首次构建推理引擎需要数分钟）",
                progress=ai * 100 // len(algorithms),
            )
            pipeline = None
            try:
                pipeline = NativePipeline.create(
                    a, req["parameters"][a], req, directory, control
                )
                raw_warm = np.load(frames[0]["path"], allow_pickle=False)
                warm = crop(raw_warm, c["roi"]) if a == "cluster" else raw_warm
                frozen_runtime = (
                    (c.get("release") or {}).get("runtime_fingerprints", {}).get(a)
                )
                runtime_digest = hashlib.sha256(
                    json.dumps(pipeline.runtime_identity, sort_keys=True).encode()
                ).hexdigest()
                if frozen_runtime and frozen_runtime != runtime_digest:
                    raise ValueError(
                        "ALGORITHM_CHANGED: 本机算法与冻结课程基准不一致，需教师发布新版本"
                    )
                if len(warm) == 0:
                    raise ValueError("EMPTY_ROI: 课程区域没有有效点云")
                pipeline.infer(
                    warm, 1000000000, warmup=True
                )  # warm-up excluded from timing/metrics
                records = []
                for i, f in enumerate(frames):
                    control.stage(
                        f"{a} 处理 {i+1}/{len(frames)} 帧",
                        progress=int((ai + (i / len(frames))) * 100 / len(algorithms)),
                    )
                    raw_points = np.load(f["path"], allow_pickle=False)
                    points = (
                        crop(raw_points, c["roi"]) if a == "cluster" else raw_points
                    )
                    if not len(points):
                        raise ValueError("EMPTY_ROI: 本帧区域中没有点云")
                    objects, ms, nonground, cluster_cloud, attempts = pipeline.infer(
                        points, 2000000000 + i * 100000000
                    )
                    objects = [o for o in objects if box_roi(o, c["roi"])]
                    out = {
                        "objects": objects,
                        "duration_ms": ms,
                        "transport_attempts": attempts,
                        "point_count": len(points),
                    }
                    # Formal reports retain boxes and rendered views. Intermediate clouds
                    # are needed only for interactive practice, avoiding redundant GBs.
                    if nonground is not None and req["kind"] != "ASSESS":
                        path = directory / f"{f['id']}-nonground.npy"
                        if (
                            shutil.disk_usage(directory).free
                            < nonground.nbytes + 536870912
                        ):
                            raise ValueError("DISK_SPACE_LOW: 保存非地面点云时空间不足")
                        np.save(path, nonground, allow_pickle=False)
                        out["nonground"] = str(path)
                        hashes[str(path)] = sha256_file(path)
                    if cluster_cloud is not None and req["kind"] != "ASSESS":
                        if (
                            shutil.disk_usage(directory).free
                            < cluster_cloud.nbytes + 536870912
                        ):
                            raise ValueError("DISK_SPACE_LOW: 保存聚类点云时空间不足")
                        path = directory / f"{f['id']}-clusters.npy"
                        np.save(path, cluster_cloud, allow_pickle=False)
                        out["clusters"] = str(path)
                        hashes[str(path)] = sha256_file(path)
                    outputs[f["id"]][a] = out
                    records.append(
                        {
                            "frame_id": f["id"],
                            "objects": objects,
                            "truth": [
                                t for t in f.get("truth", []) if box_roi(t, c["roi"])
                            ],
                        }
                    )
                metrics[a] = (
                    evaluate(records, c["iou_threshold"])
                    if req["labelled"]
                    else {
                        "frame_count": len(frames),
                        "geometry": None,
                        "class_macro_f1": None,
                        "classes": {},
                        "frames": [],
                    }
                )
                durations = [outputs[f["id"]][a]["duration_ms"] for f in frames]
                metrics[a]["latency_ms"] = {
                    "mean": float(np.mean(durations)),
                    "p95": float(np.percentile(durations, 95)),
                    "warmup_excluded": True,
                    "transport_retries": sum(
                        outputs[f["id"]][a]["transport_attempts"] - 1 for f in frames
                    ),
                    "scope": "normalized publish to matched result; includes ROS transport",
                }
                runtime[a] = pipeline.runtime_identity
            finally:
                if pipeline:
                    pipeline.close()
        verify_hashes(req["file_hashes"])
    finally:
        rclpy.shutdown()
    out = {
        "parameters": req["parameters"],
        "algorithm": req.get("algorithm"),
        "frame_ids": [f["id"] for f in frames],
        "frames": outputs,
        "metrics": metrics,
        "runtime": runtime,
        "dataset_digest": req["dataset_digest"],
        "coordinate_frame": "base_link",
    }
    out["representative_views"] = (
        representative_views(frames, outputs, metrics, algorithms, c["roi"])
        if req["kind"] == "ASSESS"
        else []
    )
    artifact = directory / "detections.json"
    write_json(artifact, out)
    hashes[str(artifact)] = sha256_file(artifact)
    return {**out, "file_hashes": hashes}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--request", type=Path, required=True)
    p.add_argument("--result", type=Path, required=True)
    a = p.parse_args()
    req = json.loads(a.request.read_text())
    directory = a.result.parent
    control = Controls(directory)
    try:
        fn = {"INSPECT": inspect_bag, "IMPORT": import_bag}.get(req["kind"])
        if fn:
            result = fn(req, directory, control)
        else:
            with native_resource(control):
                result = execute(req, directory, control)
        write_json(a.result, {"ok": True, "result": result})
    except Exception as e:
        import traceback

        traceback.print_exc()
        write_json(a.result, {"ok": False, "error": str(e)})
        raise SystemExit(1)


if __name__ == "__main__":
    main()
