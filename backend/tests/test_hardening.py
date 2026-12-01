from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.api.serializers import sensor_snapshot_out
from app.enums import CaptureStatus
from app.models import Capture
from app.db import build_engine, build_session_factory, init_db
from app.models import Evidence, ExperimentSession, SessionStep, Student, StudentAnswer, Submission, User
from app.services.capture import CaptureService, CaptureValidator, hash_bag_files
from app.services.device import DeviceBridge
from app.main import create_app
from app.services.submission import SubmissionService
from app.services.evidence import EvidenceService
from app.services.scoring import ScoringService


CONFIG_ROOT = Path(__file__).resolve().parents[2] / "configs"


def settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "environment": "test",
        "database_url": f"sqlite:///{tmp_path / 'test.db'}",
        "config_root": CONFIG_ROOT,
        "data_root": tmp_path / "data",
        "bag_job_root": tmp_path / "jobs",
        "agent_snapshot_path": tmp_path / "agent.json",
        "preview_root": tmp_path / "previews",
        "report_pdf_enabled": False,
    }
    values.update(overrides)
    return Settings(**values)


def test_production_rejects_placeholder_secret(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="APP_JWT_SECRET"):
        settings(
            tmp_path,
            environment="production",
            jwt_secret="replace-with-at-least-32-random-characters",
            report_pdf_enabled=True,
        )


def test_missing_agent_never_fabricates_online_and_exposes_topics(tmp_path: Path) -> None:
    snapshot = DeviceBridge(settings(tmp_path)).read_snapshot()
    assert snapshot["available"] is False
    assert all(item["online"] is None and item["quality"] == "UNKNOWN" for item in snapshot["sensors"])
    assert all(item["topic"].startswith("/") for item in snapshot["sensors"])


def test_rest_and_websocket_sensor_serializer_include_protected_preview_urls() -> None:
    payload = sensor_snapshot_out(
        {
            "available": True,
            "generated_at": "2026-08-12T15:00:00+00:00",
            "sensors": [
                {"sensor_id": "cam_front", "online": True, "quality": "PASS"},
                {"sensor_id": "lidar_main", "online": True, "quality": "PASS"},
            ],
        },
        27,
    )

    assert payload["sensors"][0]["preview_url"] == (
        "/api/v1/sessions/27/previews/cam_front.jpg"
    )
    assert "preview_url" not in payload["sensors"][1]


def test_device_bridge_normalizes_warn_max_hz_detail_and_interfaces(tmp_path: Path) -> None:
    cfg = settings(tmp_path)
    vehicle = __import__("yaml").safe_load((CONFIG_ROOT / "vehicle.yaml").read_text(encoding="utf-8"))
    topics_document = __import__("yaml").safe_load((CONFIG_ROOT / "topics.yaml").read_text(encoding="utf-8"))
    topics = topics_document["sensors"]
    network_check = topics_document["network_checks"][0]
    serial_check = topics_document["serial_checks"][0]
    sensors = []
    for definition in vehicle["sensors"]:
        sensor_id = definition["id"]
        hz = float(topics[sensor_id].get("min_hz", 1))
        quality = "PASS"
        if sensor_id == "cam_front":
            hz = float(topics[sensor_id]["max_hz"]) + 1
            quality = "WARN"
        detail_json = '{"source":"agent"}'
        if sensor_id == "lidar_main":
            detail_json = '{"age_ms":51.3,"data_valid":true,"detail":"points=53526 point_step=16 bytes=856416 frame_id=robosense_top"}'
        sensors.append({"sensor_id": sensor_id, "source_kind": "ros2_topic", "topic": topics[sensor_id]["topic"], "online": True, "hz": hz, "quality": quality, "detail": detail_json, "detail_json": detail_json})
    cfg.agent_snapshot_path.write_text(
        json.dumps(
            {
                "generated_at": time.time_ns(),
                "acquisition_mode": "ros2_topics",
                "sensors": sensors,
                "network": [{"interface": network_check["interface"], "quality": "PASS", "source_kind": "ros2_topic", "topic": network_check["diagnostic_topic"], "diagnostic_name": network_check["diagnostic_name"], "age_ms": 0}],
                "serial": [{"device": serial_check["device"], "quality": "PASS", "source_kind": "ros2_topic", "topic": serial_check["diagnostic_topic"], "diagnostic_name": serial_check["diagnostic_name"], "age_ms": 0}],
            }
        ),
        encoding="utf-8",
    )
    result = DeviceBridge(cfg).connectivity_result()
    camera = next(item for item in result["sensors"] if item["sensor_id"] == "cam_front")
    lidar = next(item for item in result["sensors"] if item["sensor_id"] == "lidar_main")
    can = next(item for item in result["sensors"] if item["sensor_id"] == "can_main")
    assert camera["quality"] == "WARNING"
    assert camera["detail_json"] == {"source": "agent"}
    assert lidar["age_ms"] == 51.3
    assert lidar["detail"] == "points=53526 point_step=16 bytes=856416 frame_id=robosense_top"
    assert can["interface"] == "can0"
    assert result["infrastructure_pass"] is True


