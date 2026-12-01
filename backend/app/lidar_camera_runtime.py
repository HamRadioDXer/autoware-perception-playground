"""Isolated ROS runtime for EXP05. Only accepts server-created job snapshots."""
from __future__ import annotations
import argparse
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import shutil
import subprocess
import time
import numpy as np
from .calibration_runtime import Controls, Cancelled, write_json, sha256_file, file_hashes, verify_hashes, pixel_hash, decode_image
from .lidar_camera_math import solve, rigid, residuals, geometry, pose_difference, valid_detection, autoware_extrinsic

IMAGE_TYPES={'sensor_msgs/msg/Image','sensor_msgs/msg/CompressedImage'}
LIDAR_TYPES={'sensor_msgs/msg/PointCloud2','livox_ros_driver2/msg/CustomMsg'}

def artifact_hashes(directory):
    ephemeral={'request.json','result.json','stage.json','process.json','runtime.log','cancel','stop'}
    return {str(p.resolve()):sha256_file(p) for p in sorted(directory.rglob('*')) if p.is_file() and p.name not in ephemeral and not p.name.endswith('.partial')}



def bag_uri(root):
    import yaml
    root=Path(root)
    metadata=root/'metadata.yaml'
    bags=sorted(p for p in root.iterdir() if p.suffix in {'.db3','.mcap'})
    if not bags: raise ValueError('未找到 SQLite3 或 MCAP 文件')
    if metadata.exists():
        if metadata.stat().st_size>2*1024**2: raise ValueError('metadata.yaml 过大')
        info=yaml.safe_load(metadata.read_text())['rosbag2_bagfile_information']
        if info['storage_identifier'] not in {'sqlite3','mcap'} or info.get('compression_mode') or info.get('compression_format'):
            raise ValueError('不支持 Bag 文件级压缩')
        paths=info['relative_file_paths']
        if not isinstance(paths,list) or set(paths)!={p.name for p in bags} or any(Path(p).name!=p or '\\' in p for p in paths):
            raise ValueError('Bag 元数据与上传的文件清单不一致')
        if any(p.is_symlink() or p.suffix != ('.db3' if info['storage_identifier']=='sqlite3' else '.mcap') for p in bags):
            raise ValueError('Bag 存储格式或文件路径无效')
        return root
    if len(bags)!=1: raise ValueError('多个存储分片需要 metadata.yaml')
    return bags[0]


def reader(uri, topics=None):
    import rosbag2_py
    rd=rosbag2_py.SequentialReader()
    rd.open(rosbag2_py.StorageOptions(uri=str(uri),storage_id=''),rosbag2_py.ConverterOptions('cdr','cdr'))
    types={x.name:x.type for x in rd.get_all_topics_and_types()}
    if topics:
        if any(t not in types for t in topics): raise ValueError('所选话题不存在')
        rd.set_filter(rosbag2_py.StorageFilter(topics=topics))
    return rd,types


def writer(path, topics):
    import rosbag2_py
    if path.exists(): raise ValueError('拒绝覆盖已有 Bag')
    w=rosbag2_py.SequentialWriter()
    w.open(rosbag2_py.StorageOptions(uri=str(path),storage_id='sqlite3'),rosbag2_py.ConverterOptions('cdr','cdr'))
    for topic,msg_type in topics.items():
        w.create_topic(rosbag2_py.TopicMetadata(name=topic,type=msg_type,serialization_format='cdr'))
    return w


