"""Single-photo workflow, intrinsic provenance, and no-holdout submission gates."""
import copy
import json
import uuid
from pathlib import Path

import numpy as np
import pytest
import yaml
from sqlalchemy import select

from test_calibration import env
from test_lidar_camera import detection
from app.models import CalibrationJob, CalibrationDataset, ExperimentSession, LidarCameraScene, User
from app.services.calibration import file_hash, frozen_course
from app.services.lidar_camera import LidarCameraService
from app.services.evidence import EvidenceService


@pytest.fixture
def single_env(env):
    client,app,settings,source_sid,headers,teacher=env
    sid=client.post('/api/v1/experiments/EXP05/sessions',json={},headers=headers).json()['id']
    base=f'/api/v1/sessions/{sid}/lidar-camera'
    return client,app,settings,sid,headers,teacher,source_sid,base


def make_intrinsics(ctx,topic='/camera0/image_raw/compressed'):
    _,app,settings,_,_,_,source_sid,_=ctx
    job_id=uuid.uuid4().hex
    path=settings.data_root/'calibration/jobs'/job_id/'camchain.yaml';path.parent.mkdir(parents=True)
    parameters=dict(camera_model='pinhole',distortion_model='radtan',intrinsics=[1000,1000,960,540],
                    distortion_coeffs=[-.1,.01,.0002,.0003],resolution=[1920,1080],rostopic=topic)
    path.write_text(yaml.safe_dump({'cam0':parameters}))
    with app.state.session_factory() as db:
        ds=CalibrationDataset(id=uuid.uuid4().hex,session_id=source_sid,name='Generated intrinsic fixture',source='upload',status='READY',storage_path=str(path.parent),manifest_json={},inspection_json={})
        db.add(ds);db.flush()
        job=CalibrationJob(id=job_id,session_id=source_sid,dataset_id=ds.id,kind='CALIBRATE',status='SUCCEEDED',revision=1,payload_json={},result_json={'parameters':parameters,'metrics':{'integrity_valid':True,'validation_rms':.45},'artifacts':{'camchain':str(path)},'file_hashes':{str(path):file_hash(path)}})
        db.add(job);db.commit()
    return job_id,path


def configure(ctx):
    client,_,_,_,h,_,_,base=ctx
    jid,path=make_intrinsics(ctx)
    response=client.post(base+'/configuration',json={'camera_id':'camera0','intrinsic_job_id':jid},headers=h)
    assert response.status_code==200,response.text
    return jid,path


def test_exp04_identity_binding_and_no_client_intrinsics(single_env):
    client,_,_,_,h,teacher,_,base=single_env
    assert client.get(base+'/intrinsic-sources',headers=h).json()==[]
    jid,path=make_intrinsics(single_env)
    sources=client.get(base+'/intrinsic-sources',headers=h).json()
    assert sources[0]['camera_id']=='camera0' and sources[0]['usable']
    assert str(path) not in json.dumps(sources)
    payload={'camera_id':'camera1','intrinsic_job_id':jid,'confirm_camera_binding':True}
    assert client.post(base+'/configuration',json=payload,headers=h).json()['code']=='INTRINSICS_CAMERA_MISMATCH'
    payload['camera_id']='camera0'
    assert client.post(base+'/configuration',json={**payload,'intrinsics':{}},headers=h).status_code==422
    assert client.post(base+'/configuration',json=payload,headers=teacher).status_code==403
    good=client.post(base+'/configuration',json=payload,headers=h)
    assert good.status_code==200,good.text
    assert good.json()['rig']['intrinsics']['k1']==-.1
    path.write_text('tampered')
    assert not client.get(base+'/intrinsic-sources',headers=h).json()[0]['usable']
    assert client.post(base+'/configuration',json=payload,headers=h).status_code==422


def test_unregistered_camera_requires_explicit_binding(single_env):
    client,_,_,_,h,_,_,base=single_env
    jid,_=make_intrinsics(single_env,'/imported/cam0')
    payload={'camera_id':'camera0','intrinsic_job_id':jid}
    assert client.post(base+'/configuration',json=payload,headers=h).json()['code']=='CAMERA_BINDING_REQUIRED'
    assert client.post(base+'/configuration',json={**payload,'confirm_camera_binding':True},headers=h).status_code==200


def test_other_student_intrinsics_cannot_be_listed_or_used(single_env):
    client,app,_,sid,h,_,_,base=single_env
    jid,_=make_intrinsics(single_env)
    with app.state.session_factory() as db:
        target=db.get(ExperimentSession,sid)
        source=db.get(ExperimentSession,db.get(CalibrationJob,jid).session_id)
        # A distinct existing student represents another account's historical job.
        from app.models import Student
        user=User(username='intrinsic-other',display_name='Other',password_hash='unused',role='STUDENT')
        db.add(user);db.flush()
        student=Student(user_id=user.id,student_no='other123')
        db.add(student);db.flush();assert student.id!=target.student_id
        source.student_id=student.id;db.commit()
    assert client.get(base+'/intrinsic-sources',headers=h).json()==[]
    assert client.post(base+'/configuration',json={'camera_id':'camera0','intrinsic_job_id':jid},headers=h).status_code==404