def test_bag_hashes_are_streamed_and_validation_has_no_absolute_path(tmp_path: Path) -> None:
    cfg = settings(tmp_path)
    output = tmp_path / "data" / "experiments" / "2026" / "EXP01" / "20250001" / "capture"
    output.mkdir(parents=True)
    bag = output / "rosbag2_0.mcap"
    payload = b"mcap-evidence" * 200
    bag.write_bytes(payload)
    capture = Capture(
        session_id=1,
        job_id="job",
        requested_duration_sec=10,
        dataset_name="exp01_test",
        path=str(output),
        status="VALIDATING",
    )
    topics_cfg = __import__("yaml").safe_load((CONFIG_ROOT / "topics.yaml").read_text(encoding="utf-8"))["sensors"]
    topics = {
        item["topic"]: {"messages": int(float(item.get("min_hz", 1)) * 10) + 1, "sample_valid": True}
        for item in topics_cfg.values()
    }
    result = CaptureValidator(cfg).validate(
        capture,
        {"output_path": str(output), "validation": {"readable": True, "duration_sec": 10, "topics": topics}},
    )
    assert result["file_hashes"] == {"rosbag2_0.mcap": hashlib.sha256(payload).hexdigest()}
    assert "output_path" not in result
    assert str(tmp_path) not in json.dumps(result)
    bag.write_bytes(payload + b"changed")
    assert hash_bag_files(output) != result["file_hashes"]


def test_exp01_score_is_three_clear_completion_items(tmp_path: Path) -> None:
    cfg = settings(tmp_path)
    engine = build_engine(cfg)
    init_db(engine)
    factory = build_session_factory(engine)
    bag_root = tmp_path / "data" / "experiments" / "score-case"
    bag_root.mkdir(parents=True)
    bag = bag_root / "score-case_0.mcap"
    bag.write_bytes(b"standard rosbag2 mcap payload")
    digest = hashlib.sha256(bag.read_bytes()).hexdigest()
    with factory() as db:
        user = User(username="score-student", password_hash="unused", role="student", display_name="Score Student")
        db.add(user); db.flush()
        student = Student(user_id=user.id, student_no="score-001")
        db.add(student); db.flush()
        session = ExperimentSession(experiment_code="EXP01", student_id=student.id, status="RUNNING")
        db.add(session); db.flush()
        session.steps = [SessionStep(step_code=code, status="PENDING") for code in ("installation", "connectivity", "capture")]
        db.add_all([
            StudentAnswer(session_id=session.id, question_id="sensor_types", answer_text="4"),
            StudentAnswer(session_id=session.id, question_id="lidar_no_data", answer_text="检查供电、网络和话题配置"),
        ])
        EvidenceService.create(db, session_id=session.id, evidence_type="INSTALLATION_CHECK", source="test", data={
            "manual_items": {key: True for key in ("camera_orientation", "lidar_mount", "gnss_antenna", "imu_mount", "wiring", "power")},
            "passed": True,
        })
        EvidenceService.create(db, session_id=session.id, evidence_type="CONNECTIVITY_SNAPSHOT", source="test", data={
            "sensors": [{"sensor_id": "lidar_main", "sensor_type": "lidar", "online": True, "hz": 10.0}],
            "passed": True,
        })
        capture = Capture(session_id=session.id, job_id="score-job", requested_duration_sec=10, actual_duration_sec=10,
                          dataset_name="exp01_score", path=str(bag_root), status="RECORDED", validation_status="NOT_RUN",
                          validation_json={"file_hashes": {bag.name: digest}})
        db.add(capture); db.commit(); db.refresh(capture)
        before = ScoringService(cfg).calculate(db, session)
        assert [(item["id"], item["score"]) for item in before["items"]] == [
            ("hardware_connection", 30.0), ("communication", 30.0), ("capture", 0.0)
        ]
        file_id = CaptureService(cfg).files(db, capture.id, user)[0]["id"]
        CaptureService(cfg).download(db, capture.id, user, file_id)
        after = ScoringService(cfg).calculate(db, session)
        assert after["total"] == 100.0
        assert [item["id"] for item in after["items"]] == ["hardware_connection", "communication", "capture"]
        assert next(step for step in session.steps if step.step_code == "capture").status == "COMPLETED"