def import_dataset(request, directory, controls):
    import cv2
    verify_hashes(request['file_hashes'])
    root=Path(request['dataset_path'])
    uri=bag_uri(root)
    rd,types=reader(uri)
    counts={t:0 for t,k in types.items() if k in IMAGE_TYPES|LIDAR_TYPES}
    if not any(types[t] in LIDAR_TYPES for t in counts): raise ValueError('没有支持的雷达话题')
    first,last=None,None
    while rd.has_next():
        controls.check()
        topic,raw,stamp=rd.read_next()
        first=stamp if first is None else min(first,stamp)
        last=stamp if last is None else max(last,stamp)
        if topic in counts: counts[topic]+=1
    if first is None or last<=first or not any(counts[t] for t in counts if types[t] in LIDAR_TYPES):
        raise ValueError('Bag 为空或雷达数据不足')
    images=[]
    for path in sorted(root.iterdir()):
        if path.suffix.lower() in {'.png','.jpg','.jpeg','.bmp'}:
            if path.stat().st_size>32*1024**2: raise ValueError('单张配图超过 32 MB')
            img=cv2.imread(str(path))
            if img is None: raise ValueError('配图损坏：'+path.name)
            images.append({'id':str(len(images)),'name':path.name,'width':img.shape[1],'height':img.shape[0]})
    if not images and not any(counts[t] for t in counts if types[t] in IMAGE_TYPES):
        raise ValueError('需要相机图像流或配套图片')
    streams=[{'id':str(i),'name':t,'msg_type':types[t],'count':counts[t]} for i,t in enumerate(sorted(counts))]
    return {'bag_uri':str(uri.resolve()),'streams':streams,'first_timestamp_ns':first,'last_timestamp_ns':last,
            'summary':{'images':images,'duration_sec':(last-first)/1e9,'source':'实车采集' if request.get('captured') else '已有数据导入'},
            'file_hashes':request['file_hashes']}


def camera_pose(image, config):
    import cv2
    board=config['board']; k=config['rig']['intrinsics']
    K=np.array([[k['fx'],0,k['cx']],[0,k['fy'],k['cy']],[0,0,1]],dtype=float)
    D=np.array([k[n] for n in ('k1','k2','p1','p2')]+[0.])
    corners3d=[]
    for i in range(4):
        sx=-1 if i%3==0 else 1; sy=1 if i<2 else -1
        corners3d.append(np.array([[sx*board['delta_width_qr_center']+(-1 if j%3==0 else 1)*board['marker_size']/2,
                                  sy*board['delta_height_qr_center']+(1 if j<2 else -1)*board['marker_size']/2,0] for j in range(4)],dtype=np.float32))
    dictionary=cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_6X6_250)
    detector=cv2.aruco.DetectorParameters_create(); detector.cornerRefinementMethod=cv2.aruco.CORNER_REFINE_SUBPIX
    corners,ids,_=cv2.aruco.detectMarkers(image,dictionary,parameters=detector)
    if ids is None: return None
    pairs=[(c,int(i)) for c,i in zip(corners,ids.flatten()) if int(i) in (1,2,4,3)]
    if len(pairs)<3 or len({i for c,i in pairs})!=len(pairs): return None
    corners=[c for c,i in pairs]; ids=np.array([i for c,i in pairs],dtype=np.int32)
    aruco_board=cv2.aruco.Board_create(corners3d,dictionary,np.array([1,2,4,3]))
    n,rvec,tvec=cv2.aruco.estimatePoseBoard(corners,ids,aruco_board,K,D,None,None)
    if n<3 or tvec[2,0]<=0 or not np.isfinite(tvec).all(): return None
    R,_=cv2.Rodrigues(rvec)
    return {'board_translation_m':tvec.ravel().tolist(),'board_normal':R[:,2].tolist(),'marker_count':int(n)}


