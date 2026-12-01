"""EXP05 trust-boundary, numerical and submission regressions.

API lifecycle fixtures replace only the trusted runtime; geometric tests use
known transforms. Real C++/ROS fixtures are exercised separately by verification scripts.
"""
import copy
import hashlib
import json
from pathlib import Path
import uuid
import numpy as np
import pytest
import yaml
from sqlalchemy import select
from test_calibration import env
from app.models import CalibrationDataset,CalibrationJob,ExperimentSession,LidarCameraScene,User,Student,WorkbenchLaunch
from app.services.lidar_camera import LidarCameraService
from app.services.calibration import file_hash,frozen_course,public_course
from app.services.workbench import WorkbenchService,process_identity
from app.security import hash_password
from app.lidar_camera_math import solve,residuals,rigid,geometry,pose_difference
from app.calibration_worker import CalibrationWorker
from app.lidar_camera_math import autoware_extrinsic


@pytest.fixture
def lc(env, monkeypatch):
    client,app,settings,_,headers,teacher=env
    original_rule_file=type(settings).rule_file
    legacy=Path(__file__).parent/'fixtures/exp05_legacy.yaml'
    monkeypatch.setattr(type(settings),'rule_file',lambda self,code: legacy if code=='EXP05' else original_rule_file(self,code))
    r=client.post('/api/v1/experiments/EXP05/sessions',json={},headers=headers)
    assert r.status_code==200,r.text
    sid=r.json()['id'];base=f'/api/v1/sessions/{sid}/lidar-camera'
    r=client.post(base+'/configuration',json={'rig_id':'camera4_livox'},headers=headers)
    assert r.status_code==200,r.text
    return client,app,settings,sid,headers,teacher,base


def detection(role='train',offset=0):
    points=np.array([[-.25,-.2,3],[-.25,.2,3],[.25,.2,3],[.25,-.2,3]])
    if role=='validation':points+=np.array([.4,0,.3])
    shift=np.array([.12,-.24,.06])
    return {'marker_ids':[1,2,4,3],'corner_count':16,'center_ids':[0,1,2,3],'correspondence':'fixed_mount_clockwise_v1','image_size':[1920,1080],'board_translation_m':points.mean(0).tolist(),'board_normal':[0,0,-1],'camera_centers_m':(points+offset).tolist(),'lidar_centers_m':(points-shift).tolist()}


def ready_scenes(lc):
    client,app,settings,sid,headers,_,base=lc
    with app.state.session_factory() as db:
        session=db.get(ExperimentSession,sid);service=LidarCameraService(settings)
        for role in ('train','validation'):
            did=uuid.uuid4().hex;folder=settings.data_root/'calibration/datasets'/did;folder.mkdir(parents=True)
            raw=folder/'fixture.db3';raw.write_text('trusted synthetic fixture '+role)
            hashes={str(raw):file_hash(raw)}
            dataset=CalibrationDataset(id=did,session_id=sid,name='synthetic '+role,source='upload',status='IMPORTED',storage_path=str(folder),manifest_json={'file_hashes':hashes,'bag_uri':str(raw),'first_timestamp_ns':1,'streams':[{'id':'0','name':'/points','msg_type':'sensor_msgs/msg/PointCloud2','count':40}]},inspection_json={'summary':{'images':[{'id':'0','name':'fixture.png','width':1920,'height':1080}]}})
            db.add(dataset)
            evidence={'detection':detection(role),'file_hashes':hashes,'image_sha256':hashlib.sha256(role.encode()).hexdigest(),'cloud_hashes':[role+'1',role+'2'],'source':{'pairing':'synthetic test fixture','lidar_message_count':40,'point_count':20000,'start_ns':0,'end_ns':10000000000},'stability':{'status':'VERIFIED'},'selection':{},'normalized_bag':str(folder),'image_path':str(raw)}
            scene=LidarCameraScene(id=uuid.uuid4().hex,session_id=sid,dataset_id=did,role=role,revision=session.revision,active=True,status='READY',config_json={},evidence_json=evidence)
            db.add(scene)
        from app.services.evidence import EvidenceService
        ev=EvidenceService.create(db,session_id=sid,evidence_type='LIDAR_CAMERA_SCENE',source='synthetic_test_runtime',data={})
        service.finish(db,session,'data',ev);db.commit()
    return base


