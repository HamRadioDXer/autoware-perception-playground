"""EXP01 display-only native preview. Deliberately does not write evidence or SensorStatus."""
from __future__ import annotations

import asyncio
import json
import math
import time
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .config import Settings
from .dependencies import get_app_settings, get_current_user, get_db
from .errors import ForbiddenError
from .models import User
from .security import decode_access_token, validate_token_user
from .services.common import assert_session_access, get_session_or_404

router = APIRouter(tags=['camera-preview'])


class CameraChannel(BaseModel):
    id: str
    name: str
    reserved: bool = False
    state: Literal['waiting_camera','live','stalled','offline','device_busy','capture_error','encode_error','no_frames','stopped'] = 'offline'
    message: str = '采集服务未启动'
    capture_fps: float = 0
    encode_fps: float = 0
    captured: int = 0
    encoded: int = 0
    capture_age_ms: float | None = None
    encode_age_ms: float | None = None
    input_hint: str | None = None
    viewers: int = 0
    source_width: int = 1920
    source_height: int = 1080
    width: int = 1280
    height: int = 720
    target_fps: int = 30
    stream_identity: str | None = None


class PreviewOverview(BaseModel):
    provider: Literal['ros_jpeg','hub_webrtc']
    cameras: list[CameraChannel] = Field(default_factory=list)
    gateway_online: bool = False
    timing_note: str = '帧龄来自管线与单调时钟；不代表曝光时间、硬件同步精度或端到端延迟。相机数据检查由后台独立核验，不以浏览器播放状态判分。'


class ClientMessage(BaseModel):
    model_config = ConfigDict(extra='forbid')
    type: Literal['auth','answer','ice','ping']
    token: str | None = Field(default=None, max_length=8192)
    sdp: str | None = Field(default=None, max_length=60000)
    candidate: str | None = Field(default=None, max_length=4096)
    sdpMLineIndex: int | None = Field(default=None, ge=0, le=7)


def read_json(path: Path) -> dict:
    try:
        if path.stat().st_size > 65536:
            return {}
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def configured_channels(settings: Settings) -> list[dict]:
    channels = read_json(settings.camera_preview_config).get('channels', [])
    if not isinstance(channels, list) or not channels or len(channels) > 6:
        return []
    ids = [c.get('id') for c in channels if isinstance(c, dict)]
    if len(ids) != len(channels) or len(set(ids)) != len(ids) or any(i not in [f'video{n}' for n in range(6)] for i in ids):
        return []
    return channels


def process_matches(data: dict) -> bool:
    try:
        stat = Path(f'/proc/{int(data["pid"])}/stat').read_text().rsplit(')',1)[1].split()
        return data['start_ticks'] == stat[19] and data['boot_id'] == Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return False


def camera_status(settings: Settings, index: int) -> CameraChannel:
    config = next((c for c in configured_channels(settings) if c['id'] == f'video{index}'), {})
    reserved = config.get('reserved') is True
    channel = CameraChannel(id=f'video{index}', name=f'相机 {index}', reserved=reserved)
    root = settings.camera_preview_root
    data = read_json(root/f'video{index}.json')
    try:
        now = time.monotonic_ns()
        # Reject stale boot/PID reuse, even if an old file survives reboot.
        if not process_matches(data):
            raise ValueError('old process')
        ca = (now-int(data['capture_monotonic_ns']))/1e6
        ea = (now-int(data['encode_monotonic_ns']))/1e6
        age = (now-int(data['updated_monotonic_ns']))/1e9
        if min(ca,ea,age) < 0:
            raise ValueError('future timestamp')
        cf, ef = float(data['capture_fps']), float(data['encode_fps'])
        captured, encoded = int(data['captured']), int(data['encoded'])
        if not all(math.isfinite(v) and 0 <= v <= 240 for v in (cf, ef)) or min(captured, encoded) < 0:
            raise ValueError('invalid counter')
        channel.capture_age_ms, channel.encode_age_ms = ca, ea
        channel.state = 'live' if max(ca,ea) <= 2000 and age <= 2 else 'stalled'
        channel.message = '实时预览' if channel.state == 'live' else '画面已停滞'
        channel.capture_fps = cf if ca <= 2000 else 0
        channel.encode_fps = ef if ea <= 2000 else 0
        channel.captured, channel.encoded = captured, encoded
        channel.stream_identity = f'{data["boot_id"]}:{data["pid"]}:{data["start_ticks"]}'
        flags = int(data.get('health_flags',0))
        channel.input_hint = '输入画面偏暗，请检查遮挡与照明' if flags & 2 else '输入画面过曝，请检查照明' if flags & 4 else None
    except (OSError, KeyError, ValueError, TypeError, IndexError):
        channel = CameraChannel(id=f'video{index}', name=f'相机 {index}', reserved=reserved)
        if reserved:
            channel.state = 'offline'
            channel.message = '预留通道，等待采集服务'
        error = read_json(root/f'video{index}.error.json')
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        error_age = (time.monotonic_ns()-int(error.get('updated_monotonic_ns',0)))/1e9 if type(error.get('updated_monotonic_ns')) is int else None
        valid_wait = error.get('state') != 'waiting_camera' or (process_matches(error) and error_age is not None and 0 <= error_age <= 65)
        if valid_wait and error.get('boot_id') == boot and error.get('state') in ('waiting_camera','device_busy','capture_error','encode_error','no_frames','stopped'):
            channel.state = error['state']
            channel.message = {'waiting_camera':'预留通道，等待相机有效图像；接入后自动显示', 'device_busy':'设备被占用，请先结束其他采集程序', 'capture_error':'相机采集异常，请查看教学版日志', 'encode_error':'硬件编码异常', 'no_frames':'相机无帧', 'stopped':'采集已停止'}[channel.state]
            if error.get('blocked_after_failure'):
                channel.message = '本路采集失败，已停止反复重试；请检查相机与驱动'
            elif channel.state == 'waiting_camera' and error.get('requires_boot_link'):
                channel.message = '预留通道，等待驱动链路确认；安装后重启教学机'
    return channel


