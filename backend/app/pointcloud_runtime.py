"""EXP03 native runner. Kept separate from the frozen EXP06 evaluator."""

from __future__ import annotations
import argparse, hashlib, json, subprocess, time, traceback, shutil
from pathlib import Path
import numpy as np
from .calibration_runtime import Controls, write_json, verify_hashes, sha256_file
from .perception_preprocessing_runtime import PreprocessingPipeline, ground_complement
from .perception_runtime import (
    native_cloud,
    decode_points,
    object_dict,
    native_resource,
)
from .pointcloud_course import defaults
from .pointcloud_quality import quality
from .pointcloud_lineage import restore_intensity


class Native(PreprocessingPipeline):
    def __init__(self, stages, directory, control):
        import rclpy, yaml
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import PointCloud2
        from tier4_perception_msgs.msg import DetectedObjectsWithFeature
        from geometry_msgs.msg import PoseArray
        from ament_index_python.packages import get_package_prefix

        self.processes, self.logs, self.subscriptions = [], [], []
        self.received, self.expected, self.publishers = {}, {}, {}
        self.planes = {}
        self.cluster_cloud = None
        self.control = control
        self.prefix = (
            "/exp03/j" + hashlib.sha256(str(directory).encode()).hexdigest()[:12]
        )
        self.node = rclpy.create_node("exp03_" + self.prefix.split("/")[-1])
        self.runtime = {
            "runner_sha256": sha256_file(Path(__file__)),
            "transport_sha256": sha256_file(
                Path(__file__).with_name("perception_preprocessing_runtime.py")
            ),
            "lineage_sha256": sha256_file(
                Path(__file__).with_name("pointcloud_lineage.py")
            ),
            "quality_sha256": sha256_file(
                Path(__file__).with_name("pointcloud_quality.py")
            ),
        }
        try:
            for name, package, exe, config in stages:
                incoming, outgoing = (
                    self.prefix + "/" + name + "/input",
                    self.prefix + "/" + name + "/output",
                )
                self.publishers[name] = self.node.create_publisher(
                    PointCloud2, incoming, qos_profile_sensor_data
                )

                def collect(msg, stage=name):
                    stamp = msg.header.stamp.sec * 10**9 + msg.header.stamp.nanosec
                    if self.expected.get(stage) == stamp:
                        self.received[stage] = msg
                        if stage == "objects":
                            layers = []
                            for i, o in enumerate(msg.feature_objects):
                                p = decode_points(o.feature.cluster)
                                p[:, 3] = i + 1
                                layers.append(p)
                            self.cluster_cloud = (
                                np.concatenate(layers)
                                if layers
                                else np.empty((0, 4), dtype="<f4")
                            )

                self.subscriptions.append(
                    self.node.create_subscription(
                        (
                            DetectedObjectsWithFeature
                            if name == "objects"
                            else PointCloud2
                        ),
                        outgoing,
                        collect,
                        10 if name == "objects" else qos_profile_sensor_data,
                    )
                )
                prefix = Path(get_package_prefix(package))
                executable = prefix / "lib" / package / exe
                if not executable.is_file():
                    raise ValueError("ALGORITHM_MISSING: " + exe)
                conf = directory / (name + ".yaml")
                conf.write_text(yaml.safe_dump({"/**": {"ros__parameters": config}}))
                log = (directory / (name + ".log")).open("wb")
                self.logs.append(log)
                remaps = (
                    [("/exp06/nonground", incoming), ("/exp06/clusters", outgoing)]
                    if name == "objects"
                    else [("input", incoming), ("output", outgoing)]
                )
                if name == "ransac":

                    def plane(msg):
                        stamp = msg.header.stamp.sec * 10**9 + msg.header.stamp.nanosec
                        if self.expected.get("ransac") == stamp and msg.poses:
                            pose = msg.poses[0]
                            q = pose.orientation
                            normal = [
                                2 * (q.x * q.z + q.w * q.y),
                                2 * (q.y * q.z - q.w * q.x),
                                1 - 2 * (q.x * q.x + q.y * q.y),
                            ]
                            center = [pose.position.x, pose.position.y, pose.position.z]
                            self.planes[stamp] = {
                                "normal": normal,
                                "center": center,
                                "offset": -float(np.dot(normal, center)),
                            }

                    self.subscriptions.append(
                        self.node.create_subscription(
                            PoseArray, self.prefix + "/plane", plane, 10
                        )
                    )
                    remaps.append(("debug/plane_pose_array", self.prefix + "/plane"))
                args = [str(executable), "--ros-args", "--params-file", str(conf)]
                for a, b in remaps:
                    args += ["-r", a + ":=" + b]
                self.processes.append(
                    subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
                )
                libraries = [*sorted((prefix / "lib").glob("lib" + package + "*.so"))]
                if name == "objects":
                    for dep in (
                        "autoware_euclidean_cluster",
                        "autoware_shape_estimation",
                    ):
                        libraries += list(
                            (Path(get_package_prefix(dep)) / "lib").glob(
                                "lib" + dep + "*.so"
                            )
                        )
                self.runtime[name] = {
                    "executable": exe,
                    "sha256": sha256_file(executable),
                    "configuration": config,
                    "libraries": {p.name: sha256_file(p) for p in libraries},
                }
        except BaseException:
            self.close()
            raise

    def infer(self, name, points, stamp):
        # Sensor QoS may drop a large first cloud while endpoints finish discovery.
        # Retry missing responses only, with distinct timestamps, never empty results.
        started = time.perf_counter()
        for cycle in range(2):
            try:
                output, elapsed, attempts = super().infer(
                    name, points, stamp + cycle * 10_000_000
                )
                if name != "objects":
                    voxel = (
                        self.runtime[name]["configuration"]["voxel_size_x"]
                        if name == "downsampled"
                        else None
                    )
                    output = restore_intensity(points, output, voxel)
                return (
                    output,
                    (time.perf_counter() - started) * 1000,
                    attempts + cycle * 3,
                )
            except TimeoutError as exc:
                if cycle or not str(exc).startswith("FRAME_TIMEOUT:"):
                    raise


