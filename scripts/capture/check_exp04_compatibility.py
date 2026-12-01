#!/usr/bin/env python3
"""Import a new camera MCAP into an isolated EXP04 QA session and decode/replay it.
Uses the existing EXP04 readers/writers; does not claim AprilGrid calibration.
"""
import argparse,json,os,pathlib,subprocess,time
import requests,rclpy
from rclpy.serialization import deserialize_message
from rclpy.qos import QoSProfile,ReliabilityPolicy
from sensor_msgs.msg import CompressedImage
from app.calibration_runtime import open_reader,open_writer,decode_image,sha256_file
p=argparse.ArgumentParser();p.add_argument('--bag',type=pathlib.Path,required=True);p.add_argument('--output',type=pathlib.Path,required=True);a=p.parse_args()
if os.environ.get('ROS_DOMAIN_ID')!='84':raise SystemExit('Use isolated ROS_DOMAIN_ID=84')
a.output.mkdir(parents=True,exist_ok=False);client=requests.Session();base='http://127.0.0.1:8009/api/v1'
def call(method,path,**kw):
 r=client.request(method,base+path,timeout=60,**kw);r.raise_for_status()
 if 'X-Calibration-Version' in r.headers:client.headers['X-Calibration-Version']=r.headers['X-Calibration-Version']
 return r.json()
auth=call('POST','/auth/login',json={'username':'student01','password':'Student01!'});client.headers['Authorization']='Bearer '+auth['access_token']
s=call('POST','/experiments/EXP04/sessions',json={});prefix=f'/sessions/{s["id"]}/calibration'
editor=call('POST',prefix+'/editor',json={'kind':'web'});client.headers.update({'X-Calibration-Editor':editor['editor_token'],'X-Calibration-Version':str(editor['version'])})
files=[a.bag/'metadata.yaml',*a.bag.glob('*.mcap')]
ds=call('POST',prefix+'/datasets',json={'name':'EXP01 新采集 CompressedImage 兼容性验收','files':[{'name':f.name,'size_bytes':f.stat().st_size} for f in files]})
for i,f in enumerate(files):
 with f.open('rb') as stream:call('PUT',prefix+f'/datasets/{ds["id"]}/files/{i}',data=stream)
ds=call('POST',prefix+f'/datasets/{ds["id"]}/commit',json={});assert ds['status']=='IMPORTED',ds
call('DELETE',prefix+'/editor');topic='/camera0/image_raw/compressed'
reader,typ=open_reader(a.bag,topic);writer=open_writer(a.output/'normalized',topic,typ);count=0
while reader.has_next():
 name,data,stamp=reader.read_next();image=decode_image(deserialize_message(data,CompressedImage),typ);assert image.shape[:2]==(1080,1920);writer.write(name,data,stamp);count+=1
del reader,writer
info=subprocess.run(['ros2','bag','info',str(a.bag)],capture_output=True,text=True,check=True).stdout;(a.output/'bag-info.txt').write_text(info)
rclpy.init();node=rclpy.create_node('exp01_compressed_replay_acceptance');seen=[]
def receive(msg):
 image=decode_image(msg,typ);assert image.shape[:2]==(1080,1920);seen.append(msg.header.stamp.sec*10**9+msg.header.stamp.nanosec)
sub=node.create_subscription(CompressedImage,topic,receive,QoSProfile(depth=120,reliability=ReliabilityPolicy.RELIABLE))
with (a.output/'replay.log').open('w') as log:
 proc=subprocess.Popen(['ros2','bag','play',str(a.bag),'--topics',topic,'--delay','2'],stdout=log,stderr=log)
 deadline=time.monotonic()+35
 while time.monotonic()<deadline and len(seen)<count:rclpy.spin_once(node,timeout_sec=.1)
 if proc.poll() is None:proc.terminate()
 proc.wait(timeout=5)
node.destroy_node();rclpy.shutdown();assert len(seen)==count,(len(seen),count);assert all(b>a for a,b in zip(seen,seen[1:]))
result={'imported_dataset':ds,'source_hashes':{f.name:sha256_file(f) for f in files},'exp04_decoded_frames':count,'resolution':[1920,1080],'normalized_storage':'sqlite3','replayed_frames':len(seen),'domain_id':84,'calibration_solve_tested':False}
(a.output/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False))
