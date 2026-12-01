"""Real EXP04 preview gateway in an isolated ROS domain (no vehicle hardware)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
import yaml

from app.api.calibration_workspace import camera_status


def test_image_and_compressed_preview_freshness_and_source_resolution(tmp_path):
    pytest.importorskip('rclpy')
    import cv2
    binary=Path(__file__).resolve().parents[2]/'ros2_ws/install/teaching_preview_gateway/lib/teaching_preview_gateway/teaching_preview_gateway_node'
    if not binary.is_file(): pytest.skip('Build teaching_preview_gateway first')
    root=tmp_path/'calibration'/'previews';root.mkdir(parents=True)
    cameras=[{'id':'raw','name':'Image test','topic':'/__exp04_preview/image','msg_type':'sensor_msgs/msg/Image'},
             {'id':'compressed','name':'CompressedImage test','topic':'/__exp04_preview/compressed','msg_type':'sensor_msgs/msg/CompressedImage'}]
    course={'resolution':[128,96],'cameras':cameras};settings=SimpleNamespace(data_root=tmp_path)
    (root/'channels.json').write_text(json.dumps({c['id']:{k:c[k] for k in ('topic','msg_type')} for c in cameras}))
    cfg={'/**':{'ros__parameters':{'camera_ids':[c['id'] for c in cameras], 'camera_topics':[c['topic'] for c in cameras],
         'camera_source_types':[c['msg_type'] for c in cameras], 'require_six_cameras':False,'output_directory':str(root),
         'max_fps':5.,'output_width':64,'output_height':48,'jpeg_quality':80,'timeout_ms':2000}}}
    config=tmp_path/'gateway.yaml';config.write_text(yaml.safe_dump(cfg))
    env={**os.environ,'ROS_DOMAIN_ID':str(140+os.getpid()%35),'ROS_LOCALHOST_ONLY':'1'}
    log=(tmp_path/'gateway.log').open('w')
    gateway=subprocess.Popen([str(binary),'--ros-args','--params-file',str(config),'-r','__node:=isolated_exp04_preview'],env=env,stdout=log,stderr=log)
    publisher=None
    def wait_states(expected,limit=12):
        end=time.monotonic()+limit
        while time.monotonic()<end:
            states=[camera_status(settings,course,c['id'])['state'] for c in cameras]
            if states==[expected]*2:return
            assert gateway.poll() is None, (tmp_path/'gateway.log').read_text()
            time.sleep(.1)
        pytest.fail(f'Preview expected {expected}, got {states}')
    script='''
import cv2,numpy as np,rclpy,sys
from pathlib import Path
from sensor_msgs.msg import Image,CompressedImage
from rclpy.qos import qos_profile_sensor_data
rclpy.init(args=[]);n=rclpy.create_node('isolated_exp04_publisher')
a=n.create_publisher(Image,'/__exp04_preview/image',qos_profile_sensor_data)
b=n.create_publisher(CompressedImage,'/__exp04_preview/compressed',qos_profile_sensor_data)
for i in range(1800):
    w,h=(256,128) if Path(sys.argv[1]).exists() else (128,96)
    pixels=np.full((h,w),i%200,np.uint8)
    m=Image();m.header.stamp=n.get_clock().now().to_msg();m.width=w;m.height=h;m.step=w;m.encoding='mono8';m.data=pixels.tobytes()
    c=CompressedImage();c.header=m.header;c.format='jpeg';c.data=cv2.imencode('.jpg',pixels)[1].tobytes()
    a.publish(m);b.publish(c);rclpy.spin_once(n,timeout_sec=.04)
n.destroy_node();rclpy.shutdown()
'''
    try:
        assert all(camera_status(settings,course,c['id'])['state']=='UNKNOWN' for c in cameras)
        publisher=subprocess.Popen(['/usr/bin/python3','-c',script,str(tmp_path/'wrong-resolution')],env=env,stdout=log,stderr=log)
        wait_states('ONLINE')
        for c in cameras:
            assert json.loads((root/(c['id']+'.json')).read_text())=={'width':128,'height':96}
            assert cv2.imread(str(root/(c['id']+'.jpg'))).shape[:2]==(48,64)
        (tmp_path/'wrong-resolution').touch();wait_states('INVALID')
        publisher.terminate();publisher.wait(timeout=5);wait_states('STALE',6)
    finally:
        for process in (publisher,gateway):
            if process and process.poll() is None:process.terminate();process.wait(timeout=5)
        log.close()
