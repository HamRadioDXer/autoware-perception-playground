"""Authenticated bounded EXP10 progress/frames; URLs contain opaque asset keys."""
import asyncio
import copy
import hashlib
import json
import time
from collections import OrderedDict
from pathlib import Path
from threading import Lock
from urllib.parse import quote
from fastapi import WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from .models import User
from .security import decode_access_token, validate_token_user
from .errors import DomainValidationError, NotFoundError
from .meteor_course import CAMERAS, checked_child, read_json
from .calibration_runtime import sha256_file
from .services.meteor import MeteorService, job_out, public_identity

MAX_FRAME_JSON = 2 * 1024**2
MAX_ASSET = 16 * 1024**2
PARTIAL_STATUSES = {'INTERRUPTED', 'FAILED', 'CANCELLED'}
_partial_cache = OrderedDict()
_partial_cache_lock = Lock()


def _validate_index(live, expected):
    if not isinstance(live.get('frames'), list) or any(not isinstance(r, dict) for r in live['frames']):
        raise DomainValidationError('FRAME_SEQUENCE_INVALID', '实时帧清单无效')
    actual = [r.get('id') for r in live.get('frames', [])]
    if actual != expected[:len(actual)] or len(actual) > len(expected) or live.get('completed_frames') != len(actual) or live.get('total_frames') != len(expected) or live.get('latest') != (live['frames'][-1] if actual else None):
        raise DomainValidationError('FRAME_SEQUENCE_INVALID', '实时帧顺序或数量无效')
    return live


def _read_record(settings, job, record, frame_id):
    root = settings.data_root / 'perception/jobs' / job.id
    try:
        relative = str(Path(record['path']).relative_to(root))
    except (KeyError, ValueError, TypeError) as exc:
        raise DomainValidationError('FRAME_PATH_INVALID', '帧材料路径无效') from exc
    path = checked_child(root, relative)
    data = read_json(path, MAX_FRAME_JSON)
    if sha256_file(path) != record.get('sha256') or str(data.get('frame_id')) != frame_id:
        raise DomainValidationError('FRAME_CHANGED', '帧材料身份或哈希变化')
    return data