def stages_for(exercise, params, course):
    import yaml
    from ament_index_python.packages import get_package_share_directory

    stages = []
    if exercise in ("crop", "pipeline"):
        stages.append(
            (
                "roi",
                "autoware_pointcloud_preprocessor",
                "crop_box_filter_node",
                {
                    **{k: float(v) for k, v in params["crop"].items()},
                    "negative": False,
                    "input_frame": "base_link",
                    "output_frame": "base_link",
                    "processing_time_threshold_sec": 1.0,
                },
            )
        )
    groups = set()
    if exercise == "downsample" and params["sampling"] == "voxel":
        groups.add("downsample")
    if exercise in ("ray", "ransac"):
        groups.add(exercise)
    if exercise == "cluster":
        groups.update(("ray", "cluster"))
    if exercise == "pipeline":
        if params["enabled"]["downsample"] and params["sampling"] == "voxel":
            groups.add("downsample")
        if params["enabled"]["ground"]:
            groups.add(params["ground"])
        groups.add("cluster")
    if "downsample" in groups:
        stages.append(
            (
                "downsampled",
                "autoware_pointcloud_preprocessor",
                "voxel_grid_downsample_filter_node",
                {
                    **{
                        f"voxel_size_{a}": float(params["downsample"]["voxel_size"])
                        for a in "xyz"
                    },
                    "input_frame": "base_link",
                    "output_frame": "base_link",
                },
            )
        )
    for name in ("ray", "ransac"):
        if name not in groups:
            continue
        conf = yaml.safe_load(
            (
                Path(get_package_share_directory("autoware_ground_segmentation"))
                / f"config/{name}_ground_filter.param.yaml"
            ).read_text()
        )["/**"]["ros__parameters"]
        p = params.get(name) or defaults(course, name)[name]
        conf.update(input_frame="base_link", output_frame="base_link")
        if name == "ray":
            conf.update(
                min_height_threshold=float(p["ground_height"]),
                general_max_slope=float(p["general_max_slope"]),
                local_max_slope=float(p["local_max_slope"]),
            )
        else:
            conf.update(
                outlier_threshold=float(p["distance"]),
                height_threshold=float(p["distance"]),
                plane_slope_threshold=float(p["max_slope"]),
                max_iterations=int(p["iterations"]),
                debug=True,
            )
        stages.append(
            (name, "autoware_ground_segmentation", f"{name}_ground_filter_node", conf)
        )
    if "cluster" in groups:
        p = params["cluster"]
        stages.append(
            (
                "objects",
                "teaching_perception_adapter",
                "cluster_adapter",
                dict(
                    min_points=int(p["min_points"]),
                    tolerance=float(p["tolerance"]),
                    voxel_size=float(p["voxel_size"]),
                ),
            )
        )
    return stages


