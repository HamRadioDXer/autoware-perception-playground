"""Backend acquisition evidence for EXP01; independent of browser/encoder status.

Only administrator-selected native deployments use this adapter. It reads the
teaching Hub's atomic metrics and Linux device identity, never client metrics.
"""
from __future__ import annotations

import math
import time
from pathlib import Path

from .config import Settings, load_yaml


def profile(settings: Settings) -> dict:
    cfg = load_yaml(settings.camera_check_config)
    if [c.get('id') for c in cfg.get('channels', [])] != ['video0', 'video1', 'video2', 'video3', 'video4', 'video5']:
        raise ValueError('相机检查配置必须明确列出 video0–5')
    for key in ('width', 'height', 'min_hz', 'max_hz', 'stale_ms', 'sample_seconds'):
        value = cfg.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError('相机检查阈值配置无效')
    if not 1.1 <= cfg['sample_seconds'] <= 5 or cfg['max_hz'] < cfg['min_hz']:
        raise ValueError('相机检查窗口或帧率配置无效')
    if any(not c.get('device_name') for c in cfg['channels']):
        raise ValueError('相机检查缺少设备身份')
    return cfg


def descriptors(settings: Settings) -> list[dict]:
    try:
        cfg = profile(settings)
    except (ValueError, TypeError, KeyError, OSError):
        cfg = {'channels': [{'id': f'video{i}', 'name': f'相机 {i}'} for i in range(6)]}
    return [dict(sensor_id=c['id'], name=c.get('name', c['id']), sensor_type='camera', required=c.get('required', True), reserved=c.get('reserved', False),
                 source_kind='native_hub', topic=None, interface='GMSL / V4L2',
                 expected_min_hz=cfg.get('min_hz'), expected_max_hz=cfg.get('max_hz')) for c in cfg['channels']]


def device_name(channel: str) -> str:
    return Path(f'/sys/class/video4linux/{channel}/name').read_text().strip()


