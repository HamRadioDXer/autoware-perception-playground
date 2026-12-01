"""Versioned, deployment-owned capture catalogue. Client IDs never become paths/topics."""
from __future__ import annotations

import hashlib
import json
import time
from ..config import canonical_json, load_yaml
from ..errors import ConflictError, DomainValidationError
from .device import DeviceBridge


def catalogue(settings):
    vehicle = load_yaml(settings.config_file('vehicle.yaml'))
    topics = load_yaml(settings.config_file('topics.yaml')).get('sensors', {})
    sources = []
    if settings.camera_check_provider == 'native_hub':
        cameras = load_yaml(settings.config_file('camera_checks.yaml')).get('channels', [])
        for camera in cameras:
            index = int(camera['id'][5:])
            sources.append(dict(id=camera['id'], sensor_id=camera['id'], name=camera['name'],
                group='camera', topic=f'/camera{index}/image_raw/compressed',
                msg_type='sensor_msgs/msg/CompressedImage', resource='camera',
                width=1920, height=1080, target_hz=30.0, minimum_hz=29.7,
                jpeg_quality=95, max_gap_ms=100.0, reserved=bool(camera.get('reserved')),
                metadata_topic=f'/teaching/camera_recording/video{index}/frames'))
    for sensor in vehicle.get('sensors', []):
        if sensor['type'] == 'camera' and settings.camera_check_provider == 'native_hub':
            continue
        cfg = topics.get(sensor['id'], {})
        if not cfg.get('topic'):
            continue
        sources.append(dict(id=sensor['id'], sensor_id=sensor['id'], name=sensor['name'],
            group='camera' if sensor['type']=='camera' else 'sensor', topic=cfg['topic'],
            msg_type=cfg['msg_type'], target_hz=cfg.get('min_hz',0),
            minimum_hz=float(cfg.get('min_hz',0))*0.8,
            resource={'camera':'camera','lidar':'lidar','imu':'navigation','gnss':'navigation','can':'can'}[sensor['type']]))
    for name in ('/tf','/tf_static'):
        sources.append(dict(id=name[1:],name=name,group='transform',topic=name,
            msg_type='tf2_msgs/msg/TFMessage',target_hz=None,minimum_hz=0,resource=None))
    value = dict(schema_version=2, sources=sources, warmup_sec=2, preparation_timeout_sec=10,
        disk_reserve_bytes=5*1024**3, disk_multiplier=1.5, queue_limit_bytes=1024*1024**2,
        allowed_duration_sec=[10,15,20,30], validator_version='exp01-selected-capture-v1')
    return {**value, 'version':hashlib.sha256(canonical_json(value).encode()).hexdigest()}


def options(settings):
    catalog = catalogue(settings)
    snapshot = DeviceBridge(settings).read_snapshot(sample_cameras=False)
    by_id = {s['sensor_id']:s for s in snapshot['sensors']}
    publishers={}
    try:
        discovery=json.loads((settings.bag_job_root/'sources-v2.json').read_text())
        if 0<=time.time_ns()-discovery['updated_ns']<5_000_000_000:publishers=discovery['publishers']
    except (OSError,ValueError,KeyError,TypeError):pass
    rows = []
    for entry in catalog['sources']:
        sensor = by_id.get(entry['sensor_id']) if 'sensor_id' in entry else None
        available = publishers.get(entry['topic'],0)>0 if entry['group']=='transform' else bool(sensor and sensor.get('online') is True)
        rows.append({**entry,'available':available,'observed_hz':sensor.get('hz') if sensor else None,
            'reason':None if available else ('预留，尚未收到有效数据' if entry.get('reserved') else '设备未就绪或未收到有效数据')})
    return {'version':catalog['version'], 'sources':rows,'allowed_duration_sec':catalog['allowed_duration_sec']}


def freeze_selection(settings, ids, version):
    if not ids or len(ids)!=len(set(ids)):
        raise DomainValidationError('INVALID_CAPTURE_SELECTION','请选择至少一路传感器，且不能重复选择')
    catalog = catalogue(settings)
    if version != catalog['version']:
        raise ConflictError('CAPTURE_OPTIONS_CHANGED','采集配置已更新，请重新载入话题列表')
    entries = {x['id']:x for x in catalog['sources']}
    if any(x not in entries for x in ids):
        raise DomainValidationError('UNKNOWN_CAPTURE_SOURCE','选择中包含未允许的数据源')
    selected = [entries[x] for x in ids]
    if all(x['group']=='transform' for x in selected):
        raise DomainValidationError('SENSOR_REQUIRED','不能只录制坐标变换，请选择至少一路传感器')
    ready = {x['id']:x for x in options(settings)['sources']}
    unavailable = [ready[x]['name'] for x in ids if not ready[x]['available']]
    if unavailable:
        raise ConflictError('CAPTURE_SOURCE_UNAVAILABLE','选中的数据源尚未就绪：'+'、'.join(unavailable))
    return {**catalog,'sources':selected,'selected_topic_ids':ids}
