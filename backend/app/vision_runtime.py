"""EXP07 isolated image runtime. Receives server-owned snapshots, never student commands.

The web process does not import torch, Ultralytics or a camera SDK. All prediction
coordinates here are pixels in the canonical image; the service normalizes for UI.
"""
from __future__ import annotations

import argparse
import csv
import errno
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import shutil
import signal
import stat
import subprocess
import time
import traceback
import zipfile

from .calibration_runtime import Cancelled, Controls, pixel_hash, sha256_file, verify_hashes, write_json

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"}
KINDS = {"VISION_IMPORT", "VISION_TRAIN", "VISION_EVALUATE", "VISION_PREDICT", "VISION_LANE"}


def checked_file(value, hashes=None):
    path = Path(value)
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ValueError("INPUT_INVALID: 输入必须是平台托管的普通文件")
    if hashes is not None:
        expected = hashes.get(str(path))
        if not expected or sha256_file(path) != expected:
            raise ValueError("INPUT_CHANGED: 输入材料缺失或哈希发生变化: " + path.name)
    return path


def finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("METRIC_INVALID: 算法返回非有限数值")
    return number


def classes_list(value):
    if isinstance(value, dict):
        try:
            entries = {int(k): v for k, v in value.items()}
        except (ValueError, TypeError) as exc:
            raise ValueError("CLASSES_INVALID: 类别编号必须连续") from exc
        if set(entries) != set(range(len(entries))):
            raise ValueError("CLASSES_INVALID: 类别编号必须从 0 连续编号")
        value = [entries[i] for i in range(len(entries))]
    if not isinstance(value, list) or not 1 <= len(value) <= 100:
        raise ValueError("CLASSES_INVALID: 请设置 1–100 个类别")
    if any(not isinstance(n, str) or not n.strip() or len(n) > 100 for n in value):
        raise ValueError("CLASSES_INVALID: 类别名称为空或过长")
    result = [n.strip() for n in value]
    if len(set(result)) != len(result):
        raise ValueError("CLASSES_INVALID: 类别名称不能重复")
    return result


def decode_image(path):
    import cv2
    import numpy as np
    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or not image.size:
        raise ValueError("IMAGE_INVALID: 无法解码图像 " + Path(path).name)
    if image.shape[0] * image.shape[1] > 40_000_000:
        raise ValueError("IMAGE_TOO_LARGE: 单张图像不能超过 4000 万像素")
    return image


def difference_hash(image):
    import cv2
    small = cv2.resize(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (9, 8))
    return f"{int(''.join('1' if b else '0' for b in (small[:, 1:] > small[:, :-1]).flat), 2):016x}"


def safe_zip(path, target, control):
    """Extract regular data only, with size/count/path and compression limits."""
    total = 0
    members = []
    with zipfile.ZipFile(path) as archive:
        if len(archive.infolist()) > 10000:
            raise ValueError("ZIP_TOO_LARGE: 压缩包文件数超过 10000")
        for entry in archive.infolist():
            control.check()
            name = PurePosixPath(entry.filename)
            mode = entry.external_attr >> 16
            if (name.is_absolute() or ".." in name.parts or "\\" in entry.filename
                    or ":" in entry.filename or stat.S_ISLNK(mode)
                    or (stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR))):
                raise ValueError("ZIP_PATH_INVALID: 压缩包含非法路径或链接")
            if entry.is_dir():
                continue
            suffix = name.suffix.lower()
            if suffix not in IMAGE_EXTENSIONS | {".txt", ".yaml", ".yml"}:
                raise ValueError("ZIP_FORMAT_INVALID: YOLO 压缩包仅支持图片、标签和数据配置")
            total += entry.file_size
            if (entry.file_size > 100 * 1024 * 1024 or total > 2 * 1024**3
                    or entry.file_size > max(entry.compress_size, 1) * 1000):
                raise ValueError("ZIP_TOO_LARGE: 压缩包解压体积或压缩比超限")
            destination = target.joinpath(*name.parts)
            if destination.exists():
                raise ValueError("ZIP_DUPLICATE_PATH: 压缩包含重复文件路径")
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, destination.open("wb") as stream:
                shutil.copyfileobj(source, stream, length=1024 * 1024)
            members.append(destination)
    return members


