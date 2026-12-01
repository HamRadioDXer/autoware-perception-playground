from __future__ import annotations
import hashlib
import json
from pathlib import Path
import shutil
import uuid
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.main import create_app
from app.models import CalibrationDataset, CalibrationJob, Capture, Evidence, ExperimentSession, User
from app.services.calibration import CalibrationService, file_hash

ROOT = Path(__file__).resolve().parents[2]

@pytest.fixture
def env(tmp_path, request):
    config_root=ROOT/'configs'
    if getattr(request, 'param', None) is not None:
        config_root=tmp_path/'configs'
        shutil.copytree(ROOT/'configs',config_root)
        course=yaml.safe_load((config_root/'exp04.yaml').read_text())
        course.update(max_capture_sec=request.param,version='test-capture-profile')
        (config_root/'exp04.yaml').write_text(yaml.safe_dump(course,allow_unicode=True))
    settings = Settings(environment='test', database_url=f'sqlite:///{tmp_path}/test.db', data_root=tmp_path/'data', config_root=config_root, bag_job_root=tmp_path/'jobs', report_pdf_enabled=False, demo_bootstrap=True)
    app = create_app(settings)
    with TestClient(app) as client:
        def login(name, password):
            r = client.post('/api/v1/auth/login', json={'username': name, 'password': password})
            assert r.status_code == 200, r.text
            return {'Authorization': 'Bearer '+r.json()['access_token']}
        student = login('student01', 'Student01!')
        teacher = login('teacher01', 'Teacher01!')
        r = client.post('/api/v1/experiments/EXP04/sessions', json={}, headers=student)
        assert r.status_code == 200, r.text
        sid = r.json()['id']
        lease = client.post(f'/api/v1/sessions/{sid}/calibration/editor', json={'kind':'web'}, headers=student).json()
        student.update({'X-Calibration-Editor':lease['editor_token'],'X-Calibration-Version':str(lease['version'])})
        def version_response(response):
            if response.headers.get('X-Calibration-Version') and response.request.headers.get('X-Calibration-Editor') == student['X-Calibration-Editor']:
                student['X-Calibration-Version'] = response.headers['X-Calibration-Version']
        client.event_hooks['response'].append(version_response)
        yield client, app, settings, sid, student, teacher


def prepared(env):
    client, app, settings, sid, h, _ = env
    base = f'/api/v1/sessions/{sid}/calibration'
    overview = client.get(base, headers=h).json()
    cfg = {k: overview['course'][k] for k in ('model', 'board')}
    assert client.post(base+'/configuration', json=cfg, headers=h).status_code == 200
    with app.state.session_factory() as db:
        s = db.get(ExperimentSession, sid)
        user = db.scalar(select(User).where(User.username == 'student01'))
        directory = settings.data_root/'calibration'/'datasets'/'fixture'
        directory.mkdir(parents=True)
        raw = directory/'source.db3'
        raw.write_bytes(b'test fixture replaces only trusted runtime, not public API')
        frames = []
        zones = ['screen_tl','screen_tc','screen_tr','screen_ml','screen_center','screen_mr','screen_bl','screen_bc','screen_br']
        for i in range(50):
            frames.append({'id':i,'timestamp_ns':i*1_000_000_000,'sha256':hashlib.sha256(str(i).encode()).hexdigest(),'width':1920,'height':1080,'detected':True,'corner_count':100,'blur':120.0,'screen_zone':zones[i%9],'distance':['dist_near','dist_mid','dist_far'][i%3],'tilts':[['tilt_pitch_up','tilt_pitch_down','tilt_yaw_left','tilt_yaw_right'][i%4]],'split':'train' if i<40 else 'validation','reason':None})
        index = directory/'inspection.json'
        index.write_text(json.dumps({'frames':frames}))
        files = {str(p):file_hash(p) for p in (raw,index)}
        inspection = {'frames':frames,'summary':{'train_count':40,'validation_count':10,'width':1920,'height':1080},'bag_path':str(directory),'inspection_path':str(index),'file_hashes':files}
        ds = CalibrationDataset(id=uuid.uuid4().hex,session_id=sid,name='可信验收夹具',source='upload',status='READY',storage_path=str(directory),manifest_json={'file_hashes':{str(raw):file_hash(raw)},'streams':[{'id':'0','name':'/camera','msg_type':'sensor_msgs/msg/Image','count':50}]},inspection_json=inspection)
        db.add(ds);db.flush()
        job = CalibrationJob(id=uuid.uuid4().hex,session_id=sid,dataset_id=ds.id,kind='INSPECT',status='RUNNING',revision=s.revision,payload_json={})
        db.add(job);db.flush()
        CalibrationService(settings).complete_job(db,job,inspection)
        did = ds.id
    r = client.post(base+'/selection',json={'dataset_id':did,'frame_ids':list(range(40))},headers=h)
    assert r.status_code == 200, r.text
    return base, did


