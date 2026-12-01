import copy
import json
import struct
from pathlib import Path
import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select
from app.fusion_geometry import calibration, oxts_poses, box_transform, project_box
from app.fusion_metrics import identity_score, quality_ratios, evaluate
from app.fusion_source import create_source
from app.calibration_runtime import Controls, sha256_file, write_json
from app.fusion_stream import frame_packet, live_index
from app.models import ExperimentSession,PerceptionJob,PerceptionRun,User
from app.services.common import sha256_json
from app.services.fusion import FusionService
from test_calibration import env


def create_session(env):
    client,app,settings,_,h,teacher=env
    root=settings.data_root/"perception/fusion/preset";root.mkdir(parents=True)
    image=root/"image.png";Image.new("RGB",(100,50),(80,100,120)).save(image)
    cloud=root/"points.bin";np.array([[1,0,0,.3],[2,0,1,.8]],dtype="<f4").tofile(cloud)
    truth=root/"truth.json";write_json(truth,{})
    cal={"projection":[[50,0,50,0],[0,50,25,0],[0,0,1,0]],"camera_from_lidar":np.eye(4).tolist(),"lidar_from_imu":np.eye(4).tolist()}
    frames=[{"id":f"0000-{i:06d}","scene":"0000","index":i,"timestamp_ns":(i+1)*100000000,"relative_time_sec":i*.1,"split":"practice","path":str(cloud),"sha256":sha256_file(cloud),"image_path":str(image),"image_sha256":sha256_file(image),"width":100,"height":50,"point_count":2,"calibration":cal,"world_from_lidar":np.eye(4).tolist()} for i in range(154)]
    manifest={"version":"fixture-v1","source":"synthetic test only","time_basis":"relative","frames":frames,"truth_path":str(truth),"file_hashes":{str(p):sha256_file(p) for p in (image,cloud,truth)}}
    write_json(root/"manifest.json",manifest)
    response=client.post('/api/v1/experiments/EXP08/sessions',json={},headers=h);assert response.status_code==200,response.text
    sid=response.json()['id'];base=f'/api/v1/sessions/{sid}/fusion'
    bound=client.post(base+'/preset',json={},headers=h);assert bound.status_code==200,bound.text
    return sid,base,bound.json()


def partial(env,sid,job_id,frame_index=0):
    _,app,settings,_,_,_=env
    with app.state.session_factory() as db:
        j=db.get(PerceptionJob,job_id);f=j.payload_json['frames'][frame_index]
        root=settings.data_root/'perception';out=root/'jobs'/j.id/'frames';out.mkdir(parents=True,exist_ok=True)
        display=root/'fusion/display/fixture';display.mkdir(parents=True,exist_ok=True)
        image=display/'image.jpg';Image.open(f['image_path']).save(image)
        cloud=display/'cloud.bin';cloud.write_bytes(Path(f['path']).read_bytes())
        resources={'image':str(image),'cloud':str(cloud),'image_sha256':sha256_file(image),'cloud_sha256':sha256_file(cloud)}
        value={'frame_id':f['id'],'index':frame_index,'timestamp_ns':f['timestamp_ns'],'width':100,'height':50,'detections':[],'boxes':[],'fused':[],'associations':[],'tracks':[],'tracks_world':[],'resources':resources}
        path=out/(f['id']+'.json');write_json(path,value)
        item={'id':f['id'],'path':str(path),'sha256':sha256_file(path),'index':frame_index,'timestamp_ns':f['timestamp_ns']}
        write_json(out.parent/'live.json',{'completed_frames':1,'total_frames':154,'latest':item,'frames':[item],'scorable':False})
        j.status='RUNNING';db.commit()
    return item,resources