def read_yolo_labels(path, width, height, count):
    annotations = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 5:
            raise ValueError("LABEL_INVALID: 首版仅支持 YOLO 矩形框标签")
        cls = int(parts[0])
        cx, cy, w, h = (finite(v) for v in parts[1:])
        if not (0 <= cls < count and w > 0 and h > 0
                and cx - w / 2 >= -1e-6 and cx + w / 2 <= 1 + 1e-6
                and cy - h / 2 >= -1e-6 and cy + h / 2 <= 1 + 1e-6):
            raise ValueError("LABEL_INVALID: 类别或标注框超出图像范围")
        annotations.append({"class_id": cls, "bbox_xyxy": [max(0., (cx-w/2)*width),
                            max(0., (cy-h/2)*height), min(width, (cx+w/2)*width), min(height, (cy+h/2)*height)]})
    return annotations


def import_data(req, directory, control):
    import cv2
    import yaml
    files = req.get("files", [])
    if not files:
        raise ValueError("INPUT_EMPTY: 请上传图片、视频或 YOLO 压缩包")
    limit = min(5000, max(1, int(req.get("max_frames", 500))))
    interval = finite(req.get("interval_sec", 1 / finite(req.get("sample_fps", 1))))
    start = finite(req.get("start_sec", 0))
    end = req.get("end_sec")
    end = finite(end) if end is not None else None
    if interval < .1 or start < 0 or (end is not None and end <= start):
        raise ValueError("VIDEO_RANGE_INVALID: 抽帧时间范围或间隔无效")
    frame_root = directory / "images"
    frame_root.mkdir(exist_ok=True)
    frames, sources, seen = [], [], {}
    duplicates = 0
    names = classes_list(req["classes"]) if req.get("classes") else []

    def save(image, source, *, index=0, timestamp=None, group=None, labels=None, split=None):
        nonlocal duplicates
        control.check()
        digest = pixel_hash(image)
        if digest in seen:
            duplicates += 1
            # Duplicates never silently retain contradictory annotations.
            if labels is not None and labels != seen[digest]["annotations"]:
                raise ValueError("DUPLICATE_LABEL_CONFLICT: 相同图像有不同标注")
            return
        if len(frames) >= limit:
            raise ValueError("FRAME_LIMIT: 图片/抽帧数量超过课程上限")
        fid = f"frame-{len(frames):06d}-{digest[:12]}"
        path = frame_root / f"{fid}.png"
        if not cv2.imwrite(str(path), image):
            raise OSError("图像保存失败，请检查磁盘空间")
        h, w = image.shape[:2]
        frame = {"id": fid, "path": str(path), "sha256": sha256_file(path),
                 "pixel_sha256": digest, "dhash": difference_hash(image), "width": w, "height": h,
                 "source_name": source["name"], "source_sha256": source["sha256"],
                 "source_path": source["path"], "group_id": group or digest,
                 "frame_index": index, "timestamp_ms": timestamp,
                 "annotations": labels or [], "annotation_status": "reviewed" if labels is not None else "unreviewed",
                 "split": split}
        seen[digest] = frame
        frames.append(frame)

    for file_index, entry in enumerate(files):
        control.stage("解析图像材料", progress=int(file_index / len(files) * 80))
        path = checked_file(entry["path"], req.get("input_hashes"))
        suffix = Path(entry.get("name") or path.name).suffix.lower()
        source = {"path": str(path), "name": entry.get("name") or path.name,
                  "sha256": sha256_file(path), "type": "video" if suffix in VIDEO_EXTENSIONS else "image"}
        sources.append(source)
        if suffix in IMAGE_EXTENSIONS:
            save(decode_image(path), source, group=entry.get("group_id"))
        elif suffix == ".zip":
            source["type"] = "yolo_zip"
            members = safe_zip(path, directory / f"archive-{file_index}", control)
            for metadata in (p for p in members if p.suffix.lower() in {".yaml", ".yml"}):
                spec = yaml.safe_load(metadata.read_text(encoding="utf-8-sig"))
                if not isinstance(spec, dict) or "names" not in spec:
                    raise ValueError("DATA_YAML_INVALID: YOLO 配置缺少 names 类别表")
                if "download" in spec:
                    raise ValueError("DATA_YAML_INVALID: 数据集不允许包含 download 指令")
                discovered = classes_list(spec["names"])
                if names and names != discovered:
                    raise ValueError("CLASSES_CONFLICT: 上传的类别表不一致")
                names = discovered
            if not names:
                raise ValueError("CLASSES_MISSING: YOLO 包需要 data.yaml 的 names 或已设置类别")
            image_members = sorted(p for p in members if p.suffix.lower() in IMAGE_EXTENSIONS)
            for image_index, image_path in enumerate(image_members):
                image = decode_image(image_path)
                parts = list(image_path.parts)
                label_path = image_path.with_suffix(".txt")
                if "images" in parts:
                    parts[parts.index("images")] = "labels"
                    label_path = Path(*parts).with_suffix(".txt")
                split = next((p for p in image_path.parts if p in {"train", "val", "test"}), None)
                labels = read_yolo_labels(label_path, image.shape[1], image.shape[0], len(names)) if label_path.is_file() else None
                save(image, {**source, "name": image_path.name}, labels=labels, split=split)
                if (image_index + 1) % 25 == 0 or image_index + 1 == len(image_members):
                    control.stage(f"核验图片与标注 {image_index + 1}/{len(image_members)}",
                                  progress=int(80 * (file_index + (image_index + 1) / len(image_members)) / len(files)))
        elif suffix in VIDEO_EXTENSIONS:
            capture = cv2.VideoCapture(str(path))
            try:
                if not capture.isOpened():
                    raise ValueError("VIDEO_INVALID: 视频无法解码")
                fps = finite(capture.get(cv2.CAP_PROP_FPS))
                if fps <= 0:
                    raise ValueError("VIDEO_FPS_INVALID: 无法读取视频时间基准")
                source.update(fps=fps, frame_count=int(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
                index, next_time = 0, start
                while True:
                    control.check()
                    ok, image = capture.read()
                    if not ok:
                        break
                    timestamp = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000
                    if not math.isfinite(timestamp) or (timestamp <= 0 and index > 0):
                        timestamp = index / fps
                    if end is not None and timestamp > end + 1e-7:
                        break
                    if timestamp + 1e-7 >= next_time:
                        save(image, source, index=index, timestamp=timestamp*1000,
                             group=f"{source['sha256']}:block-{int(timestamp // 5)}")
                        next_time = timestamp + interval
                    index += 1
            finally:
                capture.release()
        else:
            raise ValueError("INPUT_FORMAT_INVALID: 仅支持图片、常见视频与 YOLO ZIP")
    if not frames:
        raise ValueError("INPUT_EMPTY: 所选数据和时间范围没有可用图像")
    return {"frames": frames, "classes": names, "source_files": sources,
            "duplicate_count": duplicates, "frame_count": len(frames)}


def prepare_dataset(req, directory):
    import yaml
    classes = classes_list(req["classes"])
    frames = req.get("frames", [])
    if not frames:
        raise ValueError("DATASET_EMPTY: 数据集没有图像")
    root = directory / "dataset"
    splits = {key: [] for key in ("train", "val", "test")}
    seen = {}
    ids = set()
    for i, frame in enumerate(frames):
        split = frame.get("split")
        if split not in splits:
            continue
        path = checked_file(frame["path"])
        expected = frame.get("sha256") or req.get("input_hashes", {}).get(str(path))
        if not expected or sha256_file(path) != expected:
            raise ValueError("INPUT_CHANGED: 图像哈希发生变化")
        image = decode_image(path)
        digest = pixel_hash(image)
        if digest in seen:
            raise ValueError("SPLIT_LEAKAGE: 训练或评估包含重复图像")
        seen[digest] = split
        if frame["id"] in ids:
            raise ValueError("FRAME_ID_DUPLICATE: 图像编号重复")
        ids.add(frame["id"])
        h, w = image.shape[:2]
        annotations = frame.get("annotations")
        if annotations is None:
            raise ValueError("LABELS_MISSING: 未核对的图像不能参与训练和评估")
        labels = []
        for annotation in annotations:
            cls = annotation["class_id"]
            box = annotation.get("bbox_xyxy", [])
            if not isinstance(cls, int) or isinstance(cls, bool) or not 0 <= cls < len(classes) or len(box) != 4:
                raise ValueError("LABEL_INVALID: 类别或标注框格式不正确")
            x1, y1, x2, y2 = (finite(v) for v in box)
            if not (0 <= x1 < x2 <= w and 0 <= y1 < y2 <= h):
                raise ValueError("LABEL_INVALID: 标注框越界或面积为零")
            labels.append(f"{cls} {(x1+x2)/(2*w):.9f} {(y1+y2)/(2*h):.9f} {(x2-x1)/w:.9f} {(y2-y1)/h:.9f}")
        images_dir = root / "images" / split
        labels_dir = root / "labels" / split
        images_dir.mkdir(parents=True, exist_ok=True)
        labels_dir.mkdir(parents=True, exist_ok=True)
        stem = f"image-{i:06d}"
        target = images_dir / (stem + path.suffix.lower())
        shutil.copyfile(path, target)
        (labels_dir / (stem + ".txt")).write_text("\n".join(labels) + ("\n" if labels else ""))
        splits[split].append({**frame, "runtime_path": str(target), "width": w, "height": h})
    spec = {"path": str(root), "names": dict(enumerate(classes))}
    for split, items in splits.items():
        # Ultralytics requires train and val keys, even for test-only evaluation.
        (root / "images" / split).mkdir(parents=True, exist_ok=True)
        spec[split] = f"images/{split}"
    yaml_path = root / "data.yaml"
    yaml_path.write_text(yaml.safe_dump(spec, allow_unicode=True))
    return yaml_path, splits, classes


def model_runtime(req):
    import torch
    import ultralytics
    device = str(req.get("parameters", {}).get("device", "0"))
    if device != "cpu" and not torch.cuda.is_available():
        raise RuntimeError("CUDA_UNAVAILABLE: GPU 不可用，请检查运行环境或由教师选择 CPU")
    return {"algorithm": "Ultralytics YOLO", "ultralytics": ultralytics.__version__,
            "torch": torch.__version__, "device": device,
            "gpu": torch.cuda.get_device_name(0) if device != "cpu" else None}


def metrics_dict(metrics, classes):
    box = metrics.box
    result = {"precision": finite(box.mp), "recall": finite(box.mr),
              "map50": finite(box.map50), "map50_95": finite(box.map), "per_class": []}
    for i, cls in enumerate(box.ap_class_index):
        result["per_class"].append({"class_id": int(cls), "class_name": classes[int(cls)],
            "precision": finite(box.p[i]), "recall": finite(box.r[i]),
            "map50": finite(box.ap50[i]), "map50_95": finite(box.ap[i])})
    if getattr(metrics, "confusion_matrix", None) is not None:
        result["confusion_matrix"] = metrics.confusion_matrix.matrix.tolist()
    return result


def detection_record(prediction, frame):
    boxes = prediction.boxes.cpu() if prediction.boxes is not None else None
    detections = []
    if boxes is not None:
        for xyxy, confidence, cls in zip(boxes.xyxy.tolist(), boxes.conf.tolist(), boxes.cls.tolist()):
            detections.append({"class_id": int(cls), "class_name": prediction.names[int(cls)],
                               "confidence": finite(confidence), "bbox_xyxy": [finite(x) for x in xyxy]})
    h, w = prediction.orig_shape
    return {"id": frame["id"], "frame_id": frame["id"], "frame_index": frame.get("frame_index", 0),
            "timestamp_ms": frame.get("timestamp_ms"), "width": w, "height": h, "detections": detections,
            "speed_ms": {k: finite(v) for k, v in prediction.speed.items()}}


def predict_frames(model, frames, directory, control, parameters):
    import cv2
    output = directory / "predictions"
    output.mkdir(parents=True, exist_ok=True)
    records = []
    for index, frame in enumerate(frames):
        control.stage("生成逐图识别结果", progress=90 + int(8 * index / max(1, len(frames))))
        path = checked_file(frame["path"])
        if frame.get("sha256") and sha256_file(path) != frame["sha256"]:
            raise ValueError("INPUT_CHANGED: 推理图像材料已变化")
        prediction = model.predict(source=str(path), device=parameters.get("device", "0"),
            imgsz=int(parameters.get("imgsz", 640)), conf=float(parameters.get("conf", .25)),
            save=False, verbose=False)[0]
        record = detection_record(prediction, frame)
        overlay = output / f"image-{index:06d}.jpg"
        if not cv2.imwrite(str(overlay), prediction.plot()):
            raise OSError("结果图保存失败")
        record["overlay_path"] = str(overlay)
        records.append(record)
    return records


def train_or_evaluate(req, directory, control):
    from ultralytics import YOLO
    runtime = model_runtime(req)
    model_path = checked_file(req["model_path"])
    data, splits, classes = prepare_dataset(req, directory)
    params = dict(req.get("parameters", {}))
    device = runtime["device"]
    imgsz = int(params.get("imgsz", 640))
    batch = int(params.get("batch", 4))
    epochs = int(params.get("epochs", 30))
    seed = int(params.get("seed", 42))
    if not (320 <= imgsz <= 1280 and imgsz % 32 == 0 and 1 <= batch <= 8 and 1 <= epochs <= 100):
        raise ValueError("TRAIN_PARAMETERS_INVALID: 训练参数超出课堂范围")
    frozen = {key: req.get(key) for key in ("dataset_digest", "annotation_digest", "parameter_digest")}
    frozen.update(classes=classes, model_sha256=sha256_file(model_path),
                  parameters={"imgsz": imgsz, "batch": batch, "epochs": epochs, "seed": seed})
    identity = hashlib.sha256(json.dumps(frozen, sort_keys=True).encode()).hexdigest()
    checkpoint_metadata = directory / "checkpoint.json"
    write_json(checkpoint_metadata, {**frozen, "snapshot_digest": identity, "runtime": runtime})
    train = req["kind"] == "VISION_TRAIN"
    if train and (not splits["train"] or not splits["val"]):
        raise ValueError("SPLIT_MISSING: 训练需要独立的 train 与 val 集合")
    if train and not any(f.get("annotations") for f in splits["train"]):
        raise ValueError("TRAIN_NO_TRUTH: 训练集至少需要一个已核对的目标")
    evaluation_split = "val" if train else req.get("split", "test")
    if evaluation_split not in splits or not splits[evaluation_split]:
        raise ValueError("EVALUATION_EMPTY: 所选独立评估集合为空")
    if not any(f.get("annotations") for f in splits[evaluation_split]):
        raise ValueError("EVALUATION_NO_TRUTH: 评估集没有目标真值")
    model = YOLO(str(model_path), task="detect")
    if model.task != "detect":
        raise ValueError("MODEL_TASK_INVALID: 本实验训练只接受目标检测模型")
    training_directory = directory / "training"
    history = []
    last_path = None
    previous_history = []
    if train:
        resume_path = req.get("resume_checkpoint")
        if resume_path:
            resume = checked_file(resume_path, req.get("input_hashes"))
            metadata = checked_file(req["resume_metadata_path"], req.get("input_hashes"))
            previous = json.loads(metadata.read_text())
            if previous.get("snapshot_digest") != identity or previous.get("runtime", {}).get("ultralytics") != runtime["ultralytics"]:
                raise ValueError("RESUME_SNAPSHOT_CONFLICT: 只能续训相同数据、标签、参数和算法版本")
            model = YOLO(str(resume), task="detect")
            previous_history = previous.get("history", [])

        training_started = time.monotonic()
        live_history = list(previous_history)

        def epoch_end(trainer):
            completed = min(trainer.epoch + 1, trainer.epochs)
            values = {str(k): finite(v) for k, v in (trainer.metrics or {}).items()}
            if trainer.tloss is not None:
                values.update({str(k): finite(v) for k, v in trainer.label_loss_items(trainer.tloss, prefix="train").items()})
            point = {"epoch": completed, **values}
            if live_history and live_history[-1]["epoch"] == completed:
                live_history[-1] = point
            else:
                live_history.append(point)
            elapsed = time.monotonic() - training_started
            done = max(1, completed - getattr(trainer, "start_epoch", 0))
            write_json(checkpoint_metadata, {**frozen, "snapshot_digest": identity, "runtime": runtime,
                       "epoch": completed, "epochs": trainer.epochs, "history": live_history})
            control.stage(f"训练 {completed}/{trainer.epochs} 轮", progress=5 + int(75 * completed / trainer.epochs),
                epoch=completed, epochs=trainer.epochs, elapsed_sec=elapsed,
                eta_sec=max(0, trainer.epochs-completed)*elapsed/done, history=live_history)

        model.add_callback("on_fit_epoch_end", epoch_end)
        model.add_callback("on_train_batch_end", lambda trainer: control.check())
        control.stage("加载预训练模型并开始训练", progress=3)
        model.train(data=str(data), epochs=epochs, imgsz=imgsz, batch=batch, seed=seed,
                    device=device, workers=2, cache=False, deterministic=True, plots=True,
                    project=str(directory), name="training", save_dir=str(directory / "training"), exist_ok=False, verbose=False,
                    resume=bool(resume_path), save=True, patience=int(params.get("patience", 10)))
        best = Path(model.trainer.best)
        last = Path(model.trainer.last)
        if not best.is_file():
            raise RuntimeError("CHECKPOINT_MISSING: 训练结束但未生成有效 best.pt")
        # Resume may continue in the old output directory; freeze its checkpoints here.
        training_directory = Path(model.trainer.save_dir)
        if not best.is_relative_to(directory):
            destination = directory / "checkpoints"
            destination.mkdir()
            shutil.copyfile(best, destination / "best.pt")
            if last.is_file():
                shutil.copyfile(last, destination / "last.pt")
            best, last = destination / "best.pt", destination / "last.pt"
        model_path = best
        last_path = str(last) if last.is_file() else None
        history_path = training_directory / "results.csv"
        if history_path.is_file():
            with history_path.open() as stream:
                history = [{k.strip(): finite(v) for k, v in row.items()} for row in csv.DictReader(stream)]
        if previous_history:
            history = list({int(row["epoch"]): row for row in previous_history + history}.values())
        model = YOLO(str(best), task="detect")
    if list(model.names.values()) != classes:
        raise ValueError("MODEL_CLASSES_MISMATCH: 模型类别与评估类别表不一致")
    control.stage("在固定集合上评估模型", progress=83)
    model.add_callback("on_val_batch_end", lambda validator: control.check())
    evaluated = model.val(data=str(data), split=evaluation_split, imgsz=imgsz, batch=batch,
        device=device, workers=2, plots=True, save_json=True, project=str(directory), name="evaluation", verbose=False)
    records = predict_frames(model, splits[evaluation_split], directory, control, params)
    return {"model_path": str(model_path), "last_checkpoint_path": last_path,
            "checkpoint_metadata_path": str(checkpoint_metadata), "checkpoint_digest": identity,
            "class_names": classes, "metrics": metrics_dict(evaluated, classes), "history": history,
            "frames": records, "evaluation_split": evaluation_split,
            "split_counts": {k: len(v) for k, v in splits.items()}, "runtime": runtime,
            "trained_model_sha256": sha256_file(model_path) if train else None}


def video_metadata(path):
    import cv2
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise ValueError("VIDEO_INVALID: 视频无法解码")
        fps = finite(capture.get(cv2.CAP_PROP_FPS))
        if fps <= 0:
            raise ValueError("VIDEO_FPS_INVALID: 视频帧率无效")
        return {"fps": fps, "width": int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
                "height": int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)), "frame_count": int(capture.get(cv2.CAP_PROP_FRAME_COUNT))}
    finally:
        capture.release()


