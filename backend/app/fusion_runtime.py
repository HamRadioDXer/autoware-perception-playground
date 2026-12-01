"""Continuous offline inference: load once, process ALL frames in source order.

Each complete multimodal result is atomically published before the next frame.
Partial output is preview-only; scoring requires successful final validation.
"""
import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import signal
import time
import numpy as np
from .calibration_runtime import Controls, write_json, sha256_file, verify_hashes
from .fusion_geometry import box_transform, project_box, transform
from .fusion_source import create_source


def validate_vision_identity(identity):
    """Approved Orin profiles; each actual version remains in the frozen identity."""
    pair = (identity.get("torch", "").split("+")[0], identity.get("torchvision", "").split("+")[0])
    if (identity.get("ultralytics") != "8.4.146" or
            pair not in {("2.8.0", "0.23.0"), ("2.7.1", "0.22.1")} or
            identity.get("architecture") != "aarch64" or identity.get("cuda") != "12.6"):
        raise ValueError("YOLO 运行环境与 Orin 固定部署版本不一致")


def validate_reference_identity(identity, release):
    if not release:
        return
    frozen = release.get("runtime_identity")
    if not frozen:
        raise ValueError("Orin 参考缺少运行环境身份，请重新发布参考并领取新实验")
    # Tracker configuration contains the declared student parameters. Its
    # executable/library are already frozen by runtime_files; compare the
    # parameter-independent GPU/model/runtime identity here.
    for key in ("yolo", "centerpoint", "adapter_sha256", "source_manifest_sha256", "runtime_sha256"):
        if identity.get(key) != frozen.get(key):
            raise ValueError("运行环境与冻结参考不一致，请重新发布参考并领取新实验：" + key)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def display_resources(frame, points, root, limit):
    import cv2
    key = digest([frame["sha256"], frame["image_sha256"], limit, "display-v1"])
    directory = root/key
    directory.mkdir(parents=True, exist_ok=True)
    image_path, cloud_path = directory/"image.jpg", directory/"cloud.bin"
    if not image_path.exists():
        image = cv2.imread(frame["image_path"])
        if image is None or image.shape[:2] != (frame["height"], frame["width"]): raise ValueError("图像损坏或分辨率变化")
        ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if not ok: raise ValueError("显示图像编码失败")
        temp = directory/"image.partial"; temp.write_bytes(encoded.tobytes()); temp.replace(image_path)
    if not cloud_path.exists():
        visible = points[np.isfinite(points).all(axis=1)]
        if len(visible) > limit: visible = visible[np.linspace(0, len(visible)-1, limit, dtype=int)]
        temp = directory/"cloud.partial"; visible.astype("<f4").tofile(temp); temp.replace(cloud_path)
    return {"image": str(image_path), "cloud": str(cloud_path),
            "image_sha256": sha256_file(image_path), "cloud_sha256": sha256_file(cloud_path)}


