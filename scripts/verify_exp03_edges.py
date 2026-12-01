#!/usr/bin/env python3
"""Offline Bag and worker failure acceptance. No sensors or vehicle are contacted."""
import json,os,sys,subprocess,time,threading,signal
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app
from app.models import PerceptionJob,PerceptionRun
from app.perception_worker import PerceptionWorker
from sqlalchemy import select

WRITER='''
import sys,rosbag2_py as rb,numpy as np
from sensor_msgs.msg import PointCloud2,PointField
from rclpy.serialization import serialize_message
w=rb.SequentialWriter();w.open(rb.StorageOptions(uri=sys.argv[1],storage_id=sys.argv[2]),rb.ConverterOptions('cdr','cdr'))
w.create_topic(rb.TopicMetadata(name='/exp03/offline_test',type='sensor_msgs/msg/PointCloud2',serialization_format='cdr'))
mode=sys.argv[3]
for i in range(0 if mode=='empty' else 3):
 p=np.array([[0,0,1,12.125],[1,0,1,89.375],[2,0,1,301.625]],dtype='<f4');p[:,0]+=i*.1
 m=PointCloud2();m.header.frame_id='base_link';m.header.stamp.sec=10+i;m.height=1;m.width=len(p)
 m.fields=[PointField(name=n,offset=k*4,datatype=7,count=1) for k,n in enumerate(['x','y','z','intensity'])];m.point_step=16;m.row_step=16*len(p);m.is_dense=True;m.data=p.tobytes()
 w.write('/exp03/offline_test',serialize_message(m),(10+i)*1000000000)
del w
'''

def main():
 out=ROOT/'data/verification/exp03-edges';out.mkdir(parents=True,exist_ok=True)
 for name,storage,mode in [('sqlite','sqlite3','points'),('mcap','mcap','points'),('empty','sqlite3','empty')]:
  uri=out/name
  if not uri.exists():subprocess.run(['/bin/bash','-c','source /opt/ros/humble/setup.bash\nexec /usr/bin/python3 -c "$1" "$2" "$3" "$4"','writer',WRITER,str(uri),storage,mode],check=True,capture_output=True,timeout=30)
 settings=Settings(environment='test',database_url=f'sqlite:///{out}/edges.db',data_root=out/'data',config_root=ROOT/'configs',bag_job_root=out/'jobs',demo_bootstrap=True,report_pdf_enabled=False)
 app=create_app(settings);worker=PerceptionWorker(settings);results={}
 with TestClient(app) as c:
  token=c.post('/api/v1/auth/login',json={'username':'student01','password':'Student01!'}).json()['access_token'];h={'Authorization':'Bearer '+token}
  def req(method,path,body=None,expected=200):
   r=c.request(method,'/api/v1'+path,json=body,headers=h);assert r.status_code==expected,(path,r.status_code,r.text[:1200]);return r.json()
  sid=req('POST','/experiments/EXP03/sessions',{})['id'];base=f'/sessions/{sid}/pointcloud'
  def execute(j,expected='SUCCEEDED',w=worker):
   w.run_once()
   with app.state.session_factory() as db:
    job=db.get(PerceptionJob,j['id']);v=dict(status=job.status,error=job.error)
    assert job.status==expected,v
    if expected!='SUCCEEDED':assert db.scalar(select(PerceptionRun).where(PerceptionRun.job_id==job.id)) is None
   return v
  for name in ('sqlite','mcap','empty'):
   files=sorted((out/name).iterdir());files=[p for p in files if p.suffix in ('.yaml','.db3','.mcap')]
   ds=req('POST',base+'/datasets',dict(name='offline '+name,files=[{'name':p.name,'size_bytes':p.stat().st_size} for p in files]));did=ds['id']
   for i,p in enumerate(files):
    r=c.put('/api/v1'+base+f'/datasets/{did}/files/{i}',headers=h,content=p.read_bytes());assert r.status_code==200,r.text
   execute(req('POST',base+f'/datasets/{did}/commit',{}))
   d=next(d for d in req('GET',base)['datasets'] if d['id']==did)
   state=execute(req('POST',base+f'/datasets/{did}/stream',{'stream_id':d['streams'][0]['id']}),'FAILED' if name=='empty' else 'SUCCEEDED')
   results[name]=state
   if name=='empty':assert 'EMPTY_BAG' in state['error'];continue
   req('PUT',base+'/parameters',{'dataset_id':did});frames=req('GET',base+f'/datasets/{did}/frames');assert len(frames)==3
   j=req('POST',base+'/runs',{'exercise':'crop','scope':'frame','frame_id':frames[0]['id']});execute(j)
   with app.state.session_factory() as db:
    import numpy as np
    record=db.scalar(select(PerceptionRun).where(PerceptionRun.job_id==j['id']));cloud=np.load(record.snapshot_json['frames'][frames[0]['id']]['layers']['output'])
    np.testing.assert_array_equal(cloud[:,3],[12.125,89.375,301.625])
   results[name].update(frame_count=3,intensity_preserved=True,free_practice_score=req('GET',base)['score']['total'])
   if name=='mcap':
    state=execute(req('POST',base+'/runs',{'exercise':'ransac','scope':'frame','frame_id':frames[0]['id']}),'FAILED');assert 'NO_VALID_PLANE' in state['error'];results['no_plane']=state
    timeout_worker=PerceptionWorker(settings.model_copy(update={'perception_job_timeout_sec':1}))
    results['timeout']=execute(req('POST',base+'/runs',{'exercise':'crop','scope':'frame','frame_id':frames[0]['id']}),'TIMED_OUT',timeout_worker);timeout_worker.engine.dispose()
    for mode in ('cancel','exit'):
     j=req('POST',base+'/runs',{'exercise':'crop','scope':'frame','frame_id':frames[0]['id']})
     thread=threading.Thread(target=worker.run_once);thread.start();path=worker.root/'jobs'/j['id']/'process.json';deadline=time.monotonic()+10
     while not path.exists() and time.monotonic()<deadline:time.sleep(.03)
     assert path.exists()
     if mode=='cancel':req('POST',base+f'/jobs/{j["id"]}/cancel',{})
     else:os.killpg(json.loads(path.read_text())['pid'],signal.SIGKILL)
     thread.join(15);assert not thread.is_alive()
     with app.state.session_factory() as db:
      job=db.get(PerceptionJob,j['id']);assert job.status==('CANCELLED' if mode=='cancel' else 'FAILED'),job.error
      assert db.scalar(select(PerceptionRun).where(PerceptionRun.job_id==j['id'])) is None
      results[mode]={'status':job.status,'error':job.error}
  with patch('app.api.pointcloud.shutil.disk_usage',return_value=SimpleNamespace(free=0)):
   result=req('POST',base+'/datasets',{'name':'disk-failure','files':[{'name':'x.mcap','size_bytes':16}]},422)
   assert result['error']['code']=='DISK_SPACE_LOW';results['disk_space']=result['error']
 (out/'acceptance.json').write_text(json.dumps(results,ensure_ascii=False,indent=2));print(json.dumps(results,ensure_ascii=False,indent=2),flush=True)
 worker.engine.dispose()
if __name__=='__main__':main()