def _recover_partial_index(settings, job, expected, path):
    """Recover display-only evidence after interruption; never repair scored runs."""
    try:
        info = path.stat()
        signature = (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    except OSError:
        signature = None
    # Terminal materials are host-owned and no longer being published. Cache the
    # expensive asset verification briefly; frame/asset reads still recheck hashes.
    identity = tuple(job.payload_json.get(k) for k in ('model_digest', 'dataset_digest', 'runtime_sha256'))
    key = (str(path), job.status, tuple(expected), identity, signature, int(time.monotonic() // 30))
    with _partial_cache_lock:
        cached = _partial_cache.get(key)
        if cached is not None:
            _partial_cache.move_to_end(key)
            return copy.deepcopy(cached)
    live, malformed = None, False
    try:
        live = read_json(path, MAX_FRAME_JSON)
        _validate_index(live, expected)
    except (DomainValidationError, OSError):
        malformed = True
    records = live.get('frames', []) if isinstance(live, dict) else []
    if not isinstance(records, list):
        records = []
    native = settings.data_root / 'perception/jobs' / job.id / 'native'
    verified, asset_digests = [], {}
    for index, frame_id in enumerate(expected):
        try:
            if index < len(records):
                record = records[index]
                if not isinstance(record, dict) or record.get('id') != frame_id or record.get('index') != index:
                    break
                frame = _read_record(settings, job, record, frame_id)
            else:
                # The trusted publisher writes these canonical names. A torn
                # index may be rebuilt only from its host-only published copies.
                frame_path = None
                for width in (4, 6):
                    candidate = checked_child(native, f'frames/{index:0{width}d}/frame.json')
                    if candidate.is_file():
                        frame_path = candidate
                        break
                if frame_path is None:
                    break
                frame = read_json(frame_path, MAX_FRAME_JSON)
                record = {'id': frame_id, 'index': index, 'path': str(frame_path), 'sha256': sha256_file(frame_path)}
            if str(frame.get('frame_id')) != frame_id or frame.get('index') != index:
                break
            _, assets = asset_entries(settings, job, frame)
            declared = frame.get('asset_hashes')
            if not isinstance(declared, dict):
                break
            for asset in set(assets.values()):
                digest = declared.get(str(asset.relative_to(native)))
                if asset not in asset_digests:
                    asset_digests[asset] = sha256_file(asset)
                if not isinstance(digest, str) or digest != asset_digests[asset]:
                    raise DomainValidationError('FRAME_ASSET_CHANGED', '显示材料哈希发生变化')
            verified.append(record)
        except (DomainValidationError, OSError, ValueError, TypeError, KeyError):
            break
    unavailable = malformed or len(verified) != len(expected)
    result = {'version': 1, 'completed_frames': len(verified), 'total_frames': len(expected),
              'frames': verified, 'latest': verified[-1] if verified else None, 'scorable': False,
              'partial_unavailable': unavailable,
              'partial_message': (f'任务未成功完成，帧索引或部分显示材料未完整保存。仅提供已验证的连续 {len(verified)} / {len(expected)} 帧，不能计分。' if unavailable else '')}
    with _partial_cache_lock:
        _partial_cache[key] = copy.deepcopy(result)
        _partial_cache.move_to_end(key)
        while len(_partial_cache) > 32:
            _partial_cache.popitem(last=False)
    return result


def live_index(settings, job):
    expected = job.payload_json['dataset']['frame_ids']
    if job.kind == 'METEOR_MODEL_CHECK':
        expected = expected[:1]
    path = settings.data_root / 'perception/jobs' / job.id / 'live.json'
    if job.status in PARTIAL_STATUSES:
        return _recover_partial_index(settings, job, expected, path)
    if not path.is_file():
        if job.status == 'SUCCEEDED':
            raise DomainValidationError('FRAME_INDEX_MISSING', '成功任务的帧清单缺失，材料不可用')
        return {'completed_frames': 0, 'total_frames': len(expected), 'frames': [], 'latest': None, 'scorable': False}
    live = _validate_index(read_json(path, MAX_FRAME_JSON), expected)
    if job.status == 'SUCCEEDED' and live['completed_frames'] != len(expected):
        raise DomainValidationError('FRAME_SEQUENCE_INVALID', '成功任务的帧清单不完整，材料不可用')
    return live


def frame_record(settings, job, frame_id):
    live = live_index(settings, job)
    record = next((r for r in live['frames'] if r['id'] == frame_id), None)
    if not record:
        raise NotFoundError('该帧尚未完成')
    data = _read_record(settings, job, record, frame_id)
    return live, record, data


def asset_entries(settings, job, frame):
    """Asset references are supplied by the trusted runner, not by an HTTP path."""
    root = settings.data_root / 'perception/jobs' / job.id / 'native'
    result = {}
    assets = frame.get('assets', {})
    if not isinstance(assets, dict):
        raise DomainValidationError('FRAME_ASSET_INVALID', '帧显示材料无效')
    camera_assets = assets.get('cameras', {})
    required_views = {'rgb', 'overlay', 'depth', 'segmentation', 'overlay_2d', 'overlay_3d', 'overlay_path'}
    if not isinstance(camera_assets, dict) or set(camera_assets) != set(CAMERAS) or any(not isinstance(v, dict) or any(not isinstance(v.get(k), str) for k in required_views) for v in camera_assets.values()):
        raise DomainValidationError('FRAME_ASSET_INVALID', '帧缺少六路相机的完整显示材料')
    if any(not isinstance(assets.get(k), str) for k in ('bev', 'bev_semantic', 'bev_full_semantic', 'bev_risk', 'occupancy_preview', 'occupancy_binary')):
        raise DomainValidationError('FRAME_ASSET_INVALID', '帧缺少 BEV 或占据显示材料')

    def walk(value, location=()):
        if isinstance(value, dict):
            return {key: walk(child, (*location, key)) for key, child in value.items()}
        if isinstance(value, list):
            return [walk(child, (*location, str(index))) for index, child in enumerate(value)]
        if isinstance(value, str):
            path = checked_child(root, value)
            if path.suffix.lower() not in {'.jpg', '.jpeg', '.png', '.webp', '.bin'} or not path.is_file() or not 0 < path.stat().st_size <= MAX_ASSET:
                raise DomainValidationError('FRAME_ASSET_INVALID', '显示材料缺失、类型无效或过大')
            key = hashlib.sha256('/'.join(location).encode()).hexdigest()[:24]
            result[key] = path
            return key
        return value

    keys = walk(assets)
    return keys, result


def public_frame(settings, job, frame_id):
    live, record, frame = frame_record(settings, job, frame_id)
    keys, assets = asset_entries(settings, job, frame)
    base = f'/api/v1/sessions/{job.session_id}/meteor/jobs/{job.id}/frames/{quote(frame_id, safe="")}/assets/'

    def urls(value):
        if isinstance(value, dict):
            return {k: urls(v) for k, v in value.items()}
        if isinstance(value, list):
            return [urls(v) for v in value]
        return base + value if isinstance(value, str) and value in assets else value

    # Native result geometry (including ego_path) must retain its semantic keys.
    value = {k: copy.deepcopy(v) for k, v in frame.items() if k not in {'assets', 'asset_hashes', 'resources', 'output_dir', 'source_path'}}
    value['assets'] = urls(keys)
    value.update(frame_id=frame_id, index=record.get('index', frame.get('index')), job_id=job.id,
                 completed_frames=live['completed_frames'], total_frames=live['total_frames'], scorable=job.status == 'SUCCEEDED')
    return value


def snapshot(app, sid, jid, token):
    with app.state.session_factory() as db:
        user = db.get(User, int(token['sub']))
        validate_token_user(user, token)
        svc = MeteorService(app.state.settings)
        s = svc.session(db, sid, user)
        j = svc.job(db, s, jid)
        if not j.kind.startswith('METEOR_'):
            raise NotFoundError('任务不存在')
        return job_out(j), live_index(app.state.settings, j), j


def install_meteor_socket(app):
    @app.websocket('/ws/sessions/{session_id}/meteor/{job_id}')
    async def stream(socket: WebSocket, session_id: int, job_id: str):
        await socket.accept()
        try:
            # First message avoids secrets in URLs, cookies or proxy access logs.
            raw = await asyncio.wait_for(socket.receive_text(), 5)
            if len(raw) > 8192:
                raise ValueError('authentication too large')
            auth = json.loads(raw)
            if auth.get('type') != 'auth' or not isinstance(auth.get('token'), str):
                raise ValueError('authentication required')
            token = decode_access_token(auth['token'], app.state.settings)
            await asyncio.to_thread(snapshot, app, session_id, job_id, token)
        except Exception:
            await socket.close(code=4403, reason='无权访问该任务')
            return
        await socket.send_json({'type': 'ready'})
        pending = acknowledged = last_status = None
        sent_at = 0.
        try:
            while True:
                if time.time() >= token['exp']:
                    await socket.close(code=4401, reason='登录已过期')
                    return
                job, live, record = await asyncio.to_thread(snapshot, app, session_id, job_id, token)
                status_key = (job['status'], job['stage'], job['progress'], live['completed_frames'])
                if status_key != last_status:
                    await asyncio.wait_for(socket.send_json(jsonable_encoder({'type': 'status', 'job': job,
                        'completed_frames': live['completed_frames'], 'total_frames': live['total_frames'],
                        'partial_unavailable': live.get('partial_unavailable', False),
                        'partial_message': live.get('partial_message', ''), 'scorable': job['status'] == 'SUCCEEDED'})), 10)
                    last_status = status_key
                latest = live.get('latest')
                if pending is None and latest and latest['id'] != acknowledged:
                    frame = await asyncio.to_thread(public_frame, app.state.settings, record, latest['id'])
                    await asyncio.wait_for(socket.send_json({'type': 'frame', 'frame_id': latest['id'], 'frame': frame}), 10)
                    pending, sent_at = latest['id'], time.monotonic()
                if pending is not None and time.monotonic() - sent_at > 15:
                    await socket.close(code=1013, reason='显示端未确认帧，请重连')
                    return
                if job['status'] not in ('QUEUED', 'RUNNING') and pending is None:
                    await socket.send_json(jsonable_encoder({'type': 'finished', 'job': job}))
                    await socket.close(code=1000)
                    return
                try:
                    text = await asyncio.wait_for(socket.receive_text(), .25)
                    if len(text) > 1024:
                        await socket.close(code=1009)
                        return
                    message = json.loads(text)
                    if message.get('type') == 'ack' and message.get('frame_id') == pending:
                        acknowledged, pending = pending, None
                    elif message.get('type') == 'ping':
                        await socket.send_json({'type': 'heartbeat'})
                except asyncio.TimeoutError:
                    pass
        except WebSocketDisconnect:
            return
        except Exception:
            try:
                await socket.close(code=4403, reason='登录或材料已失效，请重新连接')
            except RuntimeError:
                pass
