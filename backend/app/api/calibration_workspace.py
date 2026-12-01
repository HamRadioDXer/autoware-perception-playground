from __future__ import annotations
import io, json, math, os, time, uuid, ipaddress
from pathlib import Path
from typing import Literal
from datetime import datetime
from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, Response
from pydantic import Field
from sqlalchemy.orm import Session
from ..calibration_schemas import Strict, CalibrationPlotsOut
from ..services.calibration_plots import chart_statistics
from ..dependencies import get_db, get_current_user, get_app_settings, require_roles
from ..enums import Role
from ..errors import ConflictError, NotFoundError, ForbiddenError, ServiceUnavailableError
from ..services.calibration import CalibrationService, safe_path, file_hash, frozen_course, lock_session
from ..services.calibration_workspace import public_workspace, acquire, renew_or_release, save_workspace

router = APIRouter(prefix='/sessions/{session_id}/calibration', tags=['calibration'])
student = require_roles(Role.STUDENT)

class WorkspaceInput(Strict):
    dataset_id: str | None = Field(default=None, max_length=64)
    frame_ids: list[int] = Field(default_factory=list, max_length=80)
    step: Literal['configure','data','select','validate','submit'] = 'select'

class WorkspaceOut(Strict):
    version: int
    dataset_id: str | None
    frame_ids: list[int]
    step: str
    needs_sync: bool
    editor_kind: str | None
    editor_expires_at: datetime | None

class EditorInput(Strict):
    kind: Literal['web','qt']

class EditorOut(WorkspaceOut):
    editor_token: str


def desktop_local(request):
    try:
        addresses = [request.client.host] + [v.strip() for v in request.headers.get('x-forwarded-for','').split(',') if v.strip()]
        return all(ipaddress.ip_address(v).is_loopback for v in addresses)
    except (ValueError, AttributeError): return False

@router.get('/workspace', response_model=WorkspaceOut)
def get_workspace(session_id:int, db:Session=Depends(get_db), user=Depends(get_current_user), settings=Depends(get_app_settings)):
    s=CalibrationService(settings).session(db, session_id, user)
    return public_workspace(db,s)

@router.put('/workspace', response_model=WorkspaceOut)
def put_workspace(session_id:int, payload:WorkspaceInput, db:Session=Depends(get_db), user=Depends(student), settings=Depends(get_app_settings)):
    svc=CalibrationService(settings); s=svc.session(db,session_id,user,edit=True)
    return save_workspace(db,s,payload.model_dump(),svc,user)

@router.post('/editor', response_model=EditorOut)
def get_editor(session_id:int,payload:EditorInput,db:Session=Depends(get_db),user=Depends(student),settings=Depends(get_app_settings)):
    lock_session(db,session_id)
    s=CalibrationService(settings).session(db,session_id,user)
    from ..services.experiment import ExperimentService
    ExperimentService._ensure_editable(s)
    return acquire(db,s,payload.kind,user)

@router.api_route('/editor', methods=['PUT','DELETE'], response_model=WorkspaceOut)
def change_editor(session_id:int,request:Request,db:Session=Depends(get_db),user=Depends(student),settings=Depends(get_app_settings)):
    lock_session(db,session_id)
    s=CalibrationService(settings).session(db,session_id,user)
    return renew_or_release(db,s,request.headers.get('X-Calibration-Editor'),request.method=='DELETE',user)

@router.get('/capabilities', response_model=dict)
def capabilities(session_id:int,request:Request,db:Session=Depends(get_db),user=Depends(get_current_user),settings=Depends(get_app_settings)):
    CalibrationService(settings).session(db,session_id,user)
    return {'desktop_local':desktop_local(request),'desktop_launch':desktop_local(request) and settings.workbench_launch_enabled}


def frame_for(svc,db,s,did,fid):
    ds=svc.dataset(db,s,did)
    f=next((v for v in ds.inspection_json.get('frames',[]) if v['id']==fid),None)
    if not f: raise NotFoundError('图像帧不存在')
    return ds,f

@router.get('/datasets/{dataset_id}/frames/{frame_id}/details', response_model=dict)
def details(session_id:int,dataset_id:str,frame_id:int,db:Session=Depends(get_db),user=Depends(get_current_user),settings=Depends(get_app_settings)):
    svc=CalibrationService(settings);s=svc.session(db,session_id,user)
    ds,f=frame_for(svc,db,s,dataset_id,frame_id)
    return {k:f.get(k) for k in ('id','width','height','corners','corner_count','sha256','split','reason','screen_zone','distance','tilts','blur')}

