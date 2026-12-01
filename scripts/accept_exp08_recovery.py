#!/usr/bin/env python3
"""Dedicated demo only: interrupts the active perception worker and restarts it."""
import httpx,json,time,os,signal,subprocess
from pathlib import Path
import argparse
parser=argparse.ArgumentParser(description='Run cancellation/restart acceptance against a dedicated demo session only')
parser.add_argument('--session',type=int,required=True)
parser.add_argument('--origin',default='http://127.0.0.1:8000');args=parser.parse_args()
root=Path(__file__).resolve().parents[1];os.chdir(root);c=httpx.Client(base_url=args.origin.rstrip('/')+'/api/v1',timeout=120)
c.headers['Authorization']='Bearer '+c.post('/auth/login',json={'username':'student01','password':'Student01!'}).raise_for_status().json()['access_token'];base=f'/sessions/{args.session}/fusion'
o=c.get(base).raise_for_status().json()
if not o['parameters']:o=c.post(base+'/preset',json={}).raise_for_status().json()
proof={}
def launch():
 o=c.get(base).raise_for_status().json();j=c.post(base+'/runs',json={'revision':o['revision'],'node':'prediction','mode':'clip','baseline':True}).raise_for_status().json()
 end=time.monotonic()+90
 while time.monotonic()<end:
  index=c.get(base+f'/jobs/{j["id"]}/frames').raise_for_status().json()
  if index['completed_frames']>=3:return j,index['completed_frames']
  time.sleep(.15)
 raise RuntimeError('No partial frames')
def terminal(j,status):
 end=time.monotonic()+30
 while time.monotonic()<end:
  o=c.get(base).raise_for_status().json();r=next(x for x in o['jobs'] if x['id']==j['id'])
  if r['status'] not in ('QUEUED','RUNNING'):
   assert r['status']==status,r
   assert not any(x['job_id']==j['id'] for x in o['runs'])
   assert not o['acceptance']['completed']
   return {'job_id':j['id'],'status':r['status'],'error':r.get('error'),'published_run':False}
  time.sleep(.3)
 raise RuntimeError('no terminal')
j,count=launch();c.post(base+f'/jobs/{j["id"]}/cancel',json={}).raise_for_status();proof['cancel']=terminal(j,'CANCELLED');proof['cancel']['partial_frames_before_stop']=count;print(proof['cancel'],flush=True)
j,count=launch();pidfile=Path(os.environ.get('ATP_RUNTIME_DIR','/tmp/autonomous-teaching-platform'))/'perception-worker.pid';pid=int(pidfile.read_text());command=Path(f'/proc/{pid}/cmdline').read_bytes();assert b'app.perception_worker' in command
heartbeat=json.loads((Path(os.environ.get('APP_DATA_ROOT',str(root/'data')))/'perception/worker.json').read_text());assert heartbeat['job_id']==j['id'],heartbeat
os.kill(pid,signal.SIGTERM)
proof['restart']=terminal(j,'INTERRUPTED');proof['restart']['partial_frames_before_stop']=count
for _ in range(100):
 if not Path(f'/proc/{pid}').exists() or Path(f'/proc/{pid}/stat').read_text().split()[2]=='Z':break
 time.sleep(.1)
else:raise RuntimeError('worker did not exit')
pidfile.unlink(missing_ok=True)
env={**os.environ,**{k:'false' for k in ('ATP_START_ROS','ATP_START_CALIBRATION','ATP_START_SENSOR_CONFIG','ATP_START_FRONTEND')},'ATP_START_PERCEPTION':'true'}
subprocess.run(['bash','scripts/start_platform.sh'],env=env,check=True)
proof['restart']['new_worker_pid']=int(pidfile.read_text());assert proof['restart']['new_worker_pid']!=pid
Path('docs/acceptance/exp08-cancel-restart.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n');print(proof['restart'],flush=True)