def cloud_message(message, msg_type):
    """Normalize numeric point fields; never assume intensity/ring storage types."""
    from sensor_msgs.msg import PointCloud2,PointField
    if msg_type=='livox_ros_driver2/msg/CustomMsg':
        if message.point_num!=len(message.points): raise ValueError('Livox 点数与消息长度不一致')
        values=np.asarray([(p.x,p.y,p.z,p.reflectivity) for p in message.points],dtype='<f4').reshape(-1,4)
        rings=None
    else:
        formats={1:'i1',2:'u1',3:'i2',4:'u2',5:'i4',6:'u4',7:'f4',8:'f8'}
        fields={f.name:f for f in message.fields}
        intensity='intensity' if 'intensity' in fields else 'reflectivity'
        names=['x','y','z',intensity]+(['ring'] if 'ring' in fields else [])
        if not message.point_step or message.row_step<message.width*message.point_step or len(message.data)<message.row_step*message.height:
            raise ValueError('PointCloud2 消息尺寸损坏')
        for n in names:
            if n not in fields or fields[n].count!=1 or fields[n].datatype not in formats:
                raise ValueError('PointCloud2 需要合法的 xyz 和强度字段')
            if fields[n].offset+np.dtype(formats[fields[n].datatype]).itemsize>message.point_step:
                raise ValueError('PointCloud2 字段越界')
        endian='>' if message.is_bigendian else '<'
        dtype=np.dtype({'names':names,'formats':[endian+formats[fields[n].datatype] for n in names], 'offsets':[fields[n].offset for n in names],'itemsize':message.point_step})
        raw=np.ndarray((message.height,message.width),dtype=dtype,buffer=bytes(message.data),strides=(message.row_step,message.point_step)).reshape(-1)
        values=np.column_stack([raw[n] for n in names[:4]]).astype('<f4')
        rings=np.asarray(raw['ring'],dtype=np.float64) if 'ring' in fields else None
    finite=np.isfinite(values).all(1)
    if rings is not None:
        finite &= np.isfinite(rings)&(rings>=0)&(rings<=65535)&(rings==np.floor(rings))
        rings=rings[finite].astype('<u2')
    values=values[finite]
    if not len(values): raise ValueError('雷达消息中没有有效点')
    fields=[PointField(name=n,offset=i*4,datatype=PointField.FLOAT32,count=1) for i,n in enumerate(('x','y','z','intensity'))]
    if rings is None: blob=values.tobytes(); step=16
    else:
        dtype=np.dtype([('values','<f4',(4,)),('ring','<u2')])
        data=np.empty(len(values),dtype=dtype); data['values']=values; data['ring']=rings
        blob=data.tobytes(); step=18
        fields.append(PointField(name='ring',offset=16,datatype=PointField.UINT16,count=1))
    output=PointCloud2(height=1,width=len(values),fields=fields,is_bigendian=False,point_step=step,row_step=step*len(values),data=blob,is_dense=True)
    if hasattr(message,'header'): output.header=message.header
    return output,hashlib.sha256(blob).hexdigest(),len(values)


class DetectionError(ValueError):
    def __init__(self,code,message):
        self.code=code
        super().__init__(message)

def detect(bag,image,config,selection,out,controls,*,fit=False):
    import yaml
    import cv2
    out.mkdir(parents=True,exist_ok=False)
    executable=Path(os.environ['FAST_CALIB_TEACHING_EXECUTABLE']).resolve()
    if not executable.is_file(): raise ValueError('FAST-Calib2 教学检测程序尚未编译安装')
    params={**config['board'],**config['rig']['intrinsics'],'lidar_camera_yaw_deg':config['rig']['lidar_camera_yaw_deg'],
            'bag_path':str(bag),'image_path':str(image),'output_path':str(out),'lidar_topic':'/exp05/points','keep_alive':False,'use_auto_lidar_roi':not bool(selection.get('roi')),'solve_extrinsic':fit}
    params.update(selection.get('roi') or {})
    config_path=out/'parameters.yaml'
    config_path.write_text(yaml.safe_dump({'/**':{'ros__parameters':params}}))
    with (out/'detector.log').open('wb') as log:
        process=subprocess.Popen([str(executable),'--ros-args','--params-file',str(config_path)],stdout=log,stderr=subprocess.STDOUT)
        try:
            while process.poll() is None:
                controls.check(); time.sleep(.1)
            if process.returncode:
                failure=json.loads((out/'failure.json').read_text()) if (out/'failure.json').is_file() else {'code':'DETECTOR_EXIT','message':'检测进程异常退出'}
                raise DetectionError(failure['code'],'标定板检测失败，请检查板位、配图和 ROI：'+failure['message'])
        finally:
            if process.poll() is None:
                process.terminate()
                try: process.wait(timeout=3)
                except subprocess.TimeoutExpired: process.kill();process.wait()
    result=json.loads((out/'detection.json').read_text())
    result['detector_sha256']=sha256_file(executable)
    return result


