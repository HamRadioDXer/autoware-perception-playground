from __future__ import annotations
import hashlib
import copy
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import select
from ..config import canonical_json
from ..enums import EvidenceType, StepStatus, SessionStatus
from ..errors import ConflictError, DomainValidationError, NotFoundError
from ..models import Capture
from .capture_selection import freeze_selection
from .common import assert_session_access, get_session_or_404, audit
from .evidence import EvidenceService
from .experiment import EDITABLE_STATUSES, ExperimentService
from .sensor_config import acquire_capture_resources, release_capture_resources
from .sensor_config import acquire_resources
from .calibration import lock_session

ACTIVE = {'PENDING','PREPARING','RUNNING','DRAINING','VALIDATING'}

def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name('.'+path.name+'.tmp')
    temp.write_text(canonical_json(value), encoding='utf-8')
    os.replace(temp,path)

def hashes(root):
    from .capture import _safe_resolve_child
    result={}
    for path in sorted(root.rglob('*')):
        if not path.is_file() or path.name=='capture_state.json': continue
        if path.is_symlink(): raise DomainValidationError('UNSAFE_CAPTURE_PATH','采集材料不能包含符号链接')
        _safe_resolve_child(root,path)
        digest=hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1024*1024),b''): digest.update(chunk)
            if path.suffix=='.mcap' and hasattr(os,'posix_fadvise'):
                # Do not retain whole Bags in Jetson page cache after hashing.
                # This is a hint on our own completed file, never global cache eviction.
                try:os.posix_fadvise(stream.fileno(),0,0,os.POSIX_FADV_DONTNEED)
                except OSError:pass
        result[str(path.relative_to(root))]=digest.hexdigest()
    return result

def create(svc,db,session_id,duration_sec,dataset_name,user,ids,version,validate_after_recording=False):
    from .capture import _safe_resolve_child
    import re
    session=get_session_or_404(db,session_id);assert_session_access(db,session,user)
    if session.experiment_code!='EXP01' or session.status not in EDITABLE_STATUSES:
        raise ConflictError('SESSION_IMMUTABLE','当前实验不能发起采集')
    if duration_sec not in (10,15,20,30) or not re.fullmatch(r'exp01_[A-Za-z0-9_-]{1,48}',dataset_name):
        raise DomainValidationError('INVALID_CAPTURE_REQUEST','采集时长或数据集名称不符合要求')
    old=db.scalar(select(Capture).where(Capture.session_id==session_id,Capture.dataset_name==dataset_name))
    if old:
        snapshot=old.request_snapshot_json or {}
        if snapshot.get('selected_topic_ids')==ids and snapshot.get('version')==version and old.requested_duration_sec==duration_sec and snapshot.get('validate_after_recording',True)==validate_after_recording:
            return svc.refresh(db,old,user.id)
        raise ConflictError('CAPTURE_OUTPUT_EXISTS','该名称已使用，请修改数据集名称')
    frozen=freeze_selection(svc.settings,ids,version)
    frozen['validate_after_recording']=validate_after_recording
    job_id=uuid.uuid4().hex
    resources=sorted({'capture',*(x['resource'] for x in frozen['sources'] if x['resource'])})
    acquire_capture_resources(db,session,job_id,resources)
    acquire_resources(db,['host:capture'],session_id=session.id,operation_id=job_id,owner_kind='capture')
    root=(svc.settings.data_root/'experiments').resolve()
    output=_safe_resolve_child(root,root/str(datetime.now().year)/'EXP01'/session.student.student_no/f'session_{session.id:06d}'/'capture'/dataset_name)
    if output.exists(): raise ConflictError('CAPTURE_OUTPUT_EXISTS','数据集目录已经存在')
    capture=Capture(session_id=session.id,job_id=job_id,requested_duration_sec=duration_sec,
        dataset_name=dataset_name,path=str(output),status='PENDING',request_snapshot_json=frozen)
    db.add(capture);db.flush()
    step=next(x for x in session.steps if x.step_code=='capture')
    step.status=StepStatus.RUNNING.value;step.evidence_id=None;step.completed_at=None
    step.started_at=datetime.now(timezone.utc);session.status=SessionStatus.RUNNING.value
    if session.start_time is None:session.start_time=step.started_at
    audit(db,action='CAPTURE_REQUESTED',user_id=user.id,session_id=session.id,detail={'capture_id':capture.id,'selected_topic_ids':ids})
    db.commit()
    dispatch(svc,capture)
    return capture

