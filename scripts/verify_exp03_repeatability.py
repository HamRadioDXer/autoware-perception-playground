#!/usr/bin/env python3
"""Run under the teaching ROS overlay; compare persisted geometry with published native baselines."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from app.pointcloud_runtime import execute
from app.pointcloud_course import defaults,EXERCISES,sha256_json
from app.calibration_runtime import Controls,sha256_file
import yaml

def main():
 root=ROOT/'data/perception/exp03';out=ROOT/'data/verification/exp03-repeatability';out.mkdir(parents=True,exist_ok=True)
 c=yaml.safe_load((ROOT/'configs/exp03.yaml').read_text());manifest=json.loads((root/'manifest.json').read_text());frames=json.loads((root/'standards.json').read_text())['frames'];checks={}
 for e in EXERCISES:
  d=out/e;d.mkdir(exist_ok=True);p=defaults(c,e)
  req=dict(exercise=e,parameters=p,scope='assessment',dataset_digest=sha256_json(manifest),parameter_digest=sha256_json(p),configuration_sha256=sha256_json(c),course=c,frames=frames,file_hashes={f[k]:f['sha256' if k=='path' else 'labels_sha256'] for f in frames for k in ('path','labels_path')})
  r=execute(req,d,Controls(d));baseline=json.loads((root/'baseline'/e/'result.json').read_text())
  assert r['quality']==baseline['quality'],e
  for fid,v in r['frames'].items():
   a=baseline['frames'][fid];assert v['objects']==a['objects'],(e,fid,'boxes')
   for layer,path in v['layers'].items():assert sha256_file(Path(path))==sha256_file(Path(a['layers'][layer])),(e,fid,layer)
  checks[e]={'identical_layers_and_boxes':True,'frame_count':len(frames),'metrics':r['quality']};print(e,'identical',flush=True)
 (out/'acceptance.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
