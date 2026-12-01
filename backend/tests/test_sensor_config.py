"""EXP02 policy tests replace only the trusted runtime, never browser evidence."""
import copy
import json
import os
from pathlib import Path
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.config import Settings
from app.main import create_app
from app.models import ExperimentSession, Student, User
from app.security import hash_password
from app.sensor_config_models import SensorConfigOperation, DeviceResourceLease
from app.services.sensor_config import SensorConfigurationService, acquire_capture_resources, release_capture_resources, resource_keys, operation_out
from app.sensor_config_worker import SensorConfigWorker

ROOT = Path(__file__).resolve().parents[2]

def test_operation_timestamps_preserve_utc_in_browser_serialization():
    operation = SimpleNamespace(
        id="operation", sensor="camera", action="baseline", mode="simulation",
        status="SUCCEEDED", stage="completed", workspace_version=1,
        payload_json={}, result_json={}, error=None, evidence_id=1,
        created_at=datetime(2026, 10, 16, 3, 15),
        started_at=datetime(2026, 10, 16, 11, 15, 1, tzinfo=timezone(timedelta(hours=8))),
        completed_at=None,
    )
    result = operation_out(operation)
    assert result["created_at"] == "2026-10-16T03:15:00+00:00"
    assert result["started_at"] == "2026-10-16T03:15:01+00:00"
    assert result["completed_at"] is None
    local = datetime.fromisoformat(result["created_at"]).astimezone(timezone(timedelta(hours=8)))
    assert local.hour == 11

@pytest.fixture
def exp02(tmp_path):
    settings = Settings(environment="test", database_url=f"sqlite:///{tmp_path}/test.db", data_root=tmp_path/"data", config_root=ROOT/"configs", report_pdf_enabled=False, demo_bootstrap=True)
    app = create_app(settings)
    with TestClient(app) as client:
        def login(name, password):
            response = client.post("/api/v1/auth/login", json={"username": name, "password": password})
            assert response.status_code == 200, response.text
            return {"Authorization": "Bearer " + response.json()["access_token"]}
        h = login("student01", "Student01!")
        t = login("teacher01", "Teacher01!")
        response = client.post("/api/v1/experiments/EXP02/sessions", json={}, headers=h)
        assert response.status_code == 200, response.text
        sid = response.json()["id"]
        base = f"/api/v1/sessions/{sid}/sensor-config"
        yield client, app, settings, sid, h, t, base

def save_mode(env, mode="simulation"):
    client, _, _, _, h, _, base = env
    workspace = client.get(base, headers=h).json()["workspace"]
    response = client.put(base+"/workspace", json={**workspace, "mode": mode}, headers=h)
    assert response.status_code == 200, response.text
    return response.json()

def finish(env, sensor, action, *, poor=False):
    client, app, settings, sid, h, _, base = env
    version = client.get(base, headers=h).json()["workspace"]["version"]
    response = client.post(base+"/"+action, json={"sensor": sensor, "version": version}, headers=h)
    assert response.status_code == 200, response.text
    oid = response.json()["id"]
    with app.state.session_factory() as db:
        o = db.get(SensorConfigOperation, oid)
        o.status = "RUNNING"
        o.started_at = datetime.now(timezone.utc)
        p = o.payload_json["parameters"]
        streams = (sensor,) if sensor != "navigation" else ("imu", "gnss")
        observation = {}
        for stream in streams:
            hz = p.get("output_hz", p.get(stream+"_output_hz", 10))
            observation[stream] = {"sample_count": 100, "valid_count": 100, "observed_hz": hz/2 if poor else hz,
                "source_hz": max(100, hz), "max_gap_sec": 1/hz, "duplicate_count": 0, "generation": oid}
            if stream == "lidar": observation[stream].update(point_count=100, excluded_count=50, min_distance=p["min_range"], max_distance=p["max_range"])
        directory = settings.data_root/"sensor_config"/"operations"/oid
        directory.mkdir(parents=True)
        (directory/"observation.json").write_text(json.dumps(observation))
        result = {"operation_id": oid, "mode": o.mode, "sensor": sensor, "action": action,
            "readback": copy.deepcopy(p), "observation": observation, "baseline": o.payload_json["baseline"],
            "restored": action == "restore", "source": "ros2_simulation", "verification_complete": True,
            "passed": True, "generation": oid, "checks": [{"id": "lineage", "passed": True}],
            "artifacts": [{"id": "observation", "path": "observation.json", "kind": "json"}]}
        SensorConfigurationService(settings).complete_operation(db, o, result)
        db.commit()
    return oid

