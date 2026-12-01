import io
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from openpyxl import load_workbook
from app.config import Settings
from app.main import create_app
from app.models import (
    User,
    Student,
    StudentImport,
    Enrollment,
    CredentialExport,
    AcademicTerm,
    TeachingClass,
    ExperimentSession,
)
from app.roster_worker import RosterWorker
from app.roster_files import workbook_bytes
from app.security import verify_password


@pytest.fixture
def roster(tmp_path):
    settings = Settings(
        environment="test",
        database_url=f"sqlite:///{tmp_path}/db.sqlite",
        data_root=tmp_path / "data",
        bag_job_root=tmp_path / "bags",
        demo_bootstrap=True,
        report_pdf_enabled=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:

        def login(name="admin", password="Admin01!"):
            r = client.post(
                "/api/v1/auth/login", json=dict(username=name, password=password)
            )
            assert r.status_code == 200, r.text
            return {"Authorization": "Bearer " + r.json()["access_token"]}

        admin = login()
        teacher = login("teacher01", "Teacher01!")
        t = client.post(
            "/api/v1/admin/terms",
            headers=admin,
            json=dict(code="2026-1", name="2026 秋季", is_current=True),
        )
        assert t.status_code == 201, t.text
        c = client.post(
            "/api/v1/admin/teaching-classes",
            headers=admin,
            json=dict(term_id=t.json()["id"], code="A01", name="教学一班"),
        ).json()
        yield client, app, settings, admin, teacher, t.json(), c, login


def upload(ctx, rows=None):
    client, app, settings, h, _, t, c, _ = ctx
    content = workbook_bytes(
        ["学号", "姓名", "行政班"], rows or [["000123", "张三", "自动驾驶一班"]]
    )
    r = client.post(
        "/api/v1/admin/student-imports",
        headers=h,
        data={"term_id": t["id"], "teaching_class_id": c["id"]},
        files={"file": ("students.xlsx", content)},
    )
    assert r.status_code == 201, r.text
    return r.json()


def run_import(ctx, b):
    client, app, settings, h, *_ = ctx
    r = client.post(
        f"/api/v1/admin/student-imports/{b['id']}/confirm",
        headers=h,
        json={"fingerprint": b["fingerprint"]},
    )
    assert r.status_code == 200, r.text
    worker = RosterWorker(settings)
    assert worker.tick()
    out = client.get(f"/api/v1/admin/student-imports/{b['id']}", headers=h).json()
    assert out["status"] == "SUCCEEDED", out
    return out


def password(ctx, b):
    client, _, _, h, *_ = ctx
    r = client.get(
        "/api/v1/admin/credential-exports/" + b["credential_export_id"], headers=h
    )
    assert r.status_code == 200, r.text
    return load_workbook(io.BytesIO(r.content)).active["F2"].value


def test_import_login_duplicate_and_history(roster):
    client, app, settings, h, teacher, t, c, login = roster
    b = run_import(roster, upload(roster))
    pw = password(roster, b)
    assert len(pw) == 12
    initial = login("000123", pw)
    assert client.get("/api/v1/auth/me", headers=initial).json()["must_change_password"]
    assert (
        client.get("/api/v1/sessions", headers=initial).json()["code"]
        == "PASSWORD_CHANGE_REQUIRED"
    )
    assert client.get("/api/v1/admin/students", headers=teacher).status_code == 200
    assert (
        client.post(
            "/api/v1/admin/terms", headers=teacher, json=dict(code="bad", name="bad")
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/admin/credential-exports/" + b["credential_export_id"],
            headers=teacher,
        ).status_code
        == 403
    )
    changed = client.post(
        "/api/v1/auth/change-password",
        headers=initial,
        json=dict(current_password=pw, new_password="MyNewPassword!"),
    )
    assert changed.status_code == 200, changed.text
    student = {"Authorization": "Bearer " + changed.json()["access_token"]}
    assert client.get("/api/v1/auth/me", headers=initial).status_code == 401
    assert client.get("/api/v1/sessions", headers=student).status_code == 200
    session = client.post("/api/v1/experiments/EXP01/sessions", headers=student).json()
    assert session["teaching_context"]["class_name"] == "教学一班"
    duplicate = run_import(roster, upload(roster))
    assert (
        duplicate["summary"]["SKIP"] == 1 and duplicate["credential_export_id"] is None
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"username": "000123", "password": "MyNewPassword!"},
        ).status_code
        == 200
    )
    t2 = client.post(
        "/api/v1/admin/terms",
        headers=h,
        json=dict(code="2027-1", name="2027 春季", is_current=True),
    ).json()
    c2 = client.post(
        "/api/v1/admin/teaching-classes",
        headers=h,
        json=dict(term_id=t2["id"], code="B01", name="教学二班"),
    ).json()
    ctx2 = (*roster[:5], t2, c2, login)
    added = run_import(ctx2, upload(ctx2))
    assert added["summary"]["ENROLL"] == 1
    newer = client.post("/api/v1/experiments/EXP01/sessions", headers=student).json()
    assert newer["id"] != session["id"]
    assert (
        client.get(f"/api/v1/sessions/{session['id']}", headers=student).json()[
            "teaching_context"
        ]["class_name"]
        == "教学一班"
    )
    reset = client.post(
        "/api/v1/admin/students/2/reset-password",
        headers=h,
        json={"reason": "课堂忘记密码"},
    )
    assert reset.status_code == 200, reset.text
    assert client.get("/api/v1/auth/me", headers=student).status_code == 401


