from __future__ import annotations
import hashlib, os, shutil, uuid
from pathlib import Path
from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session
from ..config import Settings
from ..dependencies import get_app_settings, get_current_user, get_db, require_roles
from ..enums import Role
from ..models import User, PerceptionDataset
from ..errors import DomainValidationError, ConflictError, NotFoundError
from ..perception_schemas import (
    Empty,
    Parameters,
    RunRequest,
    Comparison,
    DatasetCreate,
    ImportStream,
    JobOut,
    OverviewOut,
    PreprocessingRequest,
)
from ..schemas import SessionOut
from ..services.perception import PerceptionService, job_out, dataset_out, ACTIVE
from ..services.calibration import frozen_course, latest_evidence, safe_path
from ..services.common import audit
from .serializers import session_out

router = APIRouter(prefix="/sessions/{session_id}/perception", tags=["perception"])
student = require_roles(Role.STUDENT)


def context(session_id, db, user, settings, edit=False):
    svc = PerceptionService(settings)
    return svc, svc.session(db, session_id, user, edit=edit)


@router.get("", response_model=OverviewOut)
def overview(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
):
    svc, s = context(session_id, db, user, settings)
    return svc.overview(db, s)


@router.post("/preset", response_model=dict)
def preset(
    session_id: int,
    payload: Empty,
    db: Session = Depends(get_db),
    user: User = Depends(student),
    settings: Settings = Depends(get_app_settings),
):
    svc, s = context(session_id, db, user, settings, True)
    return svc.bind_preset(db, s, user)


@router.put("/parameters", response_model=dict)
def parameters(
    session_id: int,
    payload: Parameters,
    db: Session = Depends(get_db),
    user: User = Depends(student),
    settings: Settings = Depends(get_app_settings),
):
    svc, s = context(session_id, db, user, settings, True)
    return svc.configure(db, s, payload.model_dump(), user)


@router.post("/runs", response_model=JobOut)
def run(
    session_id: int,
    payload: RunRequest,
    db: Session = Depends(get_db),
    user: User = Depends(student),
    settings: Settings = Depends(get_app_settings),
):
    svc, s = context(session_id, db, user, settings, True)
    return svc.run(db, s, payload.model_dump(), user)


@router.put("/comparison", response_model=dict)
def compare(
    session_id: int,
    payload: Comparison,
    db: Session = Depends(get_db),
    user: User = Depends(student),
    settings: Settings = Depends(get_app_settings),
):
    svc, s = context(session_id, db, user, settings, True)
    return svc.compare(db, s, payload.model_dump(), user)


@router.post("/preprocessing/runs", response_model=JobOut)
def preprocessing_run(
    session_id: int,
    payload: PreprocessingRequest,
    db: Session = Depends(get_db),
    user: User = Depends(student),
    settings: Settings = Depends(get_app_settings),
):
    from ..services.perception_preprocessing import enqueue

    svc, s = context(session_id, db, user, settings, True)
    return enqueue(svc, db, s, payload.model_dump(), user)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel(
    session_id: int,
    job_id: str,
    payload: Empty,
    db: Session = Depends(get_db),
    user: User = Depends(student),
    settings: Settings = Depends(get_app_settings),
):
    svc, s = context(session_id, db, user, settings, True)
    j = svc.job(db, s, job_id)
    if j.status in ACTIVE:
        j.cancel_requested = True
        if j.status == "QUEUED":
            from ..perception_worker import PerceptionWorker

            PerceptionWorker(settings).fail(db, j, "CANCELLED", "任务在执行前取消")
        audit(
            db,
            action="EXP06_CANCEL",
            user_id=user.id,
            session_id=s.id,
            detail={"job_id": j.id},
        )
        db.commit()
    return job_out(j)


@router.get("/datasets/{dataset_id}/frames", response_model=list[dict])
def frames(
    session_id: int,
    dataset_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
):
    svc, s = context(session_id, db, user, settings)
    ds = svc.dataset(db, s, dataset_id)
    return [
        {k: f[k] for k in ("id", "timestamp_ns", "point_count", "split", "scene")}
        for f in ds.manifest_json.get("frames", [])
        if f["split"] == "practice" or s.submission
    ]