def test_revision_and_no_forged_metrics(env):
    client,app,settings,_,h,_=env;sid,base,o=create_session(env)
    response=client.put(base+'/parameters',json={'revision':o['revision']-1,'values':o['parameters']['values']},headers=h)
    assert response.status_code==409
    assert client.post(base+'/runs',json={'revision':o['revision'],'node':'prediction','mode':'frame'},headers=h).status_code==422
    assert client.post(base+'/runs',json={'revision':o['revision'],'score':100},headers=h).status_code==422
    values=copy.deepcopy(o['parameters']['values']);values['detection']['yolo_confidence']=.99
    assert client.put(base+'/parameters',json={'revision':o['revision'],'values':values},headers=h).status_code==422
    values['detection']['yolo_confidence']=.3
    updated=client.put(base+'/parameters',json={'revision':o['revision'],'values':values},headers=h)
    assert updated.status_code==200,updated.text
    assert updated.json()['revision']==o['revision']+1
    assert not updated.json()['acceptance']['completed']


def test_partial_frames_are_atomic_and_unscorable(env):
    client,app,settings,_,h,_=env;sid,base,o=create_session(env)
    job=client.post(base+'/runs',json={'revision':o['revision']},headers=h);assert job.status_code==200,job.text
    jid=job.json()['id'];item,resources=partial(env,sid,jid)
    response=client.get(base+f'/jobs/{jid}/frames/{item["id"]}',headers=h);assert response.status_code==200,response.text
    b=response.content;assert b[:4]==b'E08F';a,i,c=struct.unpack('<III',b[4:16]);assert len(b)==16+a+i+c
    frame=json.loads(b[16:16+a]);assert frame['frame_id']==item['id'] and frame['job_status']=='RUNNING' and not frame['scorable']
    overview=client.get(base,headers=h).json();assert not overview['acceptance']['completed'] and overview['runs']==[]
    assert client.post(f'/api/v1/sessions/{sid}/submit',headers=h).status_code in (409,422)
    Path(resources['cloud']).write_bytes(b'tampered')
    assert client.get(base+f'/jobs/{jid}/frames/{item["id"]}',headers=h).status_code==422


def test_stream_auth_reconnect_and_cancel(env):
    client,app,settings,_,h,_=env;sid,base,o=create_session(env)
    j=client.post(base+'/runs',json={'revision':o['revision']},headers=h).json();item,_=partial(env,sid,j['id'])
    token=h['Authorization'].split()[1];url=f'/ws/sessions/{sid}/fusion/jobs/{j["id"]}'
    for _ in range(2):
        with client.websocket_connect(url,subprotocols=['bearer',token]) as socket:
            assert socket.receive_json()['job']['status']=='RUNNING'
            packet=socket.receive_bytes();length=struct.unpack('<I',packet[4:8])[0];metadata=json.loads(packet[16:16+length]);assert metadata['frame_id']==item['id']
            socket.send_json({'type':'ack','frame_id':item['id']})
    # Closing a browser never cancels the durable job.
    with app.state.session_factory() as db: assert not db.get(PerceptionJob,j['id']).cancel_requested
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(url):pass
    response=client.post(base+f'/jobs/{j["id"]}/cancel',json={},headers=h);assert response.status_code==200
    with app.state.session_factory() as db: assert db.get(PerceptionJob,j['id']).cancel_requested


def test_cross_student_and_restart_terminal(env):
    client,app,settings,_,h,_=env;sid,base,o=create_session(env)
    response=client.post('/api/v1/auth/login',json={'username':'student02','password':'Student02!'})
    if response.status_code!=200:
        from app.security import hash_password
        from app.models import Student
        with app.state.session_factory() as db:
            u=User(username='fusion-other',password_hash=hash_password('Different01!'),role='student',display_name='另一学生',enabled=True);db.add(u);db.flush();db.add(Student(user_id=u.id,student_no='fusion-other',class_name='测试'));db.commit()
        response=client.post('/api/v1/auth/login',json={'username':'fusion-other','password':'Different01!'})
    other={'Authorization':'Bearer '+response.json()['access_token']}
    assert client.get(base,headers=other).status_code==403
    j=client.post(base+'/runs',json={'revision':o['revision']},headers=h).json();partial(env,sid,j['id'])
    from app.perception_worker import PerceptionWorker
    PerceptionWorker(settings).recover()
    with app.state.session_factory() as db:
        job=db.get(PerceptionJob,j['id']);assert job.status=='INTERRUPTED';assert db.scalar(select(PerceptionRun).where(PerceptionRun.job_id==job.id)) is None


