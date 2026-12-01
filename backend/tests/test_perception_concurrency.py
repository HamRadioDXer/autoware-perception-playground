from pathlib import Path
import sqlite3

from sqlalchemy.exc import OperationalError

from app.config import Settings
from app.db import build_engine
from app.perception_worker import PerceptionWorker


def test_report_write_does_not_block_queue_reader(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'concurrent.db'}", data_root=tmp_path
    )
    engine = build_engine(settings)
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE report_probe (id INTEGER, body TEXT)")
        connection.exec_driver_sql("INSERT INTO report_probe VALUES (1, 'committed')")
    writer = engine.connect()
    transaction = writer.begin()
    try:
        # Force dirty pages to spill, as a real multi-megabyte frozen report does.
        writer.exec_driver_sql("PRAGMA cache_size=8")
        writer.exec_driver_sql("UPDATE report_probe SET body=?", ("x" * 1024 * 1024,))
        reader = sqlite3.connect(tmp_path / "concurrent.db", timeout=0.1)
        try:
            assert reader.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            assert (
                reader.execute("SELECT body FROM report_probe").fetchone()[0]
                == "committed"
            )
        finally:
            reader.close()
    finally:
        transaction.rollback()
        writer.close()
        engine.dispose()


def test_worker_recovers_after_transient_database_lock(tmp_path, monkeypatch):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'worker.db'}", data_root=tmp_path
    )
    worker = PerceptionWorker(settings)
    calls = []
    monkeypatch.setattr(worker, "recover", lambda: calls.append("recover"))

    def poll():
        calls.append("poll")
        if calls.count("poll") == 1:
            raise OperationalError(
                "SELECT", {}, sqlite3.OperationalError("database is locked")
            )
        worker.stopping = True
        return False

    monkeypatch.setattr(worker, "run_once", poll)
    monkeypatch.setattr("app.perception_worker.time.sleep", lambda _: None)
    worker.run()
    assert calls == ["recover", "poll", "recover", "poll"]
    assert "stopping" in (tmp_path / "perception/worker.json").read_text()