@router.get("/datasets/{dataset_id}/frames/{frame_id}")
def frame(
    session_id: int,
    dataset_id: str,
    frame_id: str,
    layer: str = "raw",
    run_id: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
):
    import numpy as np

    svc, s = context(session_id, db, user, settings)
    ds = svc.dataset(db, s, dataset_id)
    f = svc.frame(ds, frame_id, bool(s.submission))
    path = safe_path(svc.root, f["path"])
    digest = f["sha256"]
    if layer != "raw":
        if (
            layer not in ("nonground", "clusters", "roi", "downsampled", "ground")
            or not run_id
        ):
            raise NotFoundError("点云图层不存在")
        r = svc.run_record(db, s, run_id)
        if r.dataset_id != ds.id or (r.kind == "ASSESS" and not s.submission):
            raise NotFoundError("运行与数据集不匹配")
        value = (
            r.snapshot_json.get("frames", {})
            .get(frame_id, {})
            .get("preprocessing" if r.kind == "PREPROCESS" else "cluster", {})
            .get(layer)
        )
        if not value:
            raise NotFoundError("该帧没有所选点云图层产物")
        path = safe_path(svc.root, value)
        digest = r.snapshot_json["file_hashes"].get(str(path))
    svc.hashes({str(path): digest})
    points = np.load(path, mmap_mode="r", allow_pickle=False)
    limit = frozen_course(db, s, settings)["display_max_points"]
    stride = max(1, math_ceil(len(points) / limit))
    display = np.asarray(points[::stride, :4], dtype="<f4")
    return Response(
        display.tobytes(),
        media_type="application/octet-stream",
        headers={
            "X-Point-Count": str(len(display)),
            "X-Original-Point-Count": str(len(points)),
            "Cache-Control": "private, no-store",
        },
    )


def math_ceil(v):
    import math

    return math.ceil(v)


@router.get("/datasets/{dataset_id}/frames/{frame_id}/objects", response_model=dict)
def objects(
    session_id: int,
    dataset_id: str,
    frame_id: str,
    run_id: str | None = None,
    algorithm: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
):
    svc, s = context(session_id, db, user, settings)
    ds = svc.dataset(db, s, dataset_id)
    f = svc.frame(ds, frame_id, bool(s.submission))
    roi = frozen_course(db, s, settings)["roi"]
    out = {
        # Keep displayed truth indices identical to the evaluator's ROI subset.
        "truth": [
            t
            for t in f.get("truth", [])
            if all(roi[i] <= t["center"][i] <= roi[i + 3] for i in range(3))
        ],
        "labelled": ds.manifest_json.get("labelled", False),
        "objects": [],
    }
    if run_id:
        r = svc.run_record(db, s, run_id)
        if (
            r.dataset_id != ds.id
            or frame_id not in r.snapshot_json.get("frame_ids", [])
            or (r.kind == "ASSESS" and not s.submission)
        ):
            raise NotFoundError("该运行没有可访问的帧结果")
        a = algorithm or r.snapshot_json.get("algorithm")
        v = r.snapshot_json["frames"][frame_id].get(a)
        if v:
            out.update(
                {k: v[k] for k in ("objects", "duration_ms", "point_count") if k in v}
            )
        metric = r.snapshot_json.get("metrics", {}).get(a, {})
        out["evaluation"] = next(
            (x for x in metric.get("frames", []) if x["frame_id"] == frame_id), None
        )
    return out