def completed(env, poor=False):
    client, app, settings, sid, h, _ = env
    base,did = prepared(env)
    r=client.post(base+'/runs',json={'dataset_id':did},headers=h)
    assert r.status_code==200,r.text
    jid=r.json()['id']
    with app.state.session_factory() as db:
        job=db.get(CalibrationJob,jid)
        directory=settings.data_root/'calibration'/'jobs'/jid
        directory.mkdir(parents=True)
        artifacts={}
        for name in ('camchain','report_data','validation'):
            p=directory/(name+'.json');p.write_text('{}');artifacts[name]=str(p)
        result={'metrics':{'training_rms':.5,'validation_rms':5 if poor else .6,'validation_p95':8 if poor else 1.2,'training_count':40,'validation_count':10,'validation_total':10,'validation_success_ratio':1,'integrity_valid':True},'parameters':{'intrinsics':[1000,1000,960,540],'resolution':[1920,1080]},'artifacts':artifacts,'file_hashes':{p:file_hash(Path(p)) for p in artifacts.values()}}
        CalibrationService(settings).complete_job(db,job,result)
    course=yaml.safe_load((ROOT/'configs/exp04.yaml').read_text())
    answers=[{'question_id':q['id'],'answer_text':q['correct']} for q in course['answers'] if q.get('kind')=='choice']
    r=client.put(f'/api/v1/sessions/{sid}/answers',json={'answers':answers},headers=h)
    assert r.status_code==200,r.text
    return base,did,jid


def test_frozen_rules_no_answer_key_leak_and_configuration_constraints(env):
    client,app,settings,sid,h,_=env
    base=f'/api/v1/sessions/{sid}/calibration'
    response=client.get(base,headers=h)
    assert response.status_code==200,response.text
    course=response.json()['course']
    assert 'correct' not in json.dumps(course)
    assert 'topic' not in json.dumps(course['cameras'])
    assert 'correct' not in client.get(f'/api/v1/sessions/{sid}/evidences',headers=h).text
    assert len(client.get(f'/api/v1/sessions/{sid}',headers=h).json()['steps'])==5
    bad={'model':course['model'],'board':{**course['board'],'tagSize':.1}}
    assert client.post(base+'/configuration',json=bad,headers=h).status_code==422
    assert client.post(base+'/configuration',json={**bad,'score':100},headers=h).status_code==422
    with app.state.session_factory() as db:
        snap=db.scalar(select(Evidence).where(Evidence.session_id==sid,Evidence.evidence_type=='CALIBRATION_RULES'))
        assert snap.immutable


def test_upload_path_rejection_and_commit_checks(env):
    client,_,_,sid,h,_=env
    base=f'/api/v1/sessions/{sid}/calibration'
    response=client.post(base+'/datasets',json={'name':'bag','files':[{'name':'metadata.yaml','size_bytes':1},{'name':'../secret.db3','size_bytes':1}]},headers=h)
    assert response.status_code==422
    payload=b'not a database'
    metadata=yaml.safe_dump({'rosbag2_bagfile_information':{'storage_identifier':'sqlite3','relative_file_paths':['a.db3'],'topics_with_message_count':[{'topic_metadata':{'name':'/camera','type':'sensor_msgs/msg/Image'},'message_count':1}]}}).encode()
    files=[('metadata.yaml',metadata),('a.db3',payload)]
    r=client.post(base+'/datasets',json={'name':'bag','files':[{'name':n,'size_bytes':len(data)} for n,data in files]},headers=h)
    assert r.status_code==200,r.text
    did=r.json()['id']
    assert client.post(base+f'/datasets/{did}/commit',headers=h).status_code==422
    for i,(_,data) in enumerate(files):
        assert client.put(base+f'/datasets/{did}/files/{i}',content=data,headers=h).status_code==200
    r=client.post(base+f'/datasets/{did}/commit',headers=h)
    assert r.status_code==200,r.text
    assert r.json()['status']=='IMPORTED'  # actual SQLite is checked by isolated runtime
    assert client.put(base+f'/datasets/{did}/files/0',content=metadata,headers=h).status_code==409


