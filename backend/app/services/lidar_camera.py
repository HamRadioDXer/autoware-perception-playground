"""EXP05 policy. Shares storage/locks/jobs with EXP04, never its acceptance rules."""
from __future__ import annotations
import base64
import copy
import json
import math
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from ..config import Settings
from ..errors import ConflictError, DomainValidationError, NotFoundError
from ..models import CalibrationDataset, CalibrationJob, Capture, ExperimentSession, LidarCameraScene, StudentAnswer, User
from ..lidar_camera_math import tier, valid_detection, geometry, residuals, rigid, pose_difference
from .calibration import CalibrationService, frozen_course, public_course, latest_evidence, lock_session, safe_path, file_hash, dataset_out, job_out, public_evidence
from .common import audit
from .evidence import EvidenceService
from . import lidar_camera_single as single_policy

IMAGE_TYPES = {'sensor_msgs/msg/Image','sensor_msgs/msg/CompressedImage'}
LIDAR_TYPES = {'sensor_msgs/msg/PointCloud2','livox_ros_driver2/msg/CustomMsg'}


def validate_course(course):
    if course.get('experiment_code') != 'EXP05' or course.get('model') != 'pinhole-radtan' or sum(course.get('weights',{}).values()) != 100:
        raise ValueError('Invalid EXP05 model or weights')
    mode=course.get('acceptance_mode')
    live=course.get('live_capture_enabled')
    if mode not in {'offline_bag','hybrid','single_scene'} or not isinstance(live,bool) or live != (mode in {'hybrid','single_scene'}):
        raise ValueError('Invalid EXP05 acceptance mode')
    if (mode == 'single_scene') != single_policy.single(course):
        raise ValueError('Single-scene workflow and scoring profile must agree')
    if course.get('marker_ids') != [1,2,4,3] or course.get('marker_dictionary') != 'DICT_6X6_250' or course.get('min_markers') not in (3,4):
        raise ValueError('Unsupported EXP05 board dictionary')
    if len(course['resolution']) != 2 or any(not isinstance(v,int) or v <= 0 for v in course['resolution']):
        raise ValueError('Invalid EXP05 resolution')
    if not 0 < course['default_capture_sec'] <= course['max_capture_sec'] <= 30 or not 0 < course['camera_capture_hz'] <= 5:
        raise ValueError('Invalid capture limits')
    for key in ('min_pose_translation_m','min_pose_angle_deg','max_motion_translation_m','max_motion_angle_deg','max_scene_sec','max_scene_points','min_free_bytes','max_dataset_bytes'):
        if not isinstance(course.get(key), (int,float)) or not math.isfinite(course[key]) or course[key] <= 0:
            raise ValueError('Invalid EXP05 limit: '+key)
    for limits in course['thresholds'].values():
        if not 0 < limits['excellent'] <= limits['pass'] or not math.isfinite(limits['pass']):
            raise ValueError('Invalid EXP05 thresholds')
    if any(not isinstance(v,(int,float)) or not math.isfinite(v) or v <= 0 for v in course['board'].values()):
        raise ValueError('Invalid board dimensions')
    if not course.get('rigs') or len({r['id'] for r in course['rigs']}) != len(course['rigs']):
        raise ValueError('Missing/duplicate sensor rig')
    for rig in course['rigs']:
        if not single_policy.single(course):
            k=rig['intrinsics']
            if set(k) != {'fx','fy','cx','cy','k1','k2','p1','p2'} or not all(math.isfinite(v) for v in k.values()) or k['fx'] <= 0 or k['fy'] <= 0 or not 0 <= k['cx'] < course['resolution'][0] or not 0 <= k['cy'] < course['resolution'][1]:
                raise ValueError('Invalid camera intrinsics')
        if rig['camera_msg_type'] not in IMAGE_TYPES or rig['lidar_msg_type'] not in LIDAR_TYPES or any(not rig[key].startswith('/') for key in ('camera_topic','lidar_topic')):
            raise ValueError('Unsupported configured sensor stream')


def scene_out(scene):
    return {k:getattr(scene,k) for k in ('id','dataset_id','role','revision','status')} | {
        'configuration': scene.config_json, 'evidence': public_evidence('LIDAR_CAMERA_SCENE',scene.evidence_json)}