@router.post("/datasets", response_model=dict)
def create_dataset(
    session_id: int,
    payload: DatasetCreate,
    db: Session = Depends(get_db),
    user: User = Depends(student),
    settings: Settings = Depends(get_app_settings),
):
    svc, s = context(session_id, db, user, settings, True)
    svc.idle(db, s)
    c = frozen_course(db, s, settings)
    files = [x.model_dump() for x in payload.files]
    names = [f["name"] for f in files]
    size = sum(f["size_bytes"] for f in files)
    if len(names) != len(set(names)) or not any(
        n.endswith((".db3", ".mcap")) for n in names
    ):
        raise DomainValidationError(
            "INVALID_BAG", "请选择完整 Bag 文件，文件名不能重复"
        )
    if size > c["max_dataset_bytes"]:
        raise DomainValidationError("DATASET_TOO_LARGE", "数据集超过课程容量限制")
    if shutil.disk_usage(svc.root).free < size + c["min_free_bytes"]:
        raise DomainValidationError("DISK_SPACE_LOW", "磁盘空间不足")
    did = uuid.uuid4().hex
    path = svc.root / "datasets" / did / "upload"
    path.mkdir(parents=True)
    ds = PerceptionDataset(
        id=did,
        session_id=s.id,
        name=payload.name,
        source="upload",
        status="UPLOADING",
        manifest_json={"files": files, "upload_path": str(path)},
    )
    db.add(ds)
    audit(
        db,
        action="EXP06_IMPORT_STARTED",
        user_id=user.id,
        session_id=s.id,
        detail={"dataset_id": did},
    )
    db.commit()
    return dataset_out(ds)


@router.put("/datasets/{dataset_id}/files/{file_index}", response_model=dict)
async def upload(
    session_id: int,
    dataset_id: str,
    file_index: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(student),
    settings: Settings = Depends(get_app_settings),
):
    svc, s = context(session_id, db, user, settings, True)
    ds = svc.dataset(db, s, dataset_id)
    if ds.status != "UPLOADING":
        raise ConflictError("DATASET_SEALED", "数据集已封存")
    files = ds.manifest_json["files"]
    if not 0 <= file_index < len(files):
        raise NotFoundError("文件不存在")
    f = files[file_index]
    path = safe_path(svc.root, Path(ds.manifest_json["upload_path"]) / f["name"])
    tmp = path.with_suffix(path.suffix + ".uploading")
    digest = hashlib.sha256()
    size = 0
    if f.get("sha256"):
        return {"uploaded": True}
    try:
        stream = tmp.open("xb")
    except FileExistsError:
        raise ConflictError("UPLOAD_BUSY", "该文件正在上传")
    # Release SQLite's write lock while the client streams; reacquire before sealing.
    db.commit()
    try:
        with stream:
            async for chunk in request.stream():
                size += len(chunk)
                if size > f["size_bytes"]:
                    raise DomainValidationError(
                        "UPLOAD_SIZE_MISMATCH", "内容超过声明长度"
                    )
                if shutil.disk_usage(svc.root).free < len(chunk) + 536870912:
                    raise DomainValidationError(
                        "DISK_SPACE_LOW", "磁盘空间不足，上传已中止"
                    )
                stream.write(chunk)
                digest.update(chunk)
            stream.flush()
            os.fsync(stream.fileno())
        if size != f["size_bytes"]:
            raise DomainValidationError("UPLOAD_SIZE_MISMATCH", "上传不完整")
        db.expire_all()
        svc, s = context(session_id, db, user, settings, True)
        ds = svc.dataset(db, s, dataset_id)
        if ds.status != "UPLOADING":
            raise ConflictError("DATASET_SEALED", "数据集已封存")
        files = copy_files(ds.manifest_json["files"])
        files[file_index]["sha256"] = digest.hexdigest()
        os.replace(tmp, path)
        ds.manifest_json = {**ds.manifest_json, "files": files}
        audit(
            db,
            action="EXP06_FILE_UPLOADED",
            user_id=user.id,
            session_id=s.id,
            detail={"dataset_id": ds.id, "file_index": file_index},
        )
        db.commit()
    finally:
        tmp.unlink(missing_ok=True)
    return {"uploaded": True}


def copy_files(files):
    return [dict(f) for f in files]


