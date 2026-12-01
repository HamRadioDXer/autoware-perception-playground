"""Durable, single-process calibration job dispatcher.

ROS and Kalibr remain in an isolated system-Python subprocess. A process lock,
database heartbeats and explicit terminal states make restarts observable.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
import json
import logging
import os
from pathlib import Path
import signal
import subprocess
import time
from typing import Any

from sqlalchemy import select

from .calibration_runtime import write_json
from .config import Settings, get_settings
from .db import build_engine, build_session_factory
from .models import CalibrationDataset, CalibrationJob, LidarCameraScene


LOG = logging.getLogger("calibration_worker")


def now() -> datetime:
    return datetime.now(timezone.utc)


def process_identity(pid: int) -> str | None:
    try:
        # /proc stat's comm may itself contain whitespace and parentheses.
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return fields[19]  # field 22 (starttime), rest starts at field 3
    except (OSError, IndexError):
        return None


def kill_group(pid: int, sig: int = signal.SIGKILL) -> None:
    try:
        os.killpg(pid, sig)
    except ProcessLookupError:
        pass


class CalibrationWorker:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.root = settings.data_root / "calibration"
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "jobs").mkdir(exist_ok=True)
        self.engine = build_engine(settings)
        self.sessions = build_session_factory(self.engine)
        self.stopping = False
        self.lockfile = None

    def acquire(self) -> None:
        self.lockfile = (self.root / "worker.lock").open("a+")
        try:
            fcntl.flock(self.lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            self.lockfile.close()
            self.lockfile = None
            raise RuntimeError("A calibration worker already holds the process lock") from error

    def heartbeat(self, job_id: str | None = None) -> None:
        write_json(self.root / "worker.json", {"pid": os.getpid(), "heartbeat_at": now().isoformat(),
                                              "job_id": job_id, "status": "stopping" if self.stopping else "running"})

    def recover(self) -> None:
        with self.sessions() as db:
            jobs = db.scalars(select(CalibrationJob).where(CalibrationJob.status == "RUNNING")).all()
            for job in jobs:
                marker = self.root / "jobs" / job.id / "process.json"
                try:
                    process = json.loads(marker.read_text())
                    if process_identity(int(process["pid"])) == process["identity"]:
                        kill_group(int(process["pid"]))
                except (OSError, ValueError, KeyError):
                    pass
                self.fail(db, job, "INTERRUPTED", "标定工作进程重启，未完成任务已中断，可重新运行")
            db.commit()
        self.heartbeat()

    @staticmethod
    def fail(db: Any, job: CalibrationJob, status: str, message: str) -> None:
        job.status = status
        job.error = message[:2000]
        job.stage = message[:255]
        job.completed_at = now()
        job.heartbeat_at = now()
        if job.kind in {'CAPTURE', 'LC_CAPTURE'}:
            from .services.sensor_config import release_capture_resources
            release_capture_resources(db, job.id)
        if job.kind == 'LC_SCENE':
            scene = db.get(LidarCameraScene, job.payload_json.get('scene_id'))
            if scene:
                scene.status = status
                scene.evidence_json = {'error': message[:2000]}
        if job.dataset_id and job.kind in {"INSPECT", "CAPTURE", "LC_IMPORT", "LC_CAPTURE"}:
            dataset = db.get(CalibrationDataset, job.dataset_id)
            if dataset:
                dataset.status = "FAILED"
                dataset.error = message[:2000]

    def run_once(self) -> bool:
        with self.sessions() as db:
            job = db.scalars(select(CalibrationJob).where(CalibrationJob.status == "QUEUED")
                             .order_by(CalibrationJob.created_at, CalibrationJob.id).limit(1)).first()
            if job is None:
                self.heartbeat()
                return False
            if job.cancel_requested:
                self.fail(db, job, "CANCELLED", "任务在开始前取消")
                db.commit()
                return True
            job.status = "RUNNING"
            job.started_at = job.heartbeat_at = now()
            job.stage = "准备任务运行环境"
            job_id = job.id
            payload = dict(job.payload_json)
            payload["kind"] = job.kind
            payload["timeout_sec"] = self.settings.calibration_job_timeout_sec
            db.commit()
        self.execute(job_id, payload)
        return True

    def execute(self, job_id: str, payload: dict) -> None:
        directory = self.root / "jobs" / job_id
        directory.mkdir(parents=True, exist_ok=True)
        request_path, result_path = directory / "request.json", directory / "result.json"
        is_exp05 = payload.get("experiment_code") == "EXP05"
        script = Path(__file__).resolve().parents[2] / "scripts" / ("start_lidar_camera_runtime.sh" if is_exp05 else "start_calibration_worker.sh")
        write_json(request_path, payload)
        process = None
        terminal = None
        cancellation_started = None
        started = time.monotonic()
        try:
            if result_path.exists():
                raise RuntimeError("Task output already exists; refusing to reuse old results")
            with (directory / "runtime.log").open("wb") as logfile:
                process = subprocess.Popen(["/bin/bash", str(script), "--runtime", self.settings.calibration_python,
                    str(self.settings.fast_calib_workspace if is_exp05 else self.settings.kalibr_workspace), str(request_path), str(result_path)],
                    stdout=logfile, stderr=subprocess.STDOUT, start_new_session=True)
                write_json(directory / "process.json", {"pid": process.pid, "identity": process_identity(process.pid)})
                while process.poll() is None:
                    with self.sessions() as db:
                        job = db.get(CalibrationJob, job_id)
                        if job is None:
                            raise RuntimeError("Task was removed during execution")
                        if self.stopping:
                            terminal = ("INTERRUPTED", "标定工作进程关闭，任务已中断")
                        elif job.cancel_requested:
                            terminal = ("CANCELLED", "任务已取消")
                        elif time.monotonic() - started > self.settings.calibration_job_timeout_sec:
                            terminal = ("TIMED_OUT", "任务超过允许的执行时限")
                        if terminal:
                            (directory / "cancel").touch(exist_ok=True)
                            if cancellation_started is None:
                                cancellation_started = time.monotonic()
                            elif time.monotonic() - cancellation_started > 12:
                                kill_group(process.pid)
                        elif job.stop_requested and payload["kind"] in {"CAPTURE", "LC_CAPTURE"}:
                            (directory / "stop").touch(exist_ok=True)
                        stage_file = directory / "stage.json"
                        if stage_file.is_file():
                            try:
                                stage = json.loads(stage_file.read_text())
                                job.stage = str(stage.get("stage", job.stage))[:255]
                                if payload["kind"] in {"CAPTURE", "LC_CAPTURE"} and "frame_count" in stage:
                                    job.result_json = {"frame_count": int(stage["frame_count"]),
                                                       "elapsed_sec": round(time.monotonic() - started, 2),
                                                       **{key: stage[key] for key in ('board_detected', 'corner_count', 'marker_count', 'recognition_available') if key in stage},
                                                       **({"lidar_count": int(stage["lidar_count"])} if "lidar_count" in stage else {})}
                                elif payload["kind"] == "INSPECT" and "processed" in stage:
                                    job.result_json = {"processed": int(stage["processed"])}
                            except (OSError, ValueError):
                                pass
                        job.heartbeat_at = now()
                        db.commit()
                    self.heartbeat(job_id)
                    time.sleep(.5)
                process.wait()
            # Keep the capture reservation until every child in its process
            # group has stopped, including a recorder whose parent exited.
            kill_group(process.pid)
            if terminal:
                with self.sessions() as db:
                    job = db.get(CalibrationJob, job_id)
                    self.fail(db, job, *terminal)
                    db.commit()
                return
            if not result_path.is_file():
                raise RuntimeError(f"运行环境未产生结果（退出码 {process.returncode}），请检查工作进程日志")
            response = json.loads(result_path.read_text())
            with self.sessions() as db:
                job = db.get(CalibrationJob, job_id)
                if job.cancel_requested:
                    self.fail(db, job, "CANCELLED", "任务已取消")
                elif response.get("ok") is True and process.returncode == 0:
                    from .services.calibration_dispatch import calibration_service
                    result = response["result"]
                    job.result_json = result
                    job.status = "SUCCEEDED"
                    job.completed_at = job.heartbeat_at = now()
                    job.stage = "任务完成"
                    calibration_service(self.settings, payload.get("experiment_code", "EXP04")).complete_job(db, job, result)
                    if job.kind in {'CAPTURE', 'LC_CAPTURE'}:
                        from .services.sensor_config import release_capture_resources
                        release_capture_resources(db, job.id)
                else:
                    status = response.get("status", "FAILED")
                    if status not in {"FAILED", "CANCELLED", "TIMED_OUT"}:
                        status = "FAILED"
                    self.fail(db, job, status, str(response.get("error", "任务执行失败")))
                db.commit()
        except Exception as error:
            LOG.exception("Calibration job %s failed", job_id)
            if process is not None:
                kill_group(process.pid)
                process.wait(timeout=5)
            with self.sessions() as db:
                job = db.get(CalibrationJob, job_id)
                if job is not None:
                    self.fail(db, job, "FAILED", str(error))
                    db.commit()
        finally:
            # Solver extraction children inherit the runtime process group.
            # Reap them on every path, even if their parent already exited.
            if process is not None:
                kill_group(process.pid)
                process.wait(timeout=5)
            self.heartbeat()

    def run(self, once: bool = False) -> None:
        self.acquire()
        try:
            self.recover()
            while not self.stopping:
                worked = self.run_once()
                if once:
                    break
                if not worked:
                    time.sleep(1)
        finally:
            write_json(self.root / "worker.json", {"pid": os.getpid(), "heartbeat_at": now().isoformat(), "status": "stopped"})
            if self.lockfile:
                self.lockfile.close()
                self.lockfile = None
            self.engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    worker = CalibrationWorker(get_settings())
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: setattr(worker, "stopping", True))
    worker.run(once=args.once)


if __name__ == "__main__":
    main()
