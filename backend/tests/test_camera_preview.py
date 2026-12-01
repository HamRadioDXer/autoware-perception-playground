import asyncio
import json
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from sqlalchemy import select

from app.config import Settings
from app.main import create_app
from app.camera_preview import camera_status, ClientMessage
from app.models import User, Student
from app.security import hash_password


@pytest.fixture
def preview(tmp_path):
    settings = Settings(environment='test',database_url=f'sqlite:///{tmp_path}/db',data_root=tmp_path/'data',agent_snapshot_path=tmp_path/'missing-ros-status.json',camera_preview_provider='hub_webrtc',camera_preview_root=tmp_path/'preview',demo_bootstrap=True,report_pdf_enabled=False)
    settings.camera_preview_root.mkdir()
    app = create_app(settings)
    with TestClient(app) as client:
        token = client.post('/api/v1/auth/login',json={'username':'student01','password':'Student01!'}).json()['access_token']
        headers = {'Authorization':f'Bearer {token}'}
        sid = client.post('/api/v1/experiments/EXP01/sessions',headers=headers,json={}).json()['id']
        yield app,client,settings,token,headers,sid


def live(settings):
    now = time.monotonic_ns()
    data = dict(pid=os.getpid(),boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),start_ticks=Path('/proc/self/stat').read_text().rsplit(')',1)[1].split()[19],updated_monotonic_ns=now,capture_monotonic_ns=now,encode_monotonic_ns=now,capture_fps=30,encode_fps=30,captured=10,encoded=9,health_flags=2)
    (settings.camera_preview_root/'video0.json').write_text(json.dumps(data))
    return data


def test_live_status_is_not_ros_evidence_and_stale_pid_rejected(preview):
    app,c,s,t,h,sid = preview
    data=live(s)
    result=c.get(f'/api/v1/sessions/{sid}/camera-preview',headers=h)
    assert result.status_code==200
    cam=result.json()['cameras'][0]
    assert cam['state']=='live' and cam['capture_fps']==30
    assert '偏暗' in cam['input_hint']
    assert not result.json()['gateway_online']
    response=c.get(f'/api/v1/sessions/{sid}/devices',headers=h)
    assert response.status_code==200
    sensors=response.json()['sensors']
    assert len(sensors)>0
    assert not any(x.get('online') for x in sensors)
    data['capture_monotonic_ns']-=3_000_000_000
    (s.camera_preview_root/'video0.json').write_text(json.dumps(data))
    assert camera_status(s,0).state=='stalled'
    data['start_ticks']='not-current-process'
    (s.camera_preview_root/'video0.json').write_text(json.dumps(data))
    assert camera_status(s,0).state=='offline'
    (s.camera_preview_root/'video0.error.json').write_text(json.dumps({'state':'device_busy','boot_id':data['boot_id']}))
    assert camera_status(s,0).state=='device_busy'


def test_preview_permission_and_first_message(preview):
    app,c,s,t,h,sid = preview
    url=f'/api/v1/sessions/{sid}/camera-preview'
    assert c.get(url).status_code==401
    with c.websocket_connect(f'/ws/sessions/{sid}/camera-preview/video0') as ws:
        ws.send_json({'type':'ping'})
        with pytest.raises(WebSocketDisconnect) as err: ws.receive_json()
        assert err.value.code==4401
    with c.websocket_connect(f'/ws/sessions/{sid}/camera-preview/video99') as ws:
        with pytest.raises(WebSocketDisconnect) as err: ws.receive_json()
        assert err.value.code==4404
    with app.state.session_factory() as db:
        user=db.scalar(select(User).where(User.username=='student01'))
        user.must_change_password=True; db.commit()
    assert c.get(url,headers=h).status_code==403
    with c.websocket_connect(f'/ws/sessions/{sid}/camera-preview/video0') as ws:
        ws.send_json({'type':'auth','token':t})
        with pytest.raises(WebSocketDisconnect) as err: ws.receive_json()
        assert err.value.code==4401


def test_cross_student_and_revocation(preview):
    app,c,s,t,h,sid=preview
    with app.state.session_factory() as db:
        other=User(username='second',password_hash=hash_password('Second123!'),role='student',display_name='Other',enabled=True)
        db.add(other); db.flush(); db.add(Student(user_id=other.id,student_no='002',class_name='')); db.commit()
    token=c.post('/api/v1/auth/login',json={'username':'second','password':'Second123!'}).json()['access_token']
    assert c.get(f'/api/v1/sessions/{sid}/camera-preview',headers={'Authorization':f'Bearer {token}'}).status_code==403
    with c.websocket_connect(f'/ws/sessions/{sid}/camera-preview/video0') as ws:
        ws.send_json({'type':'auth','token':token})
        with pytest.raises(WebSocketDisconnect): ws.receive_json()
    from app.camera_preview import authorize
    authorize(app,sid,t)
    with app.state.session_factory() as db:
        user=db.scalar(select(User).where(User.username=='student01')); user.token_version+=1; db.commit()
    with pytest.raises(Exception): authorize(app,sid,t)
    assert c.get(f'/api/v1/sessions/{sid}/camera-preview',headers=h).status_code==401


def test_no_arbitrary_signal_fields():
    from pydantic import ValidationError
    for message in [{'type':'open','key':'anything'}, {'type':'ice','candidate':'x','sdpMLineIndex':-1}, {'type':'ping','command':'x'}, {'type':'answer','sdp':'x'*65536}]:
        with pytest.raises(ValidationError): ClientMessage.model_validate(message)


def test_legacy_default():
    from app.camera_preview import overview
    assert overview(Settings()).model_dump()['provider']=='ros_jpeg'
    assert not overview(Settings()).cameras