def inspect_scene(request,directory,controls):
    import cv2
    from rclpy.serialization import deserialize_message,serialize_message
    from rosidl_runtime_py.utilities import get_message
    verify_hashes(request['file_hashes'])
    c=request['course'];config=request['configuration'];sel=request['selection']
    lidar=request['lidar_stream']; camera=request.get('image_stream')
    uri=Path(request['bag_uri']);rd,types=reader(uri,[lidar['name']]+([camera['name']] if camera else []))
    if types[lidar['name']]!=lidar['msg_type'] or (camera and types[camera['name']]!=camera['msg_type']):
        raise ValueError('Bag 话题类型发生变化')
    # Read selected timestamps only; never accumulate an entire moving-board recording.
    start=request['first_timestamp_ns']+round(sel['start_sec']*1e9)
    max_end=start+round(c['max_scene_sec']*1e9)
    end=request['first_timestamp_ns']+round(sel['end_sec']*1e9) if sel.get('end_sec') is not None else max_end
    if end>max_end: raise ValueError('单场景时间段超过课程上限')
    if sel.get('end_sec') is None:
        # Determine the actual selected end for balanced point-cloud stability halves.
        scan,_=reader(uri,[lidar['name']]);last=None
        while scan.has_next():
            controls.check();_,_,stamp=scan.read_next()
            if start<=stamp<=end: last=stamp
            if stamp>end and sel.get('end_sec') is None:
                raise ValueError('数据超过 30 秒，请先指定一个静止时间段')
        del scan
        if last is None: raise ValueError('所选时间段没有雷达数据')
        end=last
    if end-start<c['min_capture_sec']*1e9: raise ValueError('场景时间段不足两秒')
    midpoint=(start+end)//2
    bag=directory/'scene_bag';left=directory/'first_half';right=directory/'last_half'
    topic={'/exp05/points':'sensor_msgs/msg/PointCloud2'}
    output=writer(bag,topic);first_writer=writer(left,topic);last_writer=writer(right,topic)
    hashes=[]; temporal_hashes=[set(),set()]; count=0; image=directory/'source.png'; best=None;last_image=-1;poses=[]; pair_times=[]; display=[]
    if request.get('image_file'):
        path=Path(request['dataset_path'])/request['image_file']['name']
        original=cv2.imread(str(path))
        if original is None or [original.shape[1],original.shape[0]]!=c['resolution']: raise ValueError('配图分辨率与课程内参不一致')
        if not cv2.imwrite(str(image),original): raise ValueError('无法保存配图')
    try:
        while rd.has_next():
            controls.check();name,raw,stamp=rd.read_next()
            if stamp<start or stamp>end: continue
            if shutil.disk_usage(directory).free<c['min_free_bytes']: raise ValueError('场景处理磁盘空间不足')
            if name==lidar['name']:
                message=deserialize_message(raw,get_message(lidar['msg_type']))
                normalized,digest,n=cloud_message(message,lidar['msg_type']);count+=n
                values=np.ndarray((n,3),dtype='<f4',buffer=bytes(normalized.data),strides=(normalized.point_step,4))
                display.append(values[::max(1,math.ceil(n/5000))].copy())
                if count>c['max_scene_points']: raise ValueError('场景点数超过上限，请缩短静止时间段')
                data=serialize_message(normalized)
                if digest not in hashes:
                    hashes.append(digest)
                    output.write('/exp05/points',data,stamp)
                # Deduplicate within each time half independently. A repeated
                # static cloud still belongs to its own temporal observation;
                # global deduplication must not erase the entire second half.
                half=0 if stamp<=midpoint else 1
                if digest not in temporal_hashes[half]:
                    temporal_hashes[half].add(digest)
                    (first_writer if half==0 else last_writer).write('/exp05/points',data,stamp)
                pair_times.append(stamp)
            elif camera and stamp-last_image>=round(1e9/c['camera_capture_hz']):
                original=decode_image(deserialize_message(raw,get_message(camera['msg_type'])),camera['msg_type'])
                if [original.shape[1],original.shape[0]]!=c['resolution']: raise ValueError('图像分辨率与课程内参不一致')
                last_image=stamp; pose=camera_pose(original,config)
                if pose:
                    poses.append(pose)
                    quality=(-pose['marker_count'],abs(stamp-midpoint))
                    if best is None or quality<best[0]:
                        best=(quality,stamp)
                        if not cv2.imwrite(str(image),original): raise ValueError('无法保存原始图像')
                controls.stage('检测图像与整理场景',processed=len(hashes))
    finally:
        output=None;first_writer=None;last_writer=None;gc.collect()
    if not hashes or not image.is_file(): raise ValueError('时间段内缺少雷达或有效图像')
    if camera and len(poses)<3: raise ValueError('缺少足够图像以检查板位稳定性')
    image_motion={'translation_m':0.,'angle_deg':0.}
    for p in poses:
        delta=pose_difference(poses[0],p)
        image_motion={k:max(image_motion[k],delta[k]) for k in delta}
    if camera and (image_motion['translation_m']>c['max_motion_translation_m'] or image_motion['angle_deg']>c['max_motion_angle_deg']):
        raise ValueError('采集期间标定板发生移动，请保持板与传感器静止后重采')
    controls.stage('检测四圆心和图像标签')
    d=detect(bag,image,config,sel,directory/'detected',controls)
    valid_detection(d,c)
    # Compare independently detected temporal halves, including legacy bag + still image inputs.
    lidar_stability={'status':'UNKNOWN','reason':'旧配图没有图像序列，点云半段证据不足'}
    try:
        if not all(temporal_hashes):
            raise DetectionError('TARGET_NOT_FOUND','某个时间半段没有有效点云')
        h1=detect(left,image,config,sel,directory/'stability_first',controls)
        h2=detect(right,image,config,sel,directory/'stability_last',controls)
        valid_detection(h1,c);valid_detection(h2,c)
        a=np.asarray(h1['lidar_centers_m']);b=np.asarray(h2['lidar_centers_m'])
        delta_t=float(np.linalg.norm(a.mean(0)-b.mean(0)))
        rotation=solve(a,b)[:3,:3]
        angle=math.degrees(math.acos(float(np.clip((np.trace(rotation)-1)/2,-1,1))))
        if delta_t>c['max_motion_translation_m'] or angle>c['max_motion_angle_deg']:
            raise ValueError(f'点云板位不稳定：平移 {delta_t:.3f} m，转角 {angle:.2f}°；请保持静止后重采')
        lidar_stability={'status':'VERIFIED','translation_m':delta_t,'angle_deg':angle}
    except DetectionError as exc:
        if exc.code!='TARGET_NOT_FOUND': raise
        # Full-scene detection remains mandatory. Sparse temporal halves cannot
        # establish motion; they are UNKNOWN, never silently marked stable.
        lidar_stability={'status':'UNKNOWN','reason':'点云半段不足四圆心，无法核验点云时序稳定性'}
    artifacts={'detection':str((directory/'detected/detection.png').resolve()),'points':str((directory/'detected/points.bin').resolve()),'image':str(image.resolve()),'bag':str(next(bag.glob('*.db3')).resolve()),'metadata':str((bag/'metadata.yaml').resolve())}
    visible=np.concatenate(display)
    visible[::max(1,math.ceil(len(visible)/150000))].astype('<f4').tofile(directory/'raw_points.bin')
    artifacts['raw_points']=str((directory/'raw_points.bin').resolve())
    return {'detection':d,'geometry':geometry(d['lidar_centers_m'],c['board']),'normalized_bag':str(bag.resolve()),'image_path':str(image.resolve()),'image_sha256':pixel_hash(cv2.imread(str(image))),
            'cloud_hashes':hashes,'selection':sel,'source':{'pairing':'现场单张未校正原图 + 同板位点云' if request.get('snapshot') else 'bag 时间段自动配图' if camera else '手工配对，仅空间几何验收','image_timestamp_ns':best[1] if best else (request.get('snapshot') or {}).get('image_timestamp_ns'),'start_ns':start,'end_ns':end,'lidar_message_count':len(pair_times),'unique_cloud_count':len(hashes),'point_count':count,'snapshot':request.get('snapshot')},
            'stability':{'lidar':lidar_stability,'image':{'status':'VERIFIED',**image_motion} if camera else {'status':'UNKNOWN','reason':'单张原图不评价图像时序稳定性' if request.get('snapshot') else '外部配图无时间序列；仅进行空间几何验收'}},
            'artifacts':artifacts,'file_hashes':{**request['file_hashes'],**artifact_hashes(directory)}}