def chain(env, poor=False):
    save_mode(env)
    for resource in ("camera", "lidar", "navigation"):
        finish(env, resource, "baseline")
        finish(env, resource, "apply", poor=poor)
        finish(env, resource, "restore")

def answer(env):
    client, app, settings, sid, h, _, _ = env
    with app.state.session_factory() as db:
        course = SensorConfigurationService(settings).course(db, db.get(ExperimentSession, sid))
    answers = [{"question_id": q["id"], "answer_text": str(q.get("correct", "根据实测数据分析配置、输出与恢复的关系。"))} for q in course["answers"]]
    response = client.put(f"/api/v1/sessions/{sid}/answers", json={"answers": answers}, headers=h)
    assert response.status_code == 200, response.text

def assessment(env):
    client, _, _, _, h, _, base = env
    version = client.get(base, headers=h).json()["workspace"]["version"]
    return client.post(base+"/assessment", json={"version": version}, headers=h)

def test_course_strict_input_permissions_and_hardware_gate(exp02):
    client, app, _, sid, h, teacher, base = exp02
    view = client.get(base, headers=h).json()
    assert "correct" not in json.dumps(view["course"])
    assert not view["capabilities"]["hardware"]["available"]
    assert client.post(base+"/apply", json={"sensor":"camera", "version":1, "score":100}, headers=h).status_code == 422
    assert client.put(base+"/workspace", json={**view["workspace"], "mode":"simulation", "node":"/unsafe"}, headers=h).status_code == 422
    assert client.put(base+"/workspace", json={**view["workspace"], "mode":"simulation"}, headers=teacher).status_code == 403
    assert client.get(base, headers=teacher).json()["can_edit"] is False
    with app.state.session_factory() as db:
        u = User(username="other-exp02", display_name="Other", role="student", enabled=True, password_hash=hash_password("Other123!"))
        db.add(u); db.flush(); db.add(Student(user_id=u.id, student_no="other-exp02")); db.commit()
    token = client.post("/api/v1/auth/login", json={"username":"other-exp02", "password":"Other123!"}).json()["access_token"]
    assert client.get(base, headers={"Authorization":"Bearer "+token}).status_code == 403
    workspace = save_mode(exp02, "hardware")
    r = client.post(base+"/baseline", json={"sensor":"camera", "version":workspace["version"]}, headers=h)
    assert r.status_code == 409 and "CAPABILITY_UNVERIFIED" in r.text
    assert client.put(base+"/workspace", json={**workspace, "mode":"simulation"}, headers=h).status_code == 409

def test_versions_bounds_and_same_parameters_not_change(exp02):
    client, _, _, _, h, _, base = exp02
    workspace = save_mode(exp02)
    invalid = copy.deepcopy(workspace)
    invalid["drafts"]["camera"]["output_hz"] = 100000
    assert client.put(base+"/workspace", json=invalid, headers=h).status_code == 422
    invalid = copy.deepcopy(workspace)
    invalid["drafts"]["lidar"] = {"min_range":50, "max_range":1}
    assert client.put(base+"/workspace", json=invalid, headers=h).status_code == 422
    assert client.post(base+"/baseline", json={"sensor":"camera", "version":workspace["version"]-1}, headers=h).status_code == 409
    finish(exp02, "camera", "baseline")
    workspace["drafts"]["camera"]["output_hz"] = 15
    changed = client.put(base+"/workspace", json=workspace, headers=h).json()
    r = client.post(base+"/apply", json={"sensor":"camera", "version":changed["version"]}, headers=h)
    assert r.status_code == 422 and "NO_PARAMETER_CHANGE" in r.text

