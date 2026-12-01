from __future__ import annotations

import copy
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import Settings
from app.exp01_report import build_results, freeze_definition
from app.main import create_app
from app.models import AuditLog, Evidence, ExperimentSession, Report, Student, Submission, User
from app.services.common import sha256_json
from app.services.report import ReportService


ROOT = Path(__file__).resolve().parents[2]


def evidence(ident, kind, data):
    return {"id": ident, "type": kind, "source": "test_sensor_agent", "created_at": "2026-10-14T08:00:00+00:00", "sha256": "a" * 64, "data": copy.deepcopy(data)}


@pytest.fixture
def snapshot():
    inventory = [
        {"sensor_id": "camera", "name": "前视相机", "topic": "/camera/image", "required": True, "expected_min_hz": 20, "expected_max_hz": 40},
        {"sensor_id": "lidar", "sensor_type": "lidar", "name": "主激光雷达", "topic": "/lidar/points", "required": True, "expected_min_hz": 8},
        {"sensor_id": "imu", "name": "IMU", "topic": "/imu/data", "required": True},
        {"sensor_id": "gnss", "name": "GNSS/RTK", "topic": "/gnss/fix", "required": True},
    ]
    check = {"available": True, "passed": False, "status": "FAIL", "generated_at": "2026-10-14T07:59:59Z", "sensors": [
        {"sensor_id": "camera", "online": True, "quality": "PASS", "hz": 30, "latency_ms": 12.5, "message_count": 120},
        {"sensor_id": "lidar", "sensor_type": "lidar", "online": False, "quality": "FAIL", "hz": 0, "latency_ms": 1793064328930.0, "age_ms": 51.3, "message_count": 0},
        {"sensor_id": "imu", "online": None, "quality": "UNKNOWN", "detail": "SENSOR_NOT_IN_AGENT_SNAPSHOT"},
        {"sensor_id": "gnss", "online": True, "quality": "WARNING", "hz": .5, "expected_min_hz": 1},
    ], "network": [{"interface": "eth0", "quality": "FAIL", "expected_ip": "192.168.10.10/24", "detail": "接口未启用"}], "serial": []}
    return {
        "session": {"id": 8, "experiment_code": "EXP01"}, "student": {"name": "报告测试学生", "student_no": "TEST-01", "class_name": "测试班"},
        "vehicle": {"name": "测试教学车"}, "exp01_definition": {"sensors": inventory, "manual_items": [{"id": "wiring", "name": "线束"}], "questions": [{"id": "q1", "prompt": "解释异常原因"}]},
        "steps": [{"code": "connectivity", "status": "FAILED", "completed_at": None, "evidence_id": 11}],
        "score": {"total": 32, "max_score": 100, "items": [{"name": "通信状态", "score": 10, "max_score": 20, "reason": "频率质量异常", "evidence_ids": [11]}]},
        "capture": {"id": 7, "dataset_name": "exp01_report_test", "requested_duration_sec": 10, "actual_duration_sec": 9.8, "size_bytes": 4096,
                    "validation": {"status": "FAIL", "checks": [{"id": "duration", "passed": True, "actual": 9.8, "required": 9}],
                                   "topics": {"/lidar/points": {"sensor_id": "lidar", "messages": 0, "required_messages": 64, "sample_valid": False, "pass": False}},
                                   "file_hashes": {"test.mcap": "b" * 64}}},
        "answers": [{"question_id": "q1", "answer_text": "检查传感器供电与网络。"}],
        "evidence_index": [evidence(10, "INSTALLATION_CHECK", {"passed": False, "manual_items": {"wiring": True}, "sensor_snapshot": check}),
                           evidence(11, "CONNECTIVITY_SNAPSHOT", check),
                           evidence(12, "TIME_SYNC_SNAPSHOT", {"status": "FAIL", "passed": False, "mode": "ros_timestamp", "max_offset_ms": 25.5, "pass_ms": 20, "excellent_ms": 5, "offsets_ms": {"camera": 25.5, "imu": 0}})],
    }