def test_identity_global_assignment_and_missing_prediction_independent():
    from collections import Counter
    g=Counter({('CAR','a'):10,('CAR','b'):10});p=Counter({('CAR','x'):10,('CAR','y'):10})
    perfect=Counter({(('CAR','a'),('CAR','x')):10,(('CAR','b'),('CAR','y')):10})
    assert identity_score(g,p,perfect)['idf1']==1
    switched=Counter({(a,b):5 for a in g for b in p});assert identity_score(g,p,switched)['idf1']==.5
    ref={'image':{'macro_f1':.5},'fusion':{'macro_f1':.5},'tracking':{'idf1':.5},'prediction':{'coverage':.5,'ade':1,'fde':2}}
    sample=copy.deepcopy(ref);sample['prediction']={'coverage':0,'ade':None,'fde':None}
    assert quality_ratios(sample,ref)=={'detection_quality':1,'tracking_quality':1,'prediction_quality':0}


def test_pose_projection_and_ordered_source(tmp_path):
    poses=oxts_poses('49 8 100 0 0 0\n49 8.00001 100 0 0 0')
    fixed={'id':'fixed','label':'CAR','center':[10,0,1],'size':[4,2,2],'yaw':0}
    observed=box_transform(fixed,np.linalg.inv(poses[1]));restored=box_transform(observed,poses[1]);assert np.allclose(restored['center'],fixed['center'])
    # No future ego pose is needed to recover a static world's current point.
    assert not np.allclose(observed['center'],fixed['center'])
    cal={'camera_from_lidar':np.eye(4).tolist(),'projection':[[100,0,100,0],[0,100,50,0],[0,0,1,0]]}
    assert project_box({**fixed,'center':[0,0,-10]},cal,200,100) is None
    control=Controls(tmp_path)
    with pytest.raises(ValueError,match='未启用'):create_source('ros2',[],control)
    cloud=tmp_path/'frame.bin';np.array([[1,2,3,.7]],dtype='<f4').tofile(cloud)
    frames=[{'timestamp_ns':2,'path':str(cloud)},{'timestamp_ns':1,'path':str(cloud)}]
    with pytest.raises(ValueError,match='乱序'):list(create_source('kitti_offline',frames,control))


def test_known_motion_prediction_metrics_and_missing_tails():
    # Forty-one observations leave eleven complete 3-second origins per object.
    cal={'camera_from_lidar':np.eye(4).tolist(),'projection':[[1000,0,1000,0],[0,1000,500,0],[0,0,1,0]]}
    frames=[];outputs=[];truth={}
    for i in range(41):
        fid=str(i)
        frame={'id':fid,'scene':'generated','index':i,'calibration':cal,'width':2000,'height':1000,'world_from_lidar':np.eye(4).tolist()}
        labels=[];tracks=[]
        for j,label in enumerate(('CAR','PEDESTRIAN')):
            box={'id':f'T{j}','track_id':str(j),'label':label,'source_class':label,'center':[1+i*.1,j*2,10.],'size':[1,1,1],'yaw':0.}
            box['bbox']=project_box(box,cal,2000,1000)
            labels.append(box)
            tracks.append({**box,'prediction':[{'t':n*.5,'position':[box['center'][0]+n*.5,j*2,10]} for n in range(7)]})
        frames.append(frame);truth[fid]=labels
        outputs.append({'frame_id':fid,'detections':tracks,'fused':tracks,'tracks':tracks,'tracks_world':tracks})
    metrics=evaluate(frames,outputs,truth)
    assert metrics['prediction']['eligible_origins']==22
    assert metrics['prediction']['evaluated_origins']==22
    assert metrics['prediction']['ade']==pytest.approx(0,abs=1e-12)
    assert metrics['prediction']['fde']==pytest.approx(0,abs=1e-12)
    assert metrics['tracking']['idf1']==1
    altered=copy.deepcopy(outputs)
    for frame in altered:
        for track in frame['tracks_world']:
            for point in track['prediction']:point['position']=track['center'][:]
    wrong=evaluate(frames,altered,truth)
    assert wrong['prediction']['ade']==pytest.approx(1.55)
    assert wrong['prediction']['fde']==pytest.approx(3.)
    for frame in altered:
        for track in frame['tracks_world']:track['prediction']=track['prediction'][:3]
    short=evaluate(frames,altered,truth)
    assert short['prediction']['coverage']==0 and short['prediction']['ade'] is None