def test_complete_submission_answers_refresh_freeze_and_teacher_report(exp02):
    client, app, _, sid, h, teacher, base = exp02
    chain(exp02)
    assessed = assessment(exp02)
    assert assessed.status_code == 200, assessed.text
    assert assessed.json()["verification_complete"] and assessed.json()["score"]["total"] == 90
    answer(exp02)
    view = client.get(base, headers=h).json()
    assert view["score"]["total"] == view["acceptance"]["score"]["total"] == 100
    assert view["acceptance"]["passed"] and not view["acceptance"]["stale"]
    r = client.post(f"/api/v1/sessions/{sid}/submit", json={}, headers=h)
    assert r.status_code == 200, r.text
    assert client.post(f"/api/v1/sessions/{sid}/submit", json={}, headers=h).json()["id"] == r.json()["id"]
    assert client.put(base+"/workspace", json=view["workspace"], headers=h).status_code == 409
    frozen = client.get(base, headers=h).json()
    assert frozen["score"]["total"] == 100 and not frozen["can_edit"]
    detail = client.get(f"/api/v1/teacher/sessions/{sid}", headers=teacher)
    assert detail.status_code == 200, detail.text
    assert detail.json()["sensor_config"]["score"]["total"] == 100
    retry = client.post(base+"/retry", json={}, headers=h)
    assert retry.status_code == 200, retry.text
    assert retry.json()["id"] != sid
    assert client.post(base+"/retry", json={}, headers=h).json()["id"] == retry.json()["id"]

def test_poor_observations_do_not_trust_runtime_passed_and_can_be_archived(exp02):
    client, _, _, sid, h, _, base = exp02
    chain(exp02, poor=True)
    answer(exp02)
    r = assessment(exp02)
    assert r.status_code == 200, r.text
    assert r.json()["verification_complete"] and not r.json()["passed"]
    assert r.json()["score"]["total"] == 70
    assert "输出频率" in json.dumps(r.json(), ensure_ascii=False)
    submitted = client.post(f"/api/v1/sessions/{sid}/submit", json={}, headers=h)
    assert submitted.status_code == 200, submitted.text

def test_changed_material_and_latest_failed_operation_reject_submission(exp02):
    client, app, settings, sid, h, _, base = exp02
    chain(exp02)
    answer(exp02)
    assert assessment(exp02).status_code == 200
    with app.state.session_factory() as db:
        o = db.scalar(select(SensorConfigOperation).where(SensorConfigOperation.session_id == sid, SensorConfigOperation.action == "apply"))
        artifact = settings.data_root/"sensor_config"/"operations"/o.id/o.result_json["artifacts"][0]["path"]
    artifact.write_text("tampered")
    r = client.post(f"/api/v1/sessions/{sid}/submit", json={}, headers=h)
    assert r.status_code == 422 and "MATERIAL_CHANGED" in r.text

def test_new_baseline_invalidates_previous_assessment_and_pending_work_blocks_submit(exp02):
    client, _, _, sid, h, _, base = exp02
    chain(exp02)
    answer(exp02)
    assert assessment(exp02).status_code == 200
    version = client.get(base, headers=h).json()["workspace"]["version"]
    queued = client.post(base+"/baseline", json={"sensor":"camera", "version":version}, headers=h)
    assert queued.status_code == 200, queued.text
    assert client.get(base, headers=h).json()["acceptance"]["stale"]
    submitted = client.post(f"/api/v1/sessions/{sid}/submit", json={}, headers=h)
    assert submitted.status_code == 409, submitted.text

@pytest.mark.skipif(os.getenv("RUN_EXP02_ROS") != "1", reason="requires local ROS2; set RUN_EXP02_ROS=1")
def test_real_worker_camera_observations_and_restoration(exp02):
    client, app, settings, sid, h, _, base = exp02
    save_mode(exp02)
    worker = SensorConfigWorker(settings)
    for action in ("baseline", "apply", "restore"):
        version = client.get(base, headers=h).json()["workspace"]["version"]
        response = client.post(base+"/"+action, json={"sensor":"camera", "version":version}, headers=h)
        assert response.status_code == 200, response.text
        oid = response.json()["id"]
        assert worker.run_once()
        result = client.get(base+f"/operations/{oid}", headers=h).json()
        assert result["status"] == "SUCCEEDED", result
        assert result["result"]["source"] == "ros2_simulation"
        assert result["result"]["observation"]["camera"]["sample_count"] >= 10
        assert result["result"]["artifacts"]
    view = client.get(base, headers=h).json()
    camera_items = [i for i in view["score"]["items"] if i["id"].startswith("camera_")]
    assert all(i["score"] == i["max_score"] for i in camera_items), camera_items
    with app.state.session_factory() as db:
        assert not list(db.scalars(select(DeviceResourceLease).where(DeviceResourceLease.session_id == sid)))

