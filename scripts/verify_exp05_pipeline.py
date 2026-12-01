#!/usr/bin/env python3
"""Isolated API → actual ROS/C++ worker → immutable report/review acceptance.

Run with the backend venv. Generate the known-transform bags first using ROS
Python and generate_exp05_fixture.py. Never inserts fixtures into the live DB.
"""
import json
import os
import sys
from pathlib import Path
import numpy as np
import yaml
from fastapi.testclient import TestClient
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from app.main import create_app
from app.config import Settings
from app.calibration_worker import CalibrationWorker

source=Path(sys.argv[1]).resolve()
out=Path(sys.argv[2]).resolve()
out.mkdir(parents=True,exist_ok=False)
# Keep ROS verification traffic isolated from a vehicle/domain in use.
os.environ['ROS_LOCALHOST_ONLY']='1'
os.environ['ROS_DOMAIN_ID']='85'
settings=Settings(environment='test',database_url=f'sqlite:///{out}/platform.db',data_root=out/'data',
                  config_root=ROOT/'configs',bag_job_root=out/'bag-jobs',report_pdf_enabled=True,demo_bootstrap=True)
app=create_app(settings)
with TestClient(app) as client:
    def login(name,password):
        r=client.post('/api/v1/auth/login',json={'username':name,'password':password})
        assert r.status_code==200,r.text
        return {'Authorization':'Bearer '+r.json()['access_token']}
    student=login('student01','Student01!');teacher=login('teacher01','Teacher01!')
    def request(method,path,headers=student,**kwargs):
        r=client.request(method,'/api/v1'+path,headers=headers,**kwargs)
        assert r.status_code==200,(path,r.status_code,r.text)
        return r.json()
    sid=request('POST','/experiments/EXP05/sessions',json={})['id']
    base=f'/sessions/{sid}/lidar-camera'
    request('POST',base+'/configuration',json={'rig_id':'camera4_livox'})
    worker=CalibrationWorker(settings);worker.acquire();worker.recover()
    def drain():
        while worker.run_once():
            jobs=request('GET',base)['jobs']
            for job in jobs:
                print(job['kind'],job['status'],job.get('stage'),flush=True)
                assert job['status'] not in ('FAILED','INTERRUPTED','CANCELLED','TIMED_OUT'),job
    for role in ('train','validation'):
        files=sorted(p for p in (source/role).iterdir() if p.suffix in ('.db3','.mcap','.yaml'))
        ds=request('POST',base+'/datasets',json={'name':'合成已知外参 '+role,'files':[{'name':p.name,'size_bytes':p.stat().st_size} for p in files]})
        did=ds['id']
        for i,p in enumerate(files):
            def chunks(path=p):
                with path.open('rb') as stream:
                    while data:=stream.read(1024*1024):yield data
            request('PUT',base+f'/datasets/{did}/files/{i}',content=chunks())
        request('POST',base+f'/datasets/{did}/commit')
        drain()
        ds=next(d for d in request('GET',base)['datasets'] if d['id']==did)
        streams=ds['streams']
        request('POST',base+'/scenes',json={'role':role,'dataset_id':did,
                'lidar_stream_id':next(s['id'] for s in streams if s['msg_type'].endswith('PointCloud2')),
                'image_stream_id':next(s['id'] for s in streams if s['msg_type'].endswith(('Image','CompressedImage'))),
                'start_sec':0,'end_sec':3})
        drain()
    run=request('POST',base+'/runs',json={});drain()
    course=yaml.safe_load((ROOT/'configs/exp05.yaml').read_text())
    request('PUT',f'/sessions/{sid}/answers',json={'answers':[{'question_id':q['id'],'answer_text':q['correct']} for q in course['answers'] if q['kind']=='choice']})
    state=request('GET',base);(out/'overview.json').write_text(json.dumps(state,ensure_ascii=False,indent=2))
    assert state['acceptance']['completed'] and state['acceptance']['passed'],state['acceptance']
    result=state['latest_result']['result']
    measured=np.array(result['parameters']['T_camera_optical_lidar']);truth=np.array(json.loads((source/'truth.json').read_text())['T_camera_optical_lidar'])
    translation_error=float(np.linalg.norm(measured[:3,3]-truth[:3,3]))
    rotation_error=float(np.degrees(np.arccos(np.clip((np.trace(measured[:3,:3]@truth[:3,:3].T)-1)/2,-1,1))))
    assert translation_error<.03 and rotation_error<1,(translation_error,rotation_error)
    for artifact in result['artifacts']:
        response=client.get('/api/v1'+base+f"/jobs/{run['id']}/artifacts/{artifact['id']}",headers=student)
        assert response.status_code==200,(artifact,response.text)
    submit=request('POST',f'/sessions/{sid}/submit',json={})
    assert request('POST',f'/sessions/{sid}/submit',json={})==submit
    detail=request('GET',f'/teacher/sessions/{sid}',headers=teacher)
    subid=detail['submission']['id'];version1=detail['report']
    assert version1['pdf_url'] and version1['status']=='READY',version1
    before=client.get(version1['html_url'],headers=student).content
    review=request('POST',f'/teacher/submissions/{subid}/review',headers=teacher,json={'final_score':96,'adjustment_reason':'合成验收：验证教师调整成绩与报告历史','teacher_comment':'自动分保留，独立验证流程已核验。'})
    assert review['report']['version']==2
    assert client.get(version1['html_url'],headers=student).content==before
    assert client.post('/api/v1'+base+'/runs',json={},headers=student).status_code==409
    retry=request('POST',base+'/retry',json={});assert retry['id']!=sid
    summary={'kind':'SYNTHETIC_API_CPP_ROS_ACCEPTANCE','session_id':sid,'training_and_validation':result['metrics'],
             'translation_error_m':translation_error,'rotation_error_deg':rotation_error,'score':state['score']['total'],
             'acceptance':state['acceptance'],'report_versions':review['report']['version'],'report_pdf':'READY',
             'teacher_review':'PASS','immutable_idempotent_submission':'PASS','retry_session':retry['id'],
             'input_formats':['SQLite3 + Image','MCAP + CompressedImage'],
             'real_vehicle_capture':'PENDING_CONNECTED_SENSORS'}
    (out/'acceptance.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)
    worker.lockfile.close()