def test_conflicts_and_concurrent_preview(roster):
    c, app, settings, h, *_ = roster
    bad = upload(roster, [["001", "甲", ""], ["001", "乙", ""]])
    assert bad["summary"]["ERROR"] == 1
    assert (
        c.post(
            f"/api/v1/admin/student-imports/{bad['id']}/confirm",
            headers=h,
            json={"fingerprint": bad["fingerprint"]},
        ).status_code
        == 422
    )
    a = upload(roster)
    b = upload(roster)
    run_import(roster, a)
    assert (
        c.post(
            f"/api/v1/admin/student-imports/{b['id']}/confirm",
            headers=h,
            json={"fingerprint": b["fingerprint"]},
        ).status_code
        == 409
    )
    fresh = c.post(f"/api/v1/admin/student-imports/{b['id']}/recheck", headers=h).json()
    assert fresh["summary"]["SKIP"] == 1
    run_import(roster, fresh)
    with app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Student)) == 2


def test_failure_recovery_and_export_expiry(roster):
    c, app, settings, h, *_ = roster
    b = upload(roster)
    with app.state.session_factory() as db:
        db.get(StudentImport, b["id"]).status = "RUNNING"
        db.commit()
    w = RosterWorker(settings)
    w.recover()
    assert (
        c.get(f"/api/v1/admin/student-imports/{b['id']}", headers=h).json()["status"]
        == "INTERRUPTED"
    )
    out = run_import(roster, b)
    with app.state.session_factory() as db:
        e = db.get(CredentialExport, out["credential_export_id"])
        e.expires_at -= timedelta(days=2)
        db.commit()
    assert (
        c.get(
            "/api/v1/admin/credential-exports/" + out["credential_export_id"], headers=h
        ).json()["code"]
        == "CREDENTIALS_EXPIRED"
    )
    with app.state.session_factory() as db:
        assert db.get(CredentialExport, out["credential_export_id"]).ciphertext is None


def test_parser_and_teacher_readonly(roster):
    c, app, settings, h, teacher, t, cl, login = roster
    duplicate = upload(roster, [["000001", "小明", ""], ["000001", "小明", ""]])
    assert duplicate["summary"]["DUPLICATE"] == 1
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["学号", "姓名"])
    ws.append([123, "数字学号"])
    ws.append(["=1+1", "公式"])
    out = io.BytesIO()
    wb.save(out)
    r = c.post(
        "/api/v1/admin/student-imports",
        headers=h,
        data={"term_id": t["id"], "teaching_class_id": cl["id"]},
        files={"file": ("a.xlsx", out.getvalue())},
    ).json()
    assert r["summary"]["ERROR"] == 2
    student = login("student01", "Student01!")
    assert c.get("/api/v1/teacher/students", headers=student).status_code == 403
    assert c.get("/api/v1/admin/student-imports", headers=teacher).status_code == 403