def run_child(arguments, control, cwd=None):
    # Child deliberately stays in the runtime process group, cancelled by the worker.
    with subprocess.Popen(arguments, cwd=cwd) as proc:
        try:
            while proc.poll() is None:
                control.check()
                time.sleep(.2)
            if proc.returncode:
                raise RuntimeError(f"ALGORITHM_FAILED: 算法子进程退出 {proc.returncode}")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()


def browser_video(source, destination, control):
    executable = shutil.which("ffmpeg")
    if not executable:
        raise RuntimeError("FFMPEG_MISSING: 缺少浏览器视频编码工具")
    run_child([executable, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source),
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(destination)], control)
    if not destination.is_file() or destination.stat().st_size < 100:
        raise RuntimeError("VIDEO_ENCODE_FAILED: 未生成可播放视频")


def predict(req, directory, control):
    import cv2
    from ultralytics import YOLO
    runtime = model_runtime(req)
    model_path = checked_file(req["model_path"])
    model = YOLO(str(model_path), task="detect")
    params = req.get("parameters", {})
    if not req.get("video_path"):
        frames = req.get("frames", [])
        if not frames:
            raise ValueError("INPUT_EMPTY: 没有推理图像")
        return {"frames": predict_frames(model, frames, directory, control, params),
                "class_names": list(model.names.values()), "runtime": runtime}
    path = checked_file(req["video_path"], req.get("input_hashes"))
    metadata = video_metadata(path)
    capture = cv2.VideoCapture(str(path))
    raw = directory / "overlay-raw.mp4"
    writer = cv2.VideoWriter(str(raw), cv2.VideoWriter_fourcc(*"mp4v"), metadata["fps"], (metadata["width"], metadata["height"]))
    records = []
    try:
        if not writer.isOpened():
            raise RuntimeError("VIDEO_ENCODE_FAILED: 无法创建视频")
        limit = min(int(req.get("max_frames", 3000)), 10000)
        for index in range(limit):
            control.stage("逐帧目标检测", progress=int(85 * index / max(1, min(limit, metadata["frame_count"]))))
            ok, image = capture.read()
            if not ok:
                break
            prediction = model.predict(source=image, imgsz=int(params.get("imgsz", 640)),
                conf=float(params.get("conf", .25)), device=runtime["device"], save=False, verbose=False)[0]
            timestamp = capture.get(cv2.CAP_PROP_POS_MSEC)
            if not math.isfinite(timestamp) or (timestamp <= 0 and index):
                timestamp = index / metadata["fps"] * 1000
            record = detection_record(prediction, {"id": f"video-frame-{index:06d}", "frame_index": index, "timestamp_ms": timestamp})
            writer.write(prediction.plot())
            records.append(record)
    finally:
        capture.release()
        writer.release()
    if not records:
        raise ValueError("INPUT_EMPTY: 视频没有可解码帧")
    output = directory / "prediction.mp4"
    browser_video(raw, output, control)
    raw.unlink()
    return {"frames": records, "video_path": str(output), "video": metadata,
            "source_video_path": str(path), "source_video_sha256": sha256_file(path),
            "processed_frame_count": len(records), "source_frame_count": metadata["frame_count"],
            "truncated": metadata["frame_count"] > len(records),
            "class_names": list(model.names.values()), "runtime": runtime}