def completed(lc,poor=False):
    client,app,settings,sid,headers,_,base=lc
    ready_scenes(lc)
    r=client.post(base+'/runs',json={},headers=headers);assert r.status_code==200,r.text
    jid=r.json()['id']
    with app.state.session_factory() as db:
        job=db.get(CalibrationJob,jid);root=settings.data_root/'calibration/jobs'/jid;root.mkdir(parents=True)
        artifacts={}
        for name in ('parameters','verification','train_overlay','validation_overlay','train_detection','validation_detection'):
            path=root/(name+'.jpg');path.write_bytes(b'synthetic API lifecycle fixture');artifacts[name]=str(path)
        t=np.eye(4);t[:3,3]=[.12,-.24,.06]
        course=frozen_course(db,db.get(ExperimentSession,sid),settings)
        result={'parameters':{'T_camera_optical_lidar':t.tolist(),'intrinsics':course['rigs'][0]['intrinsics']},'detections':{'train':detection(),'validation':detection('validation',.1 if poor else 0)},'scene_ids':{s['role']:s['id'] for s in job.payload_json['scenes']},'geometry':{},'residuals':{},'metrics':{'validation_rms_mm':0},'integrity_valid':True,'fixed_parameter_sha256':'synthetic','artifacts':artifacts,'file_hashes':{p:file_hash(Path(p)) for p in artifacts.values()}}
        LidarCameraService(settings).complete_job(db,job,result)
    return jid


def answer_all(lc):
    client,app,settings,sid,h,_,_=lc
    c=yaml.safe_load(settings.rule_file('EXP05').read_text())
    r=client.put(f'/api/v1/sessions/{sid}/answers',headers=h,json={'answers':[{'question_id':q['id'],'answer_text':q['correct']} for q in c['answers'] if q['kind']=='choice']})
    assert r.status_code==200,r.text


def enable_live_capture(monkeypatch):
    """Exercise the dormant path without mutating immutable rule evidence."""
    def hybrid_course(db,session,settings):
        course=frozen_course(db,session,settings)
        return {**course,'acceptance_mode':'hybrid','live_capture_enabled':True}
    monkeypatch.setattr('app.services.lidar_camera.frozen_course',hybrid_course)


def test_known_transform_fixed_validation_and_perturbation():
    a=detection();b=detection('validation')
    t=solve(a['lidar_centers_m'],a['camera_centers_m']);before=t.tobytes()
    assert residuals(t,b['lidar_centers_m'],b['camera_centers_m'])['rms_mm']<1e-9
    assert t.tobytes()==before
    wrong=t.copy();wrong[0,3]+=.1
    assert residuals(wrong,b['lidar_centers_m'],b['camera_centers_m'])['rms_mm']>99.99
    theta=.03;wrong=t.copy();wrong[:3,:3]=[[np.cos(theta),0,np.sin(theta)],[0,1,0],[-np.sin(theta),0,np.cos(theta)]]
    assert residuals(wrong,b['lidar_centers_m'],b['camera_centers_m'])['rms_mm']>50
    assert t.tobytes()==before


def test_legacy_exp05_rule_is_exposed_as_offline_only():
    course=public_course({'experiment_code':'EXP05','answers':[]})
    assert course['acceptance_mode']=='offline_bag'
    assert course['live_capture_enabled'] is False

@pytest.mark.parametrize('bad',[float('nan'),float('inf'),2])
def test_illegal_transform(bad):
    t=np.eye(4);t[0,0]=bad
    with pytest.raises(ValueError):rigid(t)