@router.get('/datasets/{dataset_id}/frames/{frame_id}/thumbnail')
def thumbnail(session_id:int,dataset_id:str,frame_id:int,db:Session=Depends(get_db),user=Depends(get_current_user),settings=Depends(get_app_settings)):
    from PIL import Image
    svc=CalibrationService(settings);s=svc.session(db,session_id,user)
    ds,f=frame_for(svc,db,s,dataset_id,frame_id)
    if not f.get('image_path'): raise NotFoundError('图像尚未生成')
    original=safe_path(svc.root,f['image_path'])
    if not original.is_file(): raise NotFoundError('原图文件缺失')
    expected=ds.inspection_json.get('file_hashes',{}).get(str(original))
    if expected: svc.check_hashes({str(original):expected})
    directory=svc.root/'thumbnails';directory.mkdir(exist_ok=True)
    name=__import__('hashlib').sha256((f['sha256']+':thumb-v1').encode()).hexdigest()+'.jpg'
    target=directory/name
    if not target.is_file():
        tmp=target.with_suffix('.'+uuid.uuid4().hex+'.tmp')
        try:
            with Image.open(original) as img:
                img.thumbnail((240,135));img.convert('RGB').save(tmp,format='JPEG',quality=80)
            os.replace(tmp,target)
        finally: tmp.unlink(missing_ok=True)
    return FileResponse(target,media_type='image/jpeg',headers={'Cache-Control':'private, max-age=60'})


def camera_status(settings, course, cid):
    c=next((x for x in course['cameras'] if x['id']==cid),None)
    if not c: raise NotFoundError('课程未配置这一路相机')
    root=settings.data_root/'calibration'/'previews'
    status={'id':cid,'name':c['name'],'state':'UNKNOWN','reason':'预览服务未就绪','width':None,'height':None}
    try:
        registered=json.loads((root/'channels.json').read_text())
        if registered.get(cid)!={k:c[k] for k in ('topic','msg_type')}:
            status['reason']='相机配置与本次课程不一致，请教师更新预览服务';return status
        p=safe_path(root,root/(cid+'.json'));img=safe_path(root,root/(cid+'.jpg'))
        meta=json.loads(p.read_text())
        status.update(width=meta['width'],height=meta['height'])
        age=time.time()-min(p.stat().st_mtime,img.stat().st_mtime)
        if age<0 or age>3: status.update(state='STALE',reason='相机没有新图像或数据已中断')
        elif [meta['width'],meta['height']]!=course['resolution']: status.update(state='INVALID',reason='图像分辨率与本次课程不符')
        else: status.update(state='ONLINE',reason='真实相机图像已到达')
    except (OSError,ValueError,KeyError): pass
    return status

@router.get('/cameras', response_model=list[dict])
def cameras(session_id:int,db:Session=Depends(get_db),user=Depends(get_current_user),settings=Depends(get_app_settings)):
    svc=CalibrationService(settings);s=svc.session(db,session_id,user);c=frozen_course(db,s,settings)
    return [camera_status(settings,c,x['id']) for x in c['cameras']]

@router.get('/cameras/{camera_id}/preview')
def camera_preview(session_id:int,camera_id:str,db:Session=Depends(get_db),user=Depends(get_current_user),settings=Depends(get_app_settings)):
    svc=CalibrationService(settings);s=svc.session(db,session_id,user);c=frozen_course(db,s,settings)
    status=camera_status(settings,c,camera_id)
    if status['state']!='ONLINE': raise ServiceUnavailableError('PREVIEW_UNAVAILABLE',status['reason'])
    root=settings.data_root/'calibration'/'previews'
    return FileResponse(safe_path(root,root/(camera_id+'.jpg')),media_type='image/jpeg',headers={'Cache-Control':'no-store'})

@router.get('/jobs/{job_id}/plots', response_model=CalibrationPlotsOut)
def plots(session_id:int,job_id:str,db:Session=Depends(get_db),user=Depends(get_current_user),settings=Depends(get_app_settings)):
    svc=CalibrationService(settings);s=svc.session(db,session_id,user);job=svc.job(db,s,job_id)
    if job.status!='SUCCEEDED' or job.kind!='CALIBRATE': raise NotFoundError('标定结果尚未就绪')
    artifacts=job.result_json.get('artifacts',{})
    def read(key):
        p=safe_path(svc.root,artifacts[key]);svc.check_hashes({str(p):job.result_json['file_hashes'].get(str(p))})
        return json.loads(p.read_text())
    report, validation=read('report_data'),read('validation')
    selection=read('selection') if 'selection' in artifacts else {'frame_ids':job.payload_json['frame_ids']}
    ds=svc.dataset(db,s,job.dataset_id);frames={f['id']:f for f in ds.inspection_json['frames']}
    cam=report['cameras'][0];errors=cam['reprojection']['errors'];indices=cam['reprojection']['view_index']
    charts=chart_statistics(cam,validation)
    poses=cam['poses'];rows=[]
    for index,pose in enumerate(poses):
        stamp=float(pose['timestamp']);candidates=[i for i in selection['frame_ids'] if abs(frames[i]['timestamp_ns']/1e9-stamp)<1e-5]
        if len(candidates)!=1: raise ConflictError('FRAME_MAPPING_INVALID','结果帧与原始图像无法唯一关联')
        residuals=[e for e,j in zip(errors,indices) if j==index];v=[math.hypot(*e) for e in residuals]
        if not v: continue
        rows.append({'frame_id':candidates[0],'rms':math.sqrt(sum(x*x for x in v)/len(v)),'corner_count':len(v),'success':True})
    # All histograms and statistics use complete residuals; only curves/scatter are sampled.
    return {'job_id':job.id,'training':rows,'validation':validation['frames'],
            'metrics':job.result_json['metrics'],'parameters':job.result_json.get('parameters',{}),**charts}