def test_shared_capture_locks_and_queued_cancel_recovery(exp02):
    client, app, settings, sid, h, _, base = exp02
    save_mode(exp02)
    with app.state.session_factory() as db:
        s = db.get(ExperimentSession, sid)
        acquire_capture_resources(db, s, "capture-one", ["camera"])
        db.commit()
    with app.state.session_factory() as db:
        s = db.get(ExperimentSession, sid)
        with pytest.raises(Exception): acquire_capture_resources(db, s, "capture-two", ["camera"])
        db.rollback()
        release_capture_resources(db, "capture-one"); db.commit()
    version = client.get(base, headers=h).json()["workspace"]["version"]
    operation = client.post(base+"/baseline", json={"sensor":"camera", "version":version}, headers=h).json()
    assert client.post(base+f"/operations/{operation['id']}/cancel", json={}, headers=h).status_code == 200
    worker = SensorConfigWorker(settings)
    assert worker.run_once()
    assert client.get(base+f"/operations/{operation['id']}", headers=h).json()["status"] == "CANCELLED"
    # A new queue must never be silently presented as running after a restart.
    with app.state.session_factory() as db:
        o = db.get(SensorConfigOperation, operation["id"])
        o.status = "RUNNING"; db.commit()
    worker.recover()
    assert client.get(base+f"/operations/{operation['id']}", headers=h).json()["status"] == "INTERRUPTED"

def test_idle_reservation_creates_restore_instead_of_expiring_dirty_lease(exp02):
    client, app, settings, sid, h, _, base = exp02
    save_mode(exp02)
    finish(exp02, "camera", "baseline")
    oid = finish(exp02, "camera", "apply")
    with app.state.session_factory() as db:
        o = db.get(SensorConfigOperation, oid)
        o.completed_at = datetime.now(timezone.utc)-timedelta(minutes=6)
        db.commit()
    worker = SensorConfigWorker(settings)
    assert worker.queue_idle_restores()
    with app.state.session_factory() as db:
        queued = db.scalar(select(SensorConfigOperation).where(SensorConfigOperation.session_id == sid, SensorConfigOperation.status == "QUEUED"))
        assert queued.action == "restore" and queued.payload_json["parameters"] == {"output_hz":15}
        assert queued.payload_json["automatic_restore"]
        assert db.scalar(select(DeviceResourceLease).where(DeviceResourceLease.operation_id == queued.id))

def test_worker_timeout_retains_recovery_reservation_without_fabricating_evidence(exp02, monkeypatch):
    client, app, settings, sid, h, _, base = exp02
    workspace = save_mode(exp02)
    operation = client.post(base+"/baseline", json={"sensor":"camera", "version":workspace["version"]}, headers=h).json()
    import app.sensor_config_worker as module
    class Process:
        pid = 99999999
        returncode = None
        def poll(self): return self.returncode
        def wait(self, timeout=None): return self.returncode
    process = Process()
    monkeypatch.setattr(module.subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(module, "kill_group", lambda *args: setattr(process, "returncode", -9))
    clock = iter(range(0, 100000, 1000))
    monkeypatch.setattr(module.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(module.time, "sleep", lambda *_: None)
    worker = SensorConfigWorker(settings)
    assert worker.run_once()
    with app.state.session_factory() as db:
        row = db.get(SensorConfigOperation, operation["id"])
        assert row.status == "TIMED_OUT" and row.evidence_id is None
        lease = db.scalar(select(DeviceResourceLease).where(DeviceResourceLease.operation_id == row.id))
        assert lease.status == "RECOVERY_REQUIRED"

def test_worker_single_consumer_lock_and_hardware_recovery_does_not_release(exp02):
    _, app, settings, sid, _, _, _ = exp02
    worker, duplicate = SensorConfigWorker(settings), SensorConfigWorker(settings)
    worker.acquire()
    try:
        with pytest.raises(BlockingIOError): duplicate.acquire()
    finally:
        worker.lock.close()
        if duplicate.lock: duplicate.lock.close()
    save_mode(exp02)
    oid = finish(exp02, "camera", "baseline")
    with app.state.session_factory() as db:
        operation = db.get(SensorConfigOperation, oid)
        operation.mode = "hardware"
        operation.status = "RUNNING"
        db.commit()
    worker.recover()
    with app.state.session_factory() as db:
        operation = db.get(SensorConfigOperation, oid)
        assert operation.status == "INTERRUPTED"
        lease = db.scalar(select(DeviceResourceLease).where(DeviceResourceLease.operation_id == oid))
        assert lease.status == "RECOVERY_REQUIRED"