def test_report_distinguishes_connectivity_quality_unknown_and_capture_failure(snapshot):
    result = build_results(snapshot)
    rows = {r["id"]: r for r in result["observed"]["rows"]}
    assert rows["camera"]["state"]["label"] == "已连通"
    assert rows["camera"]["hz"] == "30" and rows["camera"]["latency"] == "12.5"
    assert rows["lidar"]["state"]["label"] == "未连通"
    assert rows["lidar"]["hz"] == "0" and rows["lidar"]["latency"] == "51.3"
    assert rows["lidar"]["timing_label"] == "消息帧龄"
    assert rows["imu"]["state"]["label"] == "未知"
    assert "快照未包含该传感器" in rows["imu"]["reason"]
    assert rows["gnss"]["state"]["label"] == "已连通"
    assert rows["gnss"]["quality"]["code"] == "WARNING"
    assert "频率低于下限" in rows["gnss"]["reason"]
    assert result["summary"]["online"] == 2 and result["summary"]["unknown"] == 1
    assert result["summary"]["required_online"] == 2 and result["summary"]["required_total"] == 4
    assert all(item["type"] != "TIME_SYNC_SNAPSHOT" for item in result["evidence_index"])
    assert result["observed"]["links"][0]["reason"] == "接口未启用"
    topic = result["capture"]["topics"][0]
    assert topic["messages"] == "0" and topic["required"] == "64"
    assert topic["result"]["code"] == "FAIL" and "样本无效" in topic["reason"]


def test_report_keeps_inspection_and_final_results_separate_without_order_dependency(snapshot):
    final = copy.deepcopy(snapshot["evidence_index"][1]["data"])
    final["sensors"][0]["hz"] = 28
    final["sensors"][1].update(online=True, quality="PASS", hz=10)
    snapshot["evidence_index"].append(evidence(20, "SENSOR_STATUS_SNAPSHOT", final))
    snapshot["evidence_index"].reverse()
    result = build_results(snapshot)
    assert result["observed"]["evidence_id"] == 11 and result["final"]["evidence_id"] == 20
    assert result["observed"]["rows"][0]["hz"] == "30"
    assert result["final"]["rows"][0]["hz"] == "28"
    assert result["observed"]["rows"][1]["online"] is False
    assert result["final"]["rows"][1]["online"] is True


def test_missing_sensor_stale_parent_and_legacy_records_never_fabricate_success(snapshot):
    snapshot["evidence_index"][1]["data"]["sensors"] = []
    result = build_results(snapshot)
    assert len(result["observed"]["rows"]) == 4
    assert result["summary"]["unknown"] == 4
    assert all(r["hz"] == "—" for r in result["observed"]["rows"])
    del snapshot["exp01_definition"]
    # Legacy installation evidence still supplies names, not positive status.
    result = build_results(snapshot)
    assert result["summary"]["unknown"] == 4
    assert not result["has_definition"]
    snapshot["evidence_index"] = snapshot["evidence_index"][:1]
    snapshot["evidence_index"][0]["data"]["sensor_snapshot"]["available"] = False
    assert build_results(snapshot)["summary"]["online"] == 0
    assert build_results({})["observed"]["rows"] == []


def test_render_is_escaped_frozen_and_contains_detailed_results(tmp_path, snapshot):
    snapshot["answers"][0]["answer_text"] = '<script>alert("forged")</script>'
    saved = copy.deepcopy(snapshot)
    submission = Submission(id=1, session_id=8, snapshot_json=snapshot, snapshot_sha256=sha256_json(snapshot), auto_score=32, teacher_score=40, teacher_comment="已复核", adjustment_reason="现场核验", status="REPORT_READY", submitted_at=datetime.now(timezone.utc))
    service = ReportService(Settings(data_root=tmp_path))
    with patch("app.services.device.DeviceBridge.read_snapshot", side_effect=AssertionError("must not read live status")), patch("app.exp01_report.load_yaml", side_effect=AssertionError("must not read live config")):
        html = service.templates.get_template("exp01_report.html.j2").render(**service._context(submission))
    for value in ["前视相机", "/camera/image", "已连通", "未连通", "快照未包含该传感器", "12.5", "实录 / 最低", "消息数不足", "解释异常原因", "原始自动分", "现场核验"]:
        assert value in html
    assert "实验一｜传感器安装启动试验报告" in html
    assert "时间同步" not in html
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert snapshot == saved


