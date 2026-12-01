"""Authenticated, display-only EXP01 PointCloud2 relay."""
from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
import struct
import time
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .config import Settings
from .dependencies import get_app_settings, get_current_user, get_db
from .models import User
from .security import decode_access_token, validate_token_user
from .services.common import assert_session_access, get_session_or_404
from .errors import ForbiddenError


router = APIRouter(tags=["lidar-preview"])
HEADER = struct.Struct("<4sQI")


class LidarPreviewStatus(BaseModel):
    enabled: bool = False
    state: Literal["disabled", "waiting_topic", "live", "stalled", "invalid", "offline"] = "disabled"
    message: str = "点云预览未启用"
    topic: str = "/rslidar_points"
    msg_type: str = "sensor_msgs/msg/PointCloud2"
    frame_id: str | None = None
    publisher_count: int = 0
    received: int = 0
    observed_hz: float = 0
    frame_age_ms: float | None = None
    source_points: int = 0
    display_points: int = 0
    sequence: int = 0
    fields: list[str] = Field(default_factory=list)
    max_display_points: int = 12000
    timing_note: str = "帧龄来自预览桥单调时钟，不代表雷达硬件同步或完整端到端延迟；网页抽样不参与评分。"


def read_json(path: Path) -> dict:
    try:
        if not path.is_file() or path.stat().st_size > 65536:
            return {}
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def process_matches(data: dict) -> bool:
    try:
        stat = Path(f'/proc/{int(data["pid"])}/stat').read_text().rsplit(")", 1)[1].split()
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        return str(data["start_ticks"]) == stat[19] and data["boot_id"] == boot
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return False


def status(settings: Settings) -> LidarPreviewStatus:
    result = LidarPreviewStatus(enabled=settings.lidar_preview_enabled, topic=settings.lidar_preview_topic,
                                max_display_points=settings.lidar_preview_max_points)
    if not result.enabled:
        return result
    raw = read_json(settings.lidar_preview_root / "status.json")
    try:
        now = time.monotonic_ns()
        if raw.get("schema") != 1 or not process_matches(raw) or raw.get("topic") != settings.lidar_preview_topic:
            raise ValueError("old or wrong bridge")
        age = (now - int(raw["updated_monotonic_ns"])) / 1e9
        frame_age = raw.get("frame_age_ms")
        hz = float(raw.get("observed_hz", 0))
        if not 0 <= age <= 2 or not math.isfinite(hz) or not 0 <= hz <= 100:
            raise ValueError("stale or invalid status")
        if frame_age is not None and (not isinstance(frame_age, (int, float)) or not math.isfinite(frame_age) or frame_age < 0):
            raise ValueError("invalid age")
        state = raw.get("state")
        if state not in {"waiting_topic", "live", "stalled", "invalid"}:
            raise ValueError("invalid state")
        return LidarPreviewStatus(
            enabled=True, state=state, message=str(raw.get("message", "点云状态未知"))[:300],
            topic=settings.lidar_preview_topic, frame_id=str(raw["frame_id"])[:128] if raw.get("frame_id") else None,
            publisher_count=max(0, int(raw.get("publisher_count", 0))), received=max(0, int(raw.get("received", 0))),
            observed_hz=hz, frame_age_ms=float(frame_age) if frame_age is not None else None,
            source_points=max(0, int(raw.get("source_points", 0))), display_points=max(0, int(raw.get("display_points", 0))),
            sequence=max(0, int(raw.get("sequence", 0))), fields=[str(v)[:64] for v in raw.get("fields", [])[:16]],
            max_display_points=settings.lidar_preview_max_points,
        )
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError):
        result.state = "offline"; result.message = "点云预览桥未运行或状态已过期"
        return result


def frame(settings: Settings, sequence: int) -> bytes | None:
    try:
        path = settings.lidar_preview_root / "frame.bin"
        size = path.stat().st_size
        if size < HEADER.size or size > HEADER.size + settings.lidar_preview_max_points * 16:
            return None
        packet = path.read_bytes()
        magic, actual_sequence, count = HEADER.unpack_from(packet)
        if magic != b"ATPL" or actual_sequence != sequence or count <= 0 or count > settings.lidar_preview_max_points:
            return None
        return packet if len(packet) == HEADER.size + count * 16 else None
    except (OSError, ValueError, struct.error):
        return None


def check_session(db: Session, session_id: int, user: User) -> None:
    session = get_session_or_404(db, session_id); assert_session_access(db, session, user)
    if session.experiment_code != "EXP01":
        raise ForbiddenError("点云实时预览仅用于实验一")


@router.get("/sessions/{session_id}/lidar-preview", response_model=LidarPreviewStatus)
def overview(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user),
             settings: Settings = Depends(get_app_settings)) -> LidarPreviewStatus:
    check_session(db, session_id, user)
    return status(settings)


def authorize(app: FastAPI, session_id: int, token: str) -> None:
    payload = decode_access_token(token, app.state.settings)
    with app.state.session_factory() as db:
        user = validate_token_user(db.get(User, int(payload["sub"])), payload)
        check_session(db, session_id, user)


def install_lidar_preview_socket(app: FastAPI) -> None:
    @app.websocket("/ws/sessions/{session_id}/lidar-preview")
    async def socket(ws: WebSocket, session_id: int) -> None:
        settings = app.state.settings
        await ws.accept()
        disconnect = None
        try:
            first = await asyncio.wait_for(ws.receive_json(), 5)
            if not isinstance(first, dict) or set(first) != {"type", "token"} or first.get("type") != "auth" or not isinstance(first.get("token"), str) or len(first["token"]) > 8192:
                raise ValueError("invalid auth")
            token = first["token"]
            await asyncio.to_thread(authorize, app, session_id, token)
            if not settings.lidar_preview_enabled:
                await ws.send_json({"type": "status", "preview": status(settings).model_dump()})
                await ws.close(4404, "点云预览未启用"); return
            last_sequence = -1
            # Keep one receive pending so browser close/navigation is observed
            # even though the stream is server-to-client after authentication.
            disconnect = asyncio.create_task(ws.receive())
            last_authorized = 0.0
            current = status(settings)
            while True:
                if disconnect.done():
                    disconnect.result()
                    return
                now = time.monotonic()
                if now - last_authorized >= 1:
                    await asyncio.to_thread(authorize, app, session_id, token)
                    current = await asyncio.to_thread(status, settings)
                    await ws.send_json({"type": "status", "preview": current.model_dump()})
                    last_authorized = now
                # The bridge is administrator-owned and its process identity is
                # revalidated above. Poll only its small atomic sequence record
                # between guards; avoid repeated /proc and database reads at the
                # sensor frame rate for every connected student.
                raw = read_json(settings.lidar_preview_root / "status.json")
                sequence = raw.get("sequence") if type(raw.get("sequence")) is int else -1
                if current.state == "live" and sequence != last_sequence:
                    packet = await asyncio.to_thread(frame, settings, sequence)
                    if packet is not None:
                        await ws.send_bytes(packet); last_sequence = sequence
                await asyncio.sleep(0.01 if current.state == "live" else 0.1)
        except WebSocketDisconnect:
            pass
        except Exception:
            try:
                await ws.close(4401, "登录失效、无权访问或需要先修改密码")
            except (RuntimeError, WebSocketDisconnect):
                pass
        finally:
            if disconnect is not None:
                disconnect.cancel()
                await asyncio.gather(disconnect, return_exceptions=True)