def dispatch(svc,capture):
    path=svc.settings.bag_job_root/'requests-v2'/f'{capture.job_id}.request.json'
    if not path.exists():
        atomic(path,{**capture.request_snapshot_json,'job_id':capture.job_id,'capture_id':capture.id,
            'session_id':capture.session_id,'duration_sec':capture.requested_duration_sec,
            'dataset_name':capture.dataset_name,'output_path':capture.path,'storage_id':'mcap',
            'topics':[x['topic'] for x in capture.request_snapshot_json['sources']]})

def refresh(svc,db,capture,actor_user_id=None):
    if capture.status not in ACTIVE:return capture
    lock_session(db,capture.session_id)
    db.refresh(capture)
    if capture.status not in ACTIVE:return capture
    dispatch(svc,capture) # Reconstruct a committed task after process loss before dispatch.
    result_path=svc.settings.bag_job_root/'results-v2'/f'{capture.job_id}.result.json'
    if not result_path.exists():return capture
    try: result=json.loads(result_path.read_text())
    except (OSError,ValueError):return capture
    if result.get('job_id')!=capture.job_id:return capture
    state=result.get('status')
    if state not in ACTIVE|{'COMPLETED','FAILED','CANCELLED','INTERRUPTED'}:return capture
    capture.progress_json=result
    capture.elapsed_sec=result.get('elapsed_sec',0);capture.progress_percent=result.get('progress_percent',0)
    capture.topic_progress={k:v.get('messages',0) for k,v in result.get('topics',{}).items()}
    capture.size_bytes=result.get('size_bytes',0)
    if state in ACTIVE:
        capture.status=state
        if state=='RUNNING' and capture.started_at is None:capture.started_at=datetime.now(timezone.utc)
        db.commit();return capture
    if capture.request_snapshot_json.get('validate_after_recording',True) is False:
        return finish_recording(svc,db,capture,result,actor_user_id)
    validation=copy.deepcopy(result.get('validation') or {})
    rows=validation.get('topics',{})
    expected={x['topic']:x for x in capture.request_snapshot_json['sources']}
    valid=state=='COMPLETED' and validation.get('readable') is True and set(rows)==set(expected)
    reasons=list(validation.get('reasons') or [])
    for name,entry in expected.items():
        row=rows.get(name,{})
        count=row.get('messages',0)
        detail=[]
        passed=row.get('sample_valid') is True and isinstance(count,int) and count>0
        passed=passed and row.get('msg_type')==entry['msg_type']
        if entry['group']!='transform':
            passed=passed and count>=capture.requested_duration_sec*entry['minimum_hz']
            if count<capture.requested_duration_sec*entry['minimum_hz']:
                detail.append(f"实际 {count/capture.requested_duration_sec:.2f} Hz，低于要求 {entry['minimum_hz']:.2f} Hz")
        if row.get('sample_valid') is not True:detail.append('有效负载或解码检查未通过')
        if row.get('msg_type')!=entry['msg_type']:detail.append('消息类型与选择不一致')
        if entry.get('metadata_topic'):
            passed=passed and row.get('width')==1920 and row.get('height')==1080
            passed=passed and row.get('timestamps_monotonic') is True and row.get('max_gap_ms',1e9)<=100
            passed=passed and row.get('source_frames')==count and row.get('published_frames')==count and row.get('encoded_frames')==count and row.get('received_messages')==count
            passed=passed and row.get('pipeline_errors',1)==0 and row.get('decoded_frames')==count
            if (row.get('width'),row.get('height'))!=(1920,1080):detail.append('图像分辨率不是 1920×1080')
            if row.get('timestamps_monotonic') is not True:detail.append('图像时间戳未严格递增')
            if row.get('max_gap_ms',1e9)>100:detail.append('最大帧间隔超过 100 ms')
            stages=[('源帧','source_frames'),('编码','encoded_frames'),('发布','published_frames'),('接收','received_messages'),('Bag','messages')]
            for (left,a),(right,b) in zip(stages,stages[1:]):
                if row.get(a)!=row.get(b):detail.append(f"{left} → {right}数量不一致（{row.get(a,'缺失')} / {row.get(b,'缺失')}）")
            if row.get('pipeline_errors',1):detail.append('存在采集链路错误或帧标识不一致')
        row['reason']='；'.join(detail) or ('逐条数据核验通过' if passed else '采集数据不完整')
        row.update(name=entry['name'],sensor_id=entry['id'],required_messages=max(1,capture.requested_duration_sec*entry['minimum_hz']),
            target_hz=entry['target_hz'],minimum_hz=entry['minimum_hz'],
            fps=count/capture.requested_duration_sec,format='JPEG' if entry.get('metadata_topic') else None)
        row['pass']=bool(passed);rows[name]=row;valid=valid and passed
        if not passed: reasons.append(f"{entry['name']}：{row.get('reason') or '帧数、数据内容或录制完整性未达标'}")
    root=Path(capture.path)
    if not (root/'metadata.yaml').is_file() or not list(root.glob('*.mcap')) or not (root/'capture_manifest.json').is_file():valid=False;reasons.append('录包材料不完整')
    window={}
    try:
        manifest=json.loads((root/'capture_manifest.json').read_text())
        actual_request=manifest['request']
        expected_request={**capture.request_snapshot_json,'job_id':capture.job_id,'capture_id':capture.id,
            'session_id':capture.session_id,'duration_sec':capture.requested_duration_sec,
            'dataset_name':capture.dataset_name,'output_path':capture.path,'storage_id':'mcap',
            'topics':list(expected)}
        if actual_request!=expected_request or manifest['validation']!=result.get('validation'):
            valid=False;reasons.append('采集清单与冻结请求或回读统计不一致')
        window=manifest['recording_window']
        if window['end_monotonic_ns']-window['start_monotonic_ns']!=capture.requested_duration_sec*10**9:
            valid=False;reasons.append('录制窗口与请求时长不一致')
    except (OSError,ValueError,KeyError,TypeError):
        valid=False;reasons.append('采集清单缺失或损坏')
    capture.status='PASS' if valid else state if state in {'CANCELLED','INTERRUPTED'} else 'FAIL'
    capture.validation_status='PASS' if valid else 'FAIL'
    capture.actual_duration_sec=result.get('elapsed_sec',validation.get('duration_sec'))
    if result.get('error'):reasons.append(result['error'])
    material_hashes={}
    try:
        if root.exists():
            material_hashes=hashes(root)
            # The digest list itself is also frozen in database evidence.
            sums=''.join(f'{digest}  {name}\n' for name,digest in material_hashes.items() if name!='SHA256SUMS')
            (root/'SHA256SUMS').write_text(sums,encoding='utf-8')
            material_hashes['SHA256SUMS']=hashlib.sha256((root/'SHA256SUMS').read_bytes()).hexdigest()
    except (OSError,DomainValidationError):
        valid=False;capture.validation_status='FAIL'
        if capture.status not in {'CANCELLED','INTERRUPTED'}:capture.status='FAIL'
        reasons.append('采集材料无法读取或哈希清单保存失败')
    validation.update(status=capture.validation_status,topics=rows,reasons=list(dict.fromkeys(reasons)),
        selected_topic_ids=capture.request_snapshot_json['selected_topic_ids'],
        selection=capture.request_snapshot_json['sources'],
        recording_window=window,
        checks=[{'id':'selected_topics','passed':valid,'detail':'仅核验本次勾选的话题；未选话题不计入本次采集'},
                {'id':'bag_readable','passed':validation.get('readable') is True,'detail':'回读 MCAP 并逐条校验有效负载'}],
        validator_version=capture.request_snapshot_json['validator_version'],
        file_hashes=material_hashes)
    capture.validation_json=validation;capture.completed_at=datetime.now(timezone.utc)
    evidence=EvidenceService.create(db,session_id=capture.session_id,evidence_type=EvidenceType.CAPTURE_RESULT.value,
        source='ros2_selected_capture',data={'capture_id':capture.id,**validation})
    step=next(x for x in capture.session.steps if x.step_code=='capture')
    step.status='COMPLETED' if valid else 'FAILED';step.evidence_id=evidence.id;step.completed_at=capture.completed_at
    release_capture_resources(db,capture.job_id)
    ExperimentService(svc.settings).recompute_submittable(capture.session)
    audit(db,action='CAPTURE_VALIDATED',user_id=actor_user_id,session_id=capture.session_id,detail={'capture_id':capture.id,'status':capture.status})
    db.commit();return capture