def lane(req, directory, control):
    import cv2
    root = Path(req.get("ufld_root", "/home/wk/wk/ufld_v2"))
    binary = checked_file(root / "native_build" / "ufldv2_demo")
    engine = checked_file(root / "models" / "culane_res18_fp16_optimized.engine")
    source_frames = req.get("frames", [])
    source = req.get("video_path")
    synthetic_video = False
    if not source:
        if not source_frames:
            raise ValueError("INPUT_EMPTY: 没有车道线输入")
        if len(source_frames) > 1:
            groups = {}
            for frame in source_frames:
                control.check()
                image = decode_image(checked_file(frame["path"]))
                groups.setdefault(image.shape[:2], []).append(frame)
            if len(groups) > 1:
                # Preserve native geometry: group sizes instead of stretching or
                # padding unlike photographs into an artificial common camera.
                groups_results = []
                for i, frames in enumerate(groups.values()):
                    group_dir = directory / f"lane-batch-{i:03d}"
                    group_dir.mkdir()
                    groups_results.append(lane({**req, "frames": frames}, group_dir, control))
                by_id = {f["id"]: f for result in groups_results for f in result["frames"]}
                records = [by_id[f["id"]] for f in source_frames]
                return {"frames": records, "runtime": groups_results[0]["runtime"],
                    "metrics": {"processed_frames": len(records), "frames_with_lanes": sum(bool(f["lanes"]) for f in records),
                        "mean_inference_ms": sum(f["inference_ms"] for f in records)/len(records)}}
        if len(source_frames) == 1:
            source = str(checked_file(source_frames[0]["path"]))
        else:
            # Native executable loads once; a lossless FFV1 container preserves pixels.
            source = str(directory / "lane-input.avi")
            first = decode_image(checked_file(source_frames[0]["path"]))
            size = (first.shape[1], first.shape[0])
            writer = cv2.VideoWriter(source, cv2.VideoWriter_fourcc(*"FFV1"), 1, size)
            try:
                if not writer.isOpened():
                    raise RuntimeError("VIDEO_ENCODE_FAILED: 无法创建批量车道线输入")
                for frame in source_frames:
                    control.check()
                    image = decode_image(checked_file(frame["path"]))
                    if (image.shape[1], image.shape[0]) != size:
                        raise ValueError("IMAGE_SIZE_MISMATCH: 车道线批次要求图像分辨率一致")
                    writer.write(image)
            finally:
                writer.release()
            synthetic_video = True
    else:
        checked_file(source, req.get("input_hashes"))
    is_image = Path(source).suffix.lower() in IMAGE_EXTENSIONS
    output = directory / ("lane-overlay.jpg" if is_image else "lane-raw.mp4")
    result_path = directory / "lane-native.json"
    control.stage("加载 UFLDv2 并识别车道线", progress=5)
    run_child([str(binary), "--engine", str(engine), "--input", source, "--output", str(output),
        "--json", str(result_path), "--max-frames", str(min(int(req.get("max_frames", 3000)), 10000)), "--warmup-frames", "0"], control, cwd=str(root))
    native = json.loads(result_path.read_text())
    if not native.get("frames"):
        raise ValueError("INPUT_EMPTY: 车道线算法没有处理任何帧")
    metadata = None if is_image else video_metadata(source)
    image = decode_image(source) if is_image else None
    records = []
    for i, frame in enumerate(native["frames"]):
        original = source_frames[i] if source_frames else {}
        records.append({"id": original.get("id", f"video-frame-{i:06d}"),
            "frame_id": original.get("id", f"video-frame-{i:06d}"), "frame_index": original.get("frame_index", i),
            "timestamp_ms": original.get("timestamp_ms", i/metadata["fps"]*1000 if metadata else None),
            "width": image.shape[1] if is_image else metadata["width"],
            "height": image.shape[0] if is_image else metadata["height"],
            "lanes": [{"id": lane["id"], "points": [{"x": finite(x), "y": finite(y)} for x, y in lane["points"]]} for lane in frame["lanes"]],
            "inference_ms": finite(frame["inference_ms"]), "end_to_end_ms": finite(frame["end_to_end_ms"])})
    result = {"frames": records, "runtime": {"algorithm": "UFLDv2 CULane ResNet18 FP16",
        "engine_sha256": sha256_file(engine), "binary_sha256": sha256_file(binary),
        "timing_scope": "已解码图像到车道点，不含解码、编码、网络与显示"},
        "metrics": {"processed_frames": len(records), "frames_with_lanes": sum(bool(f["lanes"]) for f in records),
                    "mean_inference_ms": sum(f["inference_ms"] for f in records)/len(records)}}
    if is_image:
        records[0]["overlay_path"] = str(output)
    else:
        video = directory / "lanes.mp4"
        browser_video(output, video, control)
        output.unlink()
        result.update(video_path=str(video), video=metadata)
        if not synthetic_video:
            result.update(source_video_path=source, source_video_sha256=sha256_file(Path(source)),
                processed_frame_count=len(records), source_frame_count=metadata["frame_count"],
                truncated=metadata["frame_count"] > len(records))
    if synthetic_video:
        Path(source).unlink()
    return result