def execute(req, directory, control):
    import rclpy
    from ament_index_python.packages import get_package_prefix
    from .fusion_native import JsonProcess, NativeTracker
    from .perception_runtime import NativePipeline, native_resource
    verify_hashes(req["file_hashes"])
    params = req["parameters"]
    root = Path(req["fusion_root"])
    output = directory/"frames"; output.mkdir(parents=True, exist_ok=True)
    model_path = Path(req["yolo_model"])
    verify_hashes({str(model_path): req["yolo_sha256"]})
    frames = req["frames"]
    if not frames: raise ValueError("空片段不能运行")
    source = create_source(req.get("source", "kitti_offline"), frames, control)
    stage_limit = {"detection": 0, "fusion": 1, "tracking": 2, "prediction": 3}[req.get("node", "prediction")]
    yolo = pipeline = tracker = adapter = None
    hashes, summaries = dict(req["file_hashes"]), []
    started = time.monotonic()
    rclpy.init()
    try:
        with native_resource(control):
            control.stage("加载驻留模型与原生节点", progress=1)
            adapter_exe = Path(get_package_prefix("teaching_fusion_adapter"))/"lib/teaching_fusion_adapter/fusion_adapter"
            adapter = JsonProcess([str(adapter_exe)], directory/"adapter.log", control)
            (root/"yolo-config").mkdir(parents=True,exist_ok=True)
            yolo = JsonProcess([req["vision_python"], "-u", "-m", "app.fusion_yolo", str(model_path)], directory/"yolo.log", control,
                env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]), "YOLO_CONFIG_DIR": str(root/"yolo-config")})
            yolo_identity = yolo.receive(timeout=180)
            validate_vision_identity(yolo_identity)
            cp_req = copy.deepcopy(req)
            cp_req["course"] = {"release": {"model_hashes": req["model_hashes"]}}
            pipeline = NativePipeline.create("centerpoint", {"confidence": params["detection"]["centerpoint_confidence"], "nms_iou": params["detection"]["centerpoint_nms"]}, cp_req, directory, control)
            if stage_limit >= 2: tracker = NativeTracker(params["tracking"], directory, control)
            identity = {"yolo": {**yolo_identity, "model_sha256": req["yolo_sha256"]}, "centerpoint": pipeline.runtime_identity,
                        "adapter_sha256": sha256_file(adapter_exe), "tracker": tracker.identity if tracker else None,
                        "source_manifest_sha256": req["source_manifest_sha256"], "runtime_sha256": sha256_file(Path(__file__))}
            validate_reference_identity(identity, req["course"].get("release"))
            write_json(directory/"identity.json", identity)
            for index, packet in enumerate(source):
                control.check()
                if shutil.disk_usage(root).free < 256*1024**2: raise OSError(28, "磁盘空间不足，任务停止；预览不可作为正式成绩")
                frame, points = packet.metadata, packet.points
                frame_started = time.monotonic()
                # Cache is keyed by exact input, model, runner and parameters. Never cache tracker state.
                cache_key = digest([frame["sha256"], frame["image_sha256"], params["detection"], identity["yolo"], identity["centerpoint"], identity["runtime_sha256"]])
                cache_path = root/"detections"/(cache_key+".json")
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache = None
                if cache_path.is_file():
                    cached = json.loads(cache_path.read_text())
                    if cached.get("sha256") == digest(cached.get("payload")): cache = cached["payload"]
                if cache is None:
                    image_result = yolo.call({"image": frame["image_path"], "confidence": params["detection"]["yolo_confidence"], "nms_iou": params["detection"]["yolo_nms"]})
                    boxes, cp_ms, _, _, attempts = pipeline.infer(points, frame["timestamp_ns"], warmup=index==0)
                    cache = {"detections": image_result["detections"], "boxes": boxes, "yolo_ms": image_result["inference_ms"], "centerpoint_ms": cp_ms, "transport_attempts": attempts}
                    write_json(cache_path, {"payload": cache, "sha256": digest(cache)})
                    cache_hit = False
                else: cache_hit = True
                detections = cache["detections"]
                boxes = [{**b, "roi": project_box(b, frame["calibration"], frame["width"], frame["height"])} for b in cache["boxes"]]
                fusion_start = time.monotonic()
                fusion = adapter.call({"operation": "fusion", "objects": boxes, "detections": detections, "parameters": params["fusion"]}) if stage_limit >= 1 else {"objects": boxes, "associations": []}
                fusion_ms = (time.monotonic()-fusion_start)*1000
                tracker_start = time.monotonic()
                tracks_world = tracker.infer(fusion["objects"], frame) if tracker else []
                tracking_ms = (time.monotonic()-tracker_start)*1000
                prediction_start = time.monotonic()
                if stage_limit >= 3:
                    tracks_world = adapter.call({"operation": "prediction", "tracks": tracks_world, "horizon": params["prediction"]["horizon"], "interval": params["prediction"]["interval"]})
                prediction_ms = (time.monotonic()-prediction_start)*1000
                lidar_from_world = np.linalg.inv(frame["world_from_lidar"])
                tracks = []
                for track in tracks_world:
                    display = box_transform(track, lidar_from_world)
                    display["world_center"] = track["center"]
                    display["roi"] = project_box(display, frame["calibration"], frame["width"], frame["height"])
                    display["history"] = [{**p, "position": transform([p["position"]], lidar_from_world)[0].tolist()} for p in track["history"]]
                    display["prediction"] = [{**p, "position": transform([p["position"]], lidar_from_world)[0].tolist()} for p in track.get("prediction", [])]
                    # Exact native association trace is carried through from the tracker.
                    tracks.append(display)
                resources = display_resources(frame, points, root/"display", req["course"].get("display_max_points", 50000))
                elapsed = time.monotonic()-started
                frame_result = {"frame_id": frame["id"], "index": index, "timestamp_ns": frame["timestamp_ns"], "relative_time_sec": frame["relative_time_sec"],
                    "width": frame["width"], "height": frame["height"], "point_count": len(points), "dataset_digest": req["dataset_digest"],
                    "parameter_digest": digest(params), "calibration_digest": digest(frame["calibration"]), "node": req.get("node", "prediction"),
                    "detections": detections, "boxes": boxes, "fused": fusion["objects"], "associations": fusion["associations"],
                    "tracks": tracks, "tracks_world": tracks_world, "resources": resources,
                    "timing": {"yolo_ms": cache["yolo_ms"], "centerpoint_ms": cache["centerpoint_ms"], "fusion_ms": fusion_ms, "tracking_ms": tracking_ms, "prediction_ms": prediction_ms,
                               "frame_ms": (time.monotonic()-frame_started)*1000, "source_hz": 10, "processing_hz": 1/max(.0001,time.monotonic()-frame_started), "average_hz": (index+1)/elapsed, "cache_hit": cache_hit}}
                path = output/(frame["id"]+".json")
                write_json(path, frame_result)
                hashes[str(path)] = sha256_file(path)
                hashes[resources["image"]] = resources["image_sha256"]
                hashes[resources["cloud"]] = resources["cloud_sha256"]
                summaries.append({"id": frame["id"], "path": str(path), "sha256": hashes[str(path)], "timestamp_ns": frame["timestamp_ns"], "index": index})
                # Only commit a frame index after JSON and both display assets are present.
                write_json(directory/"live.json", {"version": 1, "completed_frames": len(summaries), "total_frames": len(frames), "latest": summaries[-1], "frames": summaries,
                    "processing_hz": (index+1)/elapsed, "elapsed_sec": elapsed, "scorable": False})
                control.stage(f"逐帧运行 {index+1}/{len(frames)} · {len(tracks)} 个跟踪目标", progress=3+int(90*(index+1)/len(frames)))
            control.stage("完整片段已处理，核验输出与材料", progress=95)
            metrics = None
            if req["kind"] == "FUSION_ASSESS" or req.get("reference"):
                from .fusion_metrics import evaluate
                # Truth is accessed only AFTER all inference has completed.
                truth = json.loads(Path(req["truth_path"]).read_text())
                metrics = evaluate(frames, [json.loads(Path(s["path"]).read_text()) for s in summaries], truth)
            verify_hashes(hashes)
            hashes[str(directory/"identity.json")] = sha256_file(directory/"identity.json")
            return {"kind": req["kind"], "node": req.get("node", "prediction"), "frame_ids": [f["id"] for f in frames],
                    "parameters": params, "dataset_digest": req["dataset_digest"], "frames": summaries, "file_hashes": hashes,
                    "identity": identity, "metrics": metrics, "completed": True, "elapsed_sec": time.monotonic()-started}
    finally:
        source.close()
        for component in (tracker, pipeline, adapter, yolo):
            if component:
                try: component.close()
                except Exception: pass
        rclpy.shutdown()


def main():
    parser = argparse.ArgumentParser(); parser.add_argument("--request", type=Path, required=True); parser.add_argument("--result", type=Path, required=True)
    args = parser.parse_args(); directory = args.result.parent
    control = Controls(directory)
    def stop(*_): control.cancelled = True
    signal.signal(signal.SIGTERM, stop); signal.signal(signal.SIGINT, stop)
    try:
        result = execute(json.loads(args.request.read_text()), directory, control)
        write_json(args.result, {"ok": True, "result": result})
    except Exception as e:
        import traceback
        traceback.print_exc()
        write_json(args.result, {"ok": False, "error": str(e)})
        raise SystemExit(1)


if __name__ == "__main__": main()