def test_course_config_frozen_and_no_answer_leak(lc):
    client,app,settings,sid,h,_,base=lc
    overview=client.get(base,headers=h).json()
    assert overview['course']['experiment_code']=='EXP05'
    assert overview['course']['acceptance_mode']=='offline_bag'
    assert overview['course']['live_capture_enabled'] is False
    assert 'correct' not in json.dumps(overview['course'])
    assert len(overview['course']['steps'])==4
    assert not overview['acceptance']['completed']
    assert client.get(f'/api/v1/sessions/{sid}/calibration',headers=h).status_code==404
    assert client.post(base+'/configuration',headers=h,json={'rig_id':'invented'}).status_code==422
    for payload in ({'score':100},{'path':'/tmp/x'},{'T_camera_optical_lidar':np.eye(4).tolist()}):
        assert client.post(base+'/runs',headers=h,json=payload).status_code==422
    capture=client.post(base+'/captures',headers=h,json={'role':'train','duration_sec':10})
    assert capture.status_code==422 and 'LIVE_CAPTURE_DISABLED' in capture.text


def test_submission_teacher_review_retry_and_html_escape(lc):
    client,app,settings,sid,h,teacher,base=lc
    completed(lc);answer_all(lc)
    r=client.put(f'/api/v1/sessions/{sid}/answers',headers=h,json={'answers':[{'question_id':'analysis','answer_text':'<script>alert(1)</script>'}]});assert r.status_code==200
    overview=client.get(base,headers=h).json();assert overview['acceptance']['passed'];assert overview['score']['total']==100
    r=client.post(f'/api/v1/sessions/{sid}/submit',headers=h,json={});assert r.status_code==200,r.text
    assert client.post(f'/api/v1/sessions/{sid}/submit',headers=h,json={}).json()==r.json()
    assert client.post(base+'/configuration',headers=h,json={'rig_id':'camera4_livox'}).status_code==409
    assert client.post(base+'/runs',headers=h,json={}).status_code==409
    details=client.get(f'/api/v1/teacher/sessions/{sid}',headers=teacher);assert details.status_code==200,details.text
    assert details.json()['calibration']['acceptance']['passed']
    submission_id=details.json()['submission']['id']
    review=f'/api/v1/teacher/submissions/{submission_id}/review'
    assert client.post(review,headers=teacher,json={'final_score':95,'adjustment_reason':'','teacher_comment':'复核'}).status_code==422
    adjusted=client.post(review,headers=teacher,json={'final_score':95,'adjustment_reason':'课堂补充分析未完整','teacher_comment':'补充坐标变换方向说明'})
    assert adjusted.status_code==200,adjusted.text
    assert adjusted.json()['submission']['auto_score']==100
    assert adjusted.json()['submission']['final_score']==95
    assert adjusted.json()['report']['version']==2
    assert [r['version'] for r in adjusted.json()['report_history']]==[2,1]
    html=list((settings.data_root/'reports').rglob('report.html'))[0].read_text()
    assert '&lt;script&gt;' in html and '<script>alert' not in html
    evidence_text=client.get(f'/api/v1/sessions/{sid}/evidences',headers=h).text
    assert str(settings.data_root) not in evidence_text
    retry=client.post(base+'/retry',headers=h,json={});assert retry.status_code==200,retry.text
    assert retry.json()['id']!=sid
    assert client.get(base,headers=h).json()['score']['total']==100


def test_bad_quality_can_submit_and_metrics_are_recomputed(lc):
    client,app,_,sid,h,_,base=lc
    completed(lc,poor=True);answer_all(lc)
    result=client.get(base,headers=h).json()
    assert result['acceptance']['completed'] and not result['acceptance']['passed']
    assert result['latest_result']['result']['metrics']['validation_rms_mm']>100
    assert client.post(f'/api/v1/sessions/{sid}/submit',headers=h,json={}).status_code==200


