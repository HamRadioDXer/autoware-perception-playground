#!/usr/bin/env python3
"""Operator-run real recording soak through the HTTP API in an isolated QA DB."""
import argparse,json,pathlib,time,os,requests
parser=argparse.ArgumentParser();parser.add_argument('--root',type=pathlib.Path,required=True);parser.add_argument('--runs',type=int,default=9);args=parser.parse_args()
root=args.root.resolve();out=root/'var/acceptance/selected-capture-final';out.mkdir(parents=True,exist_ok=True)
client=requests.Session();base='http://127.0.0.1:8009/api/v1'
def call(method,path,**kw):
 r=client.request(method,base+path,timeout=60,**kw);r.raise_for_status();return r.json()
auth=call('POST','/auth/login',json={'username':'student01','password':'Student01!'});client.headers['Authorization']='Bearer '+auth['access_token']
session=call('POST','/experiments/EXP01/sessions',json={})
trials=[('final-four30',False)]+[(f'final-mixed30-{i:02}',True) for i in range(1,args.runs+1)]
for name,mixed in trials:
 options=call('GET',f'/sessions/{session["id"]}/capture-options');ids=[f'video{i}' for i in range(4)]+(['lidar_main','imu_main','gnss_main'] if mixed else [])
 request={'duration_sec':30,'dataset_name':'exp01_'+name+'_'+str(time.time_ns())[-12:],'selected_topic_ids':ids,'options_version':options['version']}
 existing=call('GET',f'/sessions/{session["id"]}/captures')
 capture=next((c for c in existing if c['dataset_name'].startswith('exp01_'+name+'_') and c['status'] not in ['FAIL','CANCELLED','INTERRUPTED']),None)
 if capture is None:capture=call('POST',f'/sessions/{session["id"]}/captures',json=request)
 request={k:capture[k] for k in ['dataset_name']}|{'duration_sec':capture['requested_duration_sec'],'selected_topic_ids':capture['request_snapshot_json']['selected_topic_ids'],'options_version':capture['request_snapshot_json']['version']}
 print('START',name,capture['id'],capture['job_id'],flush=True);started=time.monotonic();samples=[]
 while time.monotonic()-started<300:
  capture=call('GET',f'/captures/{capture["id"]}');temps={}
  for p in pathlib.Path('/sys/class/thermal').glob('thermal_zone*/temp'):
   try:temps[p.parent.name]=float(p.read_text())/1000
   except (OSError,ValueError,TypeError):pass
  samples.append({'elapsed':time.monotonic()-started,'status':capture['status'],'load':os.getloadavg(),'meminfo':pathlib.Path('/proc/meminfo').read_text(),'temperatures_c':temps})
  if capture['status'] not in ['PENDING','PREPARING','RUNNING','DRAINING','VALIDATING']:break
  time.sleep(1)
 else:raise RuntimeError('recording timed out')
 (out/(name+'.json')).write_text(json.dumps({'request':request,'capture':capture,'resources':samples},ensure_ascii=False,indent=2))
 assert capture['status']=='PASS',capture['validation_json']
 for t,row in capture['validation_json']['topics'].items():
  if row['format']=='JPEG':assert row['messages']==row['source_frames']==row['encoded_frames']==row['published_frames']==row['received_messages']==row['decoded_frames'] and row['fps']>=29.7 and row['max_gap_ms']<=100 and not row['pipeline_errors'],row
 print('PASS',name,[(r['name'],r['messages'],r['fps']) for r in capture['validation_json']['topics'].values()],flush=True);time.sleep(3)
