from __future__ import annotations

import asyncio
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from sqlalchemy import or_, select

from .api.serializers import sensor_snapshot_out, session_out, step_out
from .errors import ForbiddenError, UnauthorizedError
from .models import Capture, ExperimentSession, User
from .security import decode_access_token, validate_token_user
from .services.capture import CaptureService
from .services.common import assert_session_access
from .services.device import DeviceBridge


def _authorize_socket(app: FastAPI, session_id: int, user_id: int, payload: dict | None = None) -> str | None:
    with app.state.session_factory() as db:
        user = db.get(User, user_id)
        session = db.get(ExperimentSession, session_id)
        try:
            validate_token_user(user, payload or {"ver": 0})
        except Exception:
            return "unauthorized"
        if session is None:
            return "not_found"
        try:
            assert_session_access(db, session, user)
        except ForbiddenError:
            return "forbidden"
    return None


def _capture_payload(capture: Capture) -> dict[str, Any]:
    return {
        "request_snapshot_json": capture.request_snapshot_json,
        "progress_json": capture.progress_json,
        "id": capture.id,
        "job_id": capture.job_id,
        "session_id": capture.session_id,
        "requested_duration_sec": capture.requested_duration_sec,
        "actual_duration_sec": capture.actual_duration_sec,
        "dataset_name": capture.dataset_name,
        "status": capture.status,
        "elapsed_sec": getattr(capture, "elapsed_sec", (capture.progress_json or {}).get('elapsed_sec')),
        "progress_percent": getattr(capture, "progress_percent", (capture.progress_json or {}).get('progress_percent')),
        "topic_progress": getattr(capture, "topic_progress", {k:v.get('messages',0) for k,v in (capture.progress_json or {}).get('topics',{}).items()}),
        "validation_status": capture.validation_status,
        "validation_json": capture.validation_json,
        "size_bytes": capture.size_bytes,
        "started_at": capture.started_at.isoformat() if capture.started_at else None,
        "completed_at": capture.completed_at.isoformat() if capture.completed_at else None,
        "created_at": capture.created_at.isoformat(),
    }


def _collect_events(
    app: FastAPI,
    session_id: int,
    user_id: int,
    previous: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any], bool]:
    """Perform all blocking DB/file/MCAP work outside the event-loop thread."""
    events: list[dict[str, Any]] = []
    device = DeviceBridge(app.state.settings)
    captures = CaptureService(app.state.settings)
    with app.state.session_factory() as db:
        session = db.get(ExperimentSession, session_id)
        if session is None:
            return events, previous, False
        sensor_snapshot = device.read_snapshot()
        sensor_payload = sensor_snapshot_out(sensor_snapshot, session_id)
        fingerprint = {
            "session": (session.status, session.score_preview),
            "steps": tuple((item.id, item.status, item.evidence_id) for item in session.steps),
            "sensors": tuple((item["sensor_id"], item["quality"], item.get("hz")) for item in sensor_snapshot["sensors"]),
        }
        if fingerprint["sensors"] != previous.get("sensors"):
            events.append({"type": "sensor_status", "payload": sensor_payload})
        if fingerprint["session"] != previous.get("session"):
            events.append({"type": "session_updated", "payload": session_out(session)})
        if fingerprint["steps"] != previous.get("steps"):
            events.extend({"type": "step_updated", "payload": step_out(step)} for step in session.steps)
        # The independent capture worker can finish a task between socket
        # ticks. Keep following previously active IDs and send the latest
        # task on reconnect, including its terminal state.
        latest_id = db.scalar(select(Capture.id).where(Capture.session_id == session_id).order_by(Capture.id.desc()).limit(1))
        tracked_ids = list(previous.get("active_captures", []))
        if latest_id is not None:
            tracked_ids.append(latest_id)
        active_states = {"PENDING", "PREPARING", "RUNNING", "DRAINING", "VALIDATING"}
        tracked = list(
            db.scalars(
                select(Capture).where(
                    Capture.session_id == session_id,
                    or_(Capture.status.in_(active_states), Capture.id.in_(tracked_ids)),
                )
            )
        )
        fingerprint["captures"] = {}
        fingerprint["active_captures"] = []
        for capture in tracked:
            payload = _capture_payload(captures.refresh(db, capture, user_id))
            fingerprint["captures"][capture.id] = payload
            if capture.status in active_states:
                fingerprint["active_captures"].append(capture.id)
            if payload != previous.get("captures", {}).get(capture.id):
                events.append({"type": "capture_progress", "payload": payload})
    return events, fingerprint, True


def install_websocket(app: FastAPI) -> None:
    from .meteor_stream import install_meteor_socket
    install_meteor_socket(app)
    from .camera_preview import install_camera_preview_socket
    install_camera_preview_socket(app)
    from .lidar_preview import install_lidar_preview_socket
    install_lidar_preview_socket(app)
    from .fusion_stream import install_fusion_socket
    install_fusion_socket(app)
    @app.websocket("/ws/sessions/{session_id}")
    async def session_socket(websocket: WebSocket, session_id: int) -> None:
        # JWT travels as the second WebSocket subprotocol, not in a URL/query
        # that may be retained in reverse-proxy access logs.
        protocols = list(websocket.scope.get("subprotocols", []))
        if len(protocols) != 2 or protocols[0].lower() != "bearer":
            await websocket.close(code=4401, reason="Bearer subprotocol required")
            return
        try:
            payload = decode_access_token(protocols[1], app.state.settings)
            user_id = int(payload["sub"])
        except (UnauthorizedError, KeyError, TypeError, ValueError):
            await websocket.close(code=4401, reason="Invalid access token")
            return
        auth_error = await asyncio.to_thread(_authorize_socket, app, session_id, user_id, payload)
        if auth_error:
            code = {"unauthorized": 4401, "forbidden": 4403, "not_found": 4404}[auth_error]
            await websocket.close(code=code, reason=auth_error)
            return

        await websocket.accept(subprotocol="bearer")
        fingerprint: dict[str, Any] = {}
        try:
            while True:
                import time
                if time.time() >= payload['exp'] or await asyncio.to_thread(_authorize_socket, app, session_id, user_id, payload):
                    await websocket.close(code=4401, reason='登录状态已失效')
                    return
                events, fingerprint, exists = await asyncio.to_thread(
                    _collect_events, app, session_id, user_id, fingerprint
                )
                if not exists:
                    await websocket.close(code=4404, reason="Session not found")
                    return
                for event in events:
                    await websocket.send_json(jsonable_encoder(event))
                try:
                    message = await asyncio.wait_for(websocket.receive_json(), timeout=1.0)
                    if isinstance(message, dict) and message.get("type") == "ping":
                        await websocket.send_json({"type": "heartbeat", "payload": {}})
                except asyncio.TimeoutError:
                    pass
        except WebSocketDisconnect:
            return
