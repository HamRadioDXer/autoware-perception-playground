"""Authenticated EXP10 teaching endpoints, bounded personal ZIP import."""
import asyncio
import errno
import json
import shutil
import uuid
from pathlib import Path
from fastapi import APIRouter, Depends, Request, Query
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session
from ..config import Settings
from ..dependencies import get_db, get_current_user, get_app_settings, require_roles
from ..enums import Role
from ..models import User
from ..errors import DomainValidationError, NotFoundError
from ..meteor_schemas import Empty, Parameters, RunRequest, Comparison, Overview
from ..meteor_course import extract_model, UPLOAD_LIMIT, sandbox_ready, disk_reserve
from ..meteor_stream import live_index, public_frame, frame_record, asset_entries
from ..services.meteor import MeteorService, job_out, run_out
from ..services.common import audit

router = APIRouter(tags=['meteor'])
student = require_roles(Role.STUDENT)
base = '/sessions/{session_id}/meteor'


def context(sid, db, user, settings, edit=False):
    svc = MeteorService(settings)
    return svc, svc.session(db, sid, user, edit)


@router.get('/experiments/EXP10/availability')
def availability(settings: Settings = Depends(get_app_settings), user: User = Depends(get_current_user)):
    enabled, reason = sandbox_ready(settings)
    return {'enabled': enabled, 'reason': reason}