def test_repeated_image_or_pointcloud_rejected(lc):
    client,app,_,sid,h,_,base=lc;ready_scenes(lc)
    with app.state.session_factory() as db:
        scenes=LidarCameraService(app.state.settings).scenes(db,db.get(ExperimentSession,sid))
        scenes[1].evidence_json={**scenes[1].evidence_json,'cloud_hashes':scenes[0].evidence_json['cloud_hashes']};db.commit()
    assert client.post(base+'/runs',headers=h,json={}).status_code==422


def test_hash_change_and_stale_result_rejected(lc):
    client,app,_,sid,h,_,base=lc;completed(lc);answer_all(lc)
    with app.state.session_factory() as db:
        scene=db.scalar(select(LidarCameraScene).where(LidarCameraScene.session_id==sid))
        Path(next(iter(scene.evidence_json['file_hashes']))).write_text('changed')
    r=client.post(f'/api/v1/sessions/{sid}/submit',headers=h,json={});assert r.status_code==422,r.text
    with app.state.session_factory() as db:
        session=db.get(ExperimentSession,sid);session.revision+=1;db.commit()
    assert not client.get(base,headers=h).json()['acceptance']['completed']


def test_insufficient_pose_cannot_pass(lc):
    client,app,settings,sid,h,_,base=lc;completed(lc);answer_all(lc)
    with app.state.session_factory() as db:
        service=LidarCameraService(settings);session=db.get(ExperimentSession,sid);job=service.current_job(db,session)
        result=copy.deepcopy(job.result_json);result['detections']['validation']=result['detections']['train'];service.complete_job(db,job,result)
    result=client.get(base,headers=h).json()
    assert result['acceptance']['completed'] and not result['acceptance']['passed']
    assert '两组板位差异不足' in result['acceptance']['reasons']


def test_cross_student_access_and_immutable_inputs(lc):
    client,app,settings,sid,h,teacher,base=lc
    with app.state.session_factory() as db:
        user=User(username='second',password_hash=hash_password('Student02!'),role='student',display_name='Second',enabled=True);db.add(user);db.flush();db.add(Student(user_id=user.id,student_no='S2',class_name='test'));db.commit()
    token=client.post('/api/v1/auth/login',json={'username':'second','password':'Student02!'}).json()['access_token']
    assert client.get(base,headers={'Authorization':'Bearer '+token}).status_code==403
    for path in ('/configuration','/datasets','/runs','/captures'):
        assert client.post(base+path,json={},headers=teacher).status_code==403
    for name in ('../source.db3','/tmp/evil.db3','.hidden.db3','meta\\x.db3'):
        assert client.post(base+'/datasets',headers=h,json={'name':'invalid','files':[{'name':name,'size_bytes':10}]}).status_code==422


def test_job_cancel_restart_recovery(lc):
    client,app,settings,sid,h,_,base=lc;ready_scenes(lc)
    r=client.post(base+'/runs',headers=h,json={});jid=r.json()['id']
    assert client.post(base+f'/jobs/{jid}/cancel',headers=h).json()['status']=='CANCELLED'
    r=client.post(base+'/runs',headers=h,json={});jid=r.json()['id']
    with app.state.session_factory() as db:
        db.get(CalibrationJob,jid).status='RUNNING';db.commit()
    worker=CalibrationWorker(settings);worker.recover();worker.engine.dispose()
    assert client.get(base+f'/jobs/{jid}',headers=h).json()['status']=='INTERRUPTED'


def test_exp05_single_login(lc,monkeypatch):
    import os
    client,app,settings,sid,h,_,base=lc
    app.state.settings=settings.model_copy(update={"workbench_launch_enabled":True})
    monkeypatch.setenv('DISPLAY',':0')
    tickets=[]
    def spawn(self,launch,ticket,launcher):
        assert launcher==settings.fast_calib_workspace/'scripts/start_teaching.sh'
        tickets.append(ticket);return os.getpid(),process_identity(os.getpid())
    monkeypatch.setattr(WorkbenchService,'_spawn',spawn)
    r=client.post(base+'/workbench',headers=h,json={});assert r.status_code==200,r.text
    result=client.post('/api/v1/auth/workbench/exchange',json={'ticket':tickets[0]});assert result.status_code==200,result.text
    assert result.json()['session_id']==sid
    assert client.post('/api/v1/auth/workbench/exchange',json={'ticket':tickets[0]}).status_code==401


