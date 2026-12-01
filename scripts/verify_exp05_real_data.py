#!/usr/bin/env python3
"""Read-only source regression. Does not invent a second real camera4 scene."""
import os
import sys
from pathlib import Path
import shutil
import json
import yaml
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'backend'))
from app.lidar_camera_runtime import import_dataset,inspect_scene,detect
from app.calibration_runtime import Controls,file_hashes,write_json
from app.lidar_camera_math import residuals
out=Path(sys.argv[1]).resolve();out.mkdir(parents=True,exist_ok=True)
source=out/'input';source.mkdir(exist_ok=False)
bundle=os.environ.get('ATP_BUNDLE_ROOT')
bag=Path(bundle)/'data/course/exp05/camera4' if bundle else Path('/home/wk/wk/cali_tools/fast_cali2_tool/FAST-Calib2-main/config/camera4')
for p in bag.iterdir():
    if p.name=='metadata.yaml' or p.suffix=='.db3':shutil.copy2(p,source/p.name)
image=Path(bundle)/'data/course/exp05/camera4.png' if bundle else Path('/home/wk/Downloads/calib_image44444.png')
shutil.copy2(image,source/'camera4.png')
course=yaml.safe_load((root/'configs/exp05.yaml').read_text())
cfg={'board':course['board'],'rig':course['rigs'][0],'resolution':course['resolution'],'model':course['model']}
ctl=Controls(out)
m=import_dataset({'dataset_path':str(source),'file_hashes':file_hashes(source)},out,ctl)
scene_dir=out/'scene';scene_dir.mkdir()
selection={'role':'train','dataset_id':'real-camera4','lidar_stream_id':'0','image_file_id':'0','start_sec':0,'end_sec':None,'roi':{'x_min':-1.77,'x_max':.03,'y_min':2.89,'y_max':3.89,'z_min':.1,'z_max':1.52}}
scene=inspect_scene({'course':course,'configuration':cfg,'selection':selection,'dataset_path':str(source),'file_hashes':m['file_hashes'],'bag_uri':m['bag_uri'],'first_timestamp_ns':m['first_timestamp_ns'],'lidar_stream':m['streams'][0],'image_file':m['summary']['images'][0]},scene_dir,Controls(scene_dir))
d=detect(Path(scene['normalized_bag']),Path(scene['image_path']),cfg,selection,out/'solve',ctl,fit=True)
result={'source':'existing real camera4 bag + image','training':residuals(d['T_camera_optical_lidar'],d['lidar_centers_m'],d['camera_centers_m']),'geometry':scene['geometry'],'stability':scene['stability'],'marker_ids':d['marker_ids'],'lidar_center_count':len(d['lidar_centers_m']),'independent_real_validation':'PENDING_SECOND_SAME_RIG_SCENE','real_vehicle_capture':'PENDING_CONNECTED_SENSORS'}
write_json(out/'acceptance.json',result)
print(json.dumps(result,ensure_ascii=False,indent=2))
