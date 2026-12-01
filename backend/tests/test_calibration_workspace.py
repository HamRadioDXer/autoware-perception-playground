import json
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image
from sqlalchemy import select
from app.models import CalibrationWorkspace, CalibrationDataset, User, Student
from app.security import hash_password
from app.services.calibration import file_hash
from test_calibration import env, prepared, completed


def test_partial_draft_handoff_and_old_editor_rejected(env):
    client,app,settings,sid,h,_=env
    base,did=prepared(env)
    r=client.put(base+'/workspace',json={'dataset_id':did,'frame_ids':[1,3,5],'step':'select'},headers=h)
    assert r.status_code==200,r.text
    assert r.json()['needs_sync'] and len(r.json()['frame_ids'])==3
    old=dict(h)
    assert client.post(base+'/editor',json={'kind':'qt'},headers=h).status_code==409
    assert client.delete(base+'/editor',headers=h).status_code==200
    nxt=client.post(base+'/editor',json={'kind':'qt'},headers={'Authorization':h['Authorization']})
    assert nxt.status_code==200,nxt.text
    assert nxt.json()['frame_ids']==[1,3,5]
    assert client.put(base+'/workspace',json={'dataset_id':did,'frame_ids':[1,2],'step':'select'},headers=old).status_code==409
    assert client.get(base+'/workspace',headers=h).json()['frame_ids']==[1,3,5]


def test_workspace_revision_and_heldout_frames(env):
    client,_,_,sid,h,_=env;base,did=prepared(env);old=dict(h)
    value={'dataset_id':did,'frame_ids':[],'step':'select'}
    assert client.put(base+'/workspace',json=value,headers=h).status_code==200
    assert client.put(base+'/workspace',json=value,headers=old).status_code==409
    assert client.put(base+'/workspace',json={**value,'frame_ids':[40]},headers=h).status_code==422
    assert client.put(base+'/workspace',json={**value,'frame_ids':[1,1]},headers=h).status_code==422
    assert client.post(base+'/runs',json={'dataset_id':did},headers=h).status_code==409
    assert client.post(base+'/configuration',json={'model':'pinhole-radtan','board':{'tagRows':7,'tagCols':7,'tagSize':.08,'tagSpacing':.3}},headers={'Authorization':h['Authorization']}).status_code==409


def test_expiration_concurrent_acquire_and_renew(env):
    client,app,_,sid,h,_=env;base=f'/api/v1/sessions/{sid}/calibration'
    with app.state.session_factory() as db:
        w=db.get(CalibrationWorkspace,sid);w.editor_expires_at=datetime.now(timezone.utc)-timedelta(seconds=1);db.commit()
    assert client.put(base+'/editor',headers=h).status_code==409
    auth={'Authorization':h['Authorization']}
    with ThreadPoolExecutor(2) as pool:
        codes=list(pool.map(lambda _:client.post(base+'/editor',json={'kind':'qt'},headers=auth).status_code,range(2)))
    assert sorted(codes)==[200,409]


def test_draft_cannot_submit_old_result_and_immutable(env):
    client,_,_,sid,h,_=env;base,did,jid=completed(env)
    assert client.put(base+'/workspace',json={'dataset_id':did,'frame_ids':[0,1],'step':'select'},headers=h).status_code==200
    r=client.post(f'/api/v1/sessions/{sid}/submit',json={},headers=h)
    assert r.status_code==409 and 'DRAFT_NOT_SYNCED' in r.text
    assert client.post(base+'/selection',json={'dataset_id':did,'frame_ids':list(range(40))},headers=h).status_code==200
    r=client.post(f'/api/v1/sessions/{sid}/submit',json={},headers=h);assert r.status_code==200,r.text
    assert client.post(f'/api/v1/sessions/{sid}/submit',json={},headers=h).json()['id']==r.json()['id']
    assert client.post(base+'/editor',json={'kind':'qt'},headers=h).status_code==409
    assert client.put(base+'/workspace',json={'dataset_id':did,'frame_ids':[],'step':'select'},headers=h).status_code==409


