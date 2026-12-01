#!/usr/bin/env python3
"""Deterministic synthetic camera + annular LiDAR target, with known extrinsics."""
import sys
from pathlib import Path
import json
import cv2
import numpy as np
import yaml
import rosbag2_py
from sensor_msgs.msg import Image,CompressedImage,PointCloud2,PointField
from rclpy.serialization import serialize_message
root=Path(__file__).resolve().parents[1]
out=Path(sys.argv[1]).resolve();out.mkdir(parents=True,exist_ok=True)
c=yaml.safe_load((root/'configs/exp05.yaml').read_text());rig=c['rigs'][0];k=rig['intrinsics'];board=c['board']
K=np.array([[k['fx'],0,k['cx']],[0,k['fy'],k['cy']],[0,0,1]],dtype=float)
D=np.array([k[v] for v in ('k1','k2','p1','p2')]+[0.])
yaw=np.radians(110);R=np.array([[np.sin(yaw),-np.cos(yaw),0],[0,0,-1],[np.cos(yaw),np.sin(yaw),0]])
t=np.array([.01,-.3,-.1]);truth=np.eye(4);truth[:3,:3]=R;truth[:3,3]=t
(out/'truth.json').write_text(json.dumps({'T_camera_optical_lidar':truth.tolist(),'kind':'SYNTHETIC_KNOWN_TRANSFORM'}))
xs,ys=np.meshgrid(np.arange(1920),np.arange(1080));pixels=np.stack([xs,ys],axis=-1).astype(np.float32).reshape(-1,1,2)
undistorted=cv2.undistortPoints(pixels,K,D,P=K).reshape(1080,1920,2)
dictionary=cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_6X6_250)
for index,role in enumerate(('train','validation')):
    folder=out/role
    theta=np.radians(15*index);board_R=np.array([[np.cos(theta),0,np.sin(theta)],[0,1,0],[-np.sin(theta),0,np.cos(theta)]])@np.diag([1.,-1.,-1.])
    board_t=np.array([.1-.4*index,-.5+.2*index,3.5-.4*index])
    canvas=np.full((1080,1920),255,np.uint8)
    for i,ident in enumerate((1,2,4,3)):
        sx=-1 if i%3==0 else 1;sy=1 if i<2 else -1
        corners=np.array([[sx*.55+(-1 if j%3==0 else 1)*.1,sy*.35+(1 if j<2 else -1)*.1,0] for j in range(4)])
        camera=corners@board_R.T+board_t;uv=(camera@K.T);uv=uv[:,:2]/uv[:,2:]
        marker=cv2.aruco.drawMarker(dictionary,ident,180)
        H=cv2.getPerspectiveTransform(np.array([[0,0],[179,0],[179,179],[0,179]],np.float32),uv.astype(np.float32))
        warped=cv2.warpPerspective(marker,H,(1920,1080),borderValue=255,flags=cv2.INTER_NEAREST)
        canvas=np.minimum(canvas,warped)
    canvas=cv2.remap(canvas,undistorted[:,:,0],undistorted[:,:,1],cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT,borderValue=255)
    image=cv2.cvtColor(canvas,cv2.COLOR_GRAY2BGR)
    cv2.imwrite(str(out/(role+'.png')),image)
    w=rosbag2_py.SequentialWriter();storage='sqlite3' if role=='train' else 'mcap'
    w.open(rosbag2_py.StorageOptions(uri=str(folder),storage_id=storage),rosbag2_py.ConverterOptions('cdr','cdr'))
    image_type='sensor_msgs/msg/Image' if role=='train' else 'sensor_msgs/msg/CompressedImage'
    for topic,typ in [('/camera',image_type),('/points','sensor_msgs/msg/PointCloud2')]:w.create_topic(rosbag2_py.TopicMetadata(name=topic,type=typ,serialization_format='cdr'))
    rng=np.random.default_rng(405+index)
    for n in range(31):
        stamp=1_700_000_000_000_000_000+index*100_000_000_000+n*100_000_000
        plane=np.column_stack([rng.uniform(-.7,.7,9000),rng.uniform(-.5,.5,9000),rng.normal(0,.0005,9000),np.full(9000,20.)])
        rings=[]
        for x,y in [(-.25,-.2),(-.25,.2),(.25,.2),(.25,-.2)]:
            angle=rng.uniform(0,2*np.pi,1800);radius=np.sqrt(rng.uniform(.095**2,.145**2,1800))
            rings.append(np.column_stack([x+radius*np.cos(angle),y+radius*np.sin(angle),rng.normal(0,.0005,1800),np.full(1800,255.)]))
        values=np.vstack([plane,*rings]).astype('<f4')
        values[:,:3]=(values[:,:3]@board_R.T+board_t-t)@R
        fields=[PointField(name=name,offset=i*4,datatype=PointField.FLOAT32,count=1) for i,name in enumerate(('x','y','z','intensity'))]
        cloud=PointCloud2(height=1,width=len(values),fields=fields,is_bigendian=False,point_step=16,row_step=len(values)*16,data=values.tobytes(),is_dense=True)
        cloud.header.stamp.sec=stamp//10**9;cloud.header.stamp.nanosec=stamp%10**9;cloud.header.frame_id='livox_frame'
        if role=='train':msg=Image(height=1080,width=1920,encoding='bgr8',is_bigendian=0,step=1920*3,data=image.tobytes())
        else:msg=CompressedImage(format='png',data=cv2.imencode('.png',image)[1].tobytes())
        msg.header=cloud.header
        w.write('/points',serialize_message(cloud),stamp);w.write('/camera',serialize_message(msg),stamp)
    del w
print(out)
