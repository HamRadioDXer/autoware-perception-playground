#!/usr/bin/env python3
"""Summarize recorded counters, never infer a completed run from partial files."""
import argparse,json,statistics
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--browser',type=Path,required=True);p.add_argument('--telemetry',type=Path,required=True);p.add_argument('--viewers',type=int);p.add_argument('--interface',default='wlP1p1s0');p.add_argument('--output',type=Path,required=True);a=p.parse_args()
def rows(path):return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
def summary(values):return {'mean':statistics.mean(values),'min':min(values),'max':max(values)} if values else None
browser=rows(a.browser);telemetry=rows(a.telemetry)
selected=[x for x in telemetry if a.viewers is None or (x.get('gateway') or {}).get('viewers')==[a.viewers]*4]
result={'browser_samples':len(browser),'last_browser_elapsed_sec':browser[-1]['elapsed'],'pages':[],'telemetry_samples':len(selected),'telemetry_viewer_filter':a.viewers,'completion_must_be_checked_against_driver_summary':True}
for index in range(len(browser[0]['observations'])):
 page={'page':index,'hidden_samples':sum(x['observations'][index]['hidden'] for x in browser),'cameras':[]}
 for camera in range(4):
  samples=[x['observations'][index]['cameras'][camera] for x in browser]
  page['cameras'].append({'id':samples[0]['id'],'presentation_fps':summary([x['playback_fps'] for x in samples]),'decoded_fps':summary([x['decoded_fps'] for x in samples]),'nonlive_samples':sum(x['state']!='实时' for x in samples)})
 result['pages'].append(page)
if selected:
 result['capture_fps']=[summary([x['cameras'][i]['capture_fps'] for x in selected if x['cameras'][i]]) for i in range(4)]
 result['encode_fps']=[summary([x['cameras'][i]['encode_fps'] for x in selected if x['cameras'][i]]) for i in range(4)]
 result['process_counts']=sorted(set(len(x['processes']) for x in selected))
 result['process_rss_mib_sum_shared_pages_may_repeat']=summary([sum(p['rss_pages'] for p in x['processes'])*4096/1024**2 for x in selected])
 result['thermal_max_c']={key:max(x['temperatures_c'][key] for x in selected if key in x['temperatures_c']) for key in set().union(*(x['temperatures_c'] for x in selected))}
 cpu=[];network=[];ids={x['monotonic_ns'] for x in selected}
 def net(row):return {line.split(':')[0].strip():[int(v) for v in line.split(':')[1].split()] for line in row['netdev'].splitlines()[2:]}
 for left,right in zip(telemetry,telemetry[1:]):
  if left['monotonic_ns'] not in ids or right['monotonic_ns'] not in ids:continue
  l=[int(v) for v in left['cpu'].split()[1:9]];r=[int(v) for v in right['cpu'].split()[1:9]];delta=[y-x for x,y in zip(l,r)]
  if sum(delta)>0:cpu.append(100*(sum(delta)-delta[3]-delta[4])/sum(delta))
  ln,rn=net(left),net(right);dt=(right['monotonic_ns']-left['monotonic_ns'])/1e9
  if a.interface in ln and a.interface in rn and dt>0:network.append(8*(rn[a.interface][8]-ln[a.interface][8])/dt/1e6)
 result['whole_host_cpu_percent']=summary(cpu);result['whole_interface_tx_mbps']=summary(network)
a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'output':str(a.output),'elapsed_sec':result['last_browser_elapsed_sec'],'pages':len(result['pages'])}))