def _read(settings: Settings, channel: dict, cfg: dict) -> dict:
    # Lazy import avoids the FastAPI router / DeviceBridge import cycle.
    from .camera_preview import read_json, process_matches
    row = next(d for d in descriptors(settings) if d['sensor_id'] == channel['id'])
    row.update(online=None, quality='UNKNOWN', hz=None, latency_ms=None, time_offset_ms=None,
               detail='未获得有效的 Hub 采集证据', detail_json={'profile': cfg['version']})
    raw = read_json(settings.camera_preview_root / f"{channel['id']}.json")
    try:
        if raw.get('schema') != 2 or not process_matches(raw):
            raise ValueError('Hub 状态缺失、版本不兼容或进程身份已失效')
        if raw.get('test_source') is not False or raw.get('device') != f"/dev/{channel['id']}":
            raise ValueError('不是本通道的真实相机采集')
        if device_name(channel['id']) != channel['device_name']:
            raise ValueError('相机设备身份与部署配置不一致')
        now = time.monotonic_ns()
        ages = [(now - int(raw[k])) / 1e6 for k in ('updated_monotonic_ns', 'capture_monotonic_ns', 'valid_monotonic_ns', 'health_monotonic_ns')]
        hz = float(raw['capture_fps'])
        counts = [raw[k] for k in ('captured', 'valid_frames')]
        luma = float(raw['mean_luma'])
        if not math.isfinite(luma) or not 0 <= luma <= 255:
            raise ValueError('图像质量采样无效')
        if not math.isfinite(hz) or not 0 <= hz <= 240 or any(type(v) is not int or v <= 0 for v in counts):
            raise ValueError('Hub 帧率或有效帧计数无效')
        if raw['valid_frames'] > raw['captured']:
            raise ValueError('有效帧计数无效')
        if min(ages) < 0:
            raise ValueError('Hub 时间戳无效')
        preview_cfg = load_yaml(settings.camera_preview_config).get('preview', {})
        row.update(message_count=raw['captured'], width=raw.get('source_width'), height=raw.get('source_height'),
                   frame_age_ms=ages[1], hz=hz, detail_json={
                       'profile': cfg['version'], 'thresholds': {k: cfg[k] for k in ('width','height','min_hz','max_hz','stale_ms')},
                       'device_name': channel['device_name'], 'stream_identity': [raw['boot_id'], raw['pid'], raw['start_ticks']],
                       'updated_monotonic_ns': raw['updated_monotonic_ns'], 'valid_frames': raw['valid_frames'],
                       'health_flags': raw.get('health_flags'), 'mean_luma': raw.get('mean_luma'),
                       'encode_fps': raw.get('encode_fps'),
                       'preview_width': preview_cfg.get('width'), 'preview_height': preview_cfg.get('height'),
                       'timing_basis': '软件单调时钟帧龄，非曝光时间或端到端延迟'})
        if max(ages) > cfg['stale_ms']:
            row.update(online=False, quality='FAIL', hz=0, detail='采集、有效帧或图像检查已停滞超过阈值')
            return row
        row['online'] = True
        if (raw.get('source_width'), raw.get('source_height')) != (cfg['width'], cfg['height']):
            row.update(quality='FAIL', detail='实际采集分辨率与课程要求不符')
        elif type(raw.get('health_flags')) is not int or not raw['health_flags'] & 1:
            row.update(quality='UNKNOWN', detail='尚未完成真实图像有效性检查')
        else:
            warnings = []
            if not cfg['min_hz'] <= hz <= cfg['max_hz']:
                warnings.append('采集帧率超出课程范围')
            if raw['health_flags'] & 2:
                warnings.append('画面偏暗，请检查镜头遮挡与照明')
            if raw['health_flags'] & 4:
                warnings.append('画面过曝，请检查照明')
            row.update(quality='WARNING' if warnings else 'PASS', detail='；'.join(warnings) or '真实相机有效帧持续到达，分辨率、帧率与画面检查正常')
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        # Do not let a damaged status file convert into a successful check.
        row.update(online=None, quality='UNKNOWN', hz=None, detail='预留通道，尚未取得有效图像；安装并重启教学机后检查（当前不计入必需设备）' if channel.get('reserved') else 'Hub 采集证据缺失、无效或设备身份不匹配；请检查教学版采集服务')
    return row


def camera_rows(settings: Settings, *, sample: bool = False) -> list[dict]:
    try:
        cfg = profile(settings)
    except (ValueError, TypeError, KeyError, OSError):
        return [dict(d, online=None, quality='UNKNOWN', hz=None, detail='相机检查配置无效') for d in descriptors(settings)]
    first = [_read(settings, c, cfg) for c in cfg['channels']]
    if not sample:
        return first
    # One shared observation window for all four cameras, outside the event loop.
    time.sleep(cfg['sample_seconds'])
    second = [_read(settings, c, cfg) for c in cfg['channels']]
    for a, b in zip(first, second):
        ad, bd = a.get('detail_json', {}), b.get('detail_json', {})
        if a['online'] is not True or b['online'] is not True:
            if b['online'] is True:
                b.update(quality='UNKNOWN', detail='采样窗口内相机刚恢复，请重新检查')
            continue
        dt = (bd.get('updated_monotonic_ns', 0) - ad.get('updated_monotonic_ns', 0)) / 1e9
        dc = b.get('message_count', 0) - a.get('message_count', 0)
        dv = bd.get('valid_frames', 0) - ad.get('valid_frames', 0)
        b['detail_json']['observation'] = dict(seconds=dt, captured_delta=dc, valid_delta=dv, first=ad)
        if ad.get('stream_identity') != bd.get('stream_identity') or dt <= 0 or dc <= 0 or dv <= 0:
            b.update(quality='FAIL', detail='观察窗口内有效帧没有递增，或采集进程发生重启；请重新检查')
        else:
            b['hz'] = dc / dt
            if not cfg['min_hz'] <= b['hz'] <= cfg['max_hz'] and b['quality'] == 'PASS':
                b.update(quality='WARNING', detail='实测采集帧率超出课程范围')
    return second