@pytest.mark.parametrize('mutation',['enabled','must_change_password','token_version'])
def test_live_socket_revalidates_account_and_closes_media(preview,monkeypatch,mutation):
    app,c,s,token,h,sid=preview
    live(s)
    (s.camera_preview_root/'gateway.key').write_text('k'*64)
    sent=[];closed=[]
    class Media:
        async def __aenter__(self):return self
        async def __aexit__(self,*args):closed.append(True)
        async def send(self,message):sent.append(json.loads(message))
        def __aiter__(self):return self
        async def __anext__(self):
            await asyncio.sleep(60)
            raise StopAsyncIteration
    monkeypatch.setattr('websockets.asyncio.client.connect',lambda *a,**kw:Media())
    with c.websocket_connect(f'/ws/sessions/{sid}/camera-preview/video0') as ws:
        ws.send_json({'type':'auth','token':token})
        assert ws.receive_json()['type']=='status'
        assert ws.receive_json()['type']=='status'
        assert sent[0]['type']=='open' and sent[0]['camera']==0
        assert 'token' not in sent[0] and sent[0]['peer_id']
        with app.state.session_factory() as db:
            user=db.scalar(select(User).where(User.username=='student01'))
            setattr(user,mutation,False if mutation=='enabled' else True if mutation=='must_change_password' else user.token_version+1)
            db.commit()
        while True:
            event=ws.receive_json()
            if event['type']=='error':break
        assert event['code']=='AUTH_EXPIRED'
        with pytest.raises(WebSocketDisconnect) as err:ws.receive_json()
        assert err.value.code==4401
    assert closed


def test_corrupt_metrics_never_become_live(preview):
    _,_,s,_,_,_=preview
    data=live(s)
    data['capture_fps']='NaN'
    (s.camera_preview_root/'video0.json').write_text(json.dumps(data))
    assert camera_status(s,0).state=='offline'
    data=live(s);data['boot_id']='previous-boot'
    (s.camera_preview_root/'video0.json').write_text(json.dumps(data))
    assert camera_status(s,0).state=='offline'
    (s.camera_preview_root/'video0.error.json').write_text(json.dumps({'state':'device_busy','boot_id':'previous-boot'}))
    assert camera_status(s,0).state=='offline'


def test_expired_token_in_url_does_not_authenticate(preview):
    app,c,s,token,h,sid=preview
    with c.websocket_connect(f'/ws/sessions/{sid}/camera-preview/video0?token={token}') as ws:
        ws.send_json({'type':'auth','token':'invalid'})
        with pytest.raises(WebSocketDisconnect) as err:ws.receive_json()
        assert err.value.code==4401


def test_graceful_gateway_shutdown_closes_browser_socket(preview,monkeypatch):
    app,c,s,token,h,sid=preview
    live(s)
    (s.camera_preview_root/'gateway.key').write_text('k'*64)
    class Media:
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def send(self,message):pass
        def __aiter__(self):return self
        async def __anext__(self):raise StopAsyncIteration
    monkeypatch.setattr('websockets.asyncio.client.connect',lambda *a,**kw:Media())
    with c.websocket_connect(f'/ws/sessions/{sid}/camera-preview/video0') as ws:
        ws.send_json({'type':'auth','token':token})
        with pytest.raises(WebSocketDisconnect) as err:
            while True:ws.receive_json()
        assert err.value.code==1000


def test_reserved_channels_list_and_identity(preview):
    _,c,s,_,h,sid=preview
    result=c.get(f'/api/v1/sessions/{sid}/camera-preview',headers=h).json()
    assert len(result['cameras'])==6
    assert all(v['reserved'] for v in result['cameras'][4:])
    # A device node alone, or an old error file, never means a live stream.
    assert all(v['state']!='live' for v in result['cameras'][4:])
    data=live(s)
    (s.camera_preview_root/'video4.error.json').write_text(json.dumps({**data,'state':'waiting_camera'}))
    assert camera_status(s,4).state=='waiting_camera'
    data['boot_id']='previous'
    (s.camera_preview_root/'video4.error.json').write_text(json.dumps({**data,'state':'waiting_camera'}))
    assert camera_status(s,4).state=='offline'


def test_waiting_channel_auto_opens_media_and_revalidates(preview,monkeypatch):
    app,c,s,token,h,sid=preview
    data=live(s);(s.camera_preview_root/'video0.json').unlink()
    (s.camera_preview_root/'video4.error.json').write_text(json.dumps({**data,'state':'waiting_camera'}))
    (s.camera_preview_root/'gateway.key').write_text('k'*64)
    opened=[]
    class Media:
        async def __aenter__(self):opened.append(True);return self
        async def __aexit__(self,*args):pass
        async def send(self,message):pass
        def __aiter__(self):return self
        async def __anext__(self):await asyncio.sleep(60);raise StopAsyncIteration
    monkeypatch.setattr('websockets.asyncio.client.connect',lambda *a,**kw:Media())
    with c.websocket_connect(f'/ws/sessions/{sid}/camera-preview/video4') as ws:
        ws.send_json({'type':'auth','token':token})
        assert ws.receive_json()['camera']['state']=='waiting_camera'
        assert not opened
        data=live(s)
        (s.camera_preview_root/'video4.json').write_text(json.dumps(data))
        assert ws.receive_json()['camera']['state']=='live'
        assert ws.receive_json()['camera']['state']=='live'
        assert opened
        with app.state.session_factory() as db:
            user=db.scalar(select(User).where(User.username=='student01'));user.token_version+=1;db.commit()
        while ws.receive_json().get('type')!='error':pass
        with pytest.raises(WebSocketDisconnect):ws.receive_json()
