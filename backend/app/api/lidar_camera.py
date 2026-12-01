from __future__ import annotations
import hashlib
import os
import shutil
import time
from pathlib import Path
from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from ..config import Settings
from ..dependencies import get_app_settings, get_current_user, get_db, require_roles
from ..enums import Role
from ..errors import ConflictError, DomainValidationError, NotFoundError, ServiceUnavailableError
from ..models import User
from ..lidar_camera_schemas import ConfigurationRequest, DatasetCreate, SceneRequest, CaptureRequest, Empty, OverviewOut, LidarCameraRecordedBagOut, IntrinsicSourceOut, CaptureCameraOut
from ..calibration_schemas import DatasetOut, JobOut, UploadOut
from ..schemas import SessionOut
from ..services.lidar_camera import LidarCameraService
from ..services.calibration import ACTIVE, dataset_out, job_out, safe_path, latest_evidence
from ..services.common import audit
from ..services.workbench import WorkbenchService
from ..workbench_schemas import WorkbenchLaunchOut, WorkbenchLaunchRequest
from .serializers import session_out
router=APIRouter(prefix='/sessions/{session_id}/lidar-camera',tags=['lidar-camera'])
student=require_roles(Role.STUDENT)

@router.get('/intrinsic-sources', response_model=list[IntrinsicSourceOut])
def intrinsic_sources(session_id:int,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    from ..services.lidar_camera_single import intrinsic_sources
    service=LidarCameraService(settings)
    return intrinsic_sources(service,db,service.session(db,session_id,user))

@router.get('/capture-cameras', response_model=list[CaptureCameraOut])
def capture_cameras(session_id:int,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    from ..services.calibration import frozen_course
    service=LidarCameraService(settings)
    course=frozen_course(db,service.session(db,session_id,user),settings)
    states={}
    if settings.camera_check_provider == 'native_hub':
        from ..native_camera_checks import profile, _read
        cfg=profile(settings)
        states={f"camera{c['id'][-1]}":_read(settings,c,cfg) for c in cfg['channels']}
    return [dict(id=r['id'],name=r['name'],resolution=course['resolution'],raw_image=True,
                 available=states.get(r['camera_id'],{}).get('online'),
                 reason=None if states.get(r['camera_id'],{}).get('online') else states.get(r['camera_id'],{}).get('detail')) for r in course['rigs']]

@router.post('/single-scene-workflow', response_model=OverviewOut)
def single_scene_workflow(session_id:int,payload:Empty,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    service=LidarCameraService(settings)
    return service.upgrade_workflow(db,service.session(db,session_id,user,edit=True),user)

@router.get('/cameras/{camera_id}/preview')
def live_preview(session_id:int,camera_id:str,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    from ..services.calibration import frozen_course
    from .calibration_workspace import camera_status
    service=LidarCameraService(settings)
    course=frozen_course(db,service.session(db,session_id,user),settings)
    rigs=course['rigs']
    cameras=[dict(id=r['id'],name=r['name'],topic=r['camera_topic'],msg_type=r['camera_msg_type']) for r in rigs]
    status=camera_status(settings,{**course,'cameras':cameras},camera_id)
    if status['state']!='ONLINE': raise ServiceUnavailableError('PREVIEW_UNAVAILABLE',status['reason'])
    root=settings.data_root/'calibration'/'previews'
    return FileResponse(safe_path(root,root/(camera_id+'.jpg')),media_type='image/jpeg',headers={'Cache-Control':'no-store'})

@router.get('',response_model=OverviewOut)
def overview(session_id:int,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    service=LidarCameraService(settings)
    return service.overview(db,service.session(db,session_id,user))

@router.get('/course',response_model=dict)
def course(session_id:int,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    from ..services.calibration import frozen_course,public_course
    service=LidarCameraService(settings)
    return public_course(frozen_course(db,service.session(db,session_id,user),settings))

@router.post('/configuration',response_model=dict)
def configure(session_id:int,payload:ConfigurationRequest,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    service=LidarCameraService(settings)
    from ..services.calibration import public_evidence
    return public_evidence('LIDAR_CAMERA_CONFIGURATION',service.configure(db,service.session(db,session_id,user,edit=True),payload.model_dump(),user))

@router.post('/datasets',response_model=DatasetOut)
def dataset(session_id:int,payload:DatasetCreate,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    service=LidarCameraService(settings)
    return dataset_out(service.create_dataset(db,service.session(db,session_id,user,edit=True),payload.name,[f.model_dump() for f in payload.files],user))

@router.get('/recorded-bags', response_model=list[LidarCameraRecordedBagOut])
def recorded_bags(session_id:int,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    service=LidarCameraService(settings)
    return service.recorded_bags(db,service.session(db,session_id,user))

@router.post('/recorded-bags/{capture_id}/use', response_model=DatasetOut)
def use_recorded_bag(session_id:int,capture_id:int,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    service=LidarCameraService(settings)
    session=service.session(db,session_id,user,edit=True)
    return dataset_out(service.import_recorded_bag(db,session,capture_id,user))

@router.post('/datasets/{dataset_id}/commit',response_model=DatasetOut)
def commit(session_id:int,dataset_id:str,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    service=LidarCameraService(settings)
    session=service.session(db,session_id,user,edit=True)
    return dataset_out(service.commit_dataset(db,session,service.dataset(db,session,dataset_id),user))

@router.post('/scenes',response_model=JobOut)
def scene(session_id:int,payload:SceneRequest,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    service=LidarCameraService(settings)
    return job_out(service.assign_scene(db,service.session(db,session_id,user,edit=True),payload.model_dump(),user))

@router.post('/captures',response_model=JobOut)
def capture(session_id:int,payload:CaptureRequest,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    service=LidarCameraService(settings)
    return job_out(service.capture(db,service.session(db,session_id,user,edit=True),payload.model_dump(),user))

@router.post('/runs',response_model=JobOut)
def run(session_id:int,payload:Empty,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    service=LidarCameraService(settings)
    return job_out(service.run(db,service.session(db,session_id,user,edit=True),user))

@router.get('/jobs/{job_id}',response_model=JobOut)
def job(session_id:int,job_id:str,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    service=LidarCameraService(settings)
    return job_out(service.job(db,service.session(db,session_id,user),job_id))

@router.post('/jobs/{job_id}/{action}',response_model=JobOut)
def control(session_id:int,job_id:str,action:str,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    from ..calibration_worker import CalibrationWorker
    service=LidarCameraService(settings)
    item=service.job(db,service.session(db,session_id,user,edit=True),job_id)
    if action=='stop':
        if item.kind!='LC_CAPTURE' or item.status!='RUNNING':
            raise ConflictError('CAPTURE_NOT_RUNNING','只有正在录制的任务可以停止并保存')
        item.stop_requested=True
    elif action=='cancel':
        if item.status in ACTIVE:
            item.cancel_requested=True
            if item.status=='QUEUED':
                CalibrationWorker.fail(db,item,'CANCELLED','任务已取消')
    else:
        raise NotFoundError('未知任务操作')
    audit(db,action='EXP05_JOB_'+action.upper(),user_id=user.id,session_id=session_id,detail={'job_id':job_id})
    db.commit()
    return job_out(item)

@router.get('/jobs/{job_id}/preview')
def preview(session_id:int,job_id:str,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    service=LidarCameraService(settings)
    item=service.job(db,service.session(db,session_id,user),job_id)
    path=safe_path(service.root,service.root/'jobs'/job_id/'preview.jpg')
    if item.kind!='LC_CAPTURE' or item.status!='RUNNING' or not path.is_file():
        raise NotFoundError('实时预览尚未就绪')
    if time.time()-path.stat().st_mtime>5:
        raise ServiceUnavailableError('PREVIEW_STALE','相机预览已过期')
    return FileResponse(path,media_type='image/jpeg',headers={'Cache-Control':'no-store'})

@router.get('/jobs/{job_id}/artifacts/{artifact_id}')
def artifact(session_id:int,job_id:str,artifact_id:str,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    service=LidarCameraService(settings)
    item=service.job(db,service.session(db,session_id,user),job_id)
    raw=item.result_json.get('artifacts',{}).get(artifact_id)
    if item.status!='SUCCEEDED' or not raw:
        raise NotFoundError('本次任务没有该产物')
    path=safe_path(service.root,raw)
    service.check_hashes({str(path):item.result_json.get('file_hashes',{}).get(str(path))})
    return FileResponse(path,filename=path.name,headers={'Cache-Control':'private, no-store'})

@router.post('/workbench',response_model=WorkbenchLaunchOut)
def workbench(session_id:int,payload:WorkbenchLaunchRequest,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    LidarCameraService(settings).session(db,session_id,user)
    return WorkbenchService(settings).launch(db,session_id,user)

@router.get('/workbench/{launch_id}',response_model=WorkbenchLaunchOut)
def workbench_status(session_id:int,launch_id:str,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    LidarCameraService(settings).session(db,session_id,user)
    return WorkbenchService(settings).status(db,session_id,launch_id,user)

@router.post('/retry',response_model=SessionOut)
def retry(session_id:int,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    from ..services.experiment import ExperimentService
    from ..services.evidence import EvidenceService
    old=LidarCameraService(settings).session(db,session_id,user)
    if old.submission is None:
        raise ConflictError('SESSION_NOT_SUBMITTED','当前实验尚未提交，请继续当前实验')
    session=ExperimentService(settings).create_or_continue(db,experiment_code='EXP05',vehicle_code=old.vehicle.code if old.vehicle else None,user=user, retry_of_session_id=old.id, enrollment_id=old.enrollment_id)
    if not latest_evidence(db,session.id,'LIDAR_CAMERA_RETRY'):
        EvidenceService.create(db,session_id=session.id,evidence_type='LIDAR_CAMERA_RETRY',source='student_retry',data={'previous_session_id':old.id})
        audit(db,action='EXP05_RETRY_CREATED',user_id=user.id,session_id=session.id,detail={'previous_session_id':old.id})
        db.commit()
    return session_out(session)

@router.put('/datasets/{dataset_id}/files/{file_index}', response_model=UploadOut)
async def upload(session_id: int, dataset_id: str, file_index: int, request: Request, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    service = LidarCameraService(settings)
    session = service.session(db, session_id, user)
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
        return {'uploaded': True}
    path = safe_path(service.root, Path(ds.storage_path) / info['name'])
    pending = path.with_name(path.name + '.uploading')
    total, digest = 0, hashlib.sha256()
    try:
        # Exclusive creation prevents simultaneous requests from corrupting a file.
        output = pending.open('xb')
    except FileExistsError as exc:
        raise ConflictError('UPLOAD_BUSY', '该文件正在上传') from exc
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