def render_outputs(directory,role,detected,image_path,transform,config,points_path=None):
    import cv2
    raw=cv2.imread(str(image_path)); img=raw.copy()
    points=np.fromfile(points_path or directory/role/'points.bin',dtype='<f4').reshape(-1,3).astype(float)
    camera=points@transform[:3,:3].T+transform[:3,3]
    camera=camera[np.isfinite(camera).all(1)&(camera[:,2]>.05)]
    k=config['rig']['intrinsics'];K=np.array([[k['fx'],0,k['cx']],[0,k['fy'],k['cy']],[0,0,1]],dtype=float)
    D=np.array([k[n] for n in ('k1','k2','p1','p2')]+[0.])
    pixels=cv2.projectPoints(camera,np.zeros(3),np.zeros(3),K,D)[0].reshape(-1,2) if len(camera) else np.empty((0,2))
    good=np.isfinite(pixels).all(1)&(pixels[:,0]>=0)&(pixels[:,0]<img.shape[1]-1)&(pixels[:,1]>=0)&(pixels[:,1]<img.shape[0]-1)
    camera=camera[good];pixels=pixels[good].astype(int)
    depth=np.clip(camera[:,2]/max(float(np.max(camera[:,2])) if len(camera) else 1,1)*255,0,255).astype(np.uint8)
    colors=cv2.applyColorMap(depth,cv2.COLORMAP_TURBO).reshape(-1,3) if len(camera) else np.empty((0,3),np.uint8)
    for (x,y),color in zip(pixels,colors): cv2.circle(img,(int(x),int(y)),1,tuple(int(v) for v in color),-1)
    paths={}
    for suffix,frame in [('overlay',img),('detection',cv2.imread(str(directory/role/'detection.png')))]:
        scale=min(1,1000/frame.shape[1]); frame=cv2.resize(frame,(int(frame.shape[1]*scale),int(frame.shape[0]*scale)))
        path=directory/f'{role}_{suffix}.jpg'
        if not cv2.imwrite(str(path),frame): raise ValueError('无法保存结果图')
        paths[role+'_'+suffix]=str(path.resolve())
    return paths


