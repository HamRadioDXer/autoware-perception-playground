"""Authenticated, backpressured EXP08 stream. One indivisible multimodal packet.

Wire format: E08F + 3 little-endian uint32 lengths + JSON + JPEG + Float32 XYZI.
The viewer ACKs only after decoding both assets. Slow viewers receive the latest
completed frame; inference/evaluation still processes and retains every frame.
"""
import asyncio
import json
import struct
import time
from pathlib import Path
from fastapi import WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from .calibration_runtime import sha256_file
from .models import PerceptionJob, User
from .errors import DomainValidationError, NotFoundError, UnauthorizedError
from .security import decode_access_token, validate_token_user
from .services.calibration import safe_path
from .services.fusion import FusionService
from .services.perception import job_out


def live_index(settings, job):
    path = settings.data_root/"perception/jobs"/job.id/"live.json"
    if not path.is_file(): return {"completed_frames":0,"total_frames":len(job.payload_json["frames"]),"frames":[],"latest":None,"scorable":False}
    live = json.loads(path.read_text())
    expected = [f["id"] for f in job.payload_json["frames"]]
    actual = [f["id"] for f in live["frames"]]
    if not actual or actual != expected[:len(actual)] or live["latest"] != live["frames"][-1]:
        raise DomainValidationError("FRAME_SEQUENCE_INVALID","实时结果序列不完整")
    return live


def frame_packet(settings, job, frame_id):
    root = settings.data_root/"perception"
    index = live_index(settings,job)
    record = next((f for f in index["frames"] if f["id"] == frame_id),None)
    if not record: raise NotFoundError("该帧尚未完成")
    path = safe_path(root/"jobs"/job.id,record["path"])
    if sha256_file(path) != record["sha256"]: raise DomainValidationError("FRAME_CHANGED","帧材料哈希变化")
    data = json.loads(path.read_text())
    if data["frame_id"] != frame_id: raise DomainValidationError("FRAME_ID_MISMATCH","帧关联错误")
    resources = data.pop("resources")
    data.pop("tracks_world",None)
    assets = []
    for key in ("image","cloud"):
        asset = safe_path(root/"fusion/display",resources[key])
        if asset.stat().st_size > 8*1024**2 or sha256_file(asset) != resources[key+"_sha256"]: raise DomainValidationError("DISPLAY_CHANGED","显示材料已损坏")
        assets.append(asset.read_bytes())
    data.update(job_id=job.id,dataset_id=job.dataset_id,revision=job.revision,job_status=job.status,
                completed_frames=index["completed_frames"],total_frames=index["total_frames"],scorable=job.status=="SUCCEEDED")
    metadata = json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
    return b"E08F"+struct.pack("<III",len(metadata),len(assets[0]),len(assets[1]))+metadata+assets[0]+assets[1]


def snapshot(app,sid,jid,uid,token=None):
    with app.state.session_factory() as db:
        user = db.get(User,uid)
        validate_token_user(user, token or {"ver": 0})
        service = FusionService(app.state.settings)
        session = service.session(db,sid,user)
        job = service.job(db,session,jid)
        live = live_index(app.state.settings,job)
        return job_out(job),live,job


def install_fusion_socket(app):
    @app.websocket("/ws/sessions/{session_id}/fusion/jobs/{job_id}")
    async def stream(socket: WebSocket,session_id:int,job_id:str):
        protocols = list(socket.scope.get("subprotocols",[]))
        try:
            if len(protocols) != 2 or protocols[0] != "bearer": raise ValueError("authentication required")
            token = decode_access_token(protocols[1],app.state.settings); uid = int(token["sub"])
            await asyncio.to_thread(snapshot,app,session_id,job_id,uid,token)
        except Exception:
            await socket.close(code=4403,reason="无权访问该任务"); return
        await socket.accept(subprotocol="bearer")
        acknowledged,pending,last_status,last_check = None,None,None,0.
        sent_at = 0.
        try:
            while True:
                if time.time() >= token["exp"]: await socket.close(code=4401,reason="登录已过期"); return
                job,live,record = await asyncio.to_thread(snapshot,app,session_id,job_id,uid,token)
                status_key = (job["status"],job["progress"],job["stage"],live["completed_frames"])
                if status_key != last_status:
                    await asyncio.wait_for(socket.send_json({"type":"status","job":jsonable_encoder(job),"completed_frames":live["completed_frames"],"total_frames":live["total_frames"]}),10)
                    last_status = status_key
                latest = live.get("latest")
                if pending is None and latest and latest["id"] != acknowledged:
                    packet = await asyncio.to_thread(frame_packet,app.state.settings,record,latest["id"])
                    await asyncio.wait_for(socket.send_bytes(packet),10)
                    pending,sent_at = latest["id"],time.monotonic()
                if pending and time.monotonic()-sent_at > 15:
                    await socket.close(code=1013,reason="显示端未确认帧，请重连最新结果");return
                if job["status"] not in ("QUEUED","RUNNING") and pending is None:
                    await socket.send_json({"type":"finished","job":jsonable_encoder(job)})
                    await socket.close(code=1000);return
                try:
                    message = await asyncio.wait_for(socket.receive_json(),timeout=.12)
                    if message.get("type") == "ack" and message.get("frame_id") == pending: acknowledged,pending = pending,None
                    elif message.get("type") == "ping": await socket.send_json({"type":"heartbeat"})
                except asyncio.TimeoutError: pass
        except (WebSocketDisconnect,RuntimeError): return
        except Exception:
            try: await socket.close(code=1011,reason="实时材料读取失败；任务继续执行，可重新连接")
            except RuntimeError: pass
