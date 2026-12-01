"""Authenticated, bounded EXP07 media and teaching actions."""
from __future__ import annotations
import hashlib
import mimetypes
import os
import shutil
import subprocess
import uuid
import zipfile
from pathlib import Path
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from ..config import Settings
from ..dependencies import get_app_settings, get_current_user, get_db, require_roles
from ..enums import Role
from ..errors import ConflictError, DomainValidationError, NotFoundError
from ..models import User
from ..vision_schemas import DatasetCreate, ImportRequest, Revision, Classes, Annotations, Exclude, JobRequest, Assessment, Empty, Preset
from ..services.vision import VisionService, image_out, version_out, IMAGE_SUFFIXES, VIDEO_SUFFIXES
from ..services.perception import job_out, ACTIVE
from ..services.calibration import file_hash, frozen_course, safe_path
from ..services.common import audit, sha256_json
from .serializers import session_out

router = APIRouter(prefix="/sessions/{session_id}/vision", tags=["vision"])
student = require_roles(Role.STUDENT)


def context(sid, db, user, settings, edit=False):
    svc = VisionService(settings)
    return svc, svc.session(db, sid, user, edit=edit)


@router.get("")
@router.get("/overview")
def overview(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    return svc.overview(db, s)


@router.post("/datasets")
def create_dataset(session_id: int, value: DatasetCreate, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    ds = svc.create_dataset(db, s, value.model_dump(), user)
    return svc.dataset_out(db, ds)


@router.put("/datasets/{dataset_id}/files")
async def upload(session_id: int, dataset_id: str, request: Request, name: str = Query(min_length=1, max_length=255), revision: int = Query(ge=1), db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    ds = svc.dataset(db, s, dataset_id)
    svc.check_revision(ds, revision)
    from ..services.experiment import ExperimentService
    ExperimentService._ensure_editable(s)
    filename = Path(name).name
    suffix = Path(filename).suffix.lower()
    if suffix not in IMAGE_SUFFIXES | VIDEO_SUFFIXES | {".zip"} or "\x00" in name:
        raise DomainValidationError("UNSUPPORTED_MEDIA", "支持 JPG/PNG/WebP/BMP 图片、MP4/MOV/AVI/MKV/WebM 视频和 YOLO ZIP")
    c = frozen_course(db, s, settings)
    limit = c["limits"]["max_image_bytes"] if suffix in IMAGE_SUFFIXES else c["limits"]["max_dataset_bytes"]
    remaining = c["limits"]["max_dataset_bytes"] - sum(f.get("size", 0) for f in ds.manifest_json["files"])
    limit = min(limit, remaining)
    directory = svc.root / "vision" / "uploads" / dataset_id
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (uuid.uuid4().hex + suffix)
    temporary = path.with_suffix(path.suffix + ".part")
    # Do not keep SQLite's write lock while a browser sends a large video.
    db.rollback()
    total = 0
    digest = hashlib.sha256()
    try:
        with temporary.open("xb") as stream:
            async for chunk in request.stream():
                total += len(chunk)
                if total > limit:
                    raise DomainValidationError("UPLOAD_TOO_LARGE", "上传超过课程文件或数据集容量上限")
                if shutil.disk_usage(directory).free < c["limits"]["min_free_bytes"]:
                    raise DomainValidationError("DISK_FULL", "可用空间不足，请清理后重试")
                stream.write(chunk)
                digest.update(chunk)
        if not total:
            raise DomainValidationError("EMPTY_UPLOAD", "上传文件为空")
        svc, s = context(session_id, db, user, settings, True)
        ds = svc.dataset(db, s, dataset_id)
        svc.check_revision(ds, revision)
        if total + sum(f.get("size", 0) for f in ds.manifest_json["files"]) > c["limits"]["max_dataset_bytes"]:
            raise DomainValidationError("UPLOAD_TOO_LARGE", "数据集容量已超过上限")
        os.replace(temporary, path)
        return svc.add_file(db, s, ds, path, filename, digest.hexdigest(), total, revision, user)
    except BaseException:
        temporary.unlink(missing_ok=True)
        path.unlink(missing_ok=True)
        raise


@router.post("/datasets/{dataset_id}/import")
def import_dataset(session_id: int, dataset_id: str, value: ImportRequest, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    return job_out(svc.import_dataset(db, s, svc.dataset(db, s, dataset_id), value.model_dump(), user))


@router.put("/datasets/{dataset_id}/classes")
def classes(session_id: int, dataset_id: str, value: Classes, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    return svc.classes(db, s, svc.dataset(db, s, dataset_id), value.model_dump(), user)


@router.get("/datasets/{dataset_id}/images")
def images(session_id: int, dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    return [image_out(i) for i in svc.images(db, svc.dataset(db, s, dataset_id))]


@router.get("/images/{image_id}/annotations")
def annotation(session_id: int, image_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    return image_out(svc.image(db, s, image_id))


@router.put("/images/{image_id}/annotations")
def annotate(session_id: int, image_id: str, value: Annotations, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    return svc.annotate(db, s, svc.image(db, s, image_id), value.model_dump(), user)


@router.put("/images/{image_id}/excluded")
def exclude(session_id: int, image_id: str, value: Exclude, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    return svc.exclude(db, s, svc.image(db, s, image_id), value.model_dump(), user)


def image_response(path, cache, thumbnail=False):
    if thumbnail:
        if not cache.is_file():
            from PIL import Image
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_name(cache.stem + uuid.uuid4().hex + ".tmp")
            with Image.open(path) as im:
                im.thumbnail((320, 200))
                im.convert("RGB").save(tmp, format="JPEG", quality=85)
            os.replace(tmp, cache)
        path = cache
    return FileResponse(path, headers={"Cache-Control": "private, no-store"})


@router.get("/images/{image_id}/content")
def image_content(session_id: int, image_id: str, thumbnail: bool = False, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    i = svc.image(db, s, image_id)
    svc.hashes({i.path: i.sha256})
    return image_response(Path(i.path), svc.root/"vision"/"thumbnails"/(i.sha256+".jpg"), thumbnail)


@router.post("/datasets/{dataset_id}/versions")
def version(session_id: int, dataset_id: str, value: Revision, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    result = version_out(svc.freeze(db, s, svc.dataset(db, s, dataset_id), value.revision, user))
    db.commit()
    return result


@router.get("/versions/{version_id}/export")
def export_version(session_id: int, version_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    """Export only the authorized frozen images and regenerated YOLO labels."""
    import yaml
    svc, s = context(session_id, db, user, settings)
    v = svc.version(db, s, version_id)
    snap = v.snapshot_json
    if sha256_json(snap) != v.sha256:
        raise DomainValidationError("MATERIAL_CHANGED", "数据版本快照哈希不一致")
    svc.hashes(snap["file_hashes"])
    folder = svc.root/"vision"/"exports"
    folder.mkdir(parents=True, exist_ok=True)
    output = folder/(v.sha256+".zip")
    if not output.is_file():
        temporary = folder/(uuid.uuid4().hex+".part")
        try:
            with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for index, frame in enumerate(snap["frames"]):
                    split = frame["split"]
                    if split not in ("train", "val", "test"):
                        raise DomainValidationError("INVALID_SPLIT", "数据版本划分无效")
                    name = f"{index:06d}"
                    archive.write(frame["path"], f"images/{split}/{name}{Path(frame['path']).suffix}")
                    rows = []
                    for box in frame["annotations"]:
                        x1, y1, x2, y2 = box["bbox_xyxy"]
                        rows.append(f"{box['class_id']} {(x1+x2)/2/frame['width']:.9f} {(y1+y2)/2/frame['height']:.9f} {(x2-x1)/frame['width']:.9f} {(y2-y1)/frame['height']:.9f}")
                    archive.writestr(f"labels/{split}/{name}.txt", "\n".join(rows))
                archive.writestr("data.yaml", yaml.safe_dump({"train": "images/train", "val": "images/val", "test": "images/test", "names": {c["id"]: c["name"] for c in snap["classes"]}}, allow_unicode=True))
                archive.writestr("README.txt", f"EXP07 frozen dataset {v.id}\nSHA256: {v.sha256}\nSource: {snap.get('source', 'upload')}\nKeep train, validation and test groups separate.\n")
            os.replace(temporary, output)
        finally:
            temporary.unlink(missing_ok=True)
    return FileResponse(output, filename=f"exp07-dataset-{v.id[:8]}.zip", media_type="application/zip", headers={"Cache-Control": "private, no-store"})


@router.post("/jobs")
def start_job(session_id: int, value: JobRequest, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    return job_out(svc.start_job(db, s, value.model_dump(), user))


@router.get("/jobs/{job_id}")
def job(session_id: int, job_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    j = svc.job(db, s, job_id)
    return svc.job_out(j)


@router.post("/jobs/{job_id}/cancel")
def cancel(session_id: int, job_id: str, value: Empty, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    j = svc.job(db, s, job_id)
    if j.status in ACTIVE:
        j.cancel_requested = True
        if j.status == "QUEUED":
            svc.fail_job(db, j, "CANCELLED", "任务在执行前取消")
        audit(db, action="EXP07_CANCEL", session_id=s.id, user_id=user.id, detail={"job_id": j.id})
        db.commit()
    return job_out(j)


@router.get("/runs/{run_id}")
def run(session_id: int, run_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    return svc.run_out(svc.run_record(db, s, run_id), True)


@router.get("/runs/{run_id}/artifacts/{name:path}")
def artifact(session_id: int, run_id: str, name: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    r = svc.run_record(db, s, run_id)
    path = r.snapshot_json.get("artifacts", {}).get(name)
    if not path:
        raise NotFoundError("产物不存在")
    svc.hashes({path: r.snapshot_json["file_hashes"].get(path)})
    return FileResponse(path, media_type=mimetypes.guess_type(path)[0] or "application/octet-stream", headers={"Cache-Control": "private, no-store"})


@router.get("/runs/{run_id}/frames/{frame_id}/content")
def run_frame(session_id: int, run_id: str, frame_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    r = svc.run_record(db, s, run_id)
    frame = next((f for f in r.snapshot_json.get("frames", []) if f["id"] == frame_id), None)
    if frame is None:
        raise NotFoundError("运行帧不存在")
    original = next((f for f in r.snapshot_json.get("input_frames", []) if f["id"] == frame_id), None)
    if original:
        svc.hashes({original["path"]: original["sha256"]})
        return FileResponse(original["path"], headers={"Cache-Control": "private, no-store"})
    video = r.snapshot_json.get("source_video_path")
    if not video:
        raise NotFoundError("该运行没有原始视频帧")
    svc.hashes({video: r.snapshot_json["input_hashes"].get(video)})
    index = int(frame["frame_index"])
    cache = svc.root/"vision"/"video_frames"/r.id/f"{index:08d}.jpg"
    if not cache.is_file():
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_name(cache.stem+uuid.uuid4().hex+".jpg")
        try:
            proc = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", video, "-vf", f"select=eq(n\\,{index})", "-frames:v", "1", "-q:v", "2", str(tmp)], capture_output=True, timeout=30)
            if proc.returncode or not tmp.is_file():
                raise DomainValidationError("FRAME_DECODE_FAILED", "原始视频帧解码失败")
            os.replace(tmp, cache)
        finally:
            tmp.unlink(missing_ok=True)
    return FileResponse(cache, headers={"Cache-Control": "private, no-store"})


@router.get("/runs/{run_id}/source-video")
def source_video(session_id: int, run_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    r = svc.run_record(db, s, run_id)
    path = r.snapshot_json.get("source_video_path")
    if not path:
        raise NotFoundError("本次运行没有原始视频")
    svc.hashes({path: r.snapshot_json.get("input_hashes", {}).get(path)})
    return FileResponse(path, media_type=mimetypes.guess_type(path)[0] or "application/octet-stream", headers={"Cache-Control": "private, no-store"})


@router.get("/models/{model_id}/content")
def model_content(session_id: int, model_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    m = svc.model(db, s, model_id)
    svc.hashes({m.path: m.sha256})
    return FileResponse(m.path, filename=f"exp07-{m.id[:8]}.pt", media_type="application/octet-stream")


@router.post("/assess")
def assess(session_id: int, value: Assessment, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    return svc.assess(db, s, value.model_dump(), user)


@router.post("/retry")
def retry(session_id: int, value: Empty, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    if not s.submission:
        raise ConflictError("NOT_SUBMITTED", "当前实验尚未提交，可直接继续操作")
    from ..services.experiment import ExperimentService
    new = ExperimentService(settings).create_or_continue(db, user=user, experiment_code="EXP07", vehicle_code=s.vehicle.code if s.vehicle else None, new_attempt=True, retry_of_session_id=s.id, enrollment_id=s.enrollment_id)
    return session_out(new)


@router.post("/preset")
def preset(session_id: int, value: Preset, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    svc.idle(db, s)
    course_manifest = None
    if value.kind == "traffic_sign":
        from ..vision_presets import load_traffic_sign
        source, course_manifest = load_traffic_sign(settings, verify_archive=True)
        course = frozen_course(db, s, settings)
        if course_manifest["counts"]["total"] > course["limits"]["max_images"] or source.stat().st_size > course["limits"]["max_dataset_bytes"]:
            raise DomainValidationError("PRESET_TOO_LARGE", "课程数据超过本次冻结规则允许的容量或数量")
        if shutil.disk_usage(svc.root).free < source.stat().st_size + course["limits"]["min_free_bytes"]:
            raise DomainValidationError("DISK_FULL", "可用空间不足，无法载入交通标志课程数据")
        name, dataset_source = course_manifest["name"], "gtsdb_course"
    elif value.kind == "lane":
        source = settings.vision_ufld_root/"data"/"udacity"/"solidWhiteRight.mp4"
        if not source.is_file():
            raise DomainValidationError("PRESET_UNAVAILABLE", "本机道路样例尚未部署")
        name, dataset_source = "UFLD 道路体验", "lane_preset"
    else:
        name, dataset_source = "生成教学样例 · 交通锥（非实拍）", "generated_example"
    ds = svc.create_dataset(db, s, {"name": name}, user, source=dataset_source)
    folder = svc.root/"vision"/"uploads"/ds.id
    folder.mkdir(parents=True, exist_ok=True)
    if value.kind in ("lane", "traffic_sign"):
        path = folder/source.name
        shutil.copyfile(source, path)
    else:
        from ..vision_example import create_example
        path = create_example(folder)
    svc, s = context(session_id, db, user, settings, True)
    ds = svc.dataset(db, s, ds.id)
    if course_manifest is not None:
        ds.manifest_json = {**ds.manifest_json, "course_dataset": course_manifest}
    svc.add_file(db, s, ds, path, path.name, file_hash(path), path.stat().st_size, ds.manifest_json["revision"], user)
    return job_out(svc.import_dataset(db, s, ds, {"revision": ds.manifest_json["revision"], "start_sec": 0, "end_sec": None, "interval_sec": 1}, user))