@pytest.fixture
def client(tmp_path):
    cfg = Settings(environment="test", database_url=f"sqlite:///{tmp_path}/test.db", data_root=tmp_path / "data", config_root=ROOT / "configs", agent_snapshot_path=tmp_path / "missing.json", bag_job_root=tmp_path / "jobs", report_pdf_enabled=False, demo_bootstrap=True)
    app = create_app(cfg)
    with TestClient(app) as c:
        yield c, cfg, app


def login(client, username="student01", password="Student01!"):
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_preview_is_authorized_read_only_and_frozen_after_submission(client, snapshot):
    c, cfg, app = client
    headers = login(c)
    sid = c.post("/api/v1/experiments/EXP01/sessions", headers=headers).json()["id"]
    path = f"/api/v1/sessions/{sid}/report-preview"
    assert c.get(path).status_code == 401
    with app.state.session_factory() as db:
        other = User(username="other-report-student", display_name="Other", role="student", password_hash="unused")
        db.add(other)
        db.flush()
        student = Student(user_id=other.id, student_no="OTHER")
        db.add(student)
        db.flush()
        other_session = ExperimentSession(student_id=student.id, experiment_code="EXP01", status="READY")
        db.add(other_session)
        db.commit()
        other_id = other_session.id
    assert c.get(f"/api/v1/sessions/{other_id}/report-preview", headers=headers).status_code == 403
    with app.state.session_factory() as db:
        counts_before = [db.scalar(select(func.count(model.id))) for model in (Evidence, Report, Submission, AuditLog)]
        score_before = db.get(ExperimentSession, sid).score_preview
    with patch("app.services.device.DeviceBridge.read_snapshot", side_effect=AssertionError("preview must not sample devices")):
        preview = c.get(path, headers=headers)
    assert preview.status_code == 200 and preview.headers["cache-control"] == "no-store"
    assert "未提交草稿" in preview.text and "尚无独立通信检查记录" in preview.text
    assert preview.text.count('data-sensor-id=') == 10
    with app.state.session_factory() as db:
        assert [db.scalar(select(func.count(model.id))) for model in (Evidence, Report, Submission, AuditLog)] == counts_before
        assert db.get(ExperimentSession, sid).score_preview == score_before
        db.add(Evidence(session_id=sid, evidence_type="CONNECTIVITY_SNAPSHOT", source="test", json_data=snapshot["evidence_index"][1]["data"], sha256="a" * 64))
        db.commit()
    changed = c.get(path, headers=headers)
    assert "12.5" in changed.text and "接口未启用" in changed.text
    with app.state.session_factory() as db:
        submission = Submission(session_id=sid, snapshot_json=snapshot, snapshot_sha256=sha256_json(snapshot), auto_score=32, status="SUBMITTED")
        db.add(submission)
        db.commit()
    with patch("app.exp01_report.freeze_definition", side_effect=AssertionError("must use frozen config")), patch("app.services.report.freeze_definition", side_effect=AssertionError("must use frozen config")):
        frozen = c.get(path, headers=headers)
    assert frozen.status_code == 200 and "已提交 / 冻结证据报告" in frozen.text
    assert "报告测试学生" in frozen.text and "未提交草稿" not in frozen.text
    teacher = login(c, "teacher01", "Teacher01!")
    assert c.get(path, headers=teacher).text == frozen.text


def test_definition_freezes_configured_inventory_and_thresholds():
    definition = freeze_definition(Settings(config_root=ROOT / "configs"))
    assert len(definition["sensors"]) == 10
    front = next(s for s in definition["sensors"] if s["sensor_id"] == "cam_front")
    assert front["topic"] == "/camera0/image_raw" and front["expected_min_hz"] == 20
    assert len(definition["manual_items"]) == 6
    assert definition["questions"][0]["prompt"]
