"""Persistent CPU-only import consumer. Does not acquire the GPU resource lock."""

import argparse
import fcntl
import logging
import signal
import time
from sqlalchemy import select, update
from .config import get_settings
from .db import build_engine, build_session_factory
from .models import StudentImport, utcnow
from .services.roster import execute_import, expire_credentials
from .services.common import audit


class RosterWorker:
    def __init__(self, settings):
        self.settings = settings
        self.engine = build_engine(settings)
        self.sessions = build_session_factory(self.engine)
        self.stopping = False
        self.lock = None

    def acquire(self):
        root = self.settings.data_root / "roster-secrets"
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = (root / "worker.lock").open("a+")
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def recover(self):
        with self.sessions() as db:
            for b in db.scalars(
                select(StudentImport).where(StudentImport.status == "RUNNING")
            ):
                b.status = "INTERRUPTED"
                b.error = "服务重启，未提交的导入已中断，请重新检查后重试"
                audit(
                    db,
                    action="STUDENT_IMPORT_INTERRUPTED",
                    user_id=b.created_by,
                    detail={"batch_id": b.id},
                )
            expire_credentials(db)
            db.commit()

    def tick(self):
        with self.sessions() as db:
            expire_credentials(db)
            ident = db.scalar(
                select(StudentImport.id)
                .where(StudentImport.status == "QUEUED")
                .order_by(StudentImport.created_at)
                .limit(1)
            )
            if not ident:
                db.commit()
                return False
            changed = db.execute(
                update(StudentImport)
                .where(StudentImport.id == ident, StudentImport.status == "QUEUED")
                .values(status="RUNNING")
            )
            db.commit()
            if changed.rowcount != 1:
                return False
        started = time.monotonic()

        def stop():
            if time.monotonic() - started > 600:
                raise TimeoutError("名单导入超过 10 分钟，已回滚，可重试")
            return self.stopping

        try:
            execute_import(self.sessions, self.settings, ident, stop)
        except Exception as exc:
            with self.sessions() as db:
                b = db.get(StudentImport, ident)
                if b.status == "RUNNING":
                    b.status = (
                        "INTERRUPTED" if isinstance(exc, InterruptedError) else "FAILED"
                    )
                    b.error = (
                        str(exc)
                        if isinstance(exc, (InterruptedError, TimeoutError))
                        or hasattr(exc, "code")
                        else "导入失败，事务已回滚；请检查重复资料、存储空间或服务状态后重试"
                    )
                    b.completed_at = utcnow()
                    audit(
                        db,
                        action="STUDENT_IMPORT_FAILED",
                        user_id=b.created_by,
                        detail={"batch_id": ident, "error_type": type(exc).__name__},
                    )
                    db.commit()
        return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    w = RosterWorker(get_settings())
    w.acquire()
    w.recover()
    signal.signal(signal.SIGTERM, lambda *_: setattr(w, "stopping", True))
    signal.signal(signal.SIGINT, lambda *_: setattr(w, "stopping", True))
    while not w.stopping:
        try:
            worked = w.tick()
        except Exception:
            logging.error("Roster worker database unavailable; retrying")
            worked = False
        if args.once:
            break
        if not worked:
            time.sleep(1)


if __name__ == "__main__":
    main()
