import json
import os
from pathlib import Path
import struct
import time

from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.lidar_preview import frame, status
from app.main import create_app


def identity():
    return {
        "pid": os.getpid(),
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "start_ticks": Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19],
    }


@pytest.fixture
def lidar(tmp_path):
    settings = Settings(
        environment="test", database_url=f"sqlite:///{tmp_path}/db", data_root=tmp_path / "data",
        agent_snapshot_path=tmp_path / "missing.json", lidar_preview_enabled=True,
        lidar_preview_root=tmp_path / "preview", demo_bootstrap=True, report_pdf_enabled=False,
    )
    settings.lidar_preview_root.mkdir()
    app = create_app(settings)
    with TestClient(app) as client:
        token = client.post("/api/v1/auth/login", json={"username": "student01", "password": "Student01!"}).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        session_id = client.post("/api/v1/experiments/EXP01/sessions", headers=headers, json={}).json()["id"]
        yield app, client, settings, token, headers, session_id


def live(settings, sequence=4, count=3):
    now = time.monotonic_ns()
    value = {
        **identity(), "schema": 1, "state": "live", "message": "ROS2 点云持续到达",
        "topic": "/rslidar_points", "publisher_count": 1, "received": 20, "observed_hz": 10.0,
        "frame_age_ms": 12.0, "updated_monotonic_ns": now, "source_points": 50000,
        "display_points": count, "sequence": sequence, "fields": ["x", "y", "z", "intensity"],
    }
    (settings.lidar_preview_root / "status.json").write_text(json.dumps(value))
    payload = struct.pack("<4sQI", b"ATPL", sequence, count) + struct.pack("<" + "f" * count * 4, *range(count * 4))
    (settings.lidar_preview_root / "frame.bin").write_bytes(payload)
    return payload


def test_overview_rejects_old_bridge_and_reports_real_status(lidar):
    _, client, settings, _, headers, session_id = lidar
    empty = client.get(f"/api/v1/sessions/{session_id}/lidar-preview", headers=headers).json()
    assert empty["state"] == "offline" and empty["enabled"]
    live(settings)
    current = client.get(f"/api/v1/sessions/{session_id}/lidar-preview", headers=headers).json()
    assert current["state"] == "live" and current["topic"] == "/rslidar_points"
    assert current["source_points"] == 50000 and current["display_points"] == 3
    raw = json.loads((settings.lidar_preview_root / "status.json").read_text())
    raw["boot_id"] = "previous"
    (settings.lidar_preview_root / "status.json").write_text(json.dumps(raw))
    assert status(settings).state == "offline"


def test_authenticated_socket_sends_bounded_binary_frame(lidar):
    _, client, settings, token, _, session_id = lidar
    expected = live(settings)
    with client.websocket_connect(f"/ws/sessions/{session_id}/lidar-preview") as socket:
        socket.send_json({"type": "auth", "token": token})
        event = socket.receive_json()
        assert event["type"] == "status" and event["preview"]["state"] == "live"
        assert socket.receive_bytes() == expected


def test_socket_requires_first_message_auth_and_session_ownership(lidar):
    _, client, _, token, _, session_id = lidar
    with client.websocket_connect(f"/ws/sessions/{session_id}/lidar-preview?token={token}") as socket:
        socket.send_json({"type": "ping", "token": token})
        with pytest.raises(WebSocketDisconnect) as error:
            socket.receive_json()
        assert error.value.code == 4401
    assert client.get(f"/api/v1/sessions/{session_id}/lidar-preview").status_code == 401


def test_corrupt_or_mismatched_packet_is_never_relayed(lidar):
    _, _, settings, _, _, _ = lidar
    live(settings)
    assert frame(settings, 99) is None
    (settings.lidar_preview_root / "frame.bin").write_bytes(struct.pack("<4sQI", b"NOPE", 4, 3) + b"x" * 48)
    assert frame(settings, 4) is None


def test_disabled_default_does_not_claim_a_stream():
    current = status(Settings())
    assert not current.enabled and current.state == "disabled"