def test_capture_without_intrinsics_queues_one_photo_not_video(single_env):
    client,app,_,_,h,_,_,base=single_env
    response=client.post(base+'/captures',json={'camera_id':'camera0','duration_sec':3},headers=h)
    assert response.status_code==200,response.text
    with app.state.session_factory() as db:
        job=db.get(CalibrationJob,response.json()['id'])
        assert job.payload_json['course']['workflow']=='single_snapshot'
        assert 'intrinsics' not in job.payload_json['configuration']['rig']
        assert job.payload_json['configuration']['rig']['camera_topic']=='/camera0/image_raw/compressed'
        assert job.revision == db.get(ExperimentSession, job.session_id).revision
    assert client.post(base+'/captures',json={'camera_id':'/dev/video99','duration_sec':3},headers=h).status_code in (409,422)


def test_single_scene_run_submit_and_report_need_no_scene_b(single_env):
    client,app,settings,sid,h,_,_,base=single_env
    _,intrinsic_path=configure(single_env)
    with app.state.session_factory() as db:
        service=LidarCameraService(settings);session=db.get(ExperimentSession,sid)
        folder=settings.data_root/'calibration/datasets'/uuid.uuid4().hex;folder.mkdir(parents=True)
        raw=folder/'fixture.db3';raw.write_text('generated scene fixture')
        hashes={str(raw):file_hash(raw)}
        ds=CalibrationDataset(id=uuid.uuid4().hex,session_id=sid,name='single synthetic',source='capture',status='IMPORTED',storage_path=str(folder),manifest_json={'file_hashes':hashes},inspection_json={})
        db.add(ds);db.flush()
        evidence={'detection':detection(),'file_hashes':hashes,'image_sha256':'generated_image','cloud_hashes':['generated_cloud'],'source':{'pairing':'single fixture','lidar_message_count':31,'point_count':10000,'start_ns':0,'end_ns':3000000000},'stability':{},'selection':{},'normalized_bag':str(folder),'image_path':str(raw)}
        scene=LidarCameraScene(id=uuid.uuid4().hex,session_id=sid,dataset_id=ds.id,role='train',revision=session.revision,active=True,status='READY',config_json={},evidence_json=evidence)
        db.add(scene)
        ev=EvidenceService.create(db,session_id=sid,evidence_type='LIDAR_CAMERA_SCENE',source='test',data={})
        service.finish(db,session,'data',ev);db.commit()
    response=client.post(base+'/runs',json={},headers=h);assert response.status_code==200,response.text
    with app.state.session_factory() as db:
        job=db.get(CalibrationJob,response.json()['id']);folder=settings.data_root/'calibration/jobs'/job.id;folder.mkdir(parents=True)
        assert len(job.payload_json['scenes'])==1
        artifacts={}
        for key in ['parameters','verification','train_overlay','train_detection']:
            path=folder/(key+'.jpg');path.write_bytes(b'generated fixture image');artifacts[key]=str(path)
        t=np.eye(4);t[:3,3]=[.12,-.24,.06]
        result={'evaluation_scope':'single_scene_fit','integrity_valid':True,'parameters':{'T_camera_optical_lidar':t.tolist(),'intrinsics':job.payload_json['configuration']['rig']['intrinsics']},'detections':{'train':detection()},'scene_ids':{'train':job.payload_json['scenes'][0]['id']},'geometry':{},'residuals':{},'artifacts':artifacts,'file_hashes':{p:file_hash(Path(p)) for p in artifacts.values()},'fixed_parameter_sha256':'test'}
        LidarCameraService(settings).complete_job(db,job,result)
        course=frozen_course(db,db.get(ExperimentSession,sid),settings)
    final=client.get(base,headers=h).json()
    assert final['acceptance']['completed']
    assert final['latest_result']['result']['evaluation_scope']=='single_scene_fit'
    assert 'validation_rms_mm' not in final['latest_result']['result']['metrics']
    assert not any('验证' in row['name'] for row in final['score']['items'])
    answers=[dict(question_id=q['id'],answer_text=q['correct']) for q in course['answers'] if q['kind']=='choice']
    assert client.put(f'/api/v1/sessions/{sid}/answers',json={'answers':answers},headers=h).status_code==200
    submitted=client.post(f'/api/v1/sessions/{sid}/submit',headers=h)
    assert submitted.status_code==200,submitted.text
    assert client.get(base,headers=h).json()['score']['total']==100
    assert client.post(base+'/single-scene-workflow',json={},headers=h).status_code==409
    assert client.post(base+'/captures',json={'camera_id':'camera0','duration_sec':3},headers=h).status_code==409


def test_explicit_upgrade_keeps_old_evidence_and_is_idempotent(single_env):
    client,app,_,sid,h,teacher,_,base=single_env
    legacy=yaml.safe_load((Path(__file__).parent/'fixtures/exp05_legacy.yaml').read_text())
    with app.state.session_factory() as db:
        old=EvidenceService.create(db,session_id=sid,evidence_type='CALIBRATION_RULES',source='legacy_fixture',data=legacy,immutable=True)
        db.commit();old_id=old.id
    assert client.get(base,headers=h).json()['course']['version']==legacy['version']
    assert client.post(base+'/single-scene-workflow',json={},headers=teacher).status_code==403
    first=client.post(base+'/single-scene-workflow',json={},headers=h)
    assert first.status_code==200,first.text
    assert first.json()['course']['workflow']=='single_snapshot'
    assert first.json()['configuration'] is None
    from app.models import Evidence
    with app.state.session_factory() as db:
        original=db.get(Evidence,old_id)
        assert original.json_data==legacy
        before=len(db.scalars(select(Evidence).where(Evidence.session_id==sid)).all())
    assert client.post(base+'/single-scene-workflow',json={},headers=h).status_code==200
    with app.state.session_factory() as db:
        assert len(db.scalars(select(Evidence).where(Evidence.session_id==sid)).all())==before
