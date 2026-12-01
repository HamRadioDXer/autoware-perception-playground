"""One unrectified photograph plus a timed ROS point-cloud recording.

Image messages are never written to the bag. The photograph is preserved at
its original size (JPEG payload verbatim, raw Image losslessly encoded as PNG).
"""
from __future__ import annotations
import gc
import time
import shutil
import re
import numpy as np
from pathlib import Path

from .calibration_runtime import decode_image, file_hashes, write_json, sha256_file


def save_raw_photo(message, msg_type, directory, resolution):
    import cv2
    image = decode_image(message, msg_type)
    if [image.shape[1], image.shape[0]] != resolution:
        raise ValueError('原图分辨率与当前采集配置不一致')
    if msg_type == 'sensor_msgs/msg/CompressedImage':
        payload = bytes(message.data)
        if payload.startswith(b'\xff\xd8') and payload.endswith(b'\xff\xd9'):
            extension = '.jpg'
        elif payload.startswith(b'\x89PNG\r\n\x1a\n'):
            extension = '.png'
        else:
            raise ValueError('只支持原始 JPEG / PNG 压缩图像')
        path = directory / ('raw_image' + extension)
        path.write_bytes(payload)
        encoding = 'original_compressed_payload'
    else:
        path = directory / 'raw_image.png'
        if not cv2.imwrite(str(path), image):
            raise ValueError('无法保存原分辨率图像')
        encoding = 'lossless_png_from_raw_image'
    return path, image, encoding


def capture_snapshot(request, directory, controls):
    import cv2
    import rclpy
    from rclpy.serialization import serialize_message
    from rclpy.qos import qos_profile_sensor_data
    from rosidl_runtime_py.utilities import get_message
    from .lidar_camera_runtime import writer, import_dataset, cloud_message

    course, rig = request['course'], request['configuration']['rig']
    duration = float(request['duration_sec'])
    if not course['min_capture_sec'] <= duration <= course['max_capture_sec']:
        raise ValueError('点云采集时长超出课程范围')
    if 'rect' in rig['camera_topic'].lower():
        raise ValueError('现场标定必须使用未校正原图话题')
    bag = Path(request['dataset_path'])
    output = writer(bag, {rig['lidar_topic']: rig['lidar_msg_type']})
    rclpy.init(args=[])
    node = rclpy.create_node('exp05_snapshot_' + re.sub(r'[^A-Za-z0-9_]', '_', directory.name[:12]))
    started, last_cloud, photo, error = None, None, None, None
    count, cloud_stamps, display = 0, [], []
    subscriptions = {}
    def receive_cloud(message):
        nonlocal started, last_cloud, count, error
        try:
            now = time.monotonic()
            if started is not None and now - started >= duration: return
            # Validate structure, but preserve original point-cloud messages.
            normalized, _, n = cloud_message(message, rig['lidar_msg_type'])
            points=np.ndarray((n,3),dtype='<f4',buffer=bytes(normalized.data),strides=(normalized.point_step,4))
            display.append(points[::max(1,int(np.ceil(n/3000)))].copy())
            started = now if started is None else started
            stamp = int(node.get_clock().now().nanoseconds)
            output.write(rig['lidar_topic'], serialize_message(message), stamp)
            last_cloud = now
            count += 1
            cloud_stamps.append(stamp)
        except Exception as exc:
            error = exc
    def receive_image(message):
        nonlocal photo, error
        if photo is not None or started is None or time.monotonic() - started >= duration: return
        try:
            path, image, encoding = save_raw_photo(message, rig['camera_msg_type'], bag, course['resolution'])
            stamp = message.header.stamp
            photo = dict(camera_id=rig['camera_id'], name=path.name, width=image.shape[1], height=image.shape[0],
                         image_count=1, image_topic=rig['camera_topic'], unrectified=True, encoding=encoding,
                         image_timestamp_ns=int(stamp.sec)*10**9 + int(stamp.nanosec),
                         received_ros_ns=int(node.get_clock().now().nanoseconds), frame_id=message.header.frame_id,
                         sha256=sha256_file(path), timing_basis='ROS header and host receipt; no hardware sync claim')
            small = cv2.resize(image, (960, round(image.shape[0]*960/image.shape[1])))
            cv2.imwrite(str(directory/'preview.jpg'), small)
        except Exception as exc:
            error = exc
    prepared = time.monotonic()
    last_stage = 0.
    try:
        subscriptions['lidar'] = node.create_subscription(get_message(rig['lidar_msg_type']),rig['lidar_topic'],receive_cloud,qos_profile_sensor_data)
        subscriptions['camera'] = node.create_subscription(get_message(rig['camera_msg_type']),rig['camera_topic'],receive_image,qos_profile_sensor_data)
        controls.stage('等待原图与点云；保持标定板静止',frame_count=0,lidar_count=0)
        while True:
            controls.check()
            if error: raise error
            now = time.monotonic()
            # After the one photograph, release our camera subscription. Other
            # viewers remain connected; no image queue or video is retained.
            if photo and 'camera' in subscriptions:
                node.destroy_subscription(subscriptions.pop('camera'))
            if started is not None and now-started >= duration: break
            if controls.stop(): break
            if started is None and now-prepared > 10:
                raise ValueError('没有收到雷达点云，请先启动本机雷达驱动')
            if last_cloud is not None and now-last_cloud > course['capture_no_data_timeout_sec']:
                raise ValueError('点云采集期间断流')
            if shutil.disk_usage(directory).free < course['min_free_bytes']:
                raise ValueError('磁盘剩余空间不足')
            rclpy.spin_once(node, timeout_sec=.05)
            if now-last_stage >= .4:
                controls.stage('已保存 1 张原图，正在采集点云' if photo else '正在采集点云，等待相机原图',
                               frame_count=int(photo is not None),lidar_count=count)
                last_stage=now
    finally:
        node.destroy_node()
        rclpy.shutdown()
        output=None
        gc.collect()
    if error: raise error
    if not photo: raise ValueError('没有收到相机原图；未生成可用于标定的数据，请检查所选相机')
    if count<3 or (cloud_stamps[-1]-cloud_stamps[0])/1e9 < course['min_capture_sec']*.9:
        raise ValueError('点云时长不足，请重新采集至少两秒')
    photo.update(lidar_topic=rig['lidar_topic'],lidar_message_count=count,
                 cloud_start_ns=cloud_stamps[0],cloud_end_ns=cloud_stamps[-1])
    write_json(bag/'snapshot.json',photo)
    points=np.concatenate(display)
    points[::max(1,int(np.ceil(len(points)/150000)))].astype('<f4').tofile(bag/'preview_points.bin')
    result=import_dataset({'dataset_path':str(bag),'file_hashes':file_hashes(bag),'captured':True},directory,controls)
    result.update(snapshot=photo,frame_count=1,lidar_count=count,duration_sec=(cloud_stamps[-1]-cloud_stamps[0])/1e9)
    result['summary'].update(source='现场拍摄 · 1 张未校正原图 + 点云',snapshot=photo)
    result['artifacts']={'raw_image':str((bag/photo['name']).resolve()),'image':str((bag/photo['name']).resolve()),
                         'points':str((bag/'preview_points.bin').resolve()),'snapshot':str((bag/'snapshot.json').resolve()),
                         'bag':str(next(bag.glob('*.db3')).resolve()),'metadata':str((bag/'metadata.yaml').resolve())}
    return result
