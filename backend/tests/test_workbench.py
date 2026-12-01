from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.errors import ServiceUnavailableError
from app.main import create_app
from app.models import Student, User, WorkbenchLaunch
from app.security import hash_password
from app.services.workbench import WorkbenchService, process_identity


@pytest.fixture
def environment(tmp_path, monkeypatch):
    workspace = tmp_path/'kalibr'
    (workspace/'scripts').mkdir(parents=True)
    (workspace/'scripts/start_kalibr_teaching_cpp.sh').touch()
    settings = Settings(environment='test', database_url=f'sqlite:///{tmp_path}/test.db',
        data_root=tmp_path/'data', bag_job_root=tmp_path/'jobs', demo_bootstrap=True,
        kalibr_workspace=workspace, report_pdf_enabled=False, workbench_launch_enabled=True)
    monkeypatch.setenv('DISPLAY', ':0')
    handed_off = []
    def spawn(self, launch, ticket, launcher):
        handed_off.append((launch.id, ticket, launch.session_id))
        return os.getpid(), process_identity(os.getpid())
    monkeypatch.setattr(WorkbenchService, '_spawn', spawn)
    app = create_app(settings)
    with TestClient(app, client=('127.0.0.1', 50000)) as client:
        def login(username, password):
            response = client.post('/api/v1/auth/login', json={'username':username,'password':password})
            assert response.status_code == 200
            return {'Authorization':'Bearer '+response.json()['access_token']}
        student, teacher = login('student01','Student01!'), login('teacher01','Teacher01!')
        sid = client.post('/api/v1/experiments/EXP04/sessions', json={}, headers=student).json()['id']
        yield client, app, sid, student, teacher, handed_off, settings, login


def test_single_login_binds_current_session_and_is_single_use(environment):
    client,app,sid,student,_,sent,_,_=environment
    url=f'/api/v1/sessions/{sid}/calibration/workbench'
    response=client.post(url,json={},headers=student)
    assert response.status_code==200,response.text
    launch=response.json()
    assert launch['status']=='STARTING'
    assert 'ticket' not in response.text and 'token' not in response.text
    assert client.post(url,json={},headers=student).json()['id']==launch['id']
    assert len(sent)==1
    ticket=sent[0][1]
    with app.state.session_factory() as db:
        record=db.get(WorkbenchLaunch,launch['id'])
        assert record.ticket_sha256==hashlib.sha256(ticket.encode()).hexdigest()
        assert ticket not in str(record.__dict__)
    exchanged=client.post('/api/v1/auth/workbench/exchange',json={'ticket':ticket})
    assert exchanged.status_code==200,exchanged.text
    assert exchanged.headers['cache-control']=='no-store'
    assert exchanged.json()['session_id']==sid
    assert exchanged.json()['user']['username']=='student01'
    identity={'Authorization':'Bearer '+exchanged.json()['access_token']}
    assert client.get(f'/api/v1/sessions/{sid}',headers=identity).json()['id']==sid
    assert client.post('/api/v1/auth/workbench/exchange',json={'ticket':ticket}).status_code==401
    assert client.post('/api/v1/auth/workbench/exchange',json={'ticket':'x'*43}).status_code==401
    assert client.get(url+'/'+launch['id'],headers=student).json()['status']=='CONNECTED'
    assert client.post(url,json={},headers=student).json()['id']==launch['id']
    assert len(sent)==1


def test_simultaneous_ticket_exchange_only_succeeds_once(environment):
    client,_,sid,student,_,sent,_,_=environment
    client.post(f'/api/v1/sessions/{sid}/calibration/workbench',json={},headers=student)
    def exchange(_):
        return client.post('/api/v1/auth/workbench/exchange',json={'ticket':sent[0][1]}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(exchange,range(2)))==[200,401]


