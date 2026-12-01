#!/usr/bin/env python3
"""Isolated ROS-domain capture integration; explicitly synthetic, never hardware proof."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import yaml
ROOT=Path(__file__).resolve().parents[1]

def publish(source):
    import numpy as np
    import rclpy
    import rosbag2_py
    from rclpy.qos import qos_profile_sensor_data
    from rclpy.serialization import deserialize_message
    from sensor_msgs.msg import Image,PointCloud2
    from livox_ros_driver2.msg import CustomMsg,CustomPoint
    rd=rosbag2_py.SequentialReader();rd.open(rosbag2_py.StorageOptions(uri=str(source/'train'),storage_id='sqlite3'),rosbag2_py.ConverterOptions('cdr','cdr'))
    clouds=[];image=None
    while rd.has_next():
        topic,data,_=rd.read_next()
        if topic=='/camera' and image is None:image=deserialize_message(data,Image)
        elif topic=='/points' and len(clouds)<8:
            cloud=deserialize_message(data,PointCloud2);rows=np.frombuffer(cloud.data,dtype='<f4').reshape(-1,4)
            points=[CustomPoint(x=float(v[0]),y=float(v[1]),z=float(v[2]),reflectivity=int(v[3]),line=0,tag=0,offset_time=0) for v in rows]
            clouds.append(CustomMsg(point_num=len(points),points=points))
    assert image and clouds
    rclpy.init();node=rclpy.create_node('exp05_synthetic_capture_source')
    camera=node.create_publisher(Image,'/camera4/image_raw',qos_profile_sensor_data)
    lidar=node.create_publisher(CustomMsg,'/livox/lidar',qos_profile_sensor_data)
    deadline=time.monotonic()+35;index=0
    try:
        while time.monotonic()<deadline:
            stamp=node.get_clock().now().to_msg();image.header.stamp=stamp;image.header.frame_id='camera4_optical'
            cloud=clouds[index%len(clouds)];cloud.header.stamp=stamp;cloud.header.frame_id='livox_frame'
            lidar.publish(cloud);camera.publish(image);index+=1;rclpy.spin_once(node,timeout_sec=.1)
    finally:node.destroy_node();rclpy.shutdown()

if len(sys.argv)>1 and sys.argv[1]=='--publish':
    publish(Path(sys.argv[2]));raise SystemExit(0)

from fastapi.testclient import TestClient
sys.path.insert(0,str(ROOT/'backend'))
from app.config import Settings
from app.main import create_app
from app.calibration_worker import CalibrationWorker
source=Path(sys.argv[1]).resolve();out=Path(sys.argv[2]).resolve();out.mkdir(parents=True,exist_ok=False)
os.environ['ROS_LOCALHOST_ONLY']='1'
os.environ['ROS_DOMAIN_ID']='86'
config_root=out/'configs';shutil.copytree(ROOT/'configs',config_root)
course=yaml.safe_load((config_root/'exp05.yaml').read_text())
course.update(version='exp05-synthetic-capture-test',acceptance_mode='hybrid',live_capture_enabled=True)
(config_root/'exp05.yaml').write_text(yaml.safe_dump(course,allow_unicode=True,sort_keys=False))
settings=Settings(environment='test',database_url=f'sqlite:///{out}/capture.db',data_root=out/'data',config_root=config_root,bag_job_root=out/'bag-jobs',demo_bootstrap=True,report_pdf_enabled=False)
app=create_app(settings)
with TestClient(app) as client:
    response=client.post('/api/v1/auth/login',json={'username':'student01','password':'Student01!'})
    h={'Authorization':'Bearer '+response.json()['access_token']}
    def req(method,path,body=None):
        r=client.request(method,'/api/v1'+path,headers=h,**({'json':body} if body is not None else {}))
        assert r.status_code==200,r.text
        return r.json()
    sid=req('POST','/experiments/EXP05/sessions',{})['id'];base=f'/sessions/{sid}/lidar-camera'
    req('POST',base+'/configuration',{'rig_id':'camera4_livox'})
    worker=CalibrationWorker(settings);worker.acquire();worker.recover()
    empty=req('POST',base+'/captures',{'role':'train','duration_sec':6});worker.run_once()
    empty=req('GET',base+'/jobs/'+empty['id']);assert empty['status']=='FAILED' and '没有数据' in empty['error'],empty
    print('Empty capture:',empty['status'],empty['error'],flush=True)
    command=['/bin/bash','-c','source /opt/ros/humble/setup.bash && source "$1/install/setup.bash" && export PYTHONNOUSERSITE=1 PYTHONPATH="/usr/lib/python3/dist-packages:$PYTHONPATH" && exec /usr/bin/python3 "$2" --publish "$3"','exp05-publisher',str(settings.fast_calib_workspace),str(Path(__file__).resolve()),str(source)]
    with (out/'publisher.log').open('wb') as log:
        publisher=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            # Source prepares a bounded set of typed Livox messages before publishing.
            time.sleep(3)
            job=req('POST',base+'/captures',{'role':'train','duration_sec':6});worker.run_once()
            job=req('GET',base+'/jobs/'+job['id']);assert job['status']=='SUCCEEDED',job
            worker.run_once() # automatic scene inspection
            state=req('GET',base);scene=next(s for s in state['scenes'] if s['role']=='train');assert scene['status']=='READY',state
            preview=settings.data_root/'calibration/jobs'/job['id']/'preview.jpg';assert preview.is_file()
            summary={'kind':'SYNTHETIC_ROS_DOMAIN_86_CAPTURE','empty_capture':{'status':empty['status'],'error':empty['error']},
                     'capture_status':job['status'],'frame_count':job['result']['frame_count'],'lidar_count':job['result']['lidar_count'],
                     'automatic_scene_detection':scene['status'],'stability':scene['evidence']['stability'],
                     'preview':'PASS','real_vehicle_capture':'PENDING_CONNECTED_SENSORS'}
            (out/'acceptance.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2));print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)
        finally:
            publisher.terminate()
            try:publisher.wait(timeout=5)
            except subprocess.TimeoutExpired:publisher.kill();publisher.wait()
    worker.lockfile.close()