def test_ab_rejects_mixed_frames_upstream_and_identical_parameters(env,monkeypatch):
    from types import SimpleNamespace
    from app.errors import DomainValidationError
    client,app,settings,_,h,_=env;sid,base,o=create_session(env)
    svc=FusionService(settings);params=o['parameters']['values'];dataset=o['parameters']['dataset_id']
    x={'node':'prediction','parameters':copy.deepcopy(params),'dataset_digest':'same','frame_ids':['a','b'],'file_hashes':{}}
    y=copy.deepcopy(x);y['parameters']['fusion']['iou']=.35
    records={'a':SimpleNamespace(id='a',kind='FUSION_RUN',dataset_id=dataset,snapshot_json=x),'b':SimpleNamespace(id='b',kind='FUSION_RUN',dataset_id=dataset,snapshot_json=y)}
    monkeypatch.setattr(svc,'run_record',lambda db,s,id:records[id])
    monkeypatch.setattr(svc,'parameters',lambda db,s:{'dataset_id':dataset})
    request={'revision':o['revision'],'node':'fusion','run_a':'a','run_b':'b','frame_id':'a','observation':'observed'}
    with app.state.session_factory() as db:
        session=db.get(ExperimentSession,sid)
        y['frame_ids']=['b','c']
        with pytest.raises(DomainValidationError,match='相同数据'):svc.compare(db,session,request,None)
        y['frame_ids']=['a','b'];y['parameters']['detection']['yolo_confidence']=.4
        with pytest.raises(DomainValidationError,match='上游参数'):svc.compare(db,session,request,None)
        y['parameters']=copy.deepcopy(params)
        with pytest.raises(DomainValidationError,match='当前节点参数'):svc.compare(db,session,request,None)


def test_incomplete_or_cancelled_run_cannot_be_published(env):
    from app.errors import DomainValidationError
    client,app,settings,_,h,_=env;sid,base,o=create_session(env)
    j=client.post(base+'/runs',json={'revision':o['revision']},headers=h).json()
    with app.state.session_factory() as db:
        job=db.get(PerceptionJob,j['id']);svc=FusionService(settings)
        with pytest.raises(DomainValidationError,match='缺帧'):svc.complete_job(db,job,{'completed':True,'frame_ids':[]})
        job.cancel_requested=True
        with pytest.raises(DomainValidationError,match='取消'):svc.complete_job(db,job,{'completed':True})
        assert db.scalar(select(PerceptionRun).where(PerceptionRun.job_id==job.id)) is None