@router.get(base, response_model=Overview)
@router.get(base + '/overview', response_model=Overview)
def overview(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    return svc.overview(db, s)


@router.get(base + '/models')
def models(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    return svc.models(db, s)


@router.post(base + '/models/{model_id}/publish')
def publish_model(session_id: int, model_id: str, payload: Empty, db: Session = Depends(get_db), user: User = Depends(require_roles(Role.ADMIN)), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    return svc.publish_model(db, s, model_id, user)


@router.post(base + '/preset', response_model=Overview)
def preset(session_id: int, payload: Empty, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    return svc.bind_preset(db, s, user)


@router.put(base + '/parameters', response_model=Overview)
def parameters(session_id: int, payload: Parameters, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    return svc.configure(db, s, payload.model_dump(), user)


@router.post(base + '/runs')
@router.post(base + '/jobs')
def run(session_id: int, payload: RunRequest, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    return svc.run(db, s, payload.model_dump(), user)


@router.post(base + '/models')
async def upload_model(session_id: int, request: Request, name: str = Query(default='我的 METEOR 模型', min_length=1, max_length=128), db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    svc.idle(db, s)
    svc.execution_ready()
    if not svc.parameters(db, s):
        raise DomainValidationError('DATASET_REQUIRED', '请先选择课程数据')
    revision = s.revision
    db.rollback()  # Never hold the SQLite write lock while uploading.
    if request.headers.get('content-type', '').split(';')[0] not in {'application/zip', 'application/octet-stream'}:
        raise DomainValidationError('MODEL_UPLOAD_TYPE', '请上传 ZIP 二进制内容')
    try:
        claimed_size = int(request.headers.get('content-length') or 0)
    except ValueError as exc:
        raise DomainValidationError('MODEL_UPLOAD_SIZE', '上传大小无效') from exc
    if claimed_size < 0:
        raise DomainValidationError('MODEL_UPLOAD_SIZE', '上传大小无效')
    if claimed_size > UPLOAD_LIMIT:
        raise DomainValidationError('MODEL_TOO_LARGE', '模型压缩包上限为 512 MiB')
    mid = uuid.uuid4().hex
    directory = settings.data_root / 'meteor/uploads'
    directory.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(directory).free < settings.meteor_free_disk_bytes + 1536 * 1024**2:
        raise DomainValidationError('MODEL_DISK_SPACE', '模型导入空间不足，请联系管理员整理材料空间')
    temporary = directory / (mid + '.part')
    destination = settings.data_root / 'meteor/models' / mid
    total, committed = 0, False
    try:
        with temporary.open('xb') as output:
            async for chunk in request.stream():
                total += len(chunk)
                if total > UPLOAD_LIMIT:
                    raise DomainValidationError('MODEL_TOO_LARGE', '模型压缩包上限为 512 MiB')
                # Bound each write even if ASGI delivers a large buffered chunk;
                # concurrent students must not spend the native-job reserve.
                for start in range(0, len(chunk), 1024 * 1024):
                    piece = memoryview(chunk)[start:start + 1024 * 1024]
                    disk_reserve(directory, settings.meteor_free_disk_bytes, len(piece))
                    output.write(piece)
        package = await asyncio.to_thread(extract_model, temporary, destination, settings.meteor_free_disk_bytes)
        svc, s = context(session_id, db, user, settings, True)
        svc.revision(s, revision)
        result = svc.import_model(db, s, user, mid, name, package)
        committed = True
        return result
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise DomainValidationError('MODEL_DISK_SPACE', '模型上传期间磁盘空间不足，未完成材料已清理') from exc
        raise DomainValidationError('MODEL_STORAGE_FAILED', '模型材料无法保存，请联系管理员检查存储') from exc
    finally:
        temporary.unlink(missing_ok=True)
        if not committed:
            shutil.rmtree(destination, ignore_errors=True)


@router.post(base + '/comparisons', response_model=Overview)
def comparison(session_id: int, payload: Comparison, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    return svc.compare(db, s, payload.model_dump(), user)


@router.get(base + '/jobs/{job_id}')
def job_status(session_id: int, job_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    return job_out(svc.job(db, s, job_id))


@router.post(base + '/jobs/{job_id}/cancel')
def cancel(session_id: int, job_id: str, payload: Empty, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    # Disabling new EXP10 work must not prevent an owner stopping existing work.
    svc, s = context(session_id, db, user, settings)
    from ..services.calibration import lock_session
    from ..services.experiment import ExperimentService
    lock_session(db, s.id)
    ExperimentService._ensure_editable(s)
    j = svc.job(db, s, job_id)
    if j.status in ('QUEUED', 'RUNNING'):
        j.cancel_requested = True
        if j.status == 'QUEUED':
            svc.fail_job(db, j, 'CANCELLED', '任务在开始前取消')
        audit(db, action='EXP10_CANCEL', user_id=user.id, session_id=s.id, detail={'job_id': j.id})
        db.commit()
    return job_out(j)


@router.get(base + '/jobs/{job_id}/log')
def job_log(session_id: int, job_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    j = svc.job(db, s, job_id)
    path = svc.root / 'jobs' / j.id / 'runtime.log'
    text = j.error or '任务尚未产生日志'
    if path.is_file():
        with path.open('rb') as handle:
            handle.seek(max(0, path.stat().st_size - 65536))
            text = handle.read(65536).decode('utf-8', errors='replace')
    for root in (settings.data_root, settings.meteor_model_root, settings.meteor_dataset_root, settings.meteor_plugin_root):
        text = text.replace(str(root), '[材料目录]')
    return Response(text, media_type='text/plain', headers={'Cache-Control': 'private, no-store'})


@router.get(base + '/jobs/{job_id}/frames')
def frames(session_id: int, job_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    j = svc.job(db, s, job_id)
    live = live_index(settings, j)
    return {'status': j.status, 'completed_frames': live['completed_frames'], 'total_frames': live['total_frames'],
            'frames': [{'id': f['id'], 'index': index} for index, f in enumerate(live['frames'])],
            'partial_unavailable': live.get('partial_unavailable', False), 'partial_message': live.get('partial_message', ''),
            'scorable': j.status == 'SUCCEEDED'}


@router.get(base + '/runs/{run_id}/frames')
def run_frames(session_id: int, run_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    r = svc.run_record(db, s, run_id)
    return frames(session_id, r.job_id, db, user, settings)


@router.get(base + '/jobs/{job_id}/frames/{frame_id}')
def frame(session_id: int, job_id: str, frame_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    return public_frame(settings, svc.job(db, s, job_id), frame_id)


@router.get(base + '/jobs/{job_id}/frames/{frame_id}/assets/{asset_id}')
def asset(session_id: int, job_id: str, frame_id: str, asset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    j = svc.job(db, s, job_id)
    _, _, data = frame_record(settings, j, frame_id)
    _, entries = asset_entries(settings, j, data)
    path = entries.get(asset_id)
    if path is None:
        raise NotFoundError('显示材料不存在')
    from ..calibration_runtime import sha256_file
    native = svc.root / 'jobs' / j.id / 'native'
    if data.get('asset_hashes', {}).get(str(path.relative_to(native))) != sha256_file(path):
        raise DomainValidationError('FRAME_ASSET_CHANGED', '显示材料哈希发生变化')
    return FileResponse(path, headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})


@router.get(base + '/runs/{run_id}/download')
def download(session_id: int, run_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    r = svc.run_record(db, s, run_id)
    svc.verify_run(db, s, r)
    result = {'run': run_out(r), 'frames': [public_frame(settings, svc.job(db, s, r.job_id), f) for f in r.snapshot_json['frame_ids']]}
    return Response(json.dumps(result, ensure_ascii=False, default=str), media_type='application/json', headers={'Content-Disposition': f'attachment; filename="EXP10-{r.id}.json"'})


@router.post(base + '/retry')
def retry(session_id: int, payload: Empty, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    from ..services.experiment import ExperimentService
    from .serializers import session_out
    svc, s = context(session_id, db, user, settings)
    svc.enabled()
    if not s.submission:
        raise DomainValidationError('SUBMISSION_REQUIRED', '提交后才能创建关联补做')
    return session_out(ExperimentService(settings).create_or_continue(db, user=user, experiment_code='EXP10', vehicle_code=s.vehicle.code if s.vehicle else None, retry_of_session_id=s.id, enrollment_id=s.enrollment_id))
