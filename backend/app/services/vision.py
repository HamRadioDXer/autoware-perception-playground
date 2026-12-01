"""EXP07 data ownership, annotation versions and server-derived evidence."""
from __future__ import annotations
import copy
import json
import math
import random
import re
import shutil
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import select
from sqlalchemy.orm import object_session
from ..models import ExperimentSession, PerceptionDataset, PerceptionJob, PerceptionRun, StudentAnswer, VisionImage, VisionDatasetVersion, VisionModel, VisionReview, utcnow
from ..errors import ConflictError, DomainValidationError, NotFoundError
from .calibration import file_hash, frozen_course, public_course, latest_evidence, lock_session, safe_path
from .common import audit, sha256_json
from .evidence import EvidenceService
from .perception import job_out, ACTIVE

OFFICIAL_SHA256 = "9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef"
KINDS = {"train": "VISION_TRAIN", "evaluate": "VISION_EVALUATE", "predict": "VISION_PREDICT", "assist": "VISION_PREDICT", "lane": "VISION_LANE"}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
VIDEO_SUFFIXES = {".mp4", ".avi", ".mov", ".mkv", ".webm"}


def image_out(i):
    return {"id": i.id, "dataset_id": i.dataset_id, "name": i.name, "width": i.width, "height": i.height,
            "revision": i.revision, "status": i.status, "boxes": i.boxes_json, "excluded": i.excluded,
            "timestamp_ms": i.source_json.get("timestamp_ms"), "source_name": i.source_json.get("source_name", i.name), "split": i.split}


def model_out(m):
    return {"id": m.id, "name": m.name, "classes": m.classes_json, "version_id": m.version_id,
            "training_run_id": m.training_run_id, "created_at": m.created_at, "sha256": m.sha256}


def version_out(v):
    return {"id": v.id, "dataset_id": v.dataset_id, "revision": v.revision, "sha256": v.sha256,
            "classes": v.snapshot_json["classes"], "counts": v.snapshot_json["counts"],
            "image_count": len(v.snapshot_json["frames"]), "created_at": v.created_at}


def split_images(images, course):
    """Stable grouped split: identical/near images and video blocks never straddle sets."""
    parent = {i.id: i.id for i in images}
    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    def merge(a, b):
        parent[root(b)] = root(a)
    by_hash, by_group = {}, {}
    for i in images:
        if i.pixel_sha256 in by_hash:
            merge(i.id, by_hash[i.pixel_sha256])
        by_hash[i.pixel_sha256] = i.id
        group = i.source_json.get("group_id")
        if group:
            if group in by_group:
                merge(i.id, by_group[group])
            by_group[group] = i.id
    for n, a in enumerate(images):
        ah = a.source_json.get("dhash") or a.source_json.get("phash")
        if not ah:
            continue
        for b in images[n + 1:]:
            bh = b.source_json.get("dhash") or b.source_json.get("phash")
            if bh and (int(ah, 16) ^ int(bh, 16)).bit_count() <= 2:
                merge(a.id, b.id)
    groups = defaultdict(list)
    for i in images:
        groups[root(i.id)].append(i)
    gs = list(groups.values())
    if len(gs) < 3:
        raise DomainValidationError("INSUFFICIENT_GROUPS", "至少需要三个独立内容组；重复或相邻图像不能拆到不同集合")
    classes = {b["class_id"] for i in images for b in i.boxes_json}
    minimum = {"train": course.get("minimum_class_train_images", 5), "val": course.get("minimum_class_validation_images", 2), "test": course.get("minimum_class_test_images", 2)}
    fractions = {"train": course["split"]["train"], "val": course["split"]["validation"], "test": course["split"]["test"]}
    # Freeze assignments across later versions. Exposed test pictures cannot quietly become training pictures.
    fixed = {}
    for group in gs:
        known = {i.split for i in group if i.split}
        if len(known) > 1:
            raise DomainValidationError("SPLIT_LEAKAGE", "发现跨集合的重复内容，请创建独立新数据集并重新检查来源")
        if known:
            fixed[group[0].id] = known.pop()
    rng = random.Random(course["split"].get("seed", 42))
    best, best_cost = None, float("inf")
    for attempt in range(1600):
        order = list(gs)
        rng.shuffle(order)
        assigned, counts = {}, Counter()
        per_class = {k: Counter() for k in fractions}
        for group in order:
            key = group[0].id
            if key in fixed:
                part = fixed[key]
            else:
                # Weighted sampling plus many seeded candidates handles multi-label and group constraints.
                part = rng.choices(list(fractions), weights=list(fractions.values()))[0]
            for i in group:
                assigned[i.id] = part
                counts[part] += 1
                per_class[part].update({b["class_id"] for b in i.boxes_json})
        deficits = sum(max(0, minimum[p] - per_class[p][c]) for p in fractions for c in classes)
        deficits += sum(max(0, 1 - counts[p]) for p in fractions)
        cost = deficits * 10000 + sum(abs(counts[p] - len(images) * fractions[p]) for p in fractions)
        if cost < best_cost:
            best, best_cost = assigned, cost
        if cost <= 1.1:
            break
    if best_cost >= 10000:
        raise DomainValidationError("SPLIT_CLASS_SHORTAGE", "独立分组后每类需要训练至少5张、验证2张、测试2张；请补充不同场景，避免连续重复帧", {"minimum_per_class": minimum})
    return best