def test_transfer_archive_and_atomic_rollback(roster, monkeypatch):
    c, app, settings, h, teacher, t, cl, login = roster
    b = run_import(roster, upload(roster))
    pw = password(roster, b)
    temp = login("000123", pw)
    token = c.post(
        "/api/v1/auth/change-password",
        headers=temp,
        json=dict(current_password=pw, new_password="NewPass123!"),
    ).json()["access_token"]
    sh = {"Authorization": "Bearer " + token}
    original = c.post("/api/v1/experiments/EXP01/sessions", headers=sh).json()
    cl2 = c.post(
        "/api/v1/admin/teaching-classes",
        headers=h,
        json=dict(term_id=t["id"], code="A02", name="教学二班"),
    ).json()
    assert (
        c.post(
            "/api/v1/admin/students/2/transfer",
            headers=h,
            json=dict(teaching_class_id=cl2["id"], reason="调课"),
        ).status_code
        == 200
    )
    fresh = c.post("/api/v1/experiments/EXP01/sessions", headers=sh).json()
    assert fresh["id"] != original["id"]
    c.patch(
        "/api/v1/admin/teaching-classes/" + str(cl2["id"]),
        headers=h,
        json={"archived": True},
    )
    assert c.post("/api/v1/experiments/EXP01/sessions", headers=sh).status_code == 422
    assert (
        c.get("/api/v1/sessions/" + str(original["id"]), headers=sh).status_code == 200
    )
    pending = upload(roster, [["009999", "回滚学生", ""]])
    c.post(
        f"/api/v1/admin/student-imports/{pending['id']}/confirm",
        headers=h,
        json={"fingerprint": pending["fingerprint"]},
    )
    from app.services import roster as service

    def failed(*args):
        raise OSError("disk full")

    monkeypatch.setattr(service, "save_credentials", failed)
    assert RosterWorker(settings).tick()
    with app.state.session_factory() as db:
        assert db.scalar(select(Student).where(Student.student_no == "009999")) is None
        assert db.get(StudentImport, pending["id"]).status == "FAILED"


def test_password_gate_websocket_tickets_and_disabled_users(roster):
    from starlette.websockets import WebSocketDisconnect
    from app.models import WorkbenchLaunch, utcnow
    import hashlib

    c, app, settings, h, teacher, t, cl, login = roster
    b = run_import(roster, upload(roster))
    pw = password(roster, b)
    initial = login("000123", pw)
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect(
            "/ws/sessions/1", subprotocols=["bearer", initial["Authorization"][7:]]
        ):
            pass
    changed = c.post(
        "/api/v1/auth/change-password",
        headers=initial,
        json=dict(current_password=pw, new_password="Changed123!"),
    ).json()
    sh = {"Authorization": "Bearer " + changed["access_token"]}
    sid = c.post("/api/v1/experiments/EXP04/sessions", headers=sh).json()["id"]
    with app.state.session_factory() as db:
        student = db.scalar(select(Student).where(Student.student_no == "000123"))
        db.add(
            WorkbenchLaunch(
                id="qa-launch",
                user_id=student.user_id,
                session_id=sid,
                ticket_sha256=hashlib.sha256(b"qa-ticket").hexdigest(),
                expires_at=utcnow() + timedelta(minutes=1),
            )
        )
        db.commit()
    with c.websocket_connect(
        f"/ws/sessions/{sid}", subprotocols=["bearer", changed["access_token"]]
    ) as ws:
        ws.receive_json()
        c.post(
            "/api/v1/admin/students/2/reset-password",
            headers=h,
            json={"reason": "测试重置"},
        )
        with pytest.raises(WebSocketDisconnect):
            for _ in range(20):
                ws.receive_json()
    assert c.post(
        "/api/v1/auth/workbench/exchange", json={"ticket": "qa-ticket"}
    ).status_code in (401, 422)
    c.post(
        "/api/v1/admin/students/2/state",
        headers=h,
        json={"enabled": False, "reason": "测试停用"},
    )
    assert (
        c.post(
            "/api/v1/auth/login", json={"username": "000123", "password": "Changed123!"}
        ).status_code
        == 401
    )
    assert c.get("/api/v1/auth/me", headers=sh).status_code == 401


def test_import_size_limits_and_no_password_echo(roster):
    c, app, settings, h, teacher, t, cl, login = roster
    for name, data, expected in [
        ("a.csv", b"x" * (5 * 1024 * 1024 + 1), "FILE_TOO_LARGE"),
        ("a.xls", b"invalid", "FILE_FORMAT"),
        ("a.csv", ("学号,姓名\n" + "0001,甲\n" * 2001).encode(), "INVALID_CSV"),
    ]:
        r = c.post(
            "/api/v1/admin/student-imports",
            headers=h,
            data={"term_id": t["id"], "teaching_class_id": cl["id"]},
            files={"file": (name, data)},
        )
        assert r.status_code == 422, r.text
        assert r.json()["code"] == expected
    secret = "MustNotAppear!"
    r = c.post(
        "/api/v1/auth/change-password",
        headers=h,
        json={"current_password": secret, "new_password": "a"},
    )
    assert r.status_code == 422 and secret not in r.text and '"input"' not in r.text