@router.post("/datasets/{dataset_id}/commit", response_model=JobOut)
def commit(
    session_id: int,
    dataset_id: str,
    payload: Empty,
    db: Session = Depends(get_db),
    user: User = Depends(student),
    settings: Settings = Depends(get_app_settings),
):
    svc, s = context(session_id, db, user, settings, True)
    ds = svc.dataset(db, s, dataset_id)
    svc.idle(db, s)
    if ds.status not in ("UPLOADING", "FAILED", "INTERRUPTED"):
        raise ConflictError("DATASET_SEALED", "数据集已封存")
    m = ds.manifest_json
    if not m.get("files") or any(not f.get("sha256") for f in m["files"]):
        raise DomainValidationError("UPLOAD_INCOMPLETE", "文件尚未全部上传")
    hashes = {str(Path(m["upload_path"]) / f["name"]): f["sha256"] for f in m["files"]}
    svc.hashes(hashes)
    ds.status = "IMPORTING"
    return svc.enqueue(
        db,
        s,
        ds,
        "INSPECT",
        {"kind": "INSPECT", "upload_path": m["upload_path"], "file_hashes": hashes},
        user,
    )


@router.post("/datasets/{dataset_id}/stream", response_model=JobOut)
def select_stream(
    session_id: int,
    dataset_id: str,
    payload: ImportStream,
    db: Session = Depends(get_db),
    user: User = Depends(student),
    settings: Settings = Depends(get_app_settings),
):
    svc, s = context(session_id, db, user, settings, True)
    svc.idle(db, s)
    ds = svc.dataset(db, s, dataset_id)
    m = ds.manifest_json
    if ds.status not in ("INSPECTED", "FAILED", "INTERRUPTED"):
        raise ConflictError("DATASET_NOT_INSPECTED", "请先完成 Bag 检查")
    stream = next(
        (x for x in m.get("streams", []) if x["id"] == payload.stream_id), None
    )
    if not stream:
        raise NotFoundError("点云流不存在")
    ds.status = "IMPORTING"
    return svc.enqueue(
        db,
        s,
        ds,
        "IMPORT",
        {
            "kind": "IMPORT",
            "stream": stream,
            "upload_path": m["upload_path"],
            "file_hashes": m["file_hashes"],
            "course": frozen_course(db, s, settings),
        },
        user,
    )


@router.post("/retry", response_model=SessionOut)
def retry(
    session_id: int,
    payload: Empty,
    db: Session = Depends(get_db),
    user: User = Depends(student),
    settings: Settings = Depends(get_app_settings),
):
    from ..services.experiment import ExperimentService, EDITABLE_STATUSES
    from ..services.evidence import EvidenceService
    from ..services.calibration import lock_session
    from ..models import Evidence, ExperimentSession
    from sqlalchemy import select

    lock_session(db, session_id)
    svc, old = context(session_id, db, user, settings)
    preparation_only = (
        not frozen_course(db, old, settings).get("release")
        and svc.capabilities()["preset_ready"]
    )
    if not old.submission and not preparation_only:
        raise ConflictError("SESSION_NOT_SUBMITTED", "当前实验尚未提交")
    if preparation_only:
        svc.idle(db, old)
    existing = db.scalar(
        select(ExperimentSession)
        .join(Evidence, Evidence.session_id == ExperimentSession.id)
        .where(
            ExperimentSession.student_id == old.student_id,
            ExperimentSession.experiment_code == "EXP06",
            ExperimentSession.status.in_(EDITABLE_STATUSES),
            Evidence.evidence_type == "PERCEPTION_RETRY",
            Evidence.json_data["previous_session_id"].as_integer() == old.id,
        )
        .order_by(ExperimentSession.created_at.desc())
    )
    if existing is not None:
        return session_out(existing)
    s = ExperimentService(settings).create_or_continue(
        db,
        experiment_code="EXP06",
        vehicle_code=None,
        user=user,
        new_attempt=True,
        enrollment_id=old.enrollment_id,
        retry_of_session_id=old.id,
        defer_commit=True,
    )
    if not latest_evidence(db, s.id, "PERCEPTION_RETRY"):
        EvidenceService.create(
            db,
            session_id=s.id,
            evidence_type="PERCEPTION_RETRY",
            source="student_retry",
            data={"previous_session_id": old.id},
        )
        audit(
            db,
            action="EXP06_RETRY",
            session_id=s.id,
            user_id=user.id,
            detail={"previous_session_id": old.id},
        )
        db.commit()
    return session_out(s)