def test_low_disk_rejects_import_before_dataset_creation(env, monkeypatch):
    client,app,_,sid,h,_=env
    monkeypatch.setattr('app.services.calibration.shutil.disk_usage', lambda _: SimpleNamespace(free=0))
    response=client.post(f'/api/v1/sessions/{sid}/calibration/datasets',json={
        'name':'no room', 'files':[{'name':'metadata.yaml','size_bytes':10},{'name':'camera.db3','size_bytes':100}]
    },headers=h)
    assert response.status_code==422, response.text
    assert 'DISK_SPACE_LOW' in response.text
    with app.state.session_factory() as db:
        assert db.scalar(select(CalibrationDataset).where(CalibrationDataset.session_id==sid)) is None


def test_student_can_reuse_own_exp01_camera_bag(env):
    client,app,settings,sid,h,_=env
    bag=settings.data_root/'experiments'/'2026'/'EXP01'/'student01'/'capture'/'camera-bag'
    bag.mkdir(parents=True)
    (bag/'camera.mcap').write_bytes(b'mcap fixture')
    (bag/'metadata.yaml').write_text(yaml.safe_dump({'rosbag2_bagfile_information':{
        'storage_identifier':'mcap','relative_file_paths':['camera.mcap'],
        'topics_with_message_count':[{'topic_metadata':{'name':'/camera0/image_raw/compressed','type':'sensor_msgs/msg/CompressedImage'},'message_count':300}],
    }}))
    with app.state.session_factory() as db:
        current=db.get(ExperimentSession,sid)
        source=ExperimentSession(experiment_code='EXP01',student_id=current.student_id,status='RUNNING')
        db.add(source);db.flush()
        capture=Capture(session_id=source.id,job_id=uuid.uuid4().hex,requested_duration_sec=10,actual_duration_sec=10,
            dataset_name='exp01_camera_bag',path=str(bag),size_bytes=sum(p.stat().st_size for p in bag.iterdir()),status='RECORDED',
            request_snapshot_json={'sources':[{'topic':'/camera0/image_raw/compressed','msg_type':'sensor_msgs/msg/CompressedImage'}]})
        db.add(capture);db.commit();capture_id=capture.id
    base=f'/api/v1/sessions/{sid}/calibration'
    listed=client.get(base+'/recorded-bags',headers=h)
    assert listed.status_code==200,listed.text
    assert [row['id'] for row in listed.json()]==[capture_id]
    used=client.post(base+f'/recorded-bags/{capture_id}/use',headers=h)
    assert used.status_code==200,used.text
    assert used.json()['source']=='exp01_capture'
    assert used.json()['streams'][0]['name']=='/camera0/image_raw/compressed'


@pytest.mark.parametrize('env',[180,240],indirect=True)
def test_capture_duration_uses_frozen_course_limit(env):
    client,app,_,sid,h,_=env
    base=f'/api/v1/sessions/{sid}/calibration'
    course=client.get(base,headers=h).json()['course']
    camera_id=course['cameras'][0]['id']
    maximum=course['max_capture_sec']
    assert client.post(base+'/captures',json={'camera_id':camera_id,'duration_sec':maximum+1},headers=h).status_code==422
    response=client.post(base+'/captures',json={'camera_id':camera_id,'duration_sec':maximum},headers=h)
    assert response.status_code==200,response.text
    with app.state.session_factory() as db:
        job=db.get(CalibrationJob,response.json()['id'])
        session=db.get(ExperimentSession,sid)
        assert job.revision==session.revision
        assert job.payload_json['duration_sec']==maximum
        assert job.payload_json['course']['max_capture_sec']==maximum


def test_validation_frames_forbidden_and_selection_invalidates(env):
    client,_,_,sid,h,_=env
    base,did,jid=completed(env)
    assert client.get(base,headers=h).json()['acceptance']['passed']
    for frames in (list(range(29))+[40], [0]*30, list(range(29))):
        assert client.post(base+'/selection',json={'dataset_id':did,'frame_ids':frames},headers=h).status_code==422
    r=client.post(base+'/selection',json={'dataset_id':did,'frame_ids':list(range(30))},headers=h)
    assert r.status_code==200,r.text
    assert client.get(base,headers=h).json()['latest_result'] is None
    assert client.post(f'/api/v1/sessions/{sid}/submit',headers=h).status_code==422