def pcl_filter(mode, points, params, directory, control, seed):
    from ament_index_python.packages import get_package_prefix

    exe = (
        Path(get_package_prefix("teaching_perception_adapter"))
        / "lib/teaching_perception_adapter/pointcloud_filter"
    )
    incoming = directory / "pcl-input.bin"
    out = directory / "pcl-output.bin"
    removed = directory / "pcl-removed.bin"
    np.asarray(points, dtype="<f4").tofile(incoming)
    a, b = {
        "random": ("sample_count", "sample_count"),
        "statistical": ("mean_k", "stddev"),
        "radius": ("radius", "min_neighbors"),
    }[mode]
    start = time.perf_counter()
    with (directory / "pcl.log").open("ab") as log:
        proc = subprocess.Popen(
            [
                str(exe),
                mode,
                str(incoming),
                str(out),
                str(removed),
                str(params[a]),
                str(params[b]),
                str(seed),
            ],
            stdout=log,
            stderr=log,
        )
        try:
            while proc.poll() is None:
                control.check()
                if time.perf_counter() - start > 90:
                    raise TimeoutError("PCL_FILTER_TIMEOUT")
                time.sleep(0.03)
            if proc.returncode:
                raise ValueError(
                    "PCL_FILTER_FAILED: " + (directory / "pcl.log").read_text()[-400:]
                )
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    result = np.fromfile(out, dtype="<f4").reshape(-1, 4)
    gone = np.fromfile(removed, dtype="<f4").reshape(-1, 4)
    return (
        result,
        gone,
        (time.perf_counter() - start) * 1000,
        {"executable": str(exe.name), "sha256": sha256_file(exe), "seed": seed},
    )


def execute(req, directory, control):
    with native_resource(control):
        return _execute(req, directory, control)


