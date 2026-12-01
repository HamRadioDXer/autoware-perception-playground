import copy
import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app
from app.models import Capture,User,Student
from app.security import hash_password
from app.services.device import DeviceBridge
from app.services.capture_selection import catalogue
from app.services.capture import CaptureService

@pytest.fixture
def env(tmp_path,monkeypatch):
    settings=Settings(environment='test',database_url=f'sqlite:///{tmp_path}/test.db',data_root=tmp_path/'data',bag_job_root=tmp_path/'jobs',demo_bootstrap=True,report_pdf_enabled=False)
    cat=catalogue(settings)
    monkeypatch.setattr(DeviceBridge,'read_snapshot',lambda *a,**kw:{'available':True,'sensors':[dict(sensor_id=s.get('sensor_id'),online=s['group']!='camera',hz=50,quality='PASS') for s in cat['sources']]})
    app=create_app(settings)
    with TestClient(app) as client:
        def login(name,password):
            r=client.post('/api/v1/auth/login',json={'username':name,'password':password});assert r.status_code==200,r.text
            return {'Authorization':'Bearer '+r.json()['access_token']}
        student=login('student01','Student01!');teacher=login('teacher01','Teacher01!')
        sid=client.post('/api/v1/experiments/EXP01/sessions',json={},headers=student).json()['id']
        opts=client.get(f'/api/v1/sessions/{sid}/capture-options',headers=student).json()
        source=next(s for s in opts['sources'] if s['group']=='sensor' and s['available'])
        request={'duration_sec':10,'dataset_name':'exp01_selected_test','selected_topic_ids':[source['id']],'options_version':opts['version'],'validate_after_recording':True}
        yield client,app,settings,sid,student,teacher,request,source

def start(env,request=None):
    c,app,settings,sid,student,teacher,payload,source=env
    return c.post(f'/api/v1/sessions/{sid}/captures',json=request or payload,headers=student)

def finish(env,capture_id,mutate=None):
    c,app,settings,sid,student,teacher,payload,source=env
    with app.state.session_factory() as db:
        capture=db.get(Capture,capture_id);root=Path(capture.path);root.mkdir(parents=True)
        (root/'metadata.yaml').write_text('test fixture');(root/'sample.mcap').write_bytes(b'test fixture')
        (root/'camera_frame_statistics.json').write_text('{}')
        request=json.loads((settings.bag_job_root/'requests-v2'/f'{capture.job_id}.request.json').read_text())
        validation={'readable':True,'duration_sec':10,'topics':{source['topic']:{'messages':1000,'sample_valid':True,'msg_type':source['msg_type']}}}
        manifest={'request':request,'validation':copy.deepcopy(validation),'recording_window':{'start_monotonic_ns':1,'end_monotonic_ns':10_000_000_001}}
        result={'job_id':capture.job_id,'status':'COMPLETED','size_bytes':12,'validation':validation}
        if mutate:mutate(result,manifest)
        (root/'capture_manifest.json').write_text(json.dumps(manifest))
        (settings.bag_job_root/'results-v2').mkdir(exist_ok=True)
        (settings.bag_job_root/'results-v2'/f'{capture.job_id}.result.json').write_text(json.dumps(result))
    return c.get(f'/api/v1/captures/{capture_id}',headers=student)

@pytest.mark.parametrize('change',[
    {'selected_topic_ids':[]},{'selected_topic_ids':['tf']},{'selected_topic_ids':['arbitrary']},
    {'selected_topic_ids':['cam_front']},{'options_version':'old'}, {'path':'/tmp/arbitrary'}])
def test_reject_invalid_selection(env,change):
    payload={**env[6],**change};assert start(env,payload).status_code in (409,422)

def test_required_selection_and_duplicates(env):
    payload=dict(env[6]);payload.pop('selected_topic_ids');assert start(env,payload).status_code==422
    payload=dict(env[6]);payload['selected_topic_ids']*=2;assert start(env,payload).status_code==422

def test_one_source_is_sufficient_and_materials_are_hashed(env):
    first=start(env);assert first.status_code==200,first.text
    capture=first.json();assert start(env).json()['id']==capture['id']
    conflict=start(env,{**env[6],'dataset_name':'exp01_another'});assert conflict.status_code==409,conflict.text
    r=finish(env,capture['id']);assert r.status_code==200,r.text
    data=r.json();assert data['status']=='PASS',data
    assert set(data['validation_json']['topics'])=={env[7]['topic']}
    assert len(data['validation_json']['file_hashes'])==5
    files=env[0].get(f"/api/v1/captures/{capture['id']}/files",headers=env[4]);assert files.status_code==200,files.text
    assert {x['name'] for x in files.json()}=={'metadata.yaml','sample.mcap','capture_manifest.json','camera_frame_statistics.json','SHA256SUMS'}
    with env[1].state.session_factory() as db:
        row=db.get(Capture,capture['id']);(Path(row.path)/'sample.mcap').write_bytes(b'changed')
    file=next(x for x in files.json() if x['name']=='sample.mcap')
    assert env[0].get(f"/api/v1/captures/{capture['id']}/files/{file['id']}",headers=env[4]).status_code==409