def test_low_disk_rejects_capture_and_import(lc,monkeypatch):
    from types import SimpleNamespace
    client,app,settings,sid,h,_,base=lc
    enable_live_capture(monkeypatch)
    monkeypatch.setattr('app.services.lidar_camera.shutil.disk_usage',lambda _:SimpleNamespace(free=0))
    for path,payload in [('/captures',{'role':'train','duration_sec':10}),('/datasets',{'name':'no space','files':[{'name':'a.db3','size_bytes':50}]})]:
        response=client.post(base+path,headers=h,json=payload)
        assert response.status_code==422 and 'DISK_SPACE_LOW' in response.text


def test_capture_cancel_cannot_commit_empty_recording(lc,monkeypatch):
    client,app,settings,sid,h,_,base=lc
    enable_live_capture(monkeypatch)
    job=client.post(base+'/captures',headers=h,json={'role':'train','duration_sec':10}).json()
    assert client.post(base+f"/jobs/{job['id']}/cancel",headers=h).json()['status']=='CANCELLED'
    response=client.post(base+f"/datasets/{job['dataset_id']}/commit",headers=h)
    assert response.status_code==422
    assert not client.get(base,headers=h).json()['acceptance']['completed']


def test_frozen_intrinsics_and_artifact_integrity(lc):
    client,app,settings,sid,h,_,base=lc;jid=completed(lc)
    with app.state.session_factory() as db:
        service=LidarCameraService(settings);job=db.get(CalibrationJob,jid)
        result=copy.deepcopy(job.result_json);result['parameters']['intrinsics']['fx']*=1.1
        with pytest.raises(ValueError,match='intrinsics'):service.complete_job(db,job,result)
    with app.state.session_factory() as db:
        job=db.get(CalibrationJob,jid);Path(job.result_json['artifacts']['verification']).write_text('tampered')
    answer_all(lc)
    assert client.post(f'/api/v1/sessions/{sid}/submit',headers=h,json={}).status_code==422


def test_worker_timeout_has_terminal_state(lc,monkeypatch):
    import subprocess
    client,app,settings,sid,h,_,base=lc;ready_scenes(lc)
    job=client.post(base+'/runs',headers=h,json={}).json()
    worker=CalibrationWorker(settings.model_copy(update={'calibration_job_timeout_sec':0}))
    real_popen=subprocess.Popen
    monkeypatch.setattr('app.calibration_worker.subprocess.Popen',lambda _args,**kwargs:real_popen(['/bin/sleep','1'],**kwargs))
    worker.run_once();worker.engine.dispose()
    final=client.get(base+f"/jobs/{job['id']}",headers=h).json()
    assert final['status']=='TIMED_OUT',final
    assert not client.get(base,headers=h).json()['acceptance']['completed']


def test_autoware_export_frame_direction_and_units():
    theta=.37
    t=np.eye(4);t[:3,:3]=[[np.cos(theta),-np.sin(theta),0],[np.sin(theta),np.cos(theta),0],[0,0,1]];t[:3,3]=[.13,-.24,.5]
    values=autoware_extrinsic(t,'lidar','camera_flu')['lidar']['camera_flu']
    r,p,y=(values[k] for k in ('roll','pitch','yaw'))
    rx=np.array([[1,0,0],[0,np.cos(r),-np.sin(r)],[0,np.sin(r),np.cos(r)]])
    ry=np.array([[np.cos(p),0,np.sin(p)],[0,1,0],[-np.sin(p),0,np.cos(p)]])
    rz=np.array([[np.cos(y),-np.sin(y),0],[np.sin(y),np.cos(y),0],[0,0,1]])
    child_pose=np.eye(4);child_pose[:3,:3]=rz@ry@rx;child_pose[:3,3]=[values[k] for k in ('x','y','z')]
    optical_from_flu=np.eye(4);optical_from_flu[:3,:3]=[[0,-1,0],[0,0,-1],[1,0,0]]
    assert np.allclose(t@child_pose,optical_from_flu,atol=1e-9)