@pytest.mark.parametrize('fault,expected',[('timeout','TIMED_OUT'),('disk','FAILED'),('gpu','FAILED'),('exit','FAILED')])
def test_fusion_worker_faults_never_publish_partial_outputs(env,monkeypatch,fault,expected):
    import errno
    from types import SimpleNamespace
    from app import perception_worker as module
    client,app,settings,_,h,_=env;sid,base,o=create_session(env)
    job=client.post(base+'/runs',json={'revision':o['revision']},headers=h).json();jid=job['id']
    control=module.PerceptionWorker(settings)
    directory=control.root/'jobs'/jid
    class Process:
        pid=99999999
        returncode=1 if fault=='exit' else 0
        def poll(self):return None if fault=='timeout' else self.returncode
        def wait(self,timeout=None):return self.returncode
    launched=[]
    def start(args,**kwargs):
        launched.append(args)
        assert args[1].endswith('start_fusion_runtime.sh')
        assert not any('vision_runtime' in x for x in args)
        if fault=='disk':raise OSError(errno.ENOSPC,'injected disk full')
        if fault=='gpu':write_json(directory/'result.json',{'ok':False,'error':'CUDA out of memory (injected)'} )
        return Process()
    monkeypatch.setattr(module.subprocess,'Popen',start)
    monkeypatch.setattr(module,'process_identity',lambda pid:'test-process')
    monkeypatch.setattr(module,'kill_group',lambda pid:None)
    if fault=='timeout':control.settings=settings.model_copy(update={'perception_job_timeout_sec':-1})
    try:
        assert control.run_once()
        with app.state.session_factory() as db:
            completed=db.get(PerceptionJob,jid)
            assert completed.status==expected
            assert db.scalar(select(PerceptionRun).where(PerceptionRun.job_id==jid)) is None
            assert completed.error
        assert launched
    finally:control.engine.dispose()


def test_owned_job_log_is_bounded_and_requires_login(env):
    client,app,settings,_,h,_=env;sid,base,o=create_session(env)
    j=client.post(base+'/runs',json={'revision':o['revision']},headers=h).json()
    directory=settings.data_root/'perception/jobs'/j['id'];directory.mkdir(parents=True)
    (directory/'runtime.log').write_text('not-in-tail\n'+'x'*70000+'\nCUDA out of memory (fixture)')
    response=client.get(base+f'/jobs/{j["id"]}/log',headers=h)
    assert response.status_code==200 and len(response.content)==65536
    assert response.text.endswith('CUDA out of memory (fixture)') and 'not-in-tail' not in response.text
    assert client.get(base+f'/jobs/{j["id"]}/log').status_code==401


def test_quality_failure_can_be_archived_but_incomplete_or_tampered_cannot(env,monkeypatch):
    from types import SimpleNamespace
    from datetime import datetime,timezone
    from app.errors import DomainValidationError
    from app.models import PerceptionDataset
    from app import fusion_report
    client,app,settings,_,h,_=env;sid,base,o=create_session(env)
    svc=FusionService(settings)
    with app.state.session_factory() as db:
        s=db.get(ExperimentSession,sid)
        for step in s.steps:step.status='COMPLETED'
        ds=db.get(PerceptionDataset,o['parameters']['dataset_id'])
        snapshot={'node':'prediction','parameters':o['parameters']['values'],'dataset_digest':sha256_json(ds.manifest_json),'frame_ids':['a'],'frames':[],'metrics':{'prediction':{'coverage':0}}}
        record=SimpleNamespace(id='formal',job_id='job',dataset_id=ds.id,revision=s.revision,kind='FUSION_ASSESS',created_at=datetime.now(timezone.utc),snapshot_json=snapshot,evidence_id=1)
        acceptance={'completed':True,'passed':False,'reasons':['质量不足']}
        monkeypatch.setattr(svc,'refresh_steps',lambda db,s:None)
        monkeypatch.setattr(svc,'score',lambda db,s:({'total':70,'items':[]},acceptance))
        monkeypatch.setattr(svc,'current_assessment',lambda db,s:record)
        monkeypatch.setattr(svc,'runs',lambda db,s:[])
        monkeypatch.setattr(fusion_report,'representatives',lambda snapshot:[])
        frozen,_=svc.preflight(db,s)
        assert frozen['acceptance']['completed'] and not frozen['acceptance']['passed']
        acceptance['completed']=False
        with pytest.raises(DomainValidationError,match='请完成'):svc.preflight(db,s)
        acceptance['completed']=True
        Path(ds.manifest_json['frames'][0]['image_path']).write_bytes(b'modified after acceptance')
        with pytest.raises(DomainValidationError):svc.preflight(db,s)