def overview(settings: Settings) -> PreviewOverview:
    result = PreviewOverview(provider=settings.camera_preview_provider)
    if result.provider == 'hub_webrtc':
        gateway = read_json(settings.camera_preview_root/'gateway.json')
        try:
            age = (time.monotonic_ns()-int(gateway.get('updated_monotonic_ns',0)))/1e9
        except (ValueError, TypeError):
            age = -1
        result.gateway_online = 0 <= age < 3 and process_matches(gateway)
        result.cameras = [camera_status(settings, int(c['id'][5:])) for c in configured_channels(settings)]
        if result.gateway_online:
            for i, camera in enumerate(result.cameras):
                values = gateway.get('viewers')
                if isinstance(values,list) and len(values)==len(result.cameras) and type(values[i]) is int and 0 <= values[i] <= 6:
                    camera.viewers = values[i]
    return result


def check_session(db: Session, session_id: int, user: User):
    session = get_session_or_404(db,session_id)
    assert_session_access(db,session,user)
    if session.experiment_code != 'EXP01':
        raise ForbiddenError('本预览仅用于实验一')


@router.get('/sessions/{session_id}/camera-preview', response_model=PreviewOverview)
def preview_overview(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    check_session(db,session_id,user)
    return overview(settings)


def authorize(app: FastAPI, session_id: int, token: str):
    payload = decode_access_token(token,app.state.settings)
    with app.state.session_factory() as db:
        user = validate_token_user(db.get(User,int(payload['sub'])),payload)
        check_session(db,session_id,user)


def install_camera_preview_socket(app: FastAPI):
    @app.websocket('/ws/sessions/{session_id}/camera-preview/{camera_id}')
    async def socket(ws: WebSocket, session_id: int, camera_id: str):
        from websockets.asyncio.client import connect
        settings = app.state.settings
        await ws.accept()
        tasks = []
        try:
            if settings.camera_preview_provider != 'hub_webrtc' or camera_id not in [c['id'] for c in configured_channels(settings)]:
                await ws.close(4404, '预览通道不存在')
                return
            try:
                first = ClientMessage.model_validate(await asyncio.wait_for(ws.receive_json(),5))
                if first.type != 'auth' or not first.token:
                    raise ValueError('first message must authenticate')
                await asyncio.to_thread(authorize,app,session_id,first.token)
            except Exception:
                await ws.close(4401,'登录失效、无权访问或需要先修改密码')
                return
            # A reserved channel can wait without allocating a media peer or
            # causing offer/ICE timeout loops. Revalidate authorization throughout.
            while True:
                await asyncio.to_thread(authorize,app,session_id,first.token)
                state = await asyncio.to_thread(camera_status,settings,int(camera_id[5:]))
                await ws.send_json({'type':'status','camera':state.model_dump()})
                if state.state == 'live':
                    break
                await asyncio.sleep(1)
            key = (settings.camera_preview_root/'gateway.key').read_text().strip()
            # Endpoint is administrator configuration, never supplied by student.
            async with connect('ws://127.0.0.1:18610/media', open_timeout=5, max_size=65536, max_queue=16) as media:
                await media.send(json.dumps({'type':'open','key':key,'camera':int(camera_id[-1]),'peer_id':str(uuid.uuid4())}))
                async def incoming():
                    window, count = time.monotonic(), 0
                    while True:
                        raw = await ws.receive_text()
                        if len(raw) > 65536:
                            raise ValueError('message too large')
                        if time.monotonic()-window > 1:
                            window, count = time.monotonic(), 0
                        count += 1
                        if count > 80:
                            raise ValueError('rate exceeded')
                        msg = ClientMessage.model_validate_json(raw)
                        if msg.type == 'auth' or msg.token is not None:
                            raise ValueError('unexpected auth')
                        if msg.type == 'answer' and not msg.sdp:
                            raise ValueError('missing SDP')
                        if msg.type == 'ice' and (msg.candidate is None or msg.sdpMLineIndex is None):
                            raise ValueError('missing ICE')
                        await media.send(msg.model_dump_json(exclude_none=True))
                async def outgoing():
                    async for msg in media:
                        await ws.send_text(msg)
                async def guard():
                    while True:
                        # Revalidate active account, password/version, JWT expiration and ownership.
                        await asyncio.to_thread(authorize,app,session_id,first.token)
                        await media.send('{"type":"ping"}')
                        state = await asyncio.to_thread(camera_status,settings,int(camera_id[-1]))
                        await ws.send_json({'type':'status','camera':state.model_dump()})
                        if state.state != 'live':
                            return
                        await asyncio.sleep(1)
                tasks = [asyncio.create_task(fn()) for fn in (incoming,outgoing,guard)]
                done, _ = await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            from .errors import AppError
            code = 4401 if isinstance(exc, AppError) else 1011
            try:
                await ws.send_json({'type':'error','code':'AUTH_EXPIRED' if code==4401 else 'MEDIA_UNAVAILABLE','message':'登录状态已失效' if code==4401 else '视频连接中断，请重新连接；若持续失败请检查媒体网关及局域网 UDP'})
                await ws.close(code)
            except (RuntimeError, WebSocketDisconnect):
                pass
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
            # A graceful gateway close must also close the browser socket;
            # returning from an ASGI handler does not send a close frame.
            try:
                await ws.close()
            except (RuntimeError, WebSocketDisconnect):
                pass