class LidarCameraService(CalibrationService):
    def session(self, db, sid, user, *, edit=False):
        from .experiment import ExperimentService
        if edit:
            lock_session(db,sid)
        session=ExperimentService.get(db,sid,user)
        if session.experiment_code != 'EXP05':
            raise NotFoundError('该接口仅用于 EXP05')
        if edit:
            ExperimentService._ensure_editable(session)
        return session

    def scenes(self, db, session):
        return list(db.scalars(select(LidarCameraScene).where(LidarCameraScene.session_id==session.id,LidarCameraScene.active.is_(True)).order_by(LidarCameraScene.role)))

    def configuration(self, db, session):
        return self.evidence_data(db,session,'LIDAR_CAMERA_CONFIGURATION')

    def configure(self, db, session, value, user):
        self.idle(db,session)
        course=frozen_course(db,session,self.settings)
        if single_policy.single(course):
            return single_policy.configure(self, db, session, value, user)
        rig=next((r for r in course['rigs'] if r['id']==value['rig_id']),None)
        if rig is None:
            raise DomainValidationError('UNKNOWN_RIG','请选择课程提供的相机与雷达组合')
        previous=self.configuration(db,session)
        if previous and previous['rig_id']==rig['id']:
            return previous
        self.reset(session,{'configure','data','validate','submit'})
        for scene in self.scenes(db,session):
            scene.active=False
        data={'rig_id':rig['id'],'rig':rig,'model':course['model'],'board':course['board'],'resolution':course['resolution'],'valid':True,'revision':session.revision}
        ev=EvidenceService.create(db,session_id=session.id,evidence_type='LIDAR_CAMERA_CONFIGURATION',source='course_configuration',data=data)
        self.finish(db,session,'configure',ev)
        audit(db,action='EXP05_CONFIGURED',user_id=user.id,session_id=session.id,detail={'rig_id':rig['id']})
        db.commit()
        return {**data,'evidence_id':ev.id}

    def upgrade_workflow(self, db, session, user):
        """Explicitly replace the policy for an editable attempt; never submissions."""
        self.idle(db, session)
        from ..config import load_yaml
        course = load_yaml(self.settings.rule_file('EXP05'))
        validate_course(course)
        if not single_policy.single(course):
            raise DomainValidationError('PROFILE_UNAVAILABLE', '部署尚未启用单场景流程')
        if single_policy.single(frozen_course(db, session, self.settings)):
            return self.overview(db, session)
        self.reset(session, {'configure','data','validate','submit'})
        for scene in self.scenes(db, session): scene.active = False
        EvidenceService.create(db, session_id=session.id, evidence_type='CALIBRATION_RULES', source='single_scene_upgrade', data=course, immutable=True)
        EvidenceService.create(db, session_id=session.id, evidence_type='LIDAR_CAMERA_CONFIGURATION', source='single_scene_upgrade', data={})
        audit(db, action='EXP05_SINGLE_SCENE_UPGRADED', user_id=user.id, session_id=session.id, detail={'version':course['version']})
        db.commit()
        return self.overview(db, session)

    def create_dataset(self, db, session, name, files, user):
        self.idle(db,session)
        course=frozen_course(db,session,self.settings)
        names=[f['name'] for f in files]
        if len(set(names)) != len(names) or not any(n.endswith(('.db3','.mcap')) for n in names):
            raise DomainValidationError('BAG_MANIFEST_INVALID','需要 Bag 文件，文件名不可重复')
        size=sum(f['size_bytes'] for f in files)
        if size>course['max_dataset_bytes']:
            raise DomainValidationError('DATASET_TOO_LARGE','数据集超过课程容量限制')
        if shutil.disk_usage(self.settings.data_root).free < size+course['min_free_bytes']:
            raise DomainValidationError('DISK_SPACE_LOW','剩余空间不足，请释放磁盘空间后重试')
        did=uuid.uuid4().hex
        path=self.root/'datasets'/did/'upload'
        path.mkdir(parents=True,exist_ok=False)
        ds=CalibrationDataset(id=did,session_id=session.id,name=name,source='upload',status='UPLOADING',storage_path=str(path),manifest_json={'files':files},inspection_json={})
        db.add(ds)
        self.reset(session,{'validate','submit'})
        audit(db,action='EXP05_IMPORT_STARTED',user_id=user.id,session_id=session.id,detail={'dataset_id':did})
        db.commit()
        return ds

    def commit_dataset(self, db, session, ds, user):
        if ds.status in {'IMPORTED','IMPORTING'}:
            return ds
        self.idle(db,session)
        if ds.source not in {'upload', 'exp01_capture'} or not ds.manifest_json.get('files') or ds.status not in {'UPLOADING','FAILED','INTERRUPTED'} or any(not f.get('sha256') for f in ds.manifest_json['files']):
            raise DomainValidationError('UPLOAD_INCOMPLETE','数据文件尚未全部上传或已经封存')
        hashes={str(Path(ds.storage_path)/f['name']):f['sha256'] for f in ds.manifest_json['files']}
        self.check_hashes(hashes)
        ds.manifest_json={**ds.manifest_json,'file_hashes':hashes}
        ds.status='IMPORTING'
        self.enqueue(db,session,'LC_IMPORT',ds,{'file_hashes':hashes},user)
        return ds

    def recorded_bags(self, db, session):
        # The shared library already restricts ownership and requires an image
        # stream. EXP05 also needs point clouds in the same recording.
        result = []
        for item in super().recorded_bags(db, session):
            capture = db.get(Capture, item['id'])
            sources = (capture.request_snapshot_json or {}).get('sources', [])
            topics = [str(source['topic']) for source in sources
                      if source.get('msg_type') in LIDAR_TYPES and source.get('topic')]
            if topics:
                result.append({**item, 'lidar_topics': topics})
        return result

    def import_recorded_bag(self, db, session, capture_id, user):
        if not any(item['id'] == capture_id for item in self.recorded_bags(db, session)):
            raise NotFoundError('未找到本人已完成且同时包含图像和点云的录制 Bag')
        # Network retries reuse the queued/imported dataset, including its job.
        for dataset in db.scalars(select(CalibrationDataset).where(CalibrationDataset.session_id == session.id)):
            if dataset.manifest_json.get('source_capture_id') == capture_id and dataset.status in {'IMPORTING', 'IMPORTED'}:
                self.check_hashes(dataset.manifest_json['file_hashes'])
                return dataset
        return super().import_recorded_bag(db, session, capture_id, user)

    def assign_scene(self, db, session, value, user):
        self.idle(db,session)
        config=self.configuration(db,session)
        if not config:
            raise DomainValidationError('CONFIGURATION_REQUIRED','请先确认设备与标定板配置')
        ds=self.dataset(db,session,value['dataset_id'])
        if single_policy.single(frozen_course(db, session, self.settings)):
            if value['role'] != 'train':
                raise DomainValidationError('SINGLE_SCENE_ONLY','当前实验只使用一个标定场景')
            identity = ds.manifest_json.get('snapshot', {}).get('camera_id')
            if identity and identity != config['rig']['camera_id']:
                raise DomainValidationError('SCENE_CAMERA_MISMATCH','采集相机与内参绑定的相机不一致')
            self.check_hashes(config['intrinsic_source']['file_hashes'])
        if ds.status != 'IMPORTED':
            raise DomainValidationError('IMPORT_REQUIRED','请等待数据导入完成')
        streams=ds.manifest_json.get('streams',[])
        lidar=next((s for s in streams if s['id']==value['lidar_stream_id'] and s['msg_type'] in LIDAR_TYPES),None)
        camera=next((s for s in streams if s['id']==value.get('image_stream_id') and s['msg_type'] in IMAGE_TYPES),None)
        photo=next((i for i in ds.inspection_json.get('summary',{}).get('images',[]) if i['id']==value.get('image_file_id')),None)
        if not lidar or bool(camera)==bool(photo):
            raise DomainValidationError('INVALID_SCENE_STREAM','请选择本数据集提供的雷达流及一路图像来源')
        self.check_hashes(ds.manifest_json['file_hashes'])
        self.reset(session,{'data','validate','submit'})
        for scene in self.scenes(db,session):
            if scene.role==value['role']:
                scene.active=False
        scene=LidarCameraScene(id=uuid.uuid4().hex,session_id=session.id,dataset_id=ds.id,role=value['role'],revision=session.revision,active=True,status='QUEUED',config_json=value,evidence_json={})
        db.add(scene)
        return self.enqueue(db,session,'LC_SCENE',ds,{'scene_id':scene.id,'selection':value,'configuration':config,'lidar_stream':lidar,'image_stream':camera,'image_file':photo,'snapshot':ds.manifest_json.get('snapshot'),'file_hashes':ds.manifest_json['file_hashes'],'bag_uri':ds.manifest_json['bag_uri'],'first_timestamp_ns':ds.manifest_json['first_timestamp_ns']},user)

    def capture(self, db, session, value, user):
        self.idle(db,session)
        config=self.configuration(db,session)
        course=frozen_course(db,session,self.settings)
        if single_policy.single(course):
            rig = next((r for r in course['rigs'] if r['id'] == (value.get('camera_id') or (config or {}).get('rig_id'))), None)
            if rig is None or value['role'] != 'train':
                raise DomainValidationError('CAMERA_REQUIRED','请选择本次拍摄的相机')
            # Photographing raw pixels does not require K/D. Detection later
            # explicitly binds a verified EXP04 result to this captured camera.
            config = {'rig':rig,'resolution':course['resolution'],'board':course['board'],'model':course['model']}
        # Snapshots created before this switch intentionally default to offline.
        # A later hardware-enabled course must opt in with a new frozen rule.
        if course.get('live_capture_enabled') is not True:
            raise DomainValidationError('LIVE_CAPTURE_DISABLED','当前课程采用离线 Bag 验收，请导入求解与独立验证两组 Bag')
        if not config or value['duration_sec']>course['max_capture_sec']:
            raise DomainValidationError('INVALID_CAPTURE_CONFIG','请先确认配置并选择允许的采集时长')
        if shutil.disk_usage(self.settings.data_root).free < course['min_free_bytes']:
            raise DomainValidationError('DISK_SPACE_LOW','录制空间不足')
        from .sensor_config import assert_capture_allowed
        assert_capture_allowed(db, session, ['camera', 'lidar'])
        did=uuid.uuid4().hex
        path=self.root/'datasets'/did/'recording'
        path.parent.mkdir(parents=True,exist_ok=False)
        ds=CalibrationDataset(id=did,session_id=session.id,name=(f"{config['rig']['name']} · 原图与点云" if single_policy.single(course) else f"{value['role']} 实车采集"),source='capture',status='QUEUED',storage_path=str(path),manifest_json={},inspection_json={})
        db.add(ds)
        self.reset(session,{'data','validate','submit'})
        if single_policy.single(course):
            for scene in self.scenes(db,session): scene.active=False
        return self.enqueue(db,session,'LC_CAPTURE',ds,{'configuration':config,**value},user)

    def enqueue(self, db, session, kind, ds, payload, user):
        self.idle(db,session)
        job=CalibrationJob(id=uuid.uuid4().hex,session_id=session.id,dataset_id=ds.id,kind=kind,status='QUEUED',revision=session.revision,payload_json={'experiment_code':'EXP05','course':frozen_course(db,session,self.settings),'dataset_path':ds.storage_path,**payload},result_json={})
        db.add(job)
        if kind == 'LC_CAPTURE':
            from .sensor_config import acquire_capture_resources
            acquire_capture_resources(db, session, job.id, ['camera', 'lidar'])
        audit(db,action='EXP05_JOB_QUEUED',user_id=user.id if user else None,session_id=session.id,detail={'job_id':job.id,'kind':kind})
        db.commit()
        return job

    def run(self, db, session, user):
        self.idle(db,session)
        scenes=self.scenes(db,session)
        if single_policy.single(frozen_course(db, session, self.settings)):
            if len(scenes) != 1 or scenes[0].role != 'train' or scenes[0].status != 'READY':
                raise DomainValidationError('SCENES_REQUIRED','请先采集并检测本场景')
            config = self.configuration(db, session)
            self.check_hashes(config['intrinsic_source']['file_hashes'])
            scene = scenes[0]
            self.check_hashes(scene.evidence_json['file_hashes'])
            self.reset(session, {'validate','submit'})
            return self.enqueue(db, session, 'LC_RUN', self.dataset(db, session, scene.dataset_id),
                {'configuration':config,'scenes':[{'id':scene.id,'role':'train',**scene.evidence_json}]}, user)
        if {s.role for s in scenes} != {'train','validation'} or any(s.status!='READY' for s in scenes):
            raise DomainValidationError('SCENES_REQUIRED','请先准备并检测求解、验证两个场景')
        for scene in scenes:
            self.check_hashes(scene.evidence_json['file_hashes'])
        a,b=(next(s for s in scenes if s.role==r) for r in ('train','validation'))
        if a.evidence_json['image_sha256']==b.evidence_json['image_sha256'] or set(a.evidence_json['cloud_hashes']) & set(b.evidence_json['cloud_hashes']):
            raise DomainValidationError('SCENE_OVERLAP','求解和验证存在重复图像或点云，请更换验证场景')
        self.reset(session,{'validate','submit'})
        return self.enqueue(db,session,'LC_RUN',self.dataset(db,session,a.dataset_id),{'configuration':self.configuration(db,session),'scenes':[{'id':s.id,'role':s.role,**s.evidence_json} for s in (a,b)]},user)

    def current_job(self, db, session):
        return db.scalar(select(CalibrationJob).where(CalibrationJob.session_id==session.id,CalibrationJob.kind=='LC_RUN',CalibrationJob.revision==session.revision).order_by(CalibrationJob.created_at.desc(),CalibrationJob.id.desc()))

    def complete_job(self, db, job, result):
        lock_session(db,job.session_id)
        session=db.get(ExperimentSession,job.session_id)
        from .experiment import ExperimentService
        ExperimentService._ensure_editable(session)
        if session.revision != job.revision:
            raise ValueError('Stale EXP05 job')
        self.check_hashes(result.get('file_hashes',{}))
        ds=db.get(CalibrationDataset,job.dataset_id)
        if job.kind in {'LC_IMPORT','LC_CAPTURE'}:
            ds.manifest_json={**ds.manifest_json,**result}
            ds.inspection_json={'summary':result['summary']}
            ds.status='IMPORTED'
        elif job.kind=='LC_SCENE':
            scene=db.get(LidarCameraScene,job.payload_json['scene_id'])
            if not scene or not scene.active:
                raise ValueError('Scene has been superseded')
            valid_detection(result['detection'],job.payload_json['course'])
            result['job_id']=job.id
            scene.evidence_json=result
            scene.status='READY'
        elif job.kind=='LC_RUN':
            course=frozen_course(db,session,self.settings)
            t=rigid(result['parameters']['T_camera_optical_lidar'])
            if result['parameters'].get('intrinsics') != job.payload_json['configuration']['rig']['intrinsics']:
                raise ValueError('Camera intrinsics differ from the frozen course configuration')
            expected={s['role']:s['id'] for s in job.payload_json['scenes']}
            if result.get('scene_ids') != expected or not result.get('integrity_valid'):
                raise ValueError('Run input identity mismatch')
            # Recompute all scored spatial metrics from structured detector evidence.
            roles = ('train',) if single_policy.single(course) else ('train','validation')
            for role in roles:
                d=result['detections'][role]
                valid_detection(d,course)
                result['geometry'][role]=geometry(d['lidar_centers_m'],course['board'])
                result['residuals'][role]=residuals(t,d['lidar_centers_m'],d['camera_centers_m'])
            result['metrics']={'training_rms_mm':result['residuals']['train']['rms_mm'],'training_max_mm':result['residuals']['train']['max_mm'],'integrity_valid':True}
            if single_policy.single(course):
                self.check_hashes(job.payload_json['configuration']['intrinsic_source']['file_hashes'])
                if result.get('evaluation_scope') != 'single_scene_fit': raise ValueError('Incorrect single-scene evaluation scope')
            else:
                result['pose_difference']=pose_difference(result['detections']['train'],result['detections']['validation'])
                result['metrics'].update(validation_rms_mm=result['residuals']['validation']['rms_mm'],validation_max_mm=result['residuals']['validation']['max_mm'])
            for key in ('parameters','verification', *(r+'_'+suffix for r in roles for suffix in ('overlay','detection'))):
                if result.get('artifacts',{}).get(key) not in result['file_hashes']:
                    raise ValueError('Missing verified artifact '+key)
        job.result_json=result
        job.status='SUCCEEDED'
        job.completed_at=datetime.now(timezone.utc)
        job.stage='处理完成'
        ev=EvidenceService.create(db,session_id=session.id,evidence_type='LIDAR_CAMERA_'+job.kind.removeprefix('LC_'),source='calibration_worker',data={'job_id':job.id,'revision':job.revision,**result})
        if job.kind=='LC_RUN':
            self.finish(db,session,'validate',ev)
            self.refresh_answers(db,session)
        required = 1 if single_policy.single(frozen_course(db,session,self.settings)) else 2
        if job.kind=='LC_SCENE' and len([s for s in self.scenes(db,session) if s.status=='READY'])==required:
            self.finish(db,session,'data',ev)
        audit(db,action='EXP05_JOB_COMPLETED',user_id=None,session_id=session.id,detail={'job_id':job.id})
        db.commit()
        if job.kind=='LC_CAPTURE':
            if single_policy.single(job.payload_json['course']):
                # Keep the single photo available even when there is no linked
                # intrinsic result yet. The student explicitly starts detection.
                return
            streams=result['streams']
            self.assign_scene(db,session,{'role':job.payload_json['role'],'dataset_id':ds.id,'lidar_stream_id':next(s['id'] for s in streams if s['msg_type'] in LIDAR_TYPES),'image_stream_id':next(s['id'] for s in streams if s['msg_type'] in IMAGE_TYPES),'image_file_id':None,'start_sec':0,'end_sec':None,'roi':None},None)

    def score(self, db, session):
        if session.submission:
            s=session.submission.snapshot_json
            return s['score'],s['calibration']['acceptance']
        c=frozen_course(db,session,self.settings)
        if single_policy.single(c):
            return single_policy.score(self, db, session, c)
        config=self.configuration(db,session)
        job=self.current_job(db,session)
        result=job.result_json if job and job.status=='SUCCEEDED' else {}
        ev=latest_evidence(db,session.id,'LIDAR_CAMERA_RUN')
        evidence=[ev.id] if result and ev and ev.json_data['job_id']==job.id else []
        completed=bool(evidence and result.get('integrity_valid'))
        items=[]
        def add(key,name,fraction,value,threshold,reason,ids=None):
            items.append({'id':key,'name':name,'score':round(c['weights'][key]*fraction,2),'max_score':c['weights'][key],'measured':value,'threshold':threshold,'reason':reason,'evidence_ids':evidence if ids is None else ids})
        cfg_ids=[config['evidence_id']] if config else []
        for k,name in [('camera','相机内参与分辨率'),('board','标定板与坐标系')]:
            add(k,name,int(bool(config)),bool(config),True,'已核对课程配置' if config else '尚未确认配置',cfg_ids)
        add('scenes','两组独立有效场景',int(completed),2 if completed else 0,2,'两组原始材料已核验且无重复' if completed else '等待两组场景的完整验收')
        reasons=[]
        for role,key,label in [('train','train_geometry','求解场景'),('validation','validation_geometry','验证场景')]:
            g=result.get('geometry',{}).get(role,{})
            f=min(tier(g.get('rms_mm'),c['thresholds']['geometry_rms_mm']),tier(g.get('max_mm'),c['thresholds']['geometry_max_mm']))
            add(key,label+'雷达几何',f,g,{'rms':c['thresholds']['geometry_rms_mm'],'max':c['thresholds']['geometry_max_mm']},f"{label}：RMSE {g.get('rms_mm','—')} mm，最大 {g.get('max_mm','—')} mm")
            if completed and f==0:
                reasons.append(label+'雷达圆心几何尚未达标，请检查 ROI、板尺寸或补采')
        delta=result.get('pose_difference',{})
        diverse=delta.get('translation_m',0)>=c['min_pose_translation_m'] or delta.get('angle_deg',0)>=c['min_pose_angle_deg']
        add('pose','两组板位差异',int(diverse),delta,{'translation_m':c['min_pose_translation_m'],'angle_deg':c['min_pose_angle_deg']},'板位差异符合要求' if diverse else f"两组板位需要相差至少 {c['min_pose_translation_m']:.2f} m 或法向 {c['min_pose_angle_deg']}°")
        if completed and not diverse: reasons.append('两组板位差异不足')
        add('artifacts','外参与产物完整性',int(completed),completed,True,'已核验合法刚体变换及本次产物' if completed else '尚无完整验收产物')
        for k,name in [('training_rms_mm','训练三维 RMSE'),('validation_rms_mm','验证三维 RMSE'),('validation_max_mm','验证最大圆心残差')]:
            v=result.get('metrics',{}).get(k)
            limits=c['thresholds'][k]
            f=tier(v,limits)
            add(k,name,f,v,limits,f"实测 {v if v is not None else '—'} mm；满分 ≤{limits['excellent']}，合格 ≤{limits['pass']}")
            if completed and f==0: reasons.append(name+'未达标，请检查配图、ROI 或补采')
        answers={a.question_id:a.answer_text for a in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id==session.id))}
        questions=[q for q in c['answers'] if q['kind']=='choice']
        correct=sum(answers.get(q['id'])==q['correct'] for q in questions)
        answer_ev=latest_evidence(db,session.id,'STUDENT_ANSWER')
        add('questions','实验理解',correct/len(questions),correct,len(questions),f'{correct}/{len(questions)} 题正确',[answer_ev.id] if answer_ev else [])
        score={'total':round(sum(i['score'] for i in items),2),'max_score':100,'items':items}
        if not completed: reasons.insert(0,'尚未完成本次独立验收')
        if completed and score['total']<c['pass_score']: reasons.append(f"总分 {score['total']} < {c['pass_score']}")
        return score,{'completed':completed,'passed':completed and not reasons,'reasons':reasons}

    def preflight(self, db, session):
        self.idle(db,session)
        score,acceptance=self.score(db,session)
        if not acceptance['completed']:
            raise DomainValidationError('CALIBRATION_INCOMPLETE','标定尚未完成，不能提交')
        job=self.current_job(db,session)
        scenes=self.scenes(db,session)
        if {s.role:s.id for s in scenes} != job.result_json['scene_ids']:
            raise DomainValidationError('RESULT_INPUT_MISMATCH','场景已变化，请重新验收')
        for scene in scenes:
            self.check_hashes(scene.evidence_json['file_hashes'])
            self.check_hashes(self.dataset(db,session,scene.dataset_id).manifest_json['file_hashes'])
        self.check_hashes(job.result_json['file_hashes'])
        course=frozen_course(db,session,self.settings)
        answers=list(db.scalars(select(StudentAnswer).where(StudentAnswer.session_id==session.id)))
        if {q['id'] for q in course['answers'] if q.get('required')} - {a.question_id for a in answers if a.answer_text.strip()}:
            raise DomainValidationError('ANSWERS_REQUIRED','请完成实验理解题')
        self.refresh_answers(db,session)
        if any(s.status!='COMPLETED' for s in session.steps):
            raise DomainValidationError('REQUIRED_STEPS_INCOMPLETE','请完成实验步骤')
        snapshot={'course':public_course(course),'configuration':public_evidence('LIDAR_CAMERA_CONFIGURATION',self.configuration(db,session) or {}),'scenes':[scene_out(s) for s in scenes],'latest_result':job_out(job),'acceptance':acceptance,'score':score,'verification':public_evidence('LIDAR_CAMERA_RUN',job.result_json),'figures':{}}
        for key in ('train_overlay','validation_overlay','train_detection','validation_detection'):
            if key not in job.result_json['artifacts']: continue
            path=safe_path(self.root,job.result_json['artifacts'][key])
            snapshot['figures'][key]='data:image/jpeg;base64,'+base64.b64encode(path.read_bytes()).decode()
        return jsonable_encoder(snapshot),answers

    def overview(self, db, session):
        score,acceptance=self.score(db,session)
        jobs=list(db.scalars(select(CalibrationJob).where(CalibrationJob.session_id==session.id).order_by(CalibrationJob.created_at.desc())))
        datasets=list(db.scalars(select(CalibrationDataset).where(CalibrationDataset.session_id==session.id).order_by(CalibrationDataset.created_at.desc())))
        job=self.current_job(db,session)
        out={'session_id':session.id,'session_status':session.status,'course':public_course(frozen_course(db,session,self.settings)),'configuration':public_evidence('LIDAR_CAMERA_CONFIGURATION',self.configuration(db,session)) if self.configuration(db,session) else None,'datasets':[dataset_out(d) for d in datasets],'jobs':[job_out(j) for j in jobs],'scenes':[scene_out(s) for s in self.scenes(db,session)],'latest_result':job_out(job) if job and job.status=='SUCCEEDED' else None,'score':score,'acceptance':acceptance}
        if session.submission:
            frozen=session.submission.snapshot_json['calibration']
            out.update({k:frozen[k] for k in ('course','configuration','scenes','latest_result','score','acceptance')})
        return out
