#!/usr/bin/env python3
"""Explicit local demo acceptance, using the same authenticated public API as Web.

Run only against a dedicated demo session. Writes real runs, submission and teacher
review; never invents grades or inserts runtime results into the database.
"""
import argparse
import platform
import copy
import json
from pathlib import Path
import struct
import subprocess
import threading
import time
import httpx
from websockets.sync.client import connect


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--session',type=int,required=True);parser.add_argument('--origin',default='http://127.0.0.1:8000');parser.add_argument('--output',type=Path,default=Path(__file__).resolve().parents[1]/'docs/acceptance/exp08-offline.json');args=parser.parse_args()
    client=httpx.Client(base_url=args.origin+'/api/v1',timeout=120)
    token=client.post('/auth/login',json={'username':'student01','password':'Student01!'}).raise_for_status().json()['access_token']
    client.headers['Authorization']='Bearer '+token
    teacher=httpx.Client(base_url=args.origin+'/api/v1',timeout=120)
    teacher_token=teacher.post('/auth/login',json={'username':'teacher01','password':'Teacher01!'}).raise_for_status().json()['access_token']
    teacher.headers['Authorization']='Bearer '+teacher_token
    base=f'/sessions/{args.session}/fusion'
    def overview():return client.get(base).raise_for_status().json()
    o=overview()
    if o['session_status'] in ('SUBMITTED','REPORT_READY','GRADED'): raise ValueError('验收脚本需要未提交的演示会话')
    defaults={n:{k:v['default'] for k,v in specs.items()} for n,specs in o['course']['parameters'].items()}
    evidence={'session_id':args.session,'scope':f'{platform.machine()} offline; real YOLO + CenterPoint + native Autoware','stream':[],'runs':[],'gpu_peak_mib':0}
    stop=threading.Event()
    def monitor():
        while not stop.wait(.5):
            try:evidence['gpu_peak_mib']=max(evidence['gpu_peak_mib'],int(subprocess.check_output(['nvidia-smi','--query-gpu=memory.used','--format=csv,noheader,nounits'],text=True).strip()))
            except Exception:pass
    threading.Thread(target=monitor,daemon=True).start()
    def run(assess=False):
        o=overview();job=client.post(base+'/runs',json={'revision':o['revision'],'kind':'FUSION_ASSESS' if assess else 'FUSION_RUN','node':'prediction','mode':'clip'}).raise_for_status().json()
        jid=job['id'];observations=[]
        def watch():
            try:
                with connect(args.origin.replace('http','ws',1)+f'/ws/sessions/{args.session}/fusion/jobs/{jid}',subprotocols=['bearer',token],max_size=16*1024**2,open_timeout=30) as ws:
                    for message in ws:
                        if isinstance(message,bytes):
                            length=struct.unpack('<I',message[4:8])[0];frame=json.loads(message[16:16+length]);observations.append({'frame_id':frame['frame_id'],'index':frame['index'],'status':frame['job_status'],'total':frame['total_frames']});ws.send(json.dumps({'type':'ack','frame_id':frame['frame_id']}))
            except Exception as e:observations.append({'error':str(e)})
        thread=threading.Thread(target=watch,daemon=True);thread.start()
        while True:
            o=overview();job=next(j for j in o['jobs'] if j['id']==jid)
            if job['status'] not in ('RUNNING','QUEUED'):break
            time.sleep(.6)
        thread.join(3)
        if job['status']!='SUCCEEDED':raise RuntimeError(job)
        record=next(r for r in o['runs'] if r['job_id']==jid)
        live=[f for f in observations if f.get('status')=='RUNNING' and f['index']<f['total']-1]
        if len(live)<2:raise ValueError('未验证运行结束前出现多帧，不能声称实时运行')
        evidence['stream'].append({'job_id':jid,'observed_frames':len(observations),'before_completion':len(live),'first':live[0],'last_before_completion':live[-1]})
        evidence['runs'].append(record);print('completed',jid,record['id'],'streaming',len(live),flush=True)
        return record
    base_run=next((r for r in o['runs'] if r['kind']=='FUSION_RUN' and r['parameters']==defaults and len(r['frame_ids'])==154),None)
    if base_run is None:base_run=run()
    changed={'detection':('yolo_confidence',.30),'fusion':('iou',.35),'tracking':('max_lost_sec',1.2),'prediction':('interval',.2)}
    final=copy.deepcopy(defaults)
    for node,(key,value) in changed.items():
        params=copy.deepcopy(defaults);params[node][key]=value;final[node][key]=value
        o=overview();client.put(base+'/parameters',json={'revision':o['revision'],'values':params}).raise_for_status()
        variant=run();fid=variant['frame_ids'][60]
        def get_frame(record):
            data=client.get(base+f'/jobs/{record["job_id"]}/frames/{fid}').raise_for_status().content
            length=struct.unpack('<I',data[4:8])[0];return json.loads(data[16:16+length])
        a,b=get_frame(base_run),get_frame(variant)
        observation=f'离线系统验收演示。{key} 从 {defaults[node][key]} 改为 {value}。帧 {fid}：图像检测 {len(a["detections"])}→{len(b["detections"])}，融合保留 {len(a["fused"])}→{len(b["fused"])}，跟踪 {len(a["tracks"])}→{len(b["tracks"])}。同帧比较，不用数量多少直接判定准确率。'
        o=overview();client.put(base+'/comparison',json={'revision':o['revision'],'node':node,'run_a':base_run['id'],'run_b':variant['id'],'frame_id':fid,'observation':observation}).raise_for_status()
    o=overview();client.put(base+'/parameters',json={'revision':o['revision'],'values':final}).raise_for_status()
    assessed=run(True)
    answers={'depth':'b','fusion':'a','identity':'c','ego':'a','prediction':'b','analysis':'系统离线验收演示记录，不代表学生作业。固定连续帧输入，分别改变检测阈值、投影 IoU、丢失保留时间和预测采样间隔，观察实际输出。图像确认可能减少误检也可能损失召回；恒速度模型在加速或转弯时可能出现大误差。未来标注仅供独立验收，未输入预测节点。本次为当前主机离线验收，没有验证真实传感器。'}
    client.put(f'/sessions/{args.session}/answers',json={'answers':[{'question_id':k,'answer_text':v} for k,v in answers.items()]}).raise_for_status()
    o=overview();evidence['acceptance']=o['acceptance'];evidence['score']=o['score'];print('score',o['score']['total'],'acceptance',o['acceptance'],flush=True)
    submitted=client.post(f'/sessions/{args.session}/submit').raise_for_status().json();evidence['submission']=submitted
    repeated=client.post(f'/sessions/{args.session}/submit').raise_for_status().json();assert repeated['id']==submitted['id']
    rejected=client.put(base+'/parameters',json={'revision':o['revision'],'values':defaults});assert rejected.status_code==409
    reviewed=teacher.post(f'/teacher/submissions/{submitted["id"]}/review',json={'final_score':o['score']['total'],'adjustment_reason':'离线系统验收演示，保持后台自动分，不作人工调分。','teacher_comment':'已复核真实连续帧处理、四节点参数变化、独立验收与材料关联。此记录为系统验收演示，非学生个人成绩。'}).raise_for_status().json()
    evidence['review']={'final_score':reviewed['submission'].get('teacher_score'),'report':reviewed['report']}
    stop.set();evidence['completed_at']=time.strftime('%Y-%m-%dT%H:%M:%S%z')
    out=args.output.resolve();out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(evidence,ensure_ascii=False,indent=2))
    print('ACCEPTED',out,flush=True)


if __name__=='__main__':main()