def test_production_requires_pdf(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="PDF"):
        settings(
            tmp_path,
            environment="production",
            jwt_secret="valid-random-production-key-1234567890-ABCDEFG",
            report_pdf_enabled=False,
        )


def test_running_progress_and_recovery_terminal_state(tmp_path: Path) -> None:
    cfg = settings(tmp_path)
    engine = build_engine(cfg)
    init_db(engine)
    factory = build_session_factory(engine)
    with factory() as db:
        user = User(username="student", password_hash="unused", role="student", display_name="Student")
        db.add(user)
        db.flush()
        student = Student(user_id=user.id, student_no="20250099", class_name="test")
        db.add(student)
        db.flush()
        session = ExperimentSession(experiment_code="EXP01", student_id=student.id, status="RUNNING")
        db.add(session)
        db.flush()
        session.steps.append(SessionStep(step_code="capture", status="RUNNING"))
        capture = Capture(
            session_id=session.id,
            job_id="recovery-job",
            requested_duration_sec=10,
            dataset_name="exp01_recovery",
            path=str(tmp_path / "bag"),
            status="PENDING",
        )
        db.add(capture)
        db.commit()
        results = cfg.bag_job_root / "results"
        results.mkdir(parents=True)
        result_file = results / "recovery-job.result.json"
        result_file.write_text(
            json.dumps(
                {
                    "job_id": "recovery-job",
                    "status": "RUNNING",
                    "actual_duration_sec": 4.5,
                    "progress_percent": 45,
                    "topics": {"/camera0/image_raw": True},
                }
            ),
            encoding="utf-8",
        )
        service = CaptureService(cfg)
        running = service.refresh(db, capture, user.id)
        assert running.status == "RUNNING"
        assert running.elapsed_sec == 4.5
        assert running.progress_percent == 45
        assert running.topic_progress["/camera0/image_raw"] is True

        result_file.write_text(
            json.dumps({"job_id": "recovery-job", "status": "INTERRUPTED", "reason": "backend restart"}),
            encoding="utf-8",
        )
        recovered = service.refresh(db, capture, user.id)
        assert recovered.status == CaptureStatus.RECOVERY_REQUIRED.value
        assert recovered.validation_status == CaptureStatus.FAIL.value
        assert recovered.validation_json["recovery_state"] == "INTERRUPTED"
        assert db.query(Evidence).filter(Evidence.session_id == session.id).count() == 1
    engine.dispose()