def test_exp05_manifest_preserves_duplicate_basenames():
    from app.services.calibration import public_evidence
    paths={'/private/calibration/jobs/first/detection.json':'a','/private/calibration/jobs/second/detection.json':'b'}
    public=public_evidence('LIDAR_CAMERA_RUN',{'file_hashes':paths})['file_hashes']
    assert len(public)==2 and set(public.values())=={'a','b'}
    assert '/private' not in str(public)


def test_web_reuses_only_owned_combined_recordings_and_keeps_lc_queue(lc):
    from app.models import Capture
    client, app, settings, sid, headers, teacher, base = lc
    with app.state.session_factory() as db:
        current = db.get(ExperimentSession, sid)
        other_user = User(username='lc-other', password_hash=hash_password('Student02!'), role='student', display_name='Other', enabled=True)
        db.add(other_user); db.flush()
        other = Student(user_id=other_user.id, student_no='LC-OTHER', class_name='test')
        db.add(other); db.flush()
        ids = {}
        for kind, student_id in [('combined', current.student_id), ('image_only', current.student_id), ('other', other.id)]:
            source = ExperimentSession(experiment_code='EXP01', student_id=student_id, status='RUNNING')
            db.add(source); db.flush()
            folder = settings.data_root/'recorded-bags'/kind; folder.mkdir(parents=True)
            (folder/'record.mcap').write_bytes(b'API ownership fixture, not a real bag')
            (folder/'metadata.yaml').write_text('rosbag2_bagfile_information: {}')
            sources = [{'topic': '/image/compressed', 'msg_type': 'sensor_msgs/msg/CompressedImage'}]
            if kind != 'image_only': sources.append({'topic': '/points', 'msg_type': 'sensor_msgs/msg/PointCloud2'})
            capture = Capture(session_id=source.id, job_id=uuid.uuid4().hex, requested_duration_sec=10, actual_duration_sec=10, dataset_name=kind, path=str(folder), status='RECORDED', request_snapshot_json={'sources': sources})
            db.add(capture); db.flush(); ids[kind] = capture.id
        db.commit()
    result = client.get(base+'/recorded-bags', headers=headers)
    assert result.status_code == 200, result.text
    assert [item['id'] for item in result.json()] == [ids['combined']]
    assert result.json()[0]['lidar_topics'] == ['/points']
    assert str(settings.data_root) not in result.text
    for kind in ('image_only', 'other'):
        assert client.post(base+f"/recorded-bags/{ids[kind]}/use", headers=headers).status_code == 404
    assert client.post(base+f"/recorded-bags/{ids['combined']}/use", headers=teacher).status_code == 403
    used = client.post(base+f"/recorded-bags/{ids['combined']}/use", headers=headers)
    assert used.status_code == 200, used.text
    assert used.json()['source'] == 'exp01_capture' and used.json()['status'] == 'IMPORTING'
    again = client.post(base+f"/recorded-bags/{ids['combined']}/use", headers=headers)
    assert again.status_code == 200 and again.json()['id'] == used.json()['id']
    with app.state.session_factory() as db:
        jobs = list(db.scalars(select(CalibrationJob).where(CalibrationJob.dataset_id == used.json()['id'])))
        assert len(jobs) == 1 and jobs[0].kind == 'LC_IMPORT'
        assert jobs[0].payload_json['experiment_code'] == 'EXP05'
        target = db.get(CalibrationDataset, used.json()['id'])
        assert Path(target.storage_path, 'record.mcap').read_bytes() == b'API ownership fixture, not a real bag'
