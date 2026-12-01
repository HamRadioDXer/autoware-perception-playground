#!/usr/bin/env python3
"""Real HTTP/worker classroom acceptance; always uses a new isolated database."""

import argparse
import concurrent.futures
import io
import json
import os
from pathlib import Path
import secrets
import socket
import statistics
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import httpx
from openpyxl import load_workbook
from app.roster_files import workbook_bytes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--students", type=int, default=500)
    parser.add_argument("--qt-smoke", action="store_true", help="Check the bundled native Kalibr client against the isolated API")
    args = parser.parse_args()
    if not 1 <= args.students <= 2000:
        parser.error("--students must be between 1 and 2000")
    qt_binary = ROOT / "vendor/kalibr/build/kalibr_teaching_cpp/kalibr_teaching_mode_test"
    if args.qt_smoke and not qt_binary.is_file():
        parser.error("Build the bundled Kalibr Qt test first")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if (out / "platform.db").exists():
        raise SystemExit(
            "Refusing to reuse an existing database; choose a new acceptance directory"
        )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    secret = secrets.token_urlsafe(24)
    env = {
        **os.environ,
        "APP_ENVIRONMENT": "test",
        "APP_DATABASE_URL": f"sqlite:///{out}/platform.db",
        "APP_DATA_ROOT": str(out / "data"),
        "APP_DEMO_BOOTSTRAP": "false",
        "APP_BOOTSTRAP_ADMIN_USERNAME": "qa-admin",
        "APP_BOOTSTRAP_ADMIN_PASSWORD": secret,
        "APP_JWT_SECRET": secrets.token_urlsafe(40),
        "APP_REPORT_PDF_ENABLED": "false",
        "APP_WORKBENCH_LAUNCH_ENABLED": "false",
        "APP_CONFIG_ROOT": str(ROOT / "configs"),
        "APP_BAG_JOB_ROOT": str(out / "bags"),
        "PYTHONPATH": str(ROOT / "backend"),
    }
    logfile = (out / "server.log").open("w")
    workerlog = (out / "worker.log").open("w")
    api = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        env=env,
        cwd=ROOT,
        stdout=logfile,
        stderr=subprocess.STDOUT,
    )
    worker = None
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(base + "/health", timeout=1)
                break
            except Exception:
                if api.poll() is not None:
                    raise RuntimeError("Acceptance API failed to start")
                time.sleep(0.2)
        else:
            raise TimeoutError("Acceptance API startup timed out")
        worker = subprocess.Popen(
            [sys.executable, "-m", "app.roster_worker"],
            env=env,
            cwd=ROOT,
            stdout=workerlog,
            stderr=subprocess.STDOUT,
        )
        with httpx.Client(base_url=base + "/api/v1", timeout=90) as client:
            token = (
                client.post(
                    "/auth/login", json={"username": "qa-admin", "password": secret}
                )
                .raise_for_status()
                .json()["access_token"]
            )
            client.headers["Authorization"] = "Bearer " + token
            term = (
                client.post(
                    "/admin/terms",
                    json={
                        "code": "QA-2026",
                        "name": "验收模拟学期",
                        "is_current": True,
                    },
                )
                .raise_for_status()
                .json()
            )
            rows = [
                [
                    f"QA{i:06d}",
                    f"模拟学生{i:03d}",
                    f"C{i//30+1:02d}",
                    f"验收教学班{i//30+1:02d}",
                    f"模拟行政班{i//60+1:02d}",
                ]
                for i in range(args.students)
            ]
            content = workbook_bytes(
                ["学号", "姓名", "教学班编号", "教学班名称", "行政班"], rows
            )
            start = time.monotonic()
            batch = (
                client.post(
                    "/admin/student-imports",
                    data={"term_id": str(term["id"])},
                    files={"file": ("synthetic-500.xlsx", content)},
                )
                .raise_for_status()
                .json()
            )
            preview_seconds = time.monotonic() - start
            assert (
                batch["summary"]["CREATE"] == args.students
                and batch["summary"]["ERROR"] == 0
            ), batch["summary"]
            client.post(
                "/admin/student-imports/" + batch["id"] + "/confirm",
                json={"fingerprint": batch["fingerprint"]},
            ).raise_for_status()
            duplicate_click = client.post(
                "/admin/student-imports/" + batch["id"] + "/confirm",
                json={"fingerprint": batch["fingerprint"]},
            ).raise_for_status()
            start = time.monotonic()
            while True:
                batch = (
                    client.get("/admin/student-imports/" + batch["id"])
                    .raise_for_status()
                    .json()
                )
                if batch["status"] not in ("QUEUED", "RUNNING"):
                    break
                if time.monotonic() - start > 650:
                    raise TimeoutError("Import exceeded limit")
                time.sleep(0.3)
            elapsed = time.monotonic() - start
            assert batch["status"] == "SUCCEEDED", batch
            data = (
                client.get("/admin/credential-exports/" + batch["credential_export_id"])
                .raise_for_status()
                .content
            )
            ws = load_workbook(io.BytesIO(data), read_only=True).active
            credentials = [
                (r[3], r[5]) for r in ws.iter_rows(min_row=2, values_only=True) if r[0]
            ]
            assert len(credentials) == args.students
            classes = client.get("/admin/teaching-classes").raise_for_status().json()
            assert (
                len(classes) == (args.students + 29) // 30
                and sum(c["count"] for c in classes) == args.students
            )
            repeat = (
                client.post(
                    "/admin/student-imports",
                    data={"term_id": str(term["id"])},
                    files={"file": ("repeat.xlsx", content)},
                )
                .raise_for_status()
                .json()
            )
            assert (
                repeat["summary"]["SKIP"] == args.students
                and repeat["summary"]["CREATE"] == 0
            )
            client.post(
                "/admin/student-imports/" + repeat["id"] + "/confirm",
                json={"fingerprint": repeat["fingerprint"]},
            ).raise_for_status()
            for _ in range(100):
                repeat = (
                    client.get("/admin/student-imports/" + repeat["id"])
                    .raise_for_status()
                    .json()
                )
                if repeat["status"] not in ("QUEUED", "RUNNING"):
                    break
                time.sleep(0.2)
            assert (
                repeat["status"] == "SUCCEEDED"
                and repeat["credential_export_id"] is None
            )

            qt_credentials = {}

            def student_flow(pair):
                username, password = pair
                with httpx.Client(base_url=base + "/api/v1", timeout=120) as c:
                    begin = time.monotonic()
                    res = (
                        c.post(
                            "/auth/login",
                            json={"username": username, "password": password},
                        )
                        .raise_for_status()
                        .json()
                    )
                    login_time = time.monotonic() - begin
                    assert res["user"]["must_change_password"]
                    old = res["access_token"]
                    c.headers["Authorization"] = "Bearer " + old
                    assert c.get("/sessions").status_code == 403
                    new_password = "Acceptance-" + secrets.token_urlsafe(12)
                    res = (
                        c.post(
                            "/auth/change-password",
                            json={
                                "current_password": password,
                                "new_password": new_password,
                            },
                        )
                        .raise_for_status()
                        .json()
                    )
                    c.headers["Authorization"] = "Bearer " + res["access_token"]
                    begin = time.monotonic()
                    for path in ("/auth/me", "/students/me/enrollments", "/sessions"):
                        c.get(path).raise_for_status()
                    read_time = time.monotonic() - begin
                    session = (
                        c.post("/experiments/EXP01/sessions").raise_for_status().json()
                    )
                    assert session["teaching_context"]["term_id"] == term["id"]
                    assert (
                        c.get(
                            "/auth/me", headers={"Authorization": "Bearer " + old}
                        ).status_code
                        == 401
                    )
                    if args.qt_smoke and username == credentials[0][0]:
                        qt_credentials.update(username=username, password=new_password)
                    return {
                        "login_seconds": login_time,
                        "read_three_endpoints_seconds": read_time,
                    }

            with concurrent.futures.ThreadPoolExecutor(max_workers=30) as pool:
                measurements = list(pool.map(student_flow, credentials[:30]))

            def stats(key):
                values = sorted(x[key] for x in measurements)
                return {
                    "mean": statistics.mean(values),
                    "p95": values[min(len(values) - 1, int(len(values) * 0.95))],
                    "max": max(values),
                }

            teacher = (
                client.get("/teacher/sessions", params={"term_id": term["id"]})
                .raise_for_status()
                .json()
            )
            assert teacher["total"] == min(args.students, 30)
            if args.qt_smoke:
                with (out / "qt-login.log").open("w") as qt_log:
                    subprocess.run(
                        [str(qt_binary), "realPlatformSmoke"],
                        env={**env, "QT_QPA_PLATFORM": "offscreen",
                             "KALIBR_TEACHING_SMOKE_API": base,
                             "KALIBR_TEACHING_SMOKE_USERNAME": qt_credentials["username"],
                             "KALIBR_TEACHING_SMOKE_PASSWORD": qt_credentials["password"]},
                        stdout=qt_log, stderr=subprocess.STDOUT, timeout=90, check=True,
                    )
            summary = {
                "status": "passed",
                "synthetic_roster": True,
                "students": args.students,
                "classes": len(classes),
                "preview_seconds": preview_seconds,
                "import_seconds": elapsed,
                "parallel_students": len(measurements),
                "login": stats("login_seconds"),
                "class_and_session_reads": stats("read_three_endpoints_seconds"),
                "repeat_skipped": repeat["summary"]["SKIP"],
                "experiment_sessions": teacher["total"],
                "same_batch_confirm_idempotent": True,
                "first_password_change_enforced": True,
                "old_token_rejected": True,
                "runtime": "real HTTP API and separate durable CPU import worker",
                "scope": "accounts and classroom records; no parallel algorithm workload",
                "qt_imported_student_login": "passed" if args.qt_smoke else "not_requested",
            }
            (out / "verification.json").write_text(
                json.dumps(summary, ensure_ascii=False, indent=2)
            )
            print(json.dumps(summary, ensure_ascii=False, indent=2))
    finally:
        for process in (worker, api):
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        logfile.close()
        workerlog.close()


if __name__ == "__main__":
    main()