def test_capture_request_marks_capture_step_running(tmp_path: Path) -> None:
    cfg = settings(tmp_path)
    engine = build_engine(cfg)
    init_db(engine)
    factory = build_session_factory(engine)
    with factory() as db:
        user = User(username="starter", password_hash="unused", role="student", display_name="Starter")
        db.add(user)
        db.flush()
        student = Student(user_id=user.id, student_no="20250101", class_name="test")
        db.add(student)
        db.flush()
        session = ExperimentSession(experiment_code="EXP01", student_id=student.id, status="READY")
        db.add(session)
        db.flush()
        session.steps.append(SessionStep(step_code="capture", status="PENDING"))
        db.commit()

        capture = CaptureService(cfg).create(
            db,
            session_id=session.id,
            duration_sec=10,
            dataset_name="exp01_step_state",
            user=user,
        )

        db.refresh(session)
        assert capture.status == "PENDING"
        assert session.status == "RUNNING"
        assert session.start_time is not None
        assert session.steps[0].status == "RUNNING"
        assert session.steps[0].started_at is not None
        assert (cfg.bag_job_root / "requests" / f"{capture.job_id}.request.json").is_file()
    engine.dispose()


def test_immutable_evidence_cannot_be_unfrozen(tmp_path: Path) -> None:
    cfg = settings(tmp_path)
    engine = build_engine(cfg)
    init_db(engine)
    factory = build_session_factory(engine)
    with factory() as db:
        user = User(username="freeze", password_hash="unused", role="student", display_name="Freeze")
        db.add(user)
        db.flush()
        student = Student(user_id=user.id, student_no="20250100", class_name="test")
        db.add(student)
        db.flush()
        session = ExperimentSession(experiment_code="EXP01", student_id=student.id, status="SUBMITTED")
        db.add(session)
        db.flush()
        evidence = Evidence(
            session_id=session.id,
            evidence_type="SUBMISSION_SNAPSHOT",
            source="test",
            json_data={"frozen": True},
            sha256="0" * 64,
            immutable=True,
        )
        db.add(evidence)
        db.commit()

        evidence.immutable = False
        with pytest.raises(ValueError, match="cannot be updated or unfrozen"):
            db.flush()
        db.rollback()
    engine.dispose()


def test_custom_request_validation_error_remains_structured_422(tmp_path: Path) -> None:
    cfg = settings(tmp_path, demo_bootstrap=True)
    with TestClient(create_app(cfg)) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "student01", "password": "Student01!"},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        created = client.post("/api/v1/experiments/EXP01/sessions", headers=headers)
        assert created.status_code == 200

        response = client.post(
            f"/api/v1/sessions/{created.json()['id']}/checks/installation",
            headers=headers,
            json={"observations": []},
        )

    assert response.status_code == 422
    assert response.json()["code"] == "REQUEST_VALIDATION_FAILED"
    assert response.json()["error"]["code"] == "REQUEST_VALIDATION_FAILED"


def test_installation_passes_when_manual_and_interfaces_pass_even_if_a_topic_is_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = settings(tmp_path, demo_bootstrap=True)
    monkeypatch.setattr(
        DeviceBridge,
        "connectivity_result",
        lambda _self: {
            "available": True,
            "sensors": [
                {"sensor_id": "imu_main", "name": "IMU", "required": True, "online": True, "quality": "PASS"},
                {"sensor_id": "can_main", "name": "CAN总线", "required": True, "online": None, "quality": "UNKNOWN"},
            ],
            "network": [{"interface": "eth1", "passed": True}],
            "serial": [{"device": "/dev/ttyUSB0", "passed": True}],
            "infrastructure_pass": True,
            "passed": False,
        },
    )
    observations = [
        {"key": key, "label": key, "confirmed": True}
        for key in ("camera_orientation", "lidar_mount", "gnss_antenna", "imu_mount", "wiring", "power")
    ]
    with TestClient(create_app(cfg)) as client:
        login = client.post("/api/v1/auth/login", json={"username": "student01", "password": "Student01!"})
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        created = client.post("/api/v1/experiments/EXP01/sessions", headers=headers)
        response = client.post(
            f"/api/v1/sessions/{created.json()['id']}/checks/installation",
            headers=headers,
            json={"observations": observations},
        )

    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "COMPLETED"
    assert result["quality"] == "PASS"
    assert result["details"]["sensor_online_required_for_pass"] is False
    assert result["details"]["sensors_pass"] is False


