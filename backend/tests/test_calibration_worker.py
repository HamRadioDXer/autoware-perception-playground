from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import uuid

import pytest
from sqlalchemy import select

from app.calibration_worker import CalibrationWorker
from app.config import Settings
from app.db import init_db
from app.models import CalibrationDataset, CalibrationJob, Evidence, ExperimentSession, SessionStep, Student, User


def seed_worker(tmp_path, *, payload=None, status="QUEUED"):
    settings = Settings(environment="test", data_root=tmp_path / "data", database_url=f"sqlite:///{tmp_path / 'test.db'}",
                        report_pdf_enabled=False)
    worker = CalibrationWorker(settings)
    init_db(worker.engine)
    with worker.sessions() as db:
        user = User(username="worker-test", password_hash="unused", role="student", display_name="Worker Test")
        db.add(user)
        db.flush()
        student = Student(user_id=user.id, student_no="worker-001")
        db.add(student)
        db.flush()
        session = ExperimentSession(experiment_code="EXP04", student_id=student.id, status="READY", revision=1)
        db.add(session)
        db.flush()
        db.add(SessionStep(session_id=session.id, step_code="data", status="PENDING"))
        did, jid = uuid.uuid4().hex, uuid.uuid4().hex
        bag_path = settings.data_root / "calibration" / "datasets" / did / "upload"
        bag_path.parent.mkdir(parents=True)
        dataset = CalibrationDataset(id=did, session_id=session.id, name="test camera", source="upload", status="QUEUED",
                                     storage_path=str(bag_path), manifest_json={}, inspection_json={})
        db.add(dataset)
        db.flush()
        job = CalibrationJob(id=jid, session_id=session.id, dataset_id=did, kind="INSPECT", status=status,
                             revision=1, payload_json={"dataset_path": str(bag_path), **(payload or {})})
        db.add(job)
        db.commit()
    return worker, jid, did, bag_path


def test_single_worker_lock_and_running_job_recovery(tmp_path):
    worker, jid, did, _ = seed_worker(tmp_path, status="RUNNING")
    worker.acquire()
    other = CalibrationWorker(worker.settings)
    try:
        with pytest.raises(RuntimeError, match="already holds"):
            other.acquire()
        worker.recover()
        with worker.sessions() as db:
            assert db.get(CalibrationJob, jid).status == "INTERRUPTED"
            assert db.get(CalibrationDataset, did).status == "FAILED"
        assert json.loads((worker.root / "worker.json").read_text())["status"] == "running"
    finally:
        worker.lockfile.close()
        worker.engine.dispose()
        other.engine.dispose()


def test_cancelled_queued_job_never_launches_runtime(tmp_path):
    worker, jid, _, _ = seed_worker(tmp_path)
    with worker.sessions() as db:
        db.get(CalibrationJob, jid).cancel_requested = True
        db.commit()
    assert worker.run_once()
    with worker.sessions() as db:
        assert db.get(CalibrationJob, jid).status == "CANCELLED"
    assert not (worker.root / "jobs" / jid).exists()
    worker.engine.dispose()


def test_real_worker_ros_subprocess_completes_evidence(tmp_path):
    workspace = Path(os.environ.get("APP_KALIBR_WORKSPACE", "/home/wk/wk/cali_tools/kalibr-master"))
    if not (workspace / "install/setup.bash").is_file() or not Path("/opt/ros/humble/setup.bash").is_file():
        pytest.skip("ROS Humble/Kalibr runtime not installed")
    board = {"tagCols": 7, "tagRows": 7, "tagSize": .08, "tagSpacing": .3}
    worker, jid, did, source = seed_worker(tmp_path, payload={"course": {"board": board, "resolution": [128, 96]},
        "configuration": {"board": board}, "stream": {"name": "/test/image", "msg_type": "sensor_msgs/msg/Image"}})
    # Generate a real tiny SQLite3 rosbag in the managed dataset directory.
    script = """
import sys, rosbag2_py as rb
from sensor_msgs.msg import Image
from rclpy.serialization import serialize_message
w=rb.SequentialWriter()
w.open(rb.StorageOptions(uri=sys.argv[1],storage_id='sqlite3'),rb.ConverterOptions('cdr','cdr'))
w.create_topic(rb.TopicMetadata(name='/test/image',type='sensor_msgs/msg/Image',serialization_format='cdr'))
for i in range(3):
    m=Image();m.header.stamp.sec=10+3*i;m.height=96;m.width=128;m.step=128;m.encoding='mono8'
    m.data=bytes([i])*12288
    w.write('/test/image',serialize_message(m),(10+3*i)*1000000000)
del w
"""
    subprocess.run(["/bin/bash", "-c", 'source /opt/ros/humble/setup.bash; exec /usr/bin/python3 -c "$1" "$2"',
                    "test-bag", script, str(source)], check=True, timeout=20, capture_output=True)
    worker.run(once=True)
    with worker.sessions() as db:
        job, dataset = db.get(CalibrationJob, jid), db.get(CalibrationDataset, did)
        assert job.status == "SUCCEEDED", job.error
        assert job.completed_at and job.heartbeat_at
        assert dataset.status == "READY"
        assert dataset.inspection_json["summary"]["total_count"] == 3
        assert dataset.inspection_json["summary"]["detected_count"] == 0
        evidence = db.scalar(select(Evidence).where(Evidence.evidence_type == "CALIBRATION_DATASET"))
        assert evidence and evidence.source == "calibration_worker"
        assert db.scalar(select(SessionStep)).status == "COMPLETED"
        assert all(worker.root in Path(name).parents for name in dataset.inspection_json["file_hashes"])
    heartbeat = json.loads((worker.root / "worker.json").read_text())
    assert heartbeat["status"] == "stopped"