def finish_recording(svc,db,capture,result,actor_user_id):
    """Store a closed recording without claiming that its contents passed QA."""
    root=Path(capture.path)
    reasons=[result['error']] if result.get('error') else []
    success=result['status']=='COMPLETED' and not reasons
    window={}
    if success:
        try:
            manifest=json.loads((root/'capture_manifest.json').read_text())
            request=json.loads((svc.settings.bag_job_root/'requests-v2'/f'{capture.job_id}.request.json').read_text())
            if manifest['request']!=request or not (root/'metadata.yaml').is_file() or not any(p.stat().st_size>0 for p in root.glob('*.mcap')):
                raise ValueError('录包文件尚未完整保存')
            window=manifest['recording_window']
            expected={x['topic'] for x in capture.request_snapshot_json['sources']}
            rows=result.get('topics',{})
            if set(rows)!=expected or any(not isinstance(r.get('messages'),int) or r['messages']<=0 for r in rows.values()):
                raise ValueError('选中的话题未写入数据')
        except (OSError,ValueError,KeyError,TypeError) as exc:
            success=False;reasons.append(f'录包保存未完成：{exc}')
    material_hashes={}
    try:
        if root.exists():
            material_hashes=hashes(root)
            sums=''.join(f'{digest}  {name}\n' for name,digest in material_hashes.items() if name!='SHA256SUMS')
            (root/'SHA256SUMS').write_text(sums,encoding='utf-8')
            material_hashes['SHA256SUMS']=hashlib.sha256((root/'SHA256SUMS').read_bytes()).hexdigest()
    except (OSError,DomainValidationError):
        success=False;reasons.append('文件保存或材料清单写入失败')
    capture.status='RECORDED' if success else result['status'] if result['status'] in {'CANCELLED','INTERRUPTED'} else 'FAIL'
    capture.validation_status='NOT_RUN'
    capture.actual_duration_sec=result.get('elapsed_sec',0)
    capture.completed_at=datetime.now(timezone.utc)
    capture.validation_json={'status':'NOT_RUN','reasons':reasons,'file_hashes':material_hashes,
        'selected_topic_ids':capture.request_snapshot_json['selected_topic_ids'],
        'selection':capture.request_snapshot_json['sources'],'recording_window':window}
    step=next(x for x in capture.session.steps if x.step_code=='capture')
    step.status='PENDING' if success else 'FAILED'
    step.evidence_id=None;step.completed_at=None
    release_capture_resources(db,capture.job_id)
    ExperimentService(svc.settings).recompute_submittable(capture.session)
    audit(db,action='CAPTURE_RECORDED' if success else 'CAPTURE_RECORDING_FAILED',user_id=actor_user_id,
        session_id=capture.session_id,detail={'capture_id':capture.id,'status':capture.status,'validation_performed':False})
    db.commit();return capture