def test_import_revalidates_after_queue_and_unique_class_membership(roster):
    c, app, settings, h, teacher, t, cl, login = roster
    b = upload(roster)
    c.post(
        f"/api/v1/admin/student-imports/{b['id']}/confirm",
        headers=h,
        json={"fingerprint": b["fingerprint"]},
    )
    c.patch(
        "/api/v1/admin/teaching-classes/" + str(cl["id"]),
        headers=h,
        json={"archived": True},
    )
    assert RosterWorker(settings).tick()
    with app.state.session_factory() as db:
        assert db.get(StudentImport, b["id"]).status == "FAILED"
        assert db.scalar(select(Student).where(Student.student_no == "000123")) is None


def test_real_worker_crash_recovers_without_partial_accounts(roster):
    import os, sys, subprocess, time

    c, app, settings, h, *_ = roster
    b = upload(roster, [[f"R{i:05d}", f"恢复测试{i}", ""] for i in range(20)])
    c.post(
        f"/api/v1/admin/student-imports/{b['id']}/confirm",
        headers=h,
        json={"fingerprint": b["fingerprint"]},
    )
    env = {
        **os.environ,
        "APP_ENVIRONMENT": "test",
        "APP_DATABASE_URL": settings.database_url,
        "APP_DATA_ROOT": str(settings.data_root),
        "PYTHONPATH": str(__import__("pathlib").Path(__file__).resolve().parents[1]),
    }
    worker = subprocess.Popen(
        [sys.executable, "-m", "app.roster_worker"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(200):
            with app.state.session_factory() as db:
                state = db.get(StudentImport, b["id"]).status
            if state == "RUNNING":
                break
            time.sleep(0.02)
        assert state == "RUNNING"
        worker.kill()
        worker.wait(timeout=5)
        subprocess.run(
            [sys.executable, "-m", "app.roster_worker", "--once"],
            env=env,
            timeout=15,
            check=True,
            capture_output=True,
        )
        with app.state.session_factory() as db:
            assert db.get(StudentImport, b["id"]).status == "INTERRUPTED"
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(Student)
                    .where(Student.student_no.like("R%"))
                )
                == 0
            )
        fresh = c.post(
            f"/api/v1/admin/student-imports/{b['id']}/recheck", headers=h
        ).json()
        result = run_import(roster, fresh)
        assert result["summary"]["CREATE"] == 20
    finally:
        if worker.poll() is None:
            worker.kill()
            worker.wait()


def test_migration_preserves_existing_accounts_and_legacy_sessions(tmp_path):
    import os, sys, sqlite3, subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    path = tmp_path / "old.db"
    env = {
        **os.environ,
        "APP_ENVIRONMENT": "test",
        "APP_DATABASE_URL": f"sqlite:///{path}",
        "PYTHONPATH": str(root),
    }
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0008"],
        cwd=root,
        env=env,
        capture_output=True,
        check=True,
    )
    from app.security import hash_password

    encoded = hash_password("Original123!")
    with sqlite3.connect(path) as db:
        db.execute(
            "insert into users(id,username,password_hash,role,display_name,enabled,created_at) values(1,'original',?,'student','原学生',1,'2026-01-01')",
            (encoded,),
        )
        db.execute(
            "insert into students(id,user_id,student_no,class_name) values(1,1,'001','原行政班')"
        )
        db.execute(
            "insert into experiment_sessions(id,experiment_code,student_id,status,revision,created_at,updated_at) values(1,'EXP01',1,'GRADED',1,'2026-01-01','2026-01-01')"
        )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=root,
        env=env,
        capture_output=True,
        check=True,
    )
    with sqlite3.connect(path) as db:
        assert db.execute(
            "select password_hash,must_change_password,token_version from users"
        ).fetchone() == (encoded, 0, 0)
        assert db.execute(
            "select class_name,roster_managed from students"
        ).fetchone() == ("原行政班", 0)
        assert db.execute(
            "select enrollment_id,teaching_context,status from experiment_sessions"
        ).fetchone() == (None, None, "GRADED")
        assert not db.execute("pragma foreign_key_check").fetchall()