def calibrate(request,directory,controls):
    import yaml
    scenes={s['role']:s for s in request['scenes']}
    single=request['course'].get('workflow')=='single_snapshot'
    roles=('train',) if single else ('train','validation')
    if set(scenes)!=set(roles): raise ValueError('Scene roles do not match the frozen workflow')
    for s in scenes.values(): verify_hashes(s['file_hashes'])
    if not single and (scenes['train']['image_sha256']==scenes['validation']['image_sha256'] or set(scenes['train']['cloud_hashes'])&set(scenes['validation']['cloud_hashes'])):
        raise ValueError('Training/validation source overlap')
    cfg=request['configuration'];c=request['course'];detections={};all_hashes={}
    if single:
        verify_hashes(cfg['intrinsic_source']['file_hashes'])
        all_hashes.update(cfg['intrinsic_source']['file_hashes'])
    for role in roles:
        s=scenes[role];all_hashes.update(s['file_hashes'])
        controls.stage('重新检测'+('求解' if role=='train' else '独立验证')+'场景')
        detections[role]=detect(Path(s['normalized_bag']),Path(s['image_path']),cfg,s['selection'],directory/role,controls,fit=role=='train')
        valid_detection(detections[role],c)
    a=detections['train'];b=detections.get('validation')
    t=rigid(a['T_camera_optical_lidar'])
    before=t.tobytes();intrinsics=json.dumps(cfg['rig']['intrinsics'],sort_keys=True)
    train=residuals(t,a['lidar_centers_m'],a['camera_centers_m'])
    validation=residuals(t,b['lidar_centers_m'],b['camera_centers_m']) if b else None
    if t.tobytes()!=before or json.dumps(cfg['rig']['intrinsics'],sort_keys=True)!=intrinsics:
        raise ValueError('Fixed parameters changed during validation')
    parameters={'T_camera_optical_lidar':t.tolist(),'Rcl':t[:3,:3].tolist(),'Pcl':t[:3,3].tolist(),'intrinsics':cfg['rig']['intrinsics'],'model':cfg['model'],'resolution':cfg['resolution'],'from_frame':cfg['rig']['lidar_frame'],'to_frame':cfg['rig']['camera_frame'],'translation_unit':'m'}
    write_json(directory/'parameters.json',parameters)
    artifacts={'parameters':str((directory/'parameters.json').resolve())}
    # ROS child pose is the inverse of the source-to-target coordinate transform.
    inverse=np.linalg.inv(t)
    exports={'T_camera_optical_lidar':t.tolist(),'T_lidar_camera_optical':inverse.tolist(),'camera_frame':cfg['rig']['camera_frame'],'lidar_frame':cfg['rig']['lidar_frame'],'translation_unit':'m'}
    (directory/'extrinsics.yaml').write_text(yaml.safe_dump(exports,sort_keys=False))
    artifacts['ros_yaml']=str((directory/'extrinsics.yaml').resolve())
    optical_from_flu=np.array([[0,-1,0],[0,0,-1],[1,0,0]],float)
    flu=np.eye(4);flu[:3,:3]=optical_from_flu.T@t[:3,:3];flu[:3,3]=optical_from_flu.T@t[:3,3]
    (directory/'autoware.yaml').write_text(yaml.safe_dump(autoware_extrinsic(t,cfg['rig']['lidar_frame'],cfg['rig']['camera_frame'].removesuffix('_optical')+'_flu'),sort_keys=False))
    artifacts['autoware']=str((directory/'autoware.yaml').resolve())
    (directory/'fast_livo2.yaml').write_text(yaml.safe_dump({'cam_model':'Pinhole','cam_width':c['resolution'][0],'cam_height':c['resolution'][1],**{'cam_'+k:v for k,v in cfg['rig']['intrinsics'].items() if k in ('fx','fy','cx','cy')},'Rcl':t[:3,:3].ravel().tolist(),'Pcl':t[:3,3].tolist(),**{'cam_d'+str(i):cfg['rig']['intrinsics'][k] for i,k in enumerate(('k1','k2','p1','p2'))}}))
    artifacts['fast_livo2']=str((directory/'fast_livo2.yaml').resolve())
    for role,s in scenes.items(): artifacts.update(render_outputs(directory,role,detections[role],s['image_path'],t,cfg,s.get('artifacts',{}).get('raw_points')))
    result={'integrity_valid':True,'evaluation_scope':'single_scene_fit' if single else 'independent_validation',
            'parameters':parameters,'detections':detections,'residuals':{'train':train},'geometry':{r:geometry(d['lidar_centers_m'],c['board']) for r,d in detections.items()},
            'scene_ids':{r:s['id'] for r,s in scenes.items()},'fixed_parameter_sha256':hashlib.sha256(before+intrinsics.encode()).hexdigest(),
            'metrics':{'training_rms_mm':train['rms_mm'],'training_max_mm':train['max_mm'],'integrity_valid':True},'artifacts':artifacts}
    if validation:
        result['residuals']['validation']=validation
        result['pose_difference']=pose_difference(a,b)
        result['metrics'].update(validation_rms_mm=validation['rms_mm'],validation_max_mm=validation['max_mm'])
    if single:
        result['intrinsic_source']={k:v for k,v in cfg['intrinsic_source'].items() if k!='file_hashes'}
    write_json(directory/'verification.json',result)
    artifacts['verification']=str((directory/'verification.json').resolve())
    result['file_hashes']={**all_hashes,**artifact_hashes(directory)}
    return result


