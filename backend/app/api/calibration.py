from __future__ import annotations

import hashlib
import os
import shutil
import time
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..calibration_schemas import (CaptureRequest, ConfigurationOut, ConfigurationRequest, DatasetCreate, DatasetOut, FramesOut, InspectRequest, JobOut, OverviewOut, RecordedBagOut, RunRequest, SelectionOut, SelectionRequest, UploadOut)
from ..config import Settings
from ..dependencies import get_app_settings, get_current_user, get_db, require_roles
from ..enums import Role
from ..errors import ConflictError, DomainValidationError, NotFoundError, ServiceUnavailableError
from ..models import CalibrationDataset, CalibrationJob, User
from ..schemas import SessionOut
from ..services.calibration import ACTIVE, CalibrationService, dataset_out, job_out, public_course, frozen_course, safe_path
from ..services.common import audit
from ..services.workbench import WorkbenchService
from ..workbench_schemas import WorkbenchLaunchRequest, WorkbenchLaunchOut
from .serializers import session_out

router = APIRouter(prefix='/sessions/{session_id}/calibration', tags=['calibration'])
student = require_roles(Role.STUDENT)

@router.post('/workbench', response_model=WorkbenchLaunchOut)
def open_workbench(session_id: int, request: Request, payload: WorkbenchLaunchRequest, db: Session = Depends(get_db),
                   user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    from .calibration_workspace import desktop_local
    from ..errors import ForbiddenError
    if not desktop_local(request): raise ForbiddenError('客户端只能在教学机本机打开；请使用 Web 工作台')
    return WorkbenchService(settings).launch(db, session_id, user)

@router.get('/workbench/{launch_id}', response_model=WorkbenchLaunchOut)
def workbench_status(session_id: int, launch_id: str, db: Session = Depends(get_db),
                     user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    return WorkbenchService(settings).status(db, session_id, launch_id, user)

@router.get('', response_model=OverviewOut)
def overview(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    return service.overview(db, service.session(db, session_id, user))

@router.get('/course', response_model=dict)
def course(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    return public_course(frozen_course(db, service.session(db, session_id, user), settings))

@router.post('/configuration', response_model=ConfigurationOut)
def configure(session_id: int, payload: ConfigurationRequest, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    return service.configure(db, service.session(db, session_id, user, edit=True), payload.model_dump(), user)

@router.post('/datasets', response_model=DatasetOut)
def create_dataset(session_id: int, payload: DatasetCreate, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    ds = service.create_dataset(db, service.session(db, session_id, user, edit=True), payload.name, [f.model_dump() for f in payload.files], user)
    return dataset_out(ds)

@router.get('/recorded-bags', response_model=list[RecordedBagOut])
def recorded_bags(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    session = service.session(db, session_id, user)
    return service.recorded_bags(db, session)

@router.post('/recorded-bags/{capture_id}/use', response_model=DatasetOut)
def use_recorded_bag(session_id: int, capture_id: int, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    session = service.session(db, session_id, user, edit=True)
    return dataset_out(service.import_recorded_bag(db, session, capture_id, user))

@router.put('/datasets/{dataset_id}/files/{file_index}', response_model=UploadOut)
async def upload(session_id: int, dataset_id: str, file_index: int, request: Request, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    session = service.session(db, session_id, user, edit=True)
    from ..services.experiment import ExperimentService
    ExperimentService._ensure_editable(session)
    ds = service.dataset(db, session, dataset_id)
    if ds.status != 'UPLOADING':
        raise ConflictError('DATASET_SEALED', '数据集已封存')
    manifest = ds.manifest_json
    files = [dict(f) for f in manifest['files']]
    if not 0 <= file_index < len(files):
        raise NotFoundError('上传文件不存在')
    info = files[file_index]
    if info.get('sha256'):
        db.commit()
        return {'uploaded': True}
    path = safe_path(service.root, Path(ds.storage_path) / info['name'])
    pending = path.with_name(path.name + '.uploading')
    total, digest = 0, hashlib.sha256()
    try:
        # Exclusive creation prevents simultaneous requests from corrupting a file.
        output = pending.open('xb')
    except FileExistsError as exc:
        raise ConflictError('UPLOAD_BUSY', '该文件正在上传') from exc
    db.commit()  # Release the write lock during streaming so the editor can renew.
    try:
        with output:
            async for chunk in request.stream():
                total += len(chunk)
                if total > info['size_bytes']:
                    raise DomainValidationError('UPLOAD_SIZE_MISMATCH', '上传内容超过声明大小')
                if shutil.disk_usage(service.root).free < len(chunk) + 256 * 1024**2:
                    raise DomainValidationError('DISK_SPACE_LOW', '磁盘剩余空间不足，上传已中止，可释放空间后重试')
                output.write(chunk)
                digest.update(chunk)
            output.flush()
            os.fsync(output.fileno())
        if total != info['size_bytes']:
            raise DomainValidationError('UPLOAD_SIZE_MISMATCH', '上传不完整，请重试')
        # Authentication/ownership and editable state must still hold after a long upload.
        db.expire_all()
        session = service.session(db, session_id, user, edit=True)
        ds = service.dataset(db, session, dataset_id)
        if ds.status != 'UPLOADING':
            raise ConflictError('DATASET_SEALED', '数据集已封存')
        files = [dict(f) for f in ds.manifest_json['files']]
        os.replace(pending, path)
        files[file_index]['sha256'] = digest.hexdigest()
        ds.manifest_json = {**ds.manifest_json, 'files': files}
        audit(db, action='CALIBRATION_FILE_UPLOADED', user_id=user.id, session_id=session_id, detail={'dataset_id': dataset_id, 'file_index': file_index, 'size_bytes': total})
        db.commit()
    finally:
        pending.unlink(missing_ok=True)
    return {'uploaded': True}

@router.post('/datasets/{dataset_id}/commit', response_model=DatasetOut)
def commit_dataset(session_id: int, dataset_id: str, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    session = service.session(db, session_id, user, edit=True)
    return dataset_out(service.commit_dataset(db, session, service.dataset(db, session, dataset_id), user))

@router.post('/datasets/{dataset_id}/inspect', response_model=JobOut)
def inspect_dataset(session_id: int, dataset_id: str, payload: InspectRequest, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    session = service.session(db, session_id, user, edit=True)
    return job_out(service.inspect(db, session, service.dataset(db, session, dataset_id), payload.stream_id, user))

@router.get('/datasets/{dataset_id}/frames', response_model=FramesOut)
def frames(session_id: int, dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    ds = service.dataset(db, service.session(db, session_id, user), dataset_id)
    return {'frames': ds.inspection_json.get('frames', []), 'summary': ds.inspection_json.get('summary', {})}

@router.get('/datasets/{dataset_id}/frames/{frame_id}/image')
def frame_image(session_id: int, dataset_id: str, frame_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    ds = service.dataset(db, service.session(db, session_id, user), dataset_id)
    frame = next((f for f in ds.inspection_json.get('frames', []) if f['id'] == frame_id), None)
    if not frame or not frame.get('image_path'):
        raise NotFoundError('图像不可用')
    path = safe_path(service.root, frame['image_path'])
    if not path.is_file():
        raise NotFoundError('图像文件不存在')
    return FileResponse(path, media_type='image/png', headers={'Cache-Control': 'private, no-store'})

@router.post('/selection', response_model=SelectionOut)
def selection(session_id: int, payload: SelectionRequest, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    session = service.session(db, session_id, user, edit=True)
    return service.select_frames(db, session, service.dataset(db, session, payload.dataset_id), payload.frame_ids, user)

@router.post('/runs', response_model=JobOut)
def run(session_id: int, payload: RunRequest, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    session = service.session(db, session_id, user, edit=True)
    return job_out(service.run(db, session, service.dataset(db, session, payload.dataset_id), user))

@router.post('/captures', response_model=JobOut)
def capture(session_id: int, payload: CaptureRequest, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    session = service.session(db, session_id, user, edit=True)
    return job_out(service.capture(db, session, payload.camera_id, payload.duration_sec, user))

@router.get('/jobs/{job_id}', response_model=JobOut)
def get_job(session_id: int, job_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    return job_out(service.job(db, service.session(db, session_id, user), job_id))

@router.post('/jobs/{job_id}/stop', response_model=JobOut)
def stop_job(session_id: int, job_id: str, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    job = service.job(db, service.session(db, session_id, user, edit=True), job_id)
    if job.kind != 'CAPTURE' or job.status != 'RUNNING':
        raise ConflictError('CAPTURE_NOT_RUNNING', '只有正在录制的任务可以停止并保存')
    job.stop_requested = True
    audit(db, action='CALIBRATION_CAPTURE_STOP_REQUESTED', user_id=user.id, session_id=session_id, detail={'job_id': job.id})
    db.commit()
    return job_out(job)

@router.post('/jobs/{job_id}/cancel', response_model=JobOut)
def cancel_job(session_id: int, job_id: str, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    job = service.job(db, service.session(db, session_id, user, edit=True), job_id)
    if job.status in ACTIVE:
        job.cancel_requested = True
        if job.status == 'QUEUED':
            from ..models import utcnow
            job.status, job.completed_at, job.stage = 'CANCELLED', utcnow(), '已取消'
            if job.kind != 'CALIBRATE':
                ds = db.get(CalibrationDataset, job.dataset_id)
                ds.status, ds.error = 'FAILED', '任务已取消'
        audit(db, action='CALIBRATION_JOB_CANCEL_REQUESTED', user_id=user.id, session_id=session_id, detail={'job_id': job.id})
        db.commit()
    db.commit()
    return job_out(job)

@router.get('/jobs/{job_id}/preview')
def preview(session_id: int, job_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    job = service.job(db, service.session(db, session_id, user), job_id)
    path = safe_path(service.root, service.root / 'jobs' / job.id / 'preview.jpg')
    if job.kind != 'CAPTURE' or job.status != 'RUNNING' or not path.is_file():
        raise NotFoundError('实时预览尚未就绪')
    if time.time() - path.stat().st_mtime > 5:
        raise ServiceUnavailableError('PREVIEW_STALE', '相机预览已过期')
    return FileResponse(path, media_type='image/jpeg', headers={'Cache-Control': 'no-store'})

@router.get('/jobs/{job_id}/artifacts/{artifact_id}')
def artifact(session_id: int, job_id: str, artifact_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    service = CalibrationService(settings)
    job = service.job(db, service.session(db, session_id, user), job_id)
    raw = (job.result_json or {}).get('artifacts', {}).get(artifact_id)
    if job.status != 'SUCCEEDED' or not raw:
        raise NotFoundError('本次任务没有该产物')
    path = safe_path(service.root, raw)
    if not path.is_file():
        raise NotFoundError('产物文件不存在')
    expected = job.result_json.get('file_hashes', {}).get(str(path))
    service.check_hashes({str(path): expected})
    return FileResponse(path, filename=path.name)

@router.post('/retry', response_model=SessionOut)
def retry(session_id: int, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    from ..services.experiment import ExperimentService
    from ..services.evidence import EvidenceService
    service = CalibrationService(settings)
    old = service.session(db, session_id, user)
    if old.submission is None:
        raise ConflictError('SESSION_NOT_SUBMITTED', '当前实验尚未提交，请继续当前实验')
    session = ExperimentService(settings).create_or_continue(db, experiment_code='EXP04', vehicle_code=old.vehicle.code if old.vehicle else None, user=user, retry_of_session_id=old.id, enrollment_id=old.enrollment_id)
    from ..services.calibration import latest_evidence
    if not latest_evidence(db, session.id, 'CALIBRATION_RETRY'):
        EvidenceService.create(db, session_id=session.id, evidence_type='CALIBRATION_RETRY', source='student_retry', data={'previous_session_id': old.id})
        audit(db, action='CALIBRATION_RETRY_CREATED', user_id=user.id, session_id=session.id, detail={'previous_session_id': old.id})
        db.commit()
    return session_out(session)