@pytest.mark.parametrize('poor',[False,True])
def test_submission_teacher_review_and_retry_without_full_vehicle(env,poor):
    client,app,settings,sid,h,teacher=env
    base,did,jid=completed(env,poor)
    before=client.get(base,headers=h).json()
    assert before['acceptance']['completed']
    assert before['acceptance']['passed'] is (not poor)
    assert before['score']['total']==(70 if poor else 100)
    r=client.post(f'/api/v1/sessions/{sid}/submit',headers=h)
    assert r.status_code==200,r.text
    submission=r.json()
    assert client.post(f'/api/v1/sessions/{sid}/submit',headers=h).json()['id']==submission['id']
    assert client.post(base+'/selection',json={'dataset_id':did,'frame_ids':list(range(30))},headers=h).status_code==409
    detail=client.get(f'/api/v1/teacher/sessions/{sid}',headers=teacher)
    assert detail.status_code==200,detail.text
    assert detail.json()['calibration']['acceptance']['passed'] is (not poor)
    review=client.post(f"/api/v1/teacher/submissions/{submission['id']}/review",json={'final_score':88,'adjustment_reason':'课堂复核','teacher_comment':'保留技术验收结论'},headers=teacher)
    assert review.status_code==200,review.text
    assert review.json()['submission']['auto_score']==(70 if poor else 100)
    assert review.json()['report']['version']==2
    assert client.get(base,headers=h).json()['score']==before['score']
    retry=client.post(base+'/retry',json={},headers=h)
    assert retry.status_code==200,retry.text
    assert retry.json()['id']!=sid
    assert client.post(base+'/retry',json={},headers=h).json()['id']==retry.json()['id']


def test_tamper_fails_submission_and_ids_are_session_scoped(env):
    client,app,settings,sid,h,teacher=env
    base,did,jid=completed(env)
    with app.state.session_factory() as db:
        job=db.get(CalibrationJob,jid)
        Path(job.result_json['artifacts']['camchain']).write_text('tampered')
    response=client.post(f'/api/v1/sessions/{sid}/submit',headers=h)
    assert response.status_code==422,response.text
    assert response.json()['code']=='ARTIFACT_CHANGED'
    assert client.get(base+'/jobs/not-a-job',headers=h).status_code==404
    assert client.post(base+'/runs',json={'dataset_id':did,'rms':0,'passed':True},headers=h).status_code==422
    assert client.post(base+'/runs',json={'dataset_id':did},headers=teacher).status_code==403
    assert client.get(base).status_code==401


def test_stale_edit_session_is_reloaded_after_submission(env):
    client,app,settings,sid,h,_=env
    base,_,_=completed(env)
    from app.errors import ConflictError
    with app.state.session_factory() as stale_db:
        stale=stale_db.get(ExperimentSession,sid)
        user=stale_db.scalar(select(User).where(User.username=='student01'))
        assert stale.status=='SUBMITTABLE'
        response=client.post(f'/api/v1/sessions/{sid}/submit',headers=h)
        assert response.status_code==200,response.text
        with pytest.raises(ConflictError,match='read-only'):
            CalibrationService(settings).session(stale_db,sid,user,edit=True)


def test_cross_student_cannot_read_or_mutate_calibration(env):
    client,app,settings,sid,h,teacher=env
    from app.models import Student
    from app.security import hash_password
    with app.state.session_factory() as db:
        user=User(username='student02',password_hash=hash_password('Student02!'),role='student',display_name='第二名学生')
        db.add(user);db.flush();db.add(Student(user_id=user.id,student_no='student02'));db.commit()
    token=client.post('/api/v1/auth/login',json={'username':'student02','password':'Student02!'}).json()['access_token']
    foreign={'Authorization':'Bearer '+token}
    base=f'/api/v1/sessions/{sid}/calibration'
    assert client.get(base,headers=foreign).status_code==403
    assert client.post(base+'/captures',json={'camera_id':'camera1','duration_sec':10},headers=foreign).status_code==403
    assert client.post(f'/api/v1/sessions/{sid}/submit',headers=foreign).status_code==403