class VisionService:
    def __init__(self, settings):
        self.settings = settings
        self.root = (settings.data_root / "perception").resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def session(self, db, sid, user, edit=False):
        from .experiment import ExperimentService
        if edit:
            lock_session(db, sid)
        s = ExperimentService.get(db, sid, user)
        if s.experiment_code != "EXP07":
            raise NotFoundError("该接口仅用于 EXP07")
        if edit:
            ExperimentService._ensure_editable(s)
        return s

    def dataset(self, db, s, did):
        d = db.get(PerceptionDataset, did)
        if not d or d.session_id != s.id or d.manifest_json.get("family") != "vision":
            raise NotFoundError("视觉数据集不存在")
        return d

    def image(self, db, s, iid):
        i = db.get(VisionImage, iid)
        if not i:
            raise NotFoundError("图片不存在")
        self.dataset(db, s, i.dataset_id)
        return i

    def version(self, db, s, vid, current=False):
        v = db.get(VisionDatasetVersion, vid)
        if not v:
            raise NotFoundError("数据版本不存在")
        ds = self.dataset(db, s, v.dataset_id)
        if current and v.revision != ds.manifest_json["revision"]:
            raise ConflictError("VISION_VERSION_STALE", "标注或数据已经变化，请冻结新版本并重新训练、测试")
        return v

    def job(self, db, s, jid):
        j = db.get(PerceptionJob, jid)
        if not j or j.session_id != s.id or not j.kind.startswith("VISION_"):
            raise NotFoundError("任务不存在")
        return j

    def run_record(self, db, s, rid):
        r = db.get(PerceptionRun, rid)
        if not r or r.session_id != s.id or not r.kind.startswith("VISION_"):
            raise NotFoundError("运行不存在")
        return r

    def model(self, db, s, mid):
        m = db.get(VisionModel, mid)
        if not m or m.session_id != s.id:
            raise NotFoundError("模型不存在")
        return m

    def images(self, db, ds):
        return list(db.scalars(select(VisionImage).where(VisionImage.dataset_id == ds.id).order_by(VisionImage.created_at, VisionImage.id)))

    def datasets(self, db, s):
        return list(db.scalars(select(PerceptionDataset).where(PerceptionDataset.session_id == s.id).order_by(PerceptionDataset.created_at.desc())))

    def check_revision(self, ds, revision):
        if revision != ds.manifest_json["revision"]:
            raise ConflictError("VISION_REVISION_CONFLICT", "数据已在另一页面更新，请重新载入；本地草稿尚未覆盖", {"revision": ds.manifest_json["revision"]})

    def hashes(self, hashes):
        if not hashes:
            raise DomainValidationError("MATERIAL_MISSING", "材料哈希清单缺失")
        for path, digest in hashes.items():
            p = safe_path(self.root, path)
            if not p.is_file() or file_hash(p) != digest:
                raise DomainValidationError("MATERIAL_CHANGED", "材料哈希不一致，请重新导入或运行")

    def touch(self, db, s, ds, action, user=None):
        ds.manifest_json = {**ds.manifest_json, "revision": ds.manifest_json["revision"] + 1}
        s.revision += 1
        s.status = "RUNNING"
        s.start_time = s.start_time or utcnow()
        for step in s.steps:
            if step.step_code != "lane":
                step.status, step.completed_at, step.evidence_id = "PENDING", None, None
        audit(db, action=action, session_id=s.id, user_id=user.id if user else None, detail={"dataset_id": ds.id, "revision": ds.manifest_json["revision"]})

    def dataset_out(self, db, ds):
        imgs = self.images(db, ds)
        value = {"id": ds.id, "name": ds.name, "status": ds.status, "source": ds.source, "revision": ds.manifest_json["revision"],
                "classes": ds.manifest_json.get("classes", []), "image_count": sum(not i.excluded for i in imgs),
                "reviewed_count": sum(not i.excluded and i.status != "unlabelled" for i in imgs), "error": ds.error,
                "source_files": [{k: f[k] for k in ("id", "name", "kind") if k in f} for f in ds.manifest_json.get("files", [])]}
        if ds.source == "gtsdb_course" and ds.manifest_json.get("course_dataset"):
            from ..vision_presets import public_preset
            value["course_dataset"] = public_preset(ds.manifest_json["course_dataset"])
        return value

    def create_dataset(self, db, s, value, user, source="upload"):
        ds = PerceptionDataset(id=uuid.uuid4().hex, session_id=s.id, name=value["name"].strip(), source=source, status="UPLOADING",
                               manifest_json={"family": "vision", "revision": 1, "classes": [], "files": []})
        db.add(ds)
        db.flush()
        audit(db, action="EXP07_CREATE_DATASET", user_id=user.id, session_id=s.id, detail={"dataset_id": ds.id})
        db.commit()
        return ds

    def add_file(self, db, s, ds, path, name, digest, size, revision, user):
        self.check_revision(ds, revision)
        if ds.status not in ("UPLOADING", "READY", "FAILED", "INTERRUPTED"):
            raise ConflictError("DATASET_ALREADY_IMPORTED", "导入进行中，等待完成后可追加新图片")
        files = ds.manifest_json["files"]
        ds.manifest_json = {**ds.manifest_json, "files": [*files, {"id": uuid.uuid4().hex, "path": str(path), "name": name,
                            "sha256": digest, "size": size, "kind": "video" if Path(name).suffix.lower() in VIDEO_SUFFIXES else "archive" if name.lower().endswith(".zip") else "image"}]}
        self.touch(db, s, ds, "EXP07_UPLOAD", user)
        ds.status = "UPLOADING"
        db.commit()
        return self.dataset_out(db, ds)

    def classes(self, db, s, ds, value, user):
        self.check_revision(ds, value["revision"])
        cls = value["classes"]
        if [c["id"] for c in cls] != list(range(len(cls))) or len({c["name"].strip().casefold() for c in cls}) != len(cls) or any(not c["name"].strip() for c in cls):
            raise DomainValidationError("INVALID_CLASSES", "类别编号必须连续从0开始，名称不能为空或重复")
        if any(b["class_id"] >= len(cls) for i in self.images(db, ds) for b in i.boxes_json):
            raise DomainValidationError("CLASS_IN_USE", "被标注使用的类别不能直接删除，请先修正对应标注")
        if ds.status == "IMPORTING":
            raise ConflictError("IMPORT_RUNNING", "数据导入时不能修改类别")
        ds.manifest_json = {**ds.manifest_json, "classes": [{"id": c["id"], "name": c["name"].strip()} for c in cls]}
        self.touch(db, s, ds, "EXP07_CLASSES", user)
        db.commit()
        return self.dataset_out(db, ds)

    def annotate(self, db, s, image, value, user):
        if image.revision != value["revision"]:
            raise ConflictError("ANNOTATION_CONFLICT", "这张图的标注已更新，请重新载入；没有覆盖服务器标注", {"revision": image.revision})
        ds = self.dataset(db, s, image.dataset_id)
        if any(b["class_id"] >= len(ds.manifest_json["classes"]) for b in value["boxes"]):
            raise DomainValidationError("UNKNOWN_CLASS", "目标框使用了不存在的类别")
        image.boxes_json = value["boxes"]
        image.status = value["status"]
        image.revision += 1
        self.touch(db, s, ds, "EXP07_ANNOTATE", user)
        db.commit()
        return image_out(image)

    def exclude(self, db, s, image, value, user):
        if image.revision != value["revision"]:
            raise ConflictError("ANNOTATION_CONFLICT", "图片状态已更新，请重新载入")
        image.excluded = value["excluded"]
        image.revision += 1
        ds = self.dataset(db, s, image.dataset_id)
        self.touch(db, s, ds, "EXP07_EXCLUDE_IMAGE", user)
        db.commit()
        return image_out(image)

    def frame(self, i):
        return {"id": i.id, "path": i.path, "sha256": i.sha256, "pixel_sha256": i.pixel_sha256, "width": i.width, "height": i.height,
                "annotations": [{"class_id": b["class_id"], "bbox_xyxy": [b["x1"]*i.width, b["y1"]*i.height, b["x2"]*i.width, b["y2"]*i.height]} for b in i.boxes_json],
                "annotation_status": "reviewed" if i.status != "unlabelled" else "unreviewed", **i.source_json}

    def freeze(self, db, s, ds, revision, user):
        self.check_revision(ds, revision)
        old = db.scalar(select(VisionDatasetVersion).where(VisionDatasetVersion.dataset_id == ds.id, VisionDatasetVersion.revision == revision))
        if old:
            return old
        course = frozen_course(db, s, self.settings)
        if ds.status != "READY" or not ds.manifest_json["classes"]:
            raise DomainValidationError("DATASET_NOT_READY", "先完成导入并创建类别")
        images = [i for i in self.images(db, ds) if not i.excluded]
        if any(i.status == "unlabelled" for i in images):
            raise DomainValidationError("UNREVIEWED_IMAGES", "所有图片都需要确认标注，或明确确认为无目标")
        unique = {}
        for i in images:
            if i.pixel_sha256 in unique:
                if unique[i.pixel_sha256].boxes_json != i.boxes_json:
                    raise DomainValidationError("DUPLICATE_LABEL_CONFLICT", "相同图片出现不同标注，请保留一份并核对")
            else:
                unique[i.pixel_sha256] = i
        images = list(unique.values())
        if len(images) < course["minimum_images"]:
            raise DomainValidationError("INSUFFICIENT_IMAGES", f"正式训练需要至少 {course['minimum_images']} 张内容不重复的已确认图片")
        represented = {b["class_id"] for i in images for b in i.boxes_json}
        if represented != {c["id"] for c in ds.manifest_json["classes"]}:
            raise DomainValidationError("EMPTY_CLASS", "每个类别都必须有人工确认的目标，不能用全空标注训练")
        self.hashes({i.path: i.sha256 for i in images})
        assignments = split_images(images, course)
        frames = []
        for i in images:
            i.split = assignments[i.id]
            frames.append({**self.frame(i), "split": i.split, "annotation_revision": i.revision})
        snap = {"dataset_id": ds.id, "revision": revision, "classes": ds.manifest_json["classes"], "frames": frames,
                "counts": dict(Counter(f["split"] for f in frames)), "file_hashes": {f["path"]: f["sha256"] for f in frames}, "source": ds.source}
        if ds.source == "gtsdb_course" and ds.manifest_json.get("course_dataset"):
            from ..vision_presets import public_preset
            snap["course_dataset"] = public_preset(ds.manifest_json["course_dataset"])
        ev = EvidenceService.create(db, session_id=s.id, evidence_type="VISION_DATASET_VERSION", source="vision_service", data={"dataset_id": ds.id, "revision": revision, "sha256": sha256_json(snap)}, immutable=True)
        v = VisionDatasetVersion(id=uuid.uuid4().hex, dataset_id=ds.id, revision=revision, snapshot_json=snap, sha256=sha256_json(snap), evidence_id=ev.id)
        db.add(v)
        db.flush()
        self.refresh_steps(db, s)
        # The caller commits the version with its queued training job, so another
        # request cannot submit or enqueue between freezing and taking the slot.
        db.flush()
        return v

    def idle(self, db, s):
        if db.scalar(select(PerceptionJob.id).where(PerceptionJob.session_id == s.id, PerceptionJob.status.in_(ACTIVE)).limit(1)):
            raise ConflictError("VISION_BUSY", "本实验已有排队或运行任务，请等待完成或取消；仍可继续标注")

    def new_job(self, db, s, ds, kind, payload, user):
        from .experiment import ExperimentService
        lock_session(db, s.id)
        ExperimentService._ensure_editable(s)
        self.idle(db, s)
        payload = {**payload, "kind": kind, "experiment_code": "EXP07"}
        payload["request_digest"] = sha256_json(payload)
        j = PerceptionJob(id=uuid.uuid4().hex, session_id=s.id, dataset_id=ds.id, kind=kind, status="QUEUED", revision=ds.manifest_json["revision"], payload_json=payload, result_json={})
        db.add(j)
        db.flush()
        audit(db, action="EXP07_"+kind, user_id=user.id, session_id=s.id, detail={"job_id": j.id, "dataset_id": ds.id, "version_id": payload.get("version_id")})
        s.status = "RUNNING"
        s.start_time = s.start_time or utcnow()
        db.commit()
        return j

    def import_dataset(self, db, s, ds, value, user):
        from .experiment import ExperimentService
        lock_session(db, s.id)
        ExperimentService._ensure_editable(s)
        db.refresh(ds)
        self.check_revision(ds, value["revision"])
        if ds.status not in ("UPLOADING", "FAILED", "INTERRUPTED") or not ds.manifest_json["files"]:
            raise DomainValidationError("IMPORT_NOT_READY", "请先上传图片、视频或 YOLO 压缩包")
        imported = set(ds.manifest_json.get("imported_file_ids", []))
        files = [f for f in ds.manifest_json["files"] if f["id"] not in imported]
        if not files:
            raise DomainValidationError("NO_NEW_MATERIAL", "没有尚未导入的新增材料")
        self.hashes({f["path"]: f["sha256"] for f in files})
        self.idle(db, s)
        ds.status, ds.error = "IMPORTING", None
        c = frozen_course(db, s, self.settings)
        course_payload = {}
        if ds.source == "gtsdb_course" and not imported:
            from ..vision_presets import validate_manifest
            manifest = validate_manifest(ds.manifest_json.get("course_dataset"))
            if len(files) != 1 or files[0]["sha256"] != manifest["archive"]["sha256"] or files[0]["size"] != manifest["archive"]["bytes"]:
                raise DomainValidationError("PRESET_HASH_MISMATCH", "课程数据包与已冻结清单不一致")
            course_payload["course_manifest"] = copy.deepcopy(manifest)
        return self.new_job(db, s, ds, "VISION_IMPORT", {"files": files, "classes": [c["name"] for c in ds.manifest_json["classes"]],
            "input_hashes": {f["path"]: f["sha256"] for f in files}, "start_sec": value["start_sec"], "end_sec": value.get("end_sec"),
            "interval_sec": value["interval_sec"], "sample_fps": 1/value["interval_sec"], "max_frames": c["limits"]["max_images"], **course_payload}, user)

    def resolve_model(self, db, s, mid):
        if mid == "official-yolo26n":
            p = self.settings.vision_model_root / "yolo26n.pt"
            if not p.is_file() or file_hash(p) != OFFICIAL_SHA256:
                raise DomainValidationError("MODEL_UNAVAILABLE", "课程 YOLO26n 预训练模型缺失或哈希不符")
            return str(p.resolve()), OFFICIAL_SHA256, None
        model = self.model(db, s, mid)
        self.hashes({model.path: model.sha256})
        return model.path, model.sha256, model

    def start_job(self, db, s, value, user):
        from .experiment import ExperimentService
        lock_session(db, s.id)
        ExperimentService._ensure_editable(s)
        ds = self.dataset(db, s, value["dataset_id"])
        self.check_revision(ds, value["revision"])
        if ds.status != "READY":
            raise DomainValidationError("DATASET_NOT_READY", "数据导入尚未完成")
        c = frozen_course(db, s, self.settings)
        kind = value["kind"]
        requested = {k: v for k, v in value.get("parameters", {}).items() if v is not None}
        parameters = {"epochs": c["training"]["epochs"], "imgsz": c["training"]["image_size"], "batch": c["training"]["batch_size"], "seed": c["training"]["seed"], "device": "0", "patience": c["training"].get("patience", 10), **requested}
        parameters["conf"] = parameters.get("confidence", 0.25)
        if parameters["epochs"] > c["training"]["max_epochs"]:
            raise DomainValidationError("INVALID_EPOCHS", "训练轮数超过课程上限")
        payload = {"parameters": parameters, "purpose": kind, "dataset_id": ds.id, "model_id": value.get("model_id", "official-yolo26n")}
        if kind != "lane":
            path, digest, model = self.resolve_model(db, s, payload["model_id"])
            payload.update(model_path=path, model_sha256=digest)
        if kind in ("train", "evaluate"):
            v = self.version(db, s, value.get("version_id"), current=True) if value.get("version_id") else self.freeze(db, s, ds, value["revision"], user)
            if v.dataset_id != ds.id:
                raise DomainValidationError("VERSION_DATASET_MISMATCH", "数据版本与当前数据集不一致")
            if kind == "evaluate" and (model is None or model.version_id != v.id):
                raise DomainValidationError("TEST_MODEL_MISMATCH", "请测试在当前冻结数据版本上训练得到的本人模型")
            self.hashes(v.snapshot_json["file_hashes"])
            payload.update(version_id=v.id, frames=v.snapshot_json["frames"], classes=[x["name"] for x in v.snapshot_json["classes"]],
                           input_hashes=v.snapshot_json["file_hashes"], dataset_digest=v.sha256, annotation_digest=sha256_json([(f["id"], f["annotations"]) for f in v.snapshot_json["frames"]]), parameter_digest=sha256_json(parameters))
            if kind == "evaluate":
                payload["split"] = "test"
            if value.get("resume_job_id"):
                old = self.job(db, s, value["resume_job_id"])
                if kind != "train" or old.status not in ("CANCELLED", "TIMED_OUT", "INTERRUPTED", "FAILED") or any(old.payload_json.get(k) != payload.get(k) for k in ("version_id", "dataset_digest", "annotation_digest", "parameter_digest", "model_sha256")):
                    raise DomainValidationError("CHECKPOINT_MISMATCH", "只能继续相同数据版本、模型和参数的未完成训练")
                checkpoints = list((self.root / "jobs" / old.id).rglob("last.pt"))
                if len(checkpoints) != 1:
                    raise DomainValidationError("CHECKPOINT_MISSING", "尚未保存有效检查点，请重新训练")
                payload["resume_checkpoint"] = str(safe_path(self.root, checkpoints[0]))
                payload["resume_checkpoint_sha256"] = file_hash(checkpoints[0])
                metadata = safe_path(self.root, self.root / "jobs" / old.id / "checkpoint.json")
                if not metadata.is_file():
                    raise DomainValidationError("CHECKPOINT_MISSING", "检查点输入指纹缺失，不能安全续训")
                payload["resume_metadata_path"] = str(metadata)
                payload["input_hashes"] = {**payload["input_hashes"], str(checkpoints[0]): payload["resume_checkpoint_sha256"], str(metadata): file_hash(metadata)}
        else:
            images = [i for i in self.images(db, ds) if not i.excluded]
            wanted = value.get("image_ids")
            if wanted:
                images = [i for i in images if i.id in wanted]
                if len(images) != len(set(wanted)):
                    raise NotFoundError("所选图片不属于当前数据集")
            source_id = value.get("source_id")
            if source_id:
                source = next((f for f in ds.manifest_json["files"] if f["id"] == source_id and f["kind"] == "video"), None)
                if not source or wanted:
                    raise DomainValidationError("INVALID_VIDEO_SOURCE", "视频来源不正确，不能同时选择图片和视频")
                self.hashes({source["path"]: source["sha256"]})
                payload.update(video_path=source["path"], source_id=source_id, input_hashes={source["path"]: source["sha256"]})
            else:
                if not images:
                    raise DomainValidationError("EMPTY_INPUT", "没有可识别的图片")
                if kind == "assist" and any(i.split in ("val", "test") for i in images):
                    raise DomainValidationError("ASSIST_HELDOUT", "辅助标注仅用于训练图片，保留验证与测试图片需要独立人工确认")
                payload.update(frames=[self.frame(i) for i in images], input_hashes={i.path: i.sha256 for i in images})
                self.hashes(payload["input_hashes"])
        return self.new_job(db, s, ds, KINDS[kind], payload, user)

    def fail_job(self, db, j, status, error):
        j.status, j.error, j.stage, j.completed_at = status, str(error)[:2000], str(error)[:255], utcnow()
        if j.kind == "VISION_IMPORT":
            ds = db.get(PerceptionDataset, j.dataset_id)
            if ds:
                ds.status, ds.error = ("INTERRUPTED" if status == "INTERRUPTED" else "FAILED"), j.error

    def complete_job(self, db, j, result):
        lock_session(db, j.session_id)
        s = db.get(ExperimentSession, j.session_id)
        if s.submission or j.status not in ACTIVE or j.cancel_requested:
            raise ConflictError("VISION_JOB_NOT_ACTIVE", "任务已经终止或实验已经提交，不能发布产物")
        ds = self.dataset(db, s, j.dataset_id)
        payload = j.payload_json
        if result.get("kind") != j.kind or result.get("request_digest") != payload.get("request_digest"):
            raise DomainValidationError("RESULT_INPUT_MISMATCH", "运行结果与请求快照不一致")
        self.hashes(payload["input_hashes"])
        self.hashes(result.get("file_hashes"))
        out_root = (self.root / "jobs" / j.id).resolve()
        for path in result["file_hashes"]:
            safe_path(out_root, path)
        if j.kind == "VISION_IMPORT":
            if ds.manifest_json["revision"] != j.revision:
                raise ConflictError("IMPORT_STALE", "上传材料已经变化，请重新导入")
            frames = result.get("frames", [])
            if not frames or len(frames) > frozen_course(db, s, self.settings)["limits"]["max_images"]:
                raise DomainValidationError("EMPTY_IMPORT", "导入没有有效图像或超过课程数量限制")
            names = result.get("classes") or [c["name"] for c in ds.manifest_json["classes"]]
            if len(names) > 80 or len(set(names)) != len(names):
                raise DomainValidationError("INVALID_CLASSES", "导入类别表无效")
            fixed_images = {}
            if payload.get("course_manifest") is not None:
                if ds.source != "gtsdb_course" or payload["course_manifest"] != ds.manifest_json.get("course_dataset"):
                    raise DomainValidationError("PRESET_IMPORT_MISMATCH", "课程来源与任务清单不一致")
                from ..vision_presets import verify_imported_course
                fixed_images = verify_imported_course(payload["course_manifest"], frames, names)
            existing = {i.pixel_sha256: i for i in self.images(db, ds)}
            if len(existing) + sum(f["pixel_sha256"] not in existing for f in frames) > frozen_course(db, s, self.settings)["limits"]["max_images"]:
                raise DomainValidationError("DATASET_IMAGE_LIMIT", "添加后的数据集图片数量超过课程限制")
            for f in frames:
                if f["path"] not in result["file_hashes"] or f["sha256"] != result["file_hashes"][f["path"]] or min(f["width"], f["height"]) < 1:
                    raise DomainValidationError("INVALID_FRAME", "图像尺寸或材料哈希缺失")
                boxes = []
                for a in f.get("annotations", []):
                    x1, y1, x2, y2 = a["bbox_xyxy"]
                    if not 0 <= a["class_id"] < len(names) or not (0 <= x1 < x2 <= f["width"] and 0 <= y1 < y2 <= f["height"]):
                        raise DomainValidationError("INVALID_IMPORTED_LABEL", "导入框越界或引用未知类别")
                    boxes.append({"id": uuid.uuid4().hex, "class_id": a["class_id"], "x1": x1/f["width"], "y1": y1/f["height"], "x2": x2/f["width"], "y2": y2/f["height"]})
                metadata = {k: f[k] for k in ("source_name", "source_path", "source_sha256", "group_id", "frame_index", "timestamp_ms", "dhash", "phash") if k in f}
                fixed = fixed_images.get(f.get("source_name"))
                if fixed:
                    metadata.update(group_id=fixed["group_id"], course_dataset_id="gtsdb", course_dataset_version=payload["course_manifest"]["version"])
                status = ("labelled" if boxes else "empty") if f.get("annotation_status") == "reviewed" else "unlabelled"
                if f["pixel_sha256"] in existing:
                    old_image = existing[f["pixel_sha256"]]
                    if fixed and old_image.split != fixed["split"]:
                        raise DomainValidationError("SPLIT_LEAKAGE", "课程图片重复内容跨训练、验证或测试集合")
                    canonical = lambda values: sorted(tuple(b[k] for k in ("class_id", "x1", "y1", "x2", "y2")) for b in values)
                    if status != "unlabelled" and old_image.status != "unlabelled" and canonical(boxes) != canonical(old_image.boxes_json):
                        raise DomainValidationError("DUPLICATE_LABEL_CONFLICT", "新增材料中的相同图片标注不一致，请先核对")
                    continue
                # Only the verified server-installed course may assign fixed splits.
                # User ZIP directories remain hints and cannot bypass grouping checks.
                db.add(VisionImage(id=uuid.uuid4().hex, dataset_id=ds.id, name=f.get("source_name", f["id"]), path=f["path"],
                                  sha256=f["sha256"], pixel_sha256=f["pixel_sha256"], width=f["width"], height=f["height"], boxes_json=boxes,
                                  status=status, source_json=metadata, split=fixed["split"] if fixed else None, revision=1, excluded=False))
            ds.manifest_json = {**ds.manifest_json, "classes": [{"id": n, "name": name} for n, name in enumerate(names)], "import_job_id": j.id,
                                "duplicate_count": result.get("duplicate_count", 0), "import_hashes": {**ds.manifest_json.get("import_hashes", {}), **result["file_hashes"]},
                                "imported_file_ids": [f["id"] for f in ds.manifest_json["files"]]}
            self.touch(db, s, ds, "EXP07_IMPORT_COMPLETED")
            ds.status, ds.error = "READY", None
        else:
            for key in ("dataset_digest", "annotation_digest", "parameter_digest", "model_sha256"):
                if key in payload and result.get(key) != payload[key]:
                    raise DomainValidationError("RESULT_INPUT_MISMATCH", "算法运行输入关联不一致")
            if j.kind in ("VISION_TRAIN", "VISION_EVALUATE"):
                expected_split = "val" if j.kind == "VISION_TRAIN" else "test"
                ids = {f["id"] for f in payload["frames"] if f["split"] == expected_split}
                if result.get("evaluation_split") != expected_split or {f["id"] for f in result.get("frames", [])} != ids:
                    raise DomainValidationError("RESULT_INCOMPLETE", "独立评估缺帧或使用了错误的数据集合")
                if result.get("class_names") != payload["classes"]:
                    raise DomainValidationError("MODEL_CLASS_MISMATCH", "模型输出类别不匹配训练版本")
                metrics = result.get("metrics", {})
                for key in ("precision", "recall", "map50", "map50_95"):
                    if not isinstance(metrics.get(key), (int, float)) or not math.isfinite(metrics[key]) or not 0 <= metrics[key] <= 1:
                        raise DomainValidationError("INVALID_METRICS", "评估指标缺失或非法，不能完成验收")
                if j.kind == "VISION_TRAIN" and (not result.get("history") or result.get("model_path") not in result["file_hashes"]):
                    raise DomainValidationError("MODEL_INCOMPLETE", "训练没有生成学习曲线或有效权重")
            elif not result.get("frames"):
                raise DomainValidationError("RESULT_INCOMPLETE", "算法没有返回处理帧")
            frames = result.get("frames", [])
            if len({f.get("id") for f in frames}) != len(frames):
                raise DomainValidationError("RESULT_FRAME_DUPLICATE", "算法帧编号重复")
            if payload.get("frames") and j.kind in ("VISION_PREDICT", "VISION_LANE") and {f["id"] for f in frames} != {f["id"] for f in payload["frames"]}:
                raise DomainValidationError("RESULT_FRAME_MISMATCH", "结果图像与输入批次不一致")
            originals = {f["id"]: f for f in payload.get("frames", [])}
            for f in frames:
                if not isinstance(f.get("width"), int) or not isinstance(f.get("height"), int) or min(f["width"], f["height"]) <= 0:
                    raise DomainValidationError("RESULT_FRAME_INVALID", "结果帧缺少有效原始尺寸")
                original = originals.get(f.get("id"))
                if original and (f["width"], f["height"]) != (original["width"], original["height"]):
                    raise DomainValidationError("RESULT_FRAME_INVALID", "结果帧尺寸与原始图片不一致")
                for b in f.get("detections", []):
                    if type(b.get("class_id")) is not int or not 0 <= b["class_id"] < len(result.get("class_names", [])):
                        raise DomainValidationError("RESULT_CLASS_INVALID", "识别框引用了模型类别表之外的类别")
                    coords = b.get("bbox_xyxy", [])
                    if len(coords) != 4 or not all(isinstance(n, (float, int)) and math.isfinite(n) for n in coords) or not (0 <= coords[0] < coords[2] <= f["width"] and 0 <= coords[1] < coords[3] <= f["height"]) or not 0 <= b.get("confidence", -1) <= 1:
                        raise DomainValidationError("RESULT_BOX_INVALID", "识别框存在非法坐标或置信度")
                for lane in f.get("lanes", []):
                    if any(not isinstance(p, dict) or not all(isinstance(p.get(axis), (int, float)) and math.isfinite(p[axis]) for axis in ("x", "y")) for p in lane.get("points", [])):
                        raise DomainValidationError("RESULT_LANE_INVALID", "车道线坐标无效")
            if payload.get("video_path"):
                if [f.get("frame_index") for f in frames] != list(range(len(frames))) or any(not isinstance(f.get("timestamp_ms"), (int, float)) or not math.isfinite(f["timestamp_ms"]) or f["timestamp_ms"] < 0 for f in frames):
                    raise DomainValidationError("RESULT_TIMELINE_INVALID", "视频帧顺序或时间戳不完整")
        snapshot = {**result, "version_id": payload.get("version_id"), "model_id": payload.get("model_id"), "parameters": payload.get("parameters", {}), "source_id": payload.get("source_id"),
                    "input_hashes": payload["input_hashes"], "input_frames": payload.get("frames", []), "source_video_path": payload.get("video_path"), "purpose": payload.get("purpose")}
        ev = EvidenceService.create(db, session_id=s.id, evidence_type="VISION_RUN", source="vision_worker", data={"job_id": j.id, "kind": j.kind, "result_sha256": sha256_json(snapshot)}, immutable=True)
        run = PerceptionRun(id=uuid.uuid4().hex, session_id=s.id, dataset_id=ds.id, job_id=j.id, revision=j.revision, kind=j.kind,
                            snapshot_json=snapshot, sha256=sha256_json(snapshot), evidence_id=ev.id)
        db.add(run)
        db.flush()
        if j.kind == "VISION_TRAIN":
            version = self.version(db, s, payload["version_id"])
            model = VisionModel(id=uuid.uuid4().hex, session_id=s.id, version_id=version.id, training_run_id=run.id, name=f"{ds.name} · 训练 {j.created_at:%m-%d %H:%M}",
                                path=result["model_path"], sha256=result["file_hashes"][result["model_path"]], classes_json=version.snapshot_json["classes"],
                                metadata_json={"initial_model_id": payload["model_id"], "initial_model_sha256": payload["model_sha256"], "runtime": result.get("runtime"), "parameters": payload["parameters"]})
            db.add(model)
            db.flush()
        j.status, j.stage, j.progress, j.completed_at = "SUCCEEDED", "完成", 100, utcnow()
        j.result_json = {"run_id": run.id, "model_id": model.id if j.kind == "VISION_TRAIN" else None}
        self.refresh_steps(db, s)
        db.flush()

    def run_out(self, r, full=False):
        snap = copy.deepcopy(r.snapshot_json)
        # Publish identity only, never the input paths. Historical runs did not
        # freeze source_id; read their owned job without changing the run hash.
        def public_id(value):
            return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value) else None
        source_id = public_id(snap.get("source_id"))
        is_video = bool(snap.get("source_video_path") or source_id)
        if is_video and not source_id:
            db = object_session(r)
            job = db.get(PerceptionJob, r.job_id) if db is not None else None
            if job and job.session_id == r.session_id and job.dataset_id == r.dataset_id and job.kind == r.kind:
                source_id = public_id(job.payload_json.get("source_id"))
        if is_video:
            snap["input"] = {"kind": "video", "image_ids": []}
            if source_id:
                snap["input"]["source_id"] = source_id
        else:
            ids = [public_id(f.get("image_id") or f.get("id")) for f in snap.get("input_frames") or snap.get("frames", [])]
            snap["input"] = {"kind": "image", "image_ids": list(dict.fromkeys(i for i in ids if i))}
        snap.pop("source_id", None)
        base = f"/api/v1/sessions/{r.session_id}/vision/runs/{r.id}"
        from urllib.parse import quote
        snap["artifacts"] = {name: f"{base}/artifacts/{quote(name, safe='/')}" for name in snap.get("artifacts", {})}
        frames = []
        for f in snap.get("frames", []):
            frame = {k: v for k, v in f.items() if not k.endswith("path") and k not in ("sha256", "pixel_sha256", "annotations", "source_sha256")}
            frame["content_url"] = f"{base}/frames/{quote(str(f['id']), safe='')}/content"
            frames.append(frame)
        snap["frame_count"] = len(frames)
        snap["frames"] = frames if full else frames[:1]
        if snap.get("source_video_path"):
            snap["original_video_url"] = base + "/source-video"
        for k in ("file_hashes", "input_hashes", "input_frames", "result_path", "model_path", "last_checkpoint_path", "checkpoint_metadata_path", "source_files", "source_video_path"):
            snap.pop(k, None)
        if snap.get("video_path"):
            name = next((name for name, path in r.snapshot_json.get("artifacts", {}).items() if path == r.snapshot_json["video_path"]), None)
            snap["video_url"] = snap["artifacts"].get(name)
        snap.pop("video_path", None)
        return {"id": r.id, "dataset_id": r.dataset_id, "job_id": r.job_id, "kind": r.kind, "revision": r.revision, "evidence_id": r.evidence_id, "created_at": r.created_at, "snapshot": snap}

    def job_out(self, j):
        result = {**job_out(j), "result": j.result_json, "dataset_id": j.dataset_id}
        if j.kind == "VISION_TRAIN":
            p = j.payload_json
            result["resume_spec"] = {"dataset_id": j.dataset_id, "revision": j.revision,
                "version_id": p.get("version_id"), "model_id": p.get("model_id"),
                "parameters": {k: p.get("parameters", {})[k] for k in ("epochs", "imgsz", "batch", "confidence") if k in p.get("parameters", {})}}
        return result

    def selections(self, db, s):
        e = latest_evidence(db, s.id, "VISION_ASSESSMENT")
        return (e.json_data, e) if e else ({}, None)

    def material_state(self, db, s):
        selected, evidence = self.selections(db, s)
        models = list(db.scalars(select(VisionModel).where(VisionModel.session_id == s.id).order_by(VisionModel.created_at.desc())))
        chosen = next((m for m in models if m.id == selected.get("model_id")), models[0] if models else None)
        runs = list(db.scalars(select(PerceptionRun).where(PerceptionRun.session_id == s.id).order_by(PerceptionRun.created_at.desc())))
        version = db.get(VisionDatasetVersion, chosen.version_id) if chosen else None
        if not version:
            version = db.scalar(select(VisionDatasetVersion).join(PerceptionDataset).where(PerceptionDataset.session_id == s.id).order_by(VisionDatasetVersion.created_at.desc()))
        dataset = self.dataset(db, s, version.dataset_id) if version else None
        current = bool(version and version.revision == dataset.manifest_json["revision"])
        training = db.get(PerceptionRun, chosen.training_run_id) if chosen else None
        evaluation = next((r for r in runs if r.kind == "VISION_EVALUATE" and chosen and r.snapshot_json.get("model_id") == chosen.id
                           and (not selected.get("evaluation_run_id") or r.id == selected["evaluation_run_id"])), None)
        lane = next((r for r in runs if r.kind == "VISION_LANE" and (not selected.get("lane_run_id") or r.id == selected["lane_run_id"])), None)
        return dict(selected=selected, evidence=evidence, model=chosen, version=version, dataset=dataset, current=current, training=training, evaluation=evaluation, lane=lane)

    def score(self, db, s):
        if s.submission:
            from .vision_review import review_state
            review = review_state(db, s.submission)
            acceptance = copy.deepcopy(s.submission.snapshot_json.get("vision", {}).get("acceptance", {}))
            acceptance.update(review_status=review["review_status"], final_score=review["final_score"],
                              passed=bool(review["final_score"] >= frozen_course(db, s, self.settings)["pass_score"]) if review["final_score"] is not None else None)
            return s.submission.snapshot_json["score"], acceptance
        course = frozen_course(db, s, self.settings)
        state = self.material_state(db, s)
        valid = state["current"]
        v, m, tr, ev, lane = (state[k] for k in ("version", "model", "training", "evaluation", "lane"))
        answers = {a.question_id: a.answer_text for a in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == s.id))}
        points = sum(2 for q in course["answers"] if q.get("kind") == "choice" and answers.get(q["id"]) == q.get("correct"))
        answer_evidence = latest_evidence(db, s.id, "STUDENT_ANSWER")
        flags = {"image_integrity": valid, "annotation_complete": valid, "class_consistency": valid, "independent_split": valid,
                 "training_started": valid and bool(tr), "training_completed": valid and bool(tr), "model_integrity": valid and bool(m),
                 "heldout_evaluation": valid and bool(ev), "inference_completed": valid and bool(ev and ev.snapshot_json.get("frames")),
                 "lane_run": bool(lane), "lane_observation": bool(lane and state["evidence"] and state["selected"].get("observation", "").strip()), "questions": True}
        ids = {"image_integrity": v.evidence_id if v else None, "annotation_complete": v.evidence_id if v else None,
               "class_consistency": v.evidence_id if v else None, "independent_split": v.evidence_id if v else None,
               "training_started": tr.evidence_id if tr else None, "training_completed": tr.evidence_id if tr else None, "model_integrity": tr.evidence_id if tr else None,
               "heldout_evaluation": ev.evidence_id if ev else None, "inference_completed": ev.evidence_id if ev else None,
               "lane_run": lane.evidence_id if lane else None, "lane_observation": state["evidence"].id if state["evidence"] else None,
               "questions": answer_evidence.id if answer_evidence else None}
        items = [{"id": q["id"], "name": q["name"], "max_score": q["max_score"], "score": points if q["id"] == "questions" else q["max_score"] if flags[q["id"]] else 0,
                  "reason": f"答对 {points//2}/5 题" if q["id"] == "questions" else q["reason"] if flags[q["id"]] else "尚未形成当前数据版本的有效证据",
                  "evidence_ids": [ids[q["id"]]] if ids[q["id"]] else []} for q in course["automatic_rubric"]]
        required_answers = all(answers.get(q["id"], "").strip() for q in course["answers"] if q.get("required"))
        blockers = []
        for ok, message in ((valid, "请冻结当前完整标注的数据集版本"), (valid and bool(tr and m), "请完成当前版本的实际训练"),
                            (valid and bool(ev), "请完成当前模型的独立测试"), (bool(lane), "请完成车道线体验"),
                            (flags["lane_observation"], "请保存车道线代表帧和观察记录"), (required_answers, "请完成五道题和综合分析"),
                            (bool(state["evidence"]), "请核验并绑定本次实验材料")):
            if not ok:
                blockers.append(message)
        active = db.scalar(select(PerceptionJob.id).where(PerceptionJob.session_id == s.id, PerceptionJob.status.in_(ACTIVE)).limit(1))
        if active:
            blockers.append("实验仍有后台任务，请等待完成或取消")
        score = {"total": sum(i["score"] for i in items), "max_score": 70, "items": items}
        return score, {"completed": not blockers, "passed": None, "can_submit": not blockers, "blocking_reasons": blockers,
                       "review_status": "pending", "final_score": None, "note": "学生标注的保留测试集实测；效果由教师复核"}

    def assess(self, db, s, value, user):
        self.idle(db, s)
        m = self.model(db, s, value["model_id"])
        v = self.version(db, s, m.version_id, current=True)
        run = self.run_record(db, s, value["evaluation_run_id"])
        if run.kind != "VISION_EVALUATE" or run.snapshot_json.get("model_id") != m.id or run.snapshot_json.get("version_id") != v.id:
            raise DomainValidationError("ASSESSMENT_MISMATCH", "测试结果必须来自选定模型和同一数据版本")
        if not value.get("lane_run_id") or not value.get("lane_frame_id") or not value.get("observation", "").strip():
            raise DomainValidationError("LANE_OBSERVATION_MISSING", "请选择车道线运行和代表帧，保存观察记录")
        lane = self.run_record(db, s, value["lane_run_id"])
        if lane.kind != "VISION_LANE" or value["lane_frame_id"] not in {f["id"] for f in lane.snapshot_json.get("frames", [])}:
            raise DomainValidationError("LANE_FRAME_MISMATCH", "观察记录必须绑定本次实际识别的一帧")
        self.hashes(v.snapshot_json["file_hashes"])
        self.hashes({m.path: m.sha256})
        for r in (run, lane, self.run_record(db, s, m.training_run_id)):
            self.hashes(r.snapshot_json["file_hashes"])
            self.hashes(r.snapshot_json["input_hashes"])
        EvidenceService.create(db, session_id=s.id, evidence_type="VISION_ASSESSMENT", source="vision_service", data={**value, "version_id": v.id, "version_sha256": v.sha256}, immutable=True)
        audit(db, action="EXP07_ASSESS", user_id=user.id, session_id=s.id, detail=value)
        self.refresh_steps(db, s)
        db.commit()
        return self.overview(db, s)

    def refresh_steps(self, db, s):
        if s.submission:
            return
        from .calibration import CalibrationService
        state = self.material_state(db, s)
        targets = {"data": state["version"].evidence_id if state["version"] and state["current"] else None,
                   "annotate": state["version"].evidence_id if state["version"] and state["current"] else None,
                   "train": state["training"].evidence_id if state["training"] and state["current"] else None,
                   "evaluate": state["evaluation"].evidence_id if state["evaluation"] and state["current"] else None,
                   "lane": state["lane"].evidence_id if state["lane"] else None}
        score, acceptance = self.score(db, s)
        answer_ev = latest_evidence(db, s.id, "STUDENT_ANSWER")
        targets["submit"] = answer_ev.id if answer_ev and acceptance["completed"] else None
        from ..models import Evidence
        for step in s.steps:
            eid = targets.get(step.step_code)
            if eid:
                CalibrationService.finish(db, s, step.step_code, db.get(Evidence, eid))
            else:
                step.status, step.completed_at, step.evidence_id = "PENDING", None, None
        s.score_preview = score["total"]
        s.status = "SUBMITTABLE" if acceptance["completed"] else "RUNNING"

    def refresh_answers(self, db, s):
        self.refresh_steps(db, s)

    def preflight(self, db, s):
        score, acceptance = self.score(db, s)
        if not acceptance["completed"]:
            raise DomainValidationError("VISION_NOT_COMPLETE", "验收尚未完成", acceptance["blocking_reasons"])
        state = self.material_state(db, s)
        v, m, tr, ev, lane = (state[k] for k in ("version", "model", "training", "evaluation", "lane"))
        if sha256_json(v.snapshot_json) != v.sha256:
            raise DomainValidationError("VERSION_CHANGED", "冻结数据版本的材料快照已发生变化")
        self.hashes(v.snapshot_json["file_hashes"])
        self.hashes({m.path: m.sha256})
        for r in (tr, ev, lane):
            if sha256_json(r.snapshot_json) != r.sha256:
                raise DomainValidationError("RUN_CHANGED", "运行证据快照已被修改")
            self.hashes(r.snapshot_json["file_hashes"])
            self.hashes(r.snapshot_json["input_hashes"])
        training_job = self.job(db, s, tr.job_id)
        _, initial_hash, _ = self.resolve_model(db, s, training_job.payload_json["model_id"])
        if initial_hash != training_job.payload_json["model_sha256"]:
            raise DomainValidationError("INITIAL_MODEL_CHANGED", "初始模型与训练输入记录不一致")
        dataset = {**self.dataset_out(db, state["dataset"]), "version": version_out(v), "counts": v.snapshot_json["counts"], "label_source": "学生标注的保留测试集"}
        # Freeze representative original labels; report must never consult later editable rows.
        dataset["representative_annotations"] = [{k: f[k] for k in ("id", "width", "height", "split", "annotations")} for f in v.snapshot_json["frames"][:12]]
        from fastapi.encoders import jsonable_encoder
        snap = {"course": public_course(frozen_course(db, s, self.settings)), "dataset": dataset, "model": model_out(m), "training": self.run_out(tr, True),
                "evaluation": self.run_out(ev, True), "inference": self.run_out(ev, True), "lane": {**self.run_out(lane, True), "observation": state["selected"].get("observation"), "representative_frame_id": state["selected"].get("lane_frame_id")},
                "assessment": state["selected"], "score": score, "acceptance": acceptance}
        from ..vision_report import freeze_visuals
        snap["representative_views"] = freeze_visuals(v.snapshot_json, ev.snapshot_json, lane.snapshot_json)
        snap["evaluation_history"] = [{"run_id": r.id, "model_id": r.snapshot_json.get("model_id"), "version_id": r.snapshot_json.get("version_id"), "created_at": r.created_at} for r in db.scalars(select(PerceptionRun).where(PerceptionRun.session_id == s.id, PerceptionRun.kind == "VISION_EVALUATE").order_by(PerceptionRun.created_at))]
        return jsonable_encoder(snap), list(db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == s.id)))

    def overview(self, db, s):
        from ..vision_presets import available_presets
        datasets = self.datasets(db, s)
        models = list(db.scalars(select(VisionModel).where(VisionModel.session_id == s.id).order_by(VisionModel.created_at.desc())))
        versions = list(db.scalars(select(VisionDatasetVersion).join(PerceptionDataset).where(PerceptionDataset.session_id == s.id).order_by(VisionDatasetVersion.created_at.desc())))
        runs = list(db.scalars(select(PerceptionRun).where(PerceptionRun.session_id == s.id).order_by(PerceptionRun.created_at.desc())))
        jobs = list(db.scalars(select(PerceptionJob).where(PerceptionJob.session_id == s.id).order_by(PerceptionJob.created_at.desc()).limit(100)))
        score, acceptance = self.score(db, s)
        try:
            heartbeat = json.loads((self.root / "worker.json").read_text())
            online = heartbeat.get("status") == "running" and 0 <= (datetime.now(timezone.utc)-datetime.fromisoformat(heartbeat["heartbeat_at"])).total_seconds() < 15
        except (OSError, KeyError, ValueError):
            online = False
        return {"session_id": s.id, "session_status": s.status, "revision": s.revision, "course": public_course(frozen_course(db, s, self.settings)),
                "capabilities": {"offline": True, "worker_online": online, "model_available": (self.settings.vision_model_root/"yolo26n.pt").is_file(),
                                 "lane_available": (self.settings.vision_ufld_root/"native_build/ufldv2_demo").is_file(), "max_heavy_tasks": 1},
                "presets": available_presets(self.settings),
                "datasets": [self.dataset_out(db, d) for d in datasets], "active_dataset_id": next((d.id for d in datasets if d.source != "lane_preset"), datasets[0].id if datasets else None),
                "versions": [version_out(v) for v in versions], "models": [{"id": "official-yolo26n", "name": "YOLO26n · 官方通用模型", "classes": [], "version_id": None, "training_run_id": None, "sha256": OFFICIAL_SHA256}, *[model_out(m) for m in models]],
                "jobs": [self.job_out(j) for j in jobs], "runs": [self.run_out(r) for r in runs if r.kind != "VISION_IMPORT"],
                "score": score, "acceptance": acceptance, "assessment": self.selections(db, s)[0],
                "answers": [{"question_id": a.question_id, "answer_text": a.answer_text} for a in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == s.id))],
                "steps": [{"code": step.step_code, "status": step.status} for step in s.steps]}
