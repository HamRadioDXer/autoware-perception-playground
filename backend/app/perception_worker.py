"""One durable EXP03/06/07 queue consumer; children share a killable process group."""

import argparse, errno, fcntl, json, logging, os, shutil, signal, subprocess, time
from pathlib import Path
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from .config import get_settings
from .db import build_engine, build_session_factory
from .models import PerceptionJob, PerceptionDataset
from .calibration_worker import now, kill_group, process_identity
from .calibration_runtime import write_json


class PerceptionWorker:
    def __init__(self, settings):
        self.settings = settings
        self.root = settings.data_root / "perception"
        self.root.mkdir(parents=True, exist_ok=True)
        self.engine = build_engine(settings)
        self.sessions = build_session_factory(self.engine)
        self.stopping = False
        self.lock = None

    def acquire(self):
        self.lock = (self.root / "worker.lock").open("a+")
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def heartbeat(self, jid=None):
        try:
            write_json(
                self.root / "worker.json",
                {
                    "pid": os.getpid(),
                    "heartbeat_at": now().isoformat(),
                    "job_id": jid,
                    "status": "stopping" if self.stopping else "running",
                },
            )
        except OSError:
            # The database remains authoritative. A full output filesystem must
            # not replace a durable terminal state with a dead queue consumer.
            logging.exception("Cannot write perception worker heartbeat")

    def fail(self, db, j, status, error):
        if j.kind.startswith("METEOR_"):
            from .services.meteor import MeteorService
            MeteorService(self.settings).fail_job(db, j, status, str(error))
            return
        if j.kind.startswith("VISION_"):
            from .services.vision import VisionService

            VisionService(self.settings).fail_job(db, j, status, str(error))
            return
        j.status = status
        j.error = str(error)[:2000]
        j.stage = j.error[:255]
        j.completed_at = now()
        if j.kind in ("INSPECT", "IMPORT", "PCD_IMPORT"):
            ds = db.get(PerceptionDataset, j.dataset_id)
            if ds:
                ds.status = "INTERRUPTED" if status == "INTERRUPTED" else "FAILED"
                ds.error = j.error

    def recover(self):
        with self.sessions() as db:
            for j in db.scalars(
                select(PerceptionJob).where(PerceptionJob.status == "RUNNING")
            ):
                try:
                    p = json.loads(
                        (self.root / "jobs" / j.id / "process.json").read_text()
                    )
                    if process_identity(p["pid"]) == p["identity"]:
                        kill_group(p["pid"])
                except (OSError, ValueError, KeyError):
                    pass
                self.fail(
                    db, j, "INTERRUPTED", "工作进程重启，原任务已中断；可以重新运行"
                )
            db.commit()

    def run_once(self):
        with self.sessions() as db:
            j = db.scalar(
                select(PerceptionJob)
                .where(PerceptionJob.status == "QUEUED")
                .order_by(PerceptionJob.created_at, PerceptionJob.id)
                .limit(1)
            )
            if not j:
                self.heartbeat()
                return False
            if j.cancel_requested:
                self.fail(db, j, "CANCELLED", "任务在开始前取消")
                db.commit()
                return True
            j.status = "RUNNING"
            j.started_at = j.heartbeat_at = now()
            j.stage = "准备算法环境"
            jid = j.id
            payload = dict(j.payload_json)
            db.commit()
        self.execute(jid, payload)
        return True

    def execute(self, jid, payload):
        directory = self.root / "jobs" / jid
        payload.update(
            {
                "autoware_root": str(self.settings.perception_autoware_root),
                "model_root": str(self.settings.perception_model_root),
                "cache_root": str(self.root / "engines"),
            }
        )
        meteor = payload.get("kind", "").startswith("METEOR_")
        if meteor:
            payload.update(runtime_bin=str(self.settings.meteor_runtime_bin),
                plugin_root=str(self.settings.meteor_plugin_root),
                cache_root=str(self.settings.data_root / "meteor-cache"),
                free_disk_bytes=self.settings.meteor_free_disk_bytes,
                cache_limit_bytes=self.settings.meteor_cache_limit_bytes)
        vision = payload.get("kind", "").startswith("VISION_")
        fusion = payload.get("kind") in ("FUSION_RUN", "FUSION_ASSESS")
        if vision:
            payload["ufld_root"] = str(self.settings.vision_ufld_root)
        request = directory / "request.json"
        result = directory / "result.json"
        script = (
            Path(__file__).resolve().parents[2]
            / ("scripts/start_meteor_runtime.sh" if meteor else "scripts/start_fusion_runtime.sh" if fusion else "scripts/start_vision_runtime.sh" if vision else "scripts/start_perception_runtime.sh")
        )
        proc = None
        terminal = None
        started = time.monotonic()
        try:
            if meteor:
                from .meteor_course import sandbox_ready
                ready, reason = sandbox_ready(self.settings)
                if not ready:
                    raise ValueError(reason)
            if vision and shutil.disk_usage(self.root).free < 256 * 1024**2:
                raise OSError(errno.ENOSPC, "视觉任务需要至少 256 MiB 可用磁盘空间")
            directory.mkdir(parents=True, exist_ok=True)
            write_json(request, payload)
            with (directory / "runtime.log").open("wb") as log:
                env = {
                    **os.environ,
                    "APP_PERCEPTION_RUNTIME_MODULE": (
                        "app.pointcloud_import_runtime"
                        if payload["kind"] == "PCD_IMPORT"
                        else "app.pointcloud_runtime"
                        if payload["kind"] in ("PC_RUN", "PC_ASSESS")
                        else "app.perception_preprocessing_runtime"
                        if payload["kind"] == "PREPROCESS"
                        else "app.perception_runtime"
                    ),
                    "APP_PERCEPTION_AUTOWARE_ROOT": str(
                        self.settings.perception_autoware_root
                    ),
                }
                if vision:
                    env["APP_VISION_PYTHON"] = str(self.settings.vision_python)
                    env["APP_VISION_MODEL_ROOT"] = str(self.settings.vision_model_root)
                    env["APP_VISION_CACHE_ROOT"] = str(self.settings.data_root / "vision-runtime-cache")
                proc = subprocess.Popen(
                    [
                        "/bin/bash",
                        str(script),
                        "--request",
                        str(request),
                        "--result",
                        str(result),
                    ],
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    env=env,
                )
                write_json(
                    directory / "process.json",
                    {"pid": proc.pid, "identity": process_identity(proc.pid)},
                )
                while proc.poll() is None:
                    with self.sessions() as db:
                        j = db.get(PerceptionJob, jid)
                        if self.stopping:
                            terminal = ("INTERRUPTED", "工作进程关闭，任务已中断")
                        elif j.cancel_requested:
                            terminal = ("CANCELLED", "任务已取消")
                        elif (
                            time.monotonic() - started
                            > (self.settings.meteor_job_timeout_sec if meteor else self.settings.vision_job_timeout_sec if vision else self.settings.perception_job_timeout_sec)
                        ):
                            terminal = ("TIMED_OUT", "任务超过允许执行时间")
                        if terminal:
                            kill_group(proc.pid)
                            break
                        try:
                            stage = json.loads((directory / "stage.json").read_text())
                            j.stage = stage["stage"][:255]
                            j.progress = int(stage.get("progress", 0))
                            if vision:
                                details = {key: stage[key] for key in ("history", "epoch", "epochs", "elapsed_sec", "eta_sec") if key in stage}
                                if details:
                                    j.result_json = {**(j.result_json or {}), **details}
                        except (OSError, ValueError, KeyError):
                            pass
                        j.heartbeat_at = now()
                        db.commit()
                    self.heartbeat(jid)
                    time.sleep(0.5)
                proc.wait()
            with self.sessions() as db:
                j = db.get(PerceptionJob, jid)
                if terminal:
                    self.fail(db, j, *terminal)
                elif j.cancel_requested:
                    self.fail(db, j, "CANCELLED", "任务已取消")
                else:
                    if meteor and result.exists() and result.stat().st_size > 16 * 1024**2:
                        raise ValueError("METEOR 运行结果清单超过允许大小，不能作为完成证据")
                    response = (
                        json.loads(result.read_text())
                        if result.exists()
                        else {
                            "ok": False,
                            "error": f"算法进程异常退出 {proc.returncode}，请检查任务日志",
                        }
                    )
                    if response.get("ok") and proc.returncode == 0:
                        from .services.perception import PerceptionService

                        j.completed_at = now()
                        svc = PerceptionService(self.settings)
                        if meteor:
                            from .services.meteor import MeteorService
                            svc = MeteorService(self.settings)
                        elif fusion:
                            from .services.fusion import FusionService
                            svc = FusionService(self.settings)
                        elif vision:
                            from .services.vision import VisionService

                            svc = VisionService(self.settings)
                        elif payload.get("experiment_code") == "EXP03":
                            from .services.pointcloud import PointCloudService
                            svc = PointCloudService(self.settings)
                        svc.complete_job(db, j, response["result"])
                    else:
                        self.fail(
                            db, j, "FAILED", response.get("error", "任务执行失败")
                        )
                db.commit()
        except Exception as e:
            logging.exception("Perception job %s", jid)
            with self.sessions() as db:
                j = db.get(PerceptionJob, jid)
                error = "DISK_FULL: 磁盘空间不足，任务未完成" if isinstance(e, OSError) and e.errno == errno.ENOSPC else str(e)
                if j.cancel_requested:
                    self.fail(db, j, "CANCELLED", "任务已取消")
                else:
                    self.fail(db, j, "FAILED", error)
                db.commit()
        finally:
            if proc is not None:
                kill_group(proc.pid)
                proc.wait(timeout=5)
            self.heartbeat()

    def run(self, once=False):
        self.acquire()
        try:
            needs_recovery = True
            while not self.stopping:
                try:
                    if needs_recovery:
                        self.recover()
                        needs_recovery = False
                    worked = self.run_once()
                except OperationalError as exc:
                    if once or not any(
                        text in str(exc.orig).lower()
                        for text in (
                            "database is locked",
                            "database table is locked",
                            "database is busy",
                        )
                    ):
                        raise
                    logging.warning(
                        "Database busy; queue will retry after the writer finishes"
                    )
                    # A commit may have failed after claiming a job. Recover its
                    # durable state before accepting another job, never leave it RUNNING.
                    needs_recovery = True
                    self.heartbeat()
                    time.sleep(1)
                    continue
                if once:
                    break
                if not worked:
                    time.sleep(1)
        finally:
            self.stopping = True
            self.heartbeat()
            self.lock.close()
            self.engine.dispose()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--once", action="store_true")
    a = p.parse_args()
    w = PerceptionWorker(get_settings())
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: setattr(w, "stopping", True))
    w.run(a.once)


if __name__ == "__main__":
    main()
