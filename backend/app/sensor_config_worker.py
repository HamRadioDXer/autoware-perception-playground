"""Single durable EXP02 queue consumer with fail-closed recovery."""
from __future__ import annotations
import argparse
import fcntl
import json
import logging
import os
from pathlib import Path
import signal
import subprocess
import time
from sqlalchemy import select
from .config import get_settings
from .db import build_engine, build_session_factory
from .models import ExperimentSession
from .sensor_config_models import SensorConfigOperation, DeviceResourceLease
from .services.sensor_config import SensorConfigurationService, now, release_resources
from .services.calibration import lock_session
from .calibration_worker import process_identity, kill_group
from .calibration_runtime import write_json

LOG = logging.getLogger(__name__)

def stop_marker(path):
    """PID start-time fencing avoids signalling a reused process ID."""
    try:
        marker = json.loads(path.read_text())
        pid, identity = int(marker["pid"]), marker["identity"]
    except (OSError, ValueError, KeyError): return True
    if process_identity(pid) != identity: return True
    kill_group(pid)
    for _ in range(40):
        if process_identity(pid) != identity: return True
        try:
            if Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z": return True
        except OSError: return True
        time.sleep(.05)
    return False

class SensorConfigWorker:
    def __init__(self, settings):
        self.settings = settings
        self.root = settings.data_root / "sensor_config"
        (self.root / "operations").mkdir(parents=True, exist_ok=True)
        self.engine = build_engine(settings)
        self.sessions = build_session_factory(self.engine)
        self.service = SensorConfigurationService(settings)
        self.stopping = False
        self.lock = None

    def acquire(self):
        self.lock = (self.root / "worker.lock").open("a+")
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def heartbeat(self, operation_id=None):
        write_json(self.root / "worker.json", {"pid": os.getpid(), "heartbeat_at": now().isoformat(), "operation_id": operation_id, "status": "stopping" if self.stopping else "running"})

    def fail(self, db, operation, status, message, *, restored=False):
        operation.status = status
        operation.error = str(message)[:2000]
        operation.stage = str(message)[:255]
        operation.completed_at = operation.heartbeat_at = now()
        if restored:
            release_resources(db, operation_id=operation.id, verified_restored=True)
        else:
            for lease in db.scalars(select(DeviceResourceLease).where(DeviceResourceLease.operation_id == operation.id)):
                lease.status = "RECOVERY_REQUIRED"

    def recover(self):
        with self.sessions() as db:
            for operation in db.scalars(select(SensorConfigOperation).where(SensorConfigOperation.status == "RUNNING")):
                directory = self.root / "operations" / operation.id
                # Terminate both supervised runtime and independently grouped ROS source.
                stopped = all([stop_marker(directory / filename) for filename in ("process.json", "source_process.json")])
                self.fail(db, operation, "INTERRUPTED", "配置服务重启，原操作已中断；请重新执行并验证", restored=operation.mode == "simulation" and stopped)
            db.commit()
        self.heartbeat()

    def queue_idle_restores(self):
        """Restore abandoned reservations using the original observed baseline.

        Lease age never grants another user access to dirty hardware. An idle
        timeout creates a normal, auditable restore operation instead.
        """
        with self.sessions() as db:
            leases = list(db.scalars(select(DeviceResourceLease).where(DeviceResourceLease.owner_kind == "sensor_config", DeviceResourceLease.status == "HELD")))
            for lease in leases:
                previous = db.get(SensorConfigOperation, lease.operation_id)
                if previous is None or previous.status != "SUCCEEDED" or previous.action == "restore" or previous.completed_at is None:
                    continue
                completed = previous.completed_at.replace(tzinfo=now().tzinfo) if previous.completed_at.tzinfo is None else previous.completed_at
                idle_sec = previous.payload_json["course"].get("acceptance", {}).get("idle_restore_sec", 300)
                if (now() - completed).total_seconds() < idle_sec: continue
                if db.scalar(select(SensorConfigOperation.id).where(SensorConfigOperation.session_id == previous.session_id, SensorConfigOperation.status.in_({"QUEUED", "RUNNING"}))): continue
                lock_session(db, previous.session_id)
                session = db.get(ExperimentSession, previous.session_id)
                workspace = self.service.workspace(db, session)
                try:
                    queued = self.service.queue_operation(db, session, previous.sensor, "restore", workspace.version, session.student.user)
                    restored = db.get(SensorConfigOperation, queued["id"])
                    restored.stage = "闲置超时，自动恢复原配置"
                    restored.payload_json = {**restored.payload_json, "automatic_restore": True}
                    db.commit()
                    return True
                except Exception:
                    db.rollback()
                    LOG.exception("Could not schedule idle restore for %s", lease.resource_key)
                    return False
        return False

    def run_once(self):
        with self.sessions() as db:
            operation = db.scalar(select(SensorConfigOperation).where(SensorConfigOperation.status == "QUEUED").order_by(SensorConfigOperation.created_at, SensorConfigOperation.id).limit(1))
            if operation is None:
                self.heartbeat()
                return self.queue_idle_restores()
            if operation.cancel_requested:
                # No new driver was started, but an earlier apply may still own
                # the device. Keep its reservation until an explicit restore.
                self.fail(db, operation, "CANCELLED", "操作在执行前取消", restored=operation.mode == "simulation" or operation.action == "baseline")
                db.commit()
                return True
            operation.status = "RUNNING"
            operation.started_at = operation.heartbeat_at = now()
            operation.stage = "启动隔离配置与观测进程"
            oid, payload = operation.id, dict(operation.payload_json)
            db.commit()
        self.execute(oid, payload)
        return True

    def execute(self, oid, payload):
        directory = self.root / "operations" / oid
        directory.mkdir(parents=True, exist_ok=True)
        payload.update(output_dir=str(directory), cancel_path=str(directory / "cancel"))
        request, result = directory / "request.json", directory / "result.json"
        write_json(request, payload)
        script = Path(__file__).resolve().parents[2] / "scripts" / "start_sensor_config_worker.sh"
        process = None
        terminal, cancel_time = None, None
        start = time.monotonic()
        try:
            if result.exists(): raise RuntimeError("拒绝复用旧操作结果")
            with (directory / "runtime.log").open("wb") as log:
                process = subprocess.Popen(["/bin/bash", str(script), "--runtime", self.settings.sensor_config_python, str(request), str(result)], stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                write_json(directory / "process.json", {"pid": process.pid, "identity": process_identity(process.pid)})
                while process.poll() is None:
                    with self.sessions() as db:
                        operation = db.get(SensorConfigOperation, oid)
                        if self.stopping: terminal = ("INTERRUPTED", "配置服务关闭，操作中断")
                        elif operation.cancel_requested: terminal = ("CANCELLED", "操作已取消")
                        elif time.monotonic() - start > self.settings.sensor_config_job_timeout_sec: terminal = ("TIMED_OUT", "操作超过允许时限")
                        if terminal:
                            (directory / "cancel").touch(exist_ok=True)
                            cancel_time = cancel_time or time.monotonic()
                            if time.monotonic() - cancel_time > 15:
                                kill_group(process.pid)
                                stop_marker(directory / "source_process.json")
                                break
                        try:
                            stage = json.loads((directory / "stage.json").read_text())
                            operation.stage = str(stage.get("stage", operation.stage))[:255]
                        except (OSError, ValueError): pass
                        operation.heartbeat_at = now()
                        for lease in db.scalars(select(DeviceResourceLease).where(DeviceResourceLease.operation_id == oid)): lease.heartbeat_at = now()
                        db.commit()
                    self.heartbeat(oid)
                    time.sleep(.4)
                process.wait()
            with self.sessions() as db:
                operation = db.get(SensorConfigOperation, oid)
                response = json.loads(result.read_text()) if result.is_file() else {}
                data = response.get("result", response)
                verified_identity = data.get("operation_id") == oid and data.get("mode") == payload["mode"]
                if terminal:
                    if verified_identity and data.get("readback"):
                        self.service.complete_operation(db, operation, data)
                    self.fail(db, operation, terminal[0], terminal[1], restored=verified_identity and data.get("restored") is True)
                elif response.get("ok") is True and process.returncode == 0:
                    self.service.complete_operation(db, operation, data)
                else:
                    # Failure output may contain cleanup proof but is never graded.
                    if verified_identity: operation.result_json = data
                    self.fail(db, operation, "FAILED", data.get("reason", f"配置进程异常退出 {process.returncode}"), restored=verified_identity and data.get("restored") is True)
                db.commit()
        except Exception as error:
            LOG.exception("EXP02 operation failed: %s", oid)
            with self.sessions() as db:
                operation = db.get(SensorConfigOperation, oid)
                self.fail(db, operation, "FAILED", str(error))
                db.commit()
        finally:
            if process is not None:
                kill_group(process.pid)
                process.wait(timeout=5)
            stop_marker(directory / "source_process.json")
            self.heartbeat()

    def run(self, once=False):
        self.acquire()
        self.recover()
        try:
            while not self.stopping:
                worked = self.run_once()
                if once: break
                if not worked: time.sleep(.8)
        finally:
            if self.lock: self.lock.close()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    worker = SensorConfigWorker(get_settings())
    for sig in (signal.SIGTERM, signal.SIGINT): signal.signal(sig, lambda *_: setattr(worker, "stopping", True))
    worker.run(args.once)

if __name__ == "__main__": main()