def test_cross_student_access_and_teacher_readonly(env):
    client,app,_,sid,h,teacher=env;base,did=prepared(env)
    with app.state.session_factory() as db:
        u=User(username='another',display_name='other',role='student',enabled=True,password_hash=hash_password('Other123!'));db.add(u);db.flush();db.add(Student(user_id=u.id,student_no='other'));db.commit()
    token=client.post('/api/v1/auth/login',json={'username':'another','password':'Other123!'}).json()['access_token']
    other={'Authorization':'Bearer '+token}
    assert client.get(base+'/workspace',headers=other).status_code==403
    assert client.post(base+'/editor',json={'kind':'web'},headers=teacher).status_code==403
    assert client.get(base+'/workspace',headers=teacher).status_code==200
    assert client.get(base+f'/datasets/{did}/frames/1/details',headers=other).status_code==403


def test_thumbnail_corners_and_stale_preview(env):
    client,app,settings,sid,h,_=env;base,did=prepared(env)
    with app.state.session_factory() as db:
        ds=db.get(CalibrationDataset,did);info=dict(ds.inspection_json);frames=[dict(f) for f in info['frames']]
        path=Path(ds.storage_path)/'image.png';Image.new('RGB',(1920,1080),(40,80,90)).save(path)
        frames[0].update(image_path=str(path),corners=[[100,200],[300,400]])
        ds.inspection_json={**info,'frames':frames,'file_hashes':{**info['file_hashes'],str(path):file_hash(path)}};db.commit()
    assert client.get(base+f'/datasets/{did}/frames/0/details',headers=h).json()['corners']==[[100,200],[300,400]]
    assert client.get(base+f'/datasets/{did}/frames/0/thumbnail',headers=h).headers['content-type']=='image/jpeg'
    c=client.get(base,headers=h).json()['course']['cameras'][0]
    assert client.get(base+'/cameras',headers=h).json()[0]['state']=='UNKNOWN'
    assert client.get(base+f'/cameras/{c["id"]}/preview',headers=h).status_code==503
    assert client.get(base+'/cameras/not-a-camera/preview',headers=h).status_code==404


def test_remote_desktop_cannot_be_launched(env):
    client,_,_,sid,h,_=env;base=f'/api/v1/sessions/{sid}/calibration'
    assert client.post(base+'/workbench',json={},headers={**h,'X-Forwarded-For':'192.168.1.22'}).status_code==403


def test_idempotent_configuration_keeps_workspace_version_consistent(env):
    client,_,_,sid,h,_=env;base=f'/api/v1/sessions/{sid}/calibration'
    course=client.get(base,headers=h).json()['course'];data={k:course[k] for k in ('model','board')}
    for _ in range(3):
        r=client.post(base+'/configuration',json=data,headers=h);assert r.status_code==200,r.text
        assert client.get(base+'/workspace',headers=h).json()['version']==int(h['X-Calibration-Version'])


def test_clearing_dataset_cannot_hide_a_stale_solve(env):
    client,_,_,sid,h,_=env;base,did,jid=completed(env)
    r=client.put(base+'/workspace',json={'dataset_id':None,'frame_ids':[],'step':'data'},headers=h)
    assert r.status_code==200 and r.json()['needs_sync']
    r=client.post(f'/api/v1/sessions/{sid}/submit',json={},headers=h)
    assert r.status_code==409 and 'DRAFT_NOT_SYNCED' in r.text


def test_upload_cannot_commit_after_editor_handoff(env, monkeypatch):
    from starlette.requests import Request
    client,app,_,sid,h,_=env;base=f'/api/v1/sessions/{sid}/calibration'
    r=client.post(base+'/datasets',json={'name':'streaming','files':[{'name':'metadata.yaml','size_bytes':4},{'name':'camera.db3','size_bytes':2}]},headers=h)
    assert r.status_code==200,r.text
    did=r.json()['id']
    original=Request.stream
    async def handoff_during_stream(request):
        if request.url.path.endswith('/files/0'):
            # This runs after the first guard commits and releases the DB write lock.
            with app.state.session_factory() as db:
                w=db.get(CalibrationWorkspace,sid);w.editor_token_hash='new-owner-token';w.editor_kind='qt';db.commit()
        async for chunk in original(request): yield chunk
    monkeypatch.setattr(Request,'stream',handoff_during_stream)
    r=client.put(base+f'/datasets/{did}/files/0',content=b'abcd',headers=h)
    assert r.status_code==409 and 'EDITOR_EXPIRED' in r.text
    with app.state.session_factory() as db:
        ds=db.get(CalibrationDataset,did)
        assert not ds.manifest_json['files'][0].get('sha256')
        assert not (Path(ds.storage_path)/'metadata.yaml').exists()
        assert not list(Path(ds.storage_path).glob('*.uploading'))