@pytest.mark.parametrize('tamper',['count','type','unexpected','request','statistics'])
def test_invalid_or_mismatched_result_cannot_pass(env,tamper):
    first=start(env);assert first.status_code==200,first.text
    def mutate(r,m):
        row=r['validation']['topics'][env[7]['topic']]
        if tamper=='count':row['messages']=0;m['validation']=copy.deepcopy(r['validation'])
        if tamper=='type':row['msg_type']='sensor_msgs/msg/Image';m['validation']=copy.deepcopy(r['validation'])
        if tamper=='unexpected':r['validation']['topics']['/unselected']=copy.deepcopy(row);m['validation']=copy.deepcopy(r['validation'])
        if tamper=='request':m['request']['duration_sec']=30
        if tamper=='statistics':m['validation']['topics'][env[7]['topic']]['messages']=1
    assert finish(env,first.json()['id'],mutate).json()['status']=='FAIL'

def test_permissions_cancel_and_immutable_session(env):
    c,app,settings,sid,student,teacher,payload,source=env
    created=start(env).json();cid=created['id']
    assert c.post(f'/api/v1/captures/{cid}/cancel',headers=teacher).status_code==403
    assert c.post(f'/api/v1/captures/{cid}/cancel',headers=student).status_code==200
    assert (settings.bag_job_root/'cancel-v2'/f"{created['job_id']}.json").is_file()
    with app.state.session_factory() as db:
        user=User(username='other',password_hash=hash_password('Other123!'),role='student',display_name='Other',enabled=True);db.add(user);db.flush();db.add(Student(user_id=user.id,student_no='other'));db.commit()
    token=c.post('/api/v1/auth/login',json={'username':'other','password':'Other123!'}).json()['access_token'];other={'Authorization':'Bearer '+token}
    assert c.get(f'/api/v1/captures/{cid}',headers=other).status_code==403
    assert c.get(f'/api/v1/captures/{cid}/files',headers=other).status_code==403
    assert c.get(f'/api/v1/sessions/{sid}/capture-options',headers=other).status_code==403
    with app.state.session_factory() as db:
        row=db.get(Capture,cid);row.session.status='SUBMITTED';db.commit()
    assert start(env,{**payload,'dataset_name':'exp01_after_submit'}).status_code==409


def test_direct_recording_is_default_downloadable_but_not_graded(env):
    payload=dict(env[6]);payload.pop('validate_after_recording')
    created=start(env,payload).json()
    assert created['request_snapshot_json']['validate_after_recording'] is False
    def direct(r,m):
        r['validation']=None;m['validation']=None
        r.update(elapsed_sec=10,topics={env[7]['topic']:{'messages':300,'fps':30,'size_bytes':12}})
    data=finish(env,created['id'],direct).json()
    assert data['status']=='RECORDED',data
    assert data['validation_status']=='NOT_RUN'
    assert 'topics' not in data['validation_json']
    with env[1].state.session_factory() as db:
        row=db.get(Capture,created['id'])
        step=next(s for s in row.session.steps if s.step_code=='capture')
        assert step.status=='PENDING' and step.evidence_id is None
    files=env[0].get(f"/api/v1/captures/{created['id']}/files",headers=env[4]).json()
    assert any(f['name']=='sample.mcap' for f in files)
    assert start(env,payload).json()['id']==created['id']
    assert start(env,{**payload,'validate_after_recording':True}).status_code==409


def test_direct_recording_failure_does_not_invent_validation_errors(env):
    created=start(env,{**env[6],'validate_after_recording':False}).json()
    c,app,settings,_,student,*_=env
    result={'job_id':created['job_id'],'status':'FAILED','error':'相机编码启动失败'}
    path=settings.bag_job_root/'results-v2'/f"{created['job_id']}.result.json"
    path.parent.mkdir(exist_ok=True);path.write_text(json.dumps(result))
    data=c.get(f"/api/v1/captures/{created['id']}",headers=student).json()
    assert data['status']=='FAIL' and data['validation_status']=='NOT_RUN'
    assert data['validation_json']['reasons']==['相机编码启动失败']


def test_socket_delivers_worker_completed_capture_and_reconnect(env,monkeypatch):
    from app.websocket import _collect_events
    from sqlalchemy import select
    created=start(env).json()
    _,app,_,sid,*_=env
    monkeypatch.setattr(CaptureService,'refresh',lambda self,db,capture,*args:capture)
    with app.state.session_factory() as db:
        uid=db.scalar(select(User.id).where(User.username=='student01'))
        c=db.get(Capture,created['id']);c.status='RUNNING';c.elapsed_sec=9.8;db.commit()
    events,previous,_=_collect_events(app,sid,uid,{})
    assert next(e['payload'] for e in events if e['type']=='capture_progress')['status']=='RUNNING'
    # The durable worker completes between socket ticks (the reported bug).
    with app.state.session_factory() as db:
        c=db.get(Capture,created['id']);c.status='RECORDED';c.validation_status='NOT_RUN';c.elapsed_sec=10;db.commit()
    events,previous,_=_collect_events(app,sid,uid,previous)
    assert next(e['payload'] for e in events if e['type']=='capture_progress')['status']=='RECORDED'
    events,_,_=_collect_events(app,sid,uid,previous)
    assert not any(e['type']=='capture_progress' for e in events)
    events,_,_=_collect_events(app,sid,uid,{})
    assert next(e['payload'] for e in events if e['type']=='capture_progress')['status']=='RECORDED'
