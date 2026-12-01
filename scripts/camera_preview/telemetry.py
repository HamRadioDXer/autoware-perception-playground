#!/usr/bin/env python3
"""Read-only soak metrics. Does not save images or video."""
import argparse,json,time
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--seconds',type=int,default=1860);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
def read(path):
 try:return json.loads(path.read_text())
 except (OSError,ValueError):return None
start=time.monotonic();a.output.parent.mkdir(parents=True,exist_ok=True)
with a.output.open('w') as f:
 while time.monotonic()-start<a.seconds:
  root=a.root/'var/camera-preview';processes=[]
  for proc in Path('/proc').iterdir():
   if not proc.name.isdigit():continue
   try:
    command=(proc/'cmdline').read_bytes().split(b'\0')
    if not command or not (command[0] in [str(a.root/'build/camera_hub/camera_hub').encode(),str(a.root/'build/camera_hub_recording/camera_hub').encode()] or str(a.root/'deploy/camera_preview/gateway.py').encode() in command):continue
    fields=(proc/'stat').read_text().rsplit(')',1)[1].split()
    processes.append({'pid':int(proc.name),'command': [x.decode() for x in command if x], 'cpu_ticks':int(fields[11])+int(fields[12]),'rss_pages':int(fields[21])})
   except (OSError,ValueError,TypeError):pass
  temps={}
  for zone in Path('/sys/class/thermal').glob('thermal_zone*'):
   try:temps[(zone/'type').read_text().strip()]=int((zone/'temp').read_text())/1000
   except (OSError,ValueError,TypeError):pass
  data={'elapsed':time.monotonic()-start,'monotonic_ns':time.monotonic_ns(),'cameras':[read(root/f'video{i}.json') for i in range(4)],'gateway':read(root/'gateway.json'),'processes':processes,'temperatures_c':temps,'meminfo':Path('/proc/meminfo').read_text(),'netdev':Path('/proc/net/dev').read_text(),'cpu':Path('/proc/stat').read_text().splitlines()[0]}
  f.write(json.dumps(data)+'\n');f.flush();time.sleep(5)