def test_submit_rechecks_idempotency_after_acquiring_session_lock(tmp_path: Path) -> None:
    cfg = settings(tmp_path)
    session = ExperimentSession(
        id=91,
        experiment_code="EXP01",
        student_id=12,
        status="REPORT_READY",
    )
    concurrent_winner = Submission(
        id=44,
        session_id=91,
        snapshot_json={"schema_version": 1},
        snapshot_sha256="a" * 64,
        auto_score=86,
        status="REPORT_READY",
    )
    actor = User(id=7, username="teacher", password_hash="unused", role="teacher", display_name="Teacher")
    db = Mock()
    # 1: fast-path lookup sees no row; 2: SELECT ... FOR UPDATE returns after
    # the competing transaction commits; 3: the lock-time lookup sees it.
    db.scalar.side_effect = [None, session, concurrent_winner]

    result = SubmissionService(cfg).submit(db, session_id=91, user=actor)

    assert result is concurrent_winner
    assert db.scalar.call_count == 3
    db.commit.assert_not_called()


def test_exp01_rejects_direct_io_and_unverified_diagnostics(tmp_path: Path) -> None:
    cfg = settings(tmp_path)
    bridge = DeviceBridge(cfg)
    network_check = __import__('yaml').safe_load((CONFIG_ROOT / 'topics.yaml').read_text(encoding='utf-8'))['network_checks'][0]
    base = {
        'generated_at': time.time_ns(),
        'sensors': [{'sensor_id': 'can_main', 'topic': '/from_can_bus', 'source_kind': 'ros2_topic',
                     'online': True, 'hz': 10, 'quality': 'PASS'}],
        'network': [{'interface': network_check['interface'], 'quality': 'PASS', 'pass': True,
                     'source_kind': 'ros2_topic', 'topic': network_check['diagnostic_topic'],
                     'diagnostic_name': network_check['diagnostic_name'], 'age_ms': 0}],
    }

    def write(payload):
        cfg.agent_snapshot_path.write_text(json.dumps(payload), encoding='utf-8')
        return bridge.read_snapshot()

    assert write(base)['reason'] == 'ROS_TOPIC_AGENT_REQUIRED'
    base['acquisition_mode'] = 'ros2_topics'
    valid = write(base)
    assert next(s for s in valid['sensors'] if s['sensor_id'] == 'can_main')['quality'] == 'PASS'
    assert valid['network'][0]['passed'] is True
    invalid = {**base, 'sensors': [{**base['sensors'][0], 'hz': 0.1, 'quality': 'FAIL'}]}
    assert next(s for s in write(invalid)['sensors'] if s['sensor_id'] == 'can_main')['quality'] == 'FAIL'
    for field, bad in [('source_kind', 'socketcan'), ('topic', '/other_can')]:
        item = {**base, 'sensors': [{**base['sensors'][0], field: bad}]}
        can = next(s for s in write(item)['sensors'] if s['sensor_id'] == 'can_main')
        assert can['online'] is None and can['quality'] == 'UNKNOWN'
    for field, bad in [('source_kind', 'linux'), ('topic', '/other_diagnostics'),
                       ('diagnostic_name', 'network/another'), ('age_ms', 2001), ('age_ms', -1), ('age_ms', None)]:
        item = {**base, 'network': [{**base['network'][0], field: bad}]}
        network = write(item)['network'][0]
        assert network['quality'] == 'UNKNOWN' and network['passed'] is False
    assert write({**base, 'network': []})['network'][0]['quality'] == 'UNKNOWN'
    # An agent that stopped updating must not keep a fresh-looking diagnostic
    # alive until the longer aggregate snapshot timeout.
    stale_link = write({**base, 'generated_at': time.time_ns() - 2_500_000_000})['network'][0]
    assert stale_link['quality'] == 'UNKNOWN' and stale_link['passed'] is False