@pytest.mark.parametrize('invalid', ['expired','disabled','failed'])
def test_expired_disabled_or_failed_login_cannot_issue_token(environment,invalid):
    client,app,sid,student,_,sent,_,_=environment
    result=client.post(f'/api/v1/sessions/{sid}/calibration/workbench',json={},headers=student).json()
    with app.state.session_factory() as db:
        row=db.get(WorkbenchLaunch,result['id'])
        if invalid=='expired': row.expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)
        elif invalid=='disabled': db.get(User,row.user_id).enabled=False
        else: row.error='Launch failed'
        db.commit()
    assert client.post('/api/v1/auth/workbench/exchange',json={'ticket':sent[0][1]}).status_code==401
    with app.state.session_factory() as db:
        assert db.get(WorkbenchLaunch,result['id']).consumed_at is None


def test_launch_and_status_are_student_owned_and_reject_arbitrary_inputs(environment):
    client,app,sid,student,teacher,sent,_,login=environment
    url=f'/api/v1/sessions/{sid}/calibration/workbench'
    assert client.post(url,json={}).status_code==401
    assert client.post(url,json={},headers=teacher).status_code==403
    for payload in ({'command':'anything'},{'api_url':'https://other.example'},{'user_id':999},{'token':'anything'}):
        assert client.post(url,json=payload,headers=student).status_code==422
    with app.state.session_factory() as db:
        user=User(username='student02',password_hash=hash_password('Student02!'),role='student',display_name='第二位学生',enabled=True)
        db.add(user);db.flush();db.add(Student(user_id=user.id,student_no='20250002'));db.commit()
    other=login('student02','Student02!')
    assert client.post(url,json={},headers=other).status_code==403
    result=client.post(url,json={},headers=student).json()
    assert client.get(url+'/'+result['id'],headers=other).status_code==403
    assert client.get(url+'/'+result['id'],headers=teacher).status_code==403
    exp01=client.post('/api/v1/experiments/EXP01/sessions',json={},headers=student).json()['id']
    assert client.post(f'/api/v1/sessions/{exp01}/calibration/workbench',json={},headers=student).status_code==404
    assert len(sent)==1


def test_launch_failure_is_visible_and_can_retry(environment,monkeypatch):
    client,_,sid,student,_,_,_,_=environment
    def fail(*args): raise OSError('desktop unavailable')
    monkeypatch.setattr(WorkbenchService,'_spawn',fail)
    url=f'/api/v1/sessions/{sid}/calibration/workbench'
    first=client.post(url,json={},headers=student).json()
    assert first['status']=='FAILED'
    assert client.post(url,json={},headers=student).json()['id']!=first['id']


def test_launch_requires_explicit_desktop_configuration(tmp_path,monkeypatch):
    with pytest.raises(ServiceUnavailableError,match='尚未启用'):
        WorkbenchService(Settings())._check_desktop()
    monkeypatch.delenv('DISPLAY',raising=False)
    with pytest.raises(ServiceUnavailableError,match='未就绪'):
        WorkbenchService(Settings(workbench_launch_enabled=True,kalibr_workspace=tmp_path))._check_desktop()


def test_tickets_only_travel_over_stdin(environment,monkeypatch):
    _,_,sid,_,_,_,settings,_=environment
    # Exercise the real spawn boundary with a process stand-in, not the fixture's GUI stub.
    from io import BytesIO
    from app.services import workbench
    monkeypatch.setenv('APP_JWT_SECRET', 'server-key-not-for-desktop')
    captured={}
    class Pipe(BytesIO):
        def close(self): captured['payload']=self.getvalue();super().close()
    class Process:
        def __init__(self,args,**kwargs):
            captured['args']=args;captured['options']=kwargs
            self.stdin=Pipe();self.pid=os.getpid()
    monkeypatch.setattr(workbench.subprocess,'Popen',Process)
    # Read the unpatched implementation from the fixture's saved class-independent function.
    launch=WorkbenchLaunch(id='pipe-test',session_id=sid)
    original_spawn(WorkbenchService(settings),launch,'s'*43,settings.kalibr_workspace/'scripts/start_kalibr_teaching_cpp.sh')
    assert 's'*43 not in str(captured['args'])
    assert 's'*43 not in str(captured['options']['env'])
    assert 'APP_JWT_SECRET' not in captured['options']['env']
    assert captured['options']['env']['DISPLAY']==':0'
    assert b's'*43 in captured['payload']
    assert (settings.data_root/'calibration/workbench/pipe-test.log').read_bytes()==b''


original_spawn=WorkbenchService._spawn