def capture(request,directory,controls):
    if request['course'].get('workflow')=='single_snapshot':
        from .lidar_camera_snapshot import capture_snapshot
        return capture_snapshot(request,directory,controls)
    import cv2
    import rclpy
    from rclpy.serialization import serialize_message
    from rclpy.qos import qos_profile_sensor_data
    from rosidl_runtime_py.utilities import get_message
    c=request['course'];rig=request['configuration']['rig'];duration=request['duration_sec']
    if not c['min_capture_sec']<=duration<=c['max_capture_sec']: raise ValueError('采集时长超出课程限制')
    bag=Path(request['dataset_path']);w=writer(bag,{rig['camera_topic']:rig['camera_msg_type'],rig['lidar_topic']:rig['lidar_msg_type']})
    counts={'camera':0,'lidar':0}; last_seen={'camera':time.monotonic(),'lidar':time.monotonic()}; last_saved=0.;failure=[];stamps={'camera':[],'lidar':[]}
    rclpy.init(args=[]);node=rclpy.create_node('exp05_capture_'+directory.name[:12])
    def receive(message,kind):
        nonlocal last_saved
        try:
            now=time.monotonic();last_seen[kind]=now
            if kind=='camera':
                if now-last_saved<1/c['camera_capture_hz']:return
                image=decode_image(message,rig['camera_msg_type'])
                if [image.shape[1],image.shape[0]]!=c['resolution']: raise ValueError('相机实际分辨率不匹配课程内参')
                last_saved=now
                small=cv2.resize(image,(640,round(image.shape[0]*640/image.shape[1])))
                success,encoded=cv2.imencode('.jpg',small)
                if success:
                    path=directory/'preview.partial';path.write_bytes(encoded.tobytes());path.replace(directory/'preview.jpg')
            stamp=int(node.get_clock().now().nanoseconds)
            if hasattr(message,'header'):
                h=message.header.stamp
                stamps[kind].append(int(h.sec)*10**9+int(h.nanosec))
            w.write(rig[kind+'_topic'],serialize_message(message),stamp);counts[kind]+=1
            controls.stage('保持标定板静止，正在采集',frame_count=counts['camera'],lidar_count=counts['lidar'])
        except Exception as exc: failure.append(exc)
    subs=[node.create_subscription(get_message(rig[k+'_msg_type']),rig[k+'_topic'],lambda m,kind=k:receive(m,kind),qos_profile_sensor_data) for k in ('camera','lidar')]
    start=time.monotonic()
    try:
        while time.monotonic()-start<duration and not controls.stop():
            controls.check()
            if failure: raise failure[0]
            if shutil.disk_usage(directory).free<c['min_free_bytes']: raise ValueError('磁盘剩余空间不足，录制已停止')
            for kind,last in last_seen.items():
                if time.monotonic()-last>c['capture_no_data_timeout_sec']: raise ValueError(kind+' 消息中断或没有数据，请检查传感器')
            rclpy.spin_once(node,timeout_sec=.05)
    finally:
        node.destroy_node();rclpy.shutdown();w=None;gc.collect()
    if failure: raise failure[0]
    if counts['camera']<3 or counts['lidar']<3: raise ValueError('空录制或传感器数据不足')
    for values in stamps.values():
        if any(b<a for a,b in zip(values,values[1:])): raise ValueError('传感器时间戳发生倒退')
    for _ in range(30):
        if (bag/'metadata.yaml').exists(): break
        controls.check();time.sleep(.1)
    if not (bag/'metadata.yaml').exists(): raise ValueError('录制结束但 metadata 未落盘')
    result=import_dataset({'dataset_path':str(bag),'file_hashes':file_hashes(bag),'captured':True},directory,controls)
    result.update({'frame_count':counts['camera'],'lidar_count':counts['lidar'],'duration_sec':time.monotonic()-start,'sensor_timestamps':{k:{'count':len(v),'first':v[0] if v else None,'last':v[-1] if v else None} for k,v in stamps.items()}})
    return result


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--request',type=Path,required=True);parser.add_argument('--result',type=Path,required=True)
    args=parser.parse_args();directory=args.request.resolve().parent;controls=Controls(directory)
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:setattr(controls,'cancelled',True))
    try:
        request=json.loads(args.request.read_text())
        op={'LC_IMPORT':import_dataset,'LC_SCENE':inspect_scene,'LC_RUN':calibrate,'LC_CAPTURE':capture}[request['kind']]
        result=op(request,directory,controls);controls.check();write_json(args.result,{'ok':True,'result':result});return 0
    except Exception as exc:
        write_json(args.result,{'ok':False,'status':'CANCELLED' if isinstance(exc,Cancelled) else 'TIMED_OUT' if isinstance(exc,TimeoutError) else 'FAILED','error':str(exc)})
        return 1

if __name__=='__main__':raise SystemExit(main())