def _execute(req, directory, control):
    import rclpy

    verify_hashes(req["file_hashes"])
    e = req["exercise"]
    p = req["parameters"]
    course = req["course"]
    frames = {}
    stats = {}
    hashes = dict(req["file_hashes"])
    qualities = []
    rclpy.init()
    native = None
    try:
        native = Native(stages_for(e, p, course), directory, control)
        for index, frame in enumerate(req["frames"]):
            control.stage(
                f'{e} · {index+1}/{len(req["frames"])} 帧',
                progress=int(index * 95 / len(req["frames"])),
            )
            start = time.perf_counter()
            source = np.load(frame["path"], allow_pickle=False)
            if (
                source.ndim != 2
                or source.shape[1] != 4
                or not np.isfinite(source).all()
                or not len(source)
            ):
                raise ValueError("INVALID_OR_EMPTY_CLOUD")
            points = source
            layers = {}
            stage_ms = {}
            objects = []
            plane = None
            retries = {}
            stamp = int(frame["timestamp_ns"]) + index * 10000000

            def save(name, cloud):
                path = directory / f"{index:04d}-{name}.npy"
                if (
                    shutil.disk_usage(directory).free
                    < cloud.nbytes + course["min_free_bytes"]
                ):
                    raise ValueError("DISK_SPACE_LOW")
                np.save(path, np.asarray(cloud, dtype="<f4"), allow_pickle=False)
                layers[name] = str(path)
                hashes[str(path)] = sha256_file(path)

            def infer(name, cloud):
                result, ms, attempt = native.infer(name, cloud, stamp)
                stage_ms[name] = ms
                retries[name] = attempt
                return result

            if e in ("crop", "pipeline"):
                points = infer("roi", points)
                save("roi", points)
                save("cropped", ground_complement(source, points))
            if e == "cluster":
                from .perception_runtime import crop

                points = crop(points, course["roi"])
                save("roi", points)
                points = infer("ray", points)
                save("nonground", points)
            if e == "downsample" or (e == "pipeline" and p["enabled"]["downsample"]):
                if p["sampling"] == "voxel":
                    points = infer("downsampled", points)
                else:
                    points, gone, ms, meta = pcl_filter(
                        "random",
                        points,
                        p["downsample"],
                        directory,
                        control,
                        course["seed"],
                    )
                    stage_ms["random"] = ms
                    native.runtime["random"] = meta
                save("downsampled", points)
            if e in ("statistical", "radius") or (
                e == "pipeline" and p["enabled"]["denoise"]
            ):
                method = p["denoising"] if e == "pipeline" else e
                points, gone, ms, meta = pcl_filter(
                    method, points, p[method], directory, control, course["seed"]
                )
                stage_ms[method] = ms
                native.runtime[method] = meta
                save("denoised", points)
                save("noise", gone)
            if e in ("ray", "ransac") or (e == "pipeline" and p["enabled"]["ground"]):
                method = p["ground"] if e == "pipeline" else e
                before = points
                points = infer(method, points)
                save("ground", ground_complement(before, points))
                save("nonground", points)
                if method == "ransac":
                    # This upstream RANSAC debug PoseArray has no timestamp. Reconstruct
                    # a display plane from this frame's removed points instead of pairing
                    # an unstamped pose with a possibly different frame.
                    ground = np.load(layers["ground"], allow_pickle=False)[
                        :, :3
                    ].astype(float)
                    if len(ground) < 3:
                        raise ValueError("NO_VALID_PLANE: 当前帧没有有效地面平面")
                    center = ground.mean(axis=0)
                    values, vectors = np.linalg.eigh(
                        (ground - center).T @ (ground - center)
                    )
                    normal = vectors[:, 0]
                    if normal[2] < 0:
                        normal = -normal
                    if (
                        values[1] < 1e-8
                        or np.degrees(np.arccos(np.clip(normal[2], -1, 1)))
                        > p["ransac"]["max_slope"]
                    ):
                        raise ValueError("NO_VALID_PLANE: 地面点不支持有效平面")
                    plane = {
                        "normal": normal.tolist(),
                        "center": center.tolist(),
                        "offset": -float(normal @ center),
                        "source": "reconstructed_ground",
                    }
            if e in ("cluster", "pipeline"):
                native.cluster_cloud = None
                objects = infer("objects", points)
                save(
                    "clusters",
                    (
                        native.cluster_cloud
                        if native.cluster_cloud is not None
                        else np.empty((0, 4))
                    ),
                )
            save("output", points)
            stat = dict(
                raw_points=len(source),
                output_points=len(points),
                object_count=len(objects),
                duration_ms=(time.perf_counter() - start) * 1000,
                stage_ms=stage_ms,
                retries=retries,
                layer_points={
                    k: len(np.load(v, mmap_mode="r")) for k, v in layers.items()
                },
            )
            frames[frame["id"]] = dict(
                layers=layers, objects=objects, plane=plane, statistics=stat
            )
            stats[frame["id"]] = stat
            if frame.get("labels_path"):
                labels = np.load(frame["labels_path"], allow_pickle=False)
                qualities.append(
                    quality(
                        e, p, source, labels, points, objects, frame["truth"], course
                    )
                )
        metrics = (
            {k: float(min(q[k] for q in qualities)) for k in qualities[0]}
            if qualities
            else {}
        )
        result = dict(
            exercise=e,
            parameters=p,
            scope=req["scope"],
            dataset_digest=req["dataset_digest"],
            parameter_digest=req["parameter_digest"],
            frame_ids=[f["id"] for f in req["frames"]],
            frames=frames,
            frame_statistics=stats,
            quality=metrics,
            runtime=native.runtime,
            file_hashes=hashes,
            configuration_sha256=req["configuration_sha256"],
        )
        path = directory / "pointcloud.json"
        write_json(path, result)
        result["result_path"] = str(path)
        hashes[str(path)] = sha256_file(path)
        return result
    finally:
        if native:
            native.close()
        rclpy.shutdown()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True)
    parser.add_argument("--result", required=True)
    args = parser.parse_args()
    req = json.loads(Path(args.request).read_text())
    directory = Path(args.result).parent
    try:
        result = execute(req, directory, Controls(directory))
        write_json(Path(args.result), {"ok": True, "result": result})
    except Exception as exc:
        traceback.print_exc()
        write_json(Path(args.result), {"ok": False, "error": str(exc)})


if __name__ == "__main__":
    main()