def execute(req, directory, control):
    kind = req.get("kind")
    if kind not in KINDS:
        raise ValueError("JOB_KIND_INVALID: 未知视觉任务")
    directory.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(directory).free < 256 * 1024**2:
        raise OSError(errno.ENOSPC, "视觉任务需要至少 256 MiB 可用磁盘空间")
    control.stage("核验输入材料", progress=0)
    if not req.get("input_hashes"):
        raise ValueError("INPUT_HASHES_MISSING: 缺少输入材料哈希")
    verify_hashes(req["input_hashes"])
    model_hash = sha256_file(checked_file(req["model_path"])) if req.get("model_path") else None
    if req.get("model_sha256") and req["model_sha256"] != model_hash:
        raise ValueError("MODEL_CHANGED: 模型文件哈希已变化")
    before = time.monotonic()
    if kind == "VISION_IMPORT":
        result = import_data(req, directory, control)
    else:
        lock_path = Path("/tmp") / f"autonomous-teaching-exp06-native-{os.getuid()}.lock"
        with lock_path.open("a+") as lock:
            while True:
                control.check()
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    control.stage("等待本机感知计算资源", progress=0)
                    time.sleep(.25)
            if kind in {"VISION_TRAIN", "VISION_EVALUATE"}:
                result = train_or_evaluate(req, directory, control)
            elif kind == "VISION_PREDICT":
                result = predict(req, directory, control)
            else:
                result = lane(req, directory, control)
    control.check()
    verify_hashes(req["input_hashes"])
    if model_hash and sha256_file(Path(req["model_path"])) != model_hash:
        raise ValueError("MODEL_CHANGED: 运行期间模型材料发生变化")
    result.update(kind=kind, duration_sec=time.monotonic()-before)
    if model_hash:
        result["model_sha256"] = model_hash
    for key in ("request_digest", "dataset_digest", "annotation_digest", "parameter_digest", "configuration_sha256"):
        if key in req:
            result[key] = req[key]
    write_json(directory / "vision.json", result)
    artifacts = {str(p.relative_to(directory)): str(p) for p in directory.rglob("*")
        if p.is_file() and p.name not in {"request.json", "result.json", "stage.json", "process.json", "runtime.log"}
        and not str(p.relative_to(directory)).startswith(("dataset/", "archive-"))}
    result["artifacts"] = artifacts
    result["result_path"] = str(directory / "vision.json")
    result["file_hashes"] = {path: sha256_file(Path(path)) for path in artifacts.values()}
    control.stage("处理完成", progress=100)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True)
    parser.add_argument("--result", required=True)
    args = parser.parse_args()
    target = Path(args.result)
    control = Controls(target.parent)
    signal.signal(signal.SIGTERM, lambda *_: setattr(control, "cancelled", True))
    signal.signal(signal.SIGINT, lambda *_: setattr(control, "cancelled", True))
    try:
        req = json.loads(Path(args.request).read_text())
        result = execute(req, target.parent, control)
        write_json(target, {"ok": True, "result": result})
        return 0
    except Exception as exc:
        traceback.print_exc()
        error = str(exc)
        if "out of memory" in error.lower():
            error = "CUDA_OUT_OF_MEMORY: GPU 显存不足，请减小批次或等待其他任务结束"
        elif isinstance(exc, OSError) and exc.errno == 28:
            error = "DISK_FULL: 磁盘空间不足，任务未完成"
        write_json(target, {"ok": False, "error": error, "cancelled": isinstance(exc, Cancelled)})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
