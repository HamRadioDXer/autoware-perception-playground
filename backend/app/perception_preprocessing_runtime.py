"""Native Autoware preprocessing stages, with exact frame/stage matching.

Separate from the published EXP06 evaluator so old course fingerprints remain
reproducible. Only the durable worker constructs these requests.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time
import traceback

import numpy as np
from .calibration_runtime import Controls, write_json, sha256_file, verify_hashes
from .perception_runtime import (
    crop,
    native_cloud,
    decode_points,
    native_resource,
    object_dict,
)


def ground_complement(source, kept):
    """Use XYZ and multiplicity: native transport may quantize intensity."""
    key = (
        lambda cloud: np.ascontiguousarray(cloud[:, :3], dtype="<f4")
        .view("V12")
        .reshape(-1)
    )
    remaining = Counter(bytes(p) for p in key(kept))
    mask = np.ones(len(source), dtype=bool)
    for i, item in enumerate(key(source)):
        b = bytes(item)
        if remaining[b]:
            remaining[b] -= 1
            mask[i] = False
    if any(remaining.values()):
        raise ValueError("GROUND_OUTPUT_MISMATCH: 非地面输出不是输入点云的子集")
    return source[mask]


class PreprocessingPipeline:
    def __init__(self, req, directory, control):
        import rclpy
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import PointCloud2
        from tier4_perception_msgs.msg import DetectedObjectsWithFeature
        from ament_index_python.packages import (
            get_package_prefix,
            get_package_share_directory,
        )
        import yaml

        self.processes, self.logs, self.subscriptions = [], [], []
        self.received, self.expected, self.publishers = {}, {}, {}
        self.control = control
        job_key = hashlib.sha256(str(directory.resolve()).encode()).hexdigest()[:12]
        self.node = rclpy.create_node("preprocess_" + job_key)
        self.runtime = {
            "runner_sha256": sha256_file(Path(__file__)),
            "cloud_transport_sha256": sha256_file(
                Path(__file__).with_name("perception_runtime.py")
            ),
        }
        self.prefix = "/exp06/preprocess_" + job_key
        try:
            p = req["parameters"]["preprocessing"]
            mode = req["mode"]
            stages = []
            if mode != "ground":
                stages.append(
                    (
                        "downsampled",
                        "autoware_pointcloud_preprocessor",
                        "voxel_grid_downsample_filter_node",
                        {
                            **{
                                f"voxel_size_{a}": float(p["voxel_size"]) for a in "xyz"
                            },
                            "input_frame": "base_link",
                            "output_frame": "base_link",
                        },
                    )
                )
            if mode != "downsample":
                ground = yaml.safe_load(
                    (
                        Path(
                            get_package_share_directory("autoware_ground_segmentation")
                        )
                        / "config/ray_ground_filter.param.yaml"
                    ).read_text()
                )["/**"]["ros__parameters"]
                ground.update(
                    min_height_threshold=float(p["ground_height"]),
                    general_max_slope=float(p["general_max_slope"]),
                    local_max_slope=float(p["local_max_slope"]),
                    input_frame="base_link",
                    output_frame="base_link",
                )
                stages.append(
                    (
                        "nonground",
                        "autoware_ground_segmentation",
                        "ray_ground_filter_node",
                        ground,
                    )
                )
            if mode == "pipeline":
                cluster = req["parameters"]["cluster"]
                stages.append(
                    (
                        "objects",
                        "teaching_perception_adapter",
                        "cluster_adapter",
                        {
                            "min_points": int(cluster["min_points"]),
                            "tolerance": float(cluster["tolerance"]),
                            "voxel_size": float(cluster["voxel_size"]),
                        },
                    )
                )
            for name, package, exe, config in stages:
                in_topic, out_topic = (
                    self.prefix + "/" + name + "/input",
                    self.prefix + "/" + name + "/output",
                )
                self.publishers[name] = self.node.create_publisher(
                    PointCloud2, in_topic, qos_profile_sensor_data
                )

                def collect(msg, stage=name):
                    stamp = msg.header.stamp.sec * 10**9 + msg.header.stamp.nanosec
                    if self.expected.get(stage) == stamp:
                        self.received[stage] = msg

                self.subscriptions.append(
                    self.node.create_subscription(
                        (
                            DetectedObjectsWithFeature
                            if name == "objects"
                            else PointCloud2
                        ),
                        out_topic,
                        collect,
                        10 if name == "objects" else qos_profile_sensor_data,
                    )
                )
                prefix = Path(get_package_prefix(package))
                executable = prefix / "lib" / package / exe
                if not executable.is_file():
                    raise ValueError("ALGORITHM_MISSING: 未安装 " + exe)
                config_path = directory / (name + ".yaml")
                config_path.write_text(
                    yaml.safe_dump({"/**": {"ros__parameters": config}})
                )
                log = (directory / (name + ".log")).open("wb")
                self.logs.append(log)
                remaps = (
                    (("/exp06/nonground", in_topic), ("/exp06/clusters", out_topic))
                    if name == "objects"
                    else (("input", in_topic), ("output", out_topic))
                )
                args = [
                    str(executable),
                    "--ros-args",
                    "--params-file",
                    str(config_path),
                ]
                for a, b in remaps:
                    args += ["-r", a + ":=" + b]
                self.processes.append(
                    subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
                )
                self.runtime[name] = {
                    "package": package,
                    "executable": exe,
                    "sha256": sha256_file(executable),
                    "configuration": config,
                    "libraries": {
                        f.name: sha256_file(f)
                        for f in sorted((prefix / "lib").glob("lib" + package + "*.so"))
                    },
                }
                if name == "objects":
                    for dependency in (
                        "autoware_euclidean_cluster",
                        "autoware_shape_estimation",
                    ):
                        libraries = Path(get_package_prefix(dependency)) / "lib"
                        self.runtime[name]["libraries"].update(
                            {
                                f.name: sha256_file(f)
                                for f in sorted(
                                    libraries.glob("lib" + dependency + "*.so")
                                )
                            }
                        )
        except BaseException:
            self.close()
            raise

    def infer(self, name, points, stamp):
        import rclpy

        if not len(points):
            return ([] if name == "objects" else np.empty((0, 4), dtype="<f4")), 0.0, 0
        deadline = time.monotonic() + 60
        pub = self.publishers[name]
        topic = self.prefix + "/" + name + "/output"
        while not pub.get_subscription_count() or not self.node.count_publishers(topic):
            self.check()
            rclpy.spin_once(self.node, timeout_sec=0.03)
            if time.monotonic() > deadline:
                raise TimeoutError("ALGORITHM_INIT_TIMEOUT: " + name)
        start = time.perf_counter()
        attempts = 0
        for attempt in range(3):
            self.check()
            attempts += 1
            self.expected[name] = stamp + attempt * 1000000
            self.received.pop(name, None)
            pub.publish(native_cloud(points, self.expected[name]))
            until = time.monotonic() + 5
            while name not in self.received and time.monotonic() < until:
                self.check()
                rclpy.spin_once(self.node, timeout_sec=0.01)
            if name in self.received:
                break
        if name not in self.received:
            raise TimeoutError("FRAME_TIMEOUT: " + name)
        result = self.received.pop(name)
        self.expected.pop(name, None)
        elapsed = (time.perf_counter() - start) * 1000
        if name == "objects":
            return (
                [
                    object_dict(
                        o.object, i, o.feature.cluster.width * o.feature.cluster.height
                    )
                    for i, o in enumerate(result.feature_objects)
                ],
                elapsed,
                attempts,
            )
        return decode_points(result), elapsed, attempts

    def check(self):
        self.control.check()
        if any(p.poll() is not None for p in self.processes):
            raise RuntimeError("ALGORITHM_EXITED: 预处理进程退出，请检查任务日志")

    def close(self):
        for proc in self.processes:
            if proc.poll() is None:
                proc.terminate()
        for proc in self.processes:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        for log in self.logs:
            log.close()
        self.node.destroy_node()


def execute(req, directory, control):
    import rclpy

    if req["kind"] != "PREPROCESS" or req["mode"] not in (
        "downsample",
        "ground",
        "pipeline",
    ):
        raise ValueError("INVALID_PREPROCESSING_TASK")
    verify_hashes(req["file_hashes"])
    outputs, statistics, hashes = {}, {}, dict(req["file_hashes"])
    rclpy.init()
    pipeline = None
    try:
        control.stage("初始化点云预处理算法", progress=0)
        pipeline = PreprocessingPipeline(req, directory, control)
        # Warm each stage once; all practice-frame timings exclude initialization.
        warm = crop(
            np.load(req["frames"][0]["path"], allow_pickle=False), req["course"]["roi"]
        )
        for i, stage in enumerate(pipeline.publishers):
            result, _, _ = pipeline.infer(stage, warm, 1000000000 + i * 10000000)
            if stage != "objects":
                warm = result
        for i, frame in enumerate(req["frames"]):
            control.stage(
                f"预处理 {i+1}/{len(req['frames'])} 帧",
                progress=i * 100 // len(req["frames"]),
            )
            raw = np.load(frame["path"], allow_pickle=False)
            region = crop(raw, req["course"]["roi"])
            if not len(region):
                raise ValueError("EMPTY_ROI: 课程区域没有有效点云")
            clouds, timing, attempts = {"roi": region}, {}, {}
            points, objects = region, []
            started = time.perf_counter()
            for si, stage in enumerate(pipeline.publishers):
                result, timing[stage], attempts[stage] = pipeline.infer(
                    stage, points, 2000000000 + i * 100000000 + si * 10000000
                )
                if stage == "objects":
                    objects = result
                else:
                    if stage == "nonground":
                        clouds["ground"] = ground_complement(points, result)
                    clouds[stage] = result
                    points = result
            stat = {
                "raw_points": len(raw),
                **{k + "_points": len(v) for k, v in clouds.items()},
                "output_points": len(points),
                "object_count": len(objects),
                "duration_ms": (time.perf_counter() - started) * 1000,
                "stage_ms": timing,
                "transport_attempts": attempts,
            }
            output = {
                "objects": objects,
                "point_count": len(points),
                "duration_ms": stat["duration_ms"],
            }
            for name, cloud in clouds.items():
                if (
                    shutil.disk_usage(directory).free
                    < cloud.nbytes + req["course"]["min_free_bytes"]
                ):
                    raise ValueError("DISK_SPACE_LOW: 保存预处理点云时磁盘空间不足")
                path = directory / f"{frame['id']}-{name}.npy"
                np.save(path, cloud, allow_pickle=False)
                hashes[str(path)] = sha256_file(path)
                output[name] = str(path)
            outputs[frame["id"]] = {"preprocessing": output}
            statistics[frame["id"]] = stat
        verify_hashes(req["file_hashes"])
        durations = [s["duration_ms"] for s in statistics.values()]
        out = {
            "algorithm": "preprocessing",
            "mode": req["mode"],
            "scope": req["scope"],
            "configuration_sha256": req["configuration_sha256"],
            "configuration": req["configuration"],
            "parameters": req["parameters"],
            "dataset_digest": req["dataset_digest"],
            "frame_ids": [f["id"] for f in req["frames"]],
            "frames": outputs,
            "frame_statistics": statistics,
            "coordinate_frame": "base_link",
            "runtime": pipeline.runtime,
            "metrics": {
                "preprocessing": {
                    "frame_count": len(statistics),
                    "latency_ms": {
                        "mean": float(np.mean(durations)),
                        "p95": float(np.percentile(durations, 95)),
                        "warmup_excluded": True,
                        "scope": "native stages, transport and ground partition; excludes disk writes",
                    },
                }
            },
        }
        path = directory / "preprocessing.json"
        write_json(path, out)
        hashes[str(path)] = sha256_file(path)
        return {**out, "file_hashes": hashes}
    finally:
        if pipeline:
            pipeline.close()
        rclpy.shutdown()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args = parser.parse_args()
    args.result = args.result.resolve()
    req = json.loads(args.request.read_text())
    control = Controls(args.result.parent)
    try:
        with native_resource(control):
            result = execute(req, args.result.parent, control)
        write_json(args.result, {"ok": True, "result": result})
    except Exception as error:
        traceback.print_exc()
        write_json(args.result, {"ok": False, "error": str(error)})
        raise SystemExit(1)


if __name__ == "__main__":
    main()
