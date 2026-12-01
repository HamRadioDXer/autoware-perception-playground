#!/usr/bin/env python3
"""Real EXP04 acceptance through HTTP + the actual ROS/Kalibr worker.

Run with the backend virtualenv. Uses an isolated temporary database/data root,
streams the source bag without changing it, and retains only small reports.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import httpx
import yaml


PLATFORM = Path(__file__).resolve().parents[1]


def write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bag", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=PLATFORM / "data" / "verification" / datetime.now().strftime("exp04-%Y%m%d-%H%M%S"))
    args = parser.parse_args()
    source = args.bag.resolve()
    metadata = yaml.safe_load((source / "metadata.yaml").read_text())["rosbag2_bagfile_information"]
    names = ["metadata.yaml", *metadata["relative_file_paths"]]
    if any(Path(name).name != name for name in names):
        raise ValueError("Expected flat bag storage filenames")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    temporary = Path(tempfile.mkdtemp(prefix="exp04-http-verification-"))
    print("Temporary verification root:", temporary, flush=True)
    summary = {"source_bag": str(source), "started_at": datetime.now(timezone.utc).isoformat(),
               "temporary_root": str(temporary), "real_vehicle_tested": False, "succeeded": False}
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    environment = dict(os.environ,
        APP_ENVIRONMENT="test", APP_DEMO_BOOTSTRAP="true", APP_JWT_SECRET=secrets.token_hex(32),
        APP_DATABASE_URL=f"sqlite:///{temporary / 'verification.db'}", APP_DATA_ROOT=str(temporary / "data"),
        APP_CONFIG_ROOT=str(PLATFORM / "configs"), APP_BAG_JOB_ROOT=str(temporary / "bag-jobs"),
        APP_REPORT_PDF_ENABLED="true", APP_BACKEND_PYTHON=sys.executable,
        PYTHONPATH=str(PLATFORM / "backend"), ROS_LOCALHOST_ONLY="1", ROS_DOMAIN_ID="219")
    server_log = (output / "http-server.log").open("wb")
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--app-dir", str(PLATFORM / "backend"),
                               "--host", "127.0.0.1", "--port", str(port)], env=environment,
                              stdout=server_log, stderr=subprocess.STDOUT)
    client = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=180)
    headers: dict[str, str] = {}

    def version_response(response):
        if response.headers.get('X-Calibration-Version'):
            headers['X-Calibration-Version'] = response.headers['X-Calibration-Version']
    client.event_hooks['response'].append(version_response)

    def api(method: str, path: str, payload=None, *, auth=None):
        response = client.request(method, "/api/v1" + path, json=payload, headers=headers if auth is None else auth)
        if response.status_code >= 400:
            raise RuntimeError(f"{method} {path}: {response.status_code} {response.text[:2000]}")
        return response.json()

    def run_worker(job: dict, base: str) -> dict:
        log_path = output / f"worker-{job['kind'].lower()}.log"
        print("Running real worker:", job["kind"], job["id"], flush=True)
        with log_path.open("wb") as logfile:
            worker = subprocess.Popen(["/bin/bash", str(PLATFORM / "scripts" / "start_calibration_worker.sh"), "--once"],
                                      env=environment, stdout=logfile, stderr=subprocess.STDOUT)
            deadline = time.monotonic() + 1850
            try:
                last_stage = None
                last_renew = time.monotonic()
                while worker.poll() is None:
                    if time.monotonic() > deadline:
                        raise TimeoutError("Acceptance worker timed out")
                    if time.monotonic() - last_renew > 20:
                        api("PUT", base + "/editor", {})
                        last_renew = time.monotonic()
                    current = api("GET", base + "/jobs/" + job["id"])
                    if current["stage"] != last_stage:
                        print(current["stage"], flush=True)
                        last_stage = current["stage"]
                    time.sleep(1)
                current = api("GET", base + "/jobs/" + job["id"])
                if worker.returncode != 0 or current["status"] != "SUCCEEDED":
                    write(output / f"failed-{job['kind'].lower()}.json", current)
                    raise RuntimeError(f"{job['kind']} failed: {current.get('error')}")
                write(output / f"{job['kind'].lower()}-job.json", current)
                return current
            finally:
                if worker.poll() is None:
                    worker.terminate()
                    worker.wait(timeout=20)

    try:
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError("Temporary backend did not start; see http-server.log")
            try:
                if client.get("/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(.2)
        else:
            raise RuntimeError("Temporary backend health check timed out")
        login = api("POST", "/auth/login", {"username": "student01", "password": "Student01!"})
        headers["Authorization"] = "Bearer " + login["access_token"]
        session = api("POST", "/experiments/EXP04/sessions", {})
        sid = session["id"]
        base = f"/sessions/{sid}/calibration"
        lease = api("POST", base + "/editor", {"kind":"web"})
        headers.update({'X-Calibration-Editor':lease['editor_token'],'X-Calibration-Version':str(lease['version'])})
        overview = api("GET", base)
        course = overview["course"]
        api("POST", base + "/configuration", {"model": course["model"], "board": course["board"]})
        dataset = api("POST", base + "/datasets", {"name": "真实Bag全链路验收", "files":
            [{"name": name, "size_bytes": (source / name).stat().st_size} for name in names]})
        did = dataset["id"]
        for index, name in enumerate(names):
            path = source / name
            print("Streaming upload:", name, path.stat().st_size, flush=True)
            with path.open("rb") as stream:
                response = client.put(f"/api/v1{base}/datasets/{did}/files/{index}",
                    content=iter(lambda: stream.read(1024 * 1024), b""),
                    headers={**headers, "Content-Length": str(path.stat().st_size), "Content-Type": "application/octet-stream"})
                if response.status_code != 200:
                    raise RuntimeError(f"Streaming upload failed: {response.status_code} {response.text}")
        dataset = api("POST", base + f"/datasets/{did}/commit", {})
        job = api("POST", base + f"/datasets/{did}/inspect", {"stream_id": dataset["streams"][0]["id"]})
        run_worker(job, base)
        inspected = api("GET", base + f"/datasets/{did}/frames")
        write(output / "frames.json", inspected)
        candidates = [frame["id"] for frame in inspected["frames"] if frame["split"] == "train"]
        if len(candidates) < 40:
            raise RuntimeError(f"Real data has only {len(candidates)} training frames after guarded holdout")
        selected = [candidates[round(index * (len(candidates) - 1) / 39)] for index in range(40)]
        api("PUT", base + "/workspace", {"dataset_id":did,"frame_ids":selected[:3],"step":"select"})
        api("DELETE", base + "/editor", {})
        headers.pop('X-Calibration-Editor',None)
        headers.pop('X-Calibration-Version',None)
        workspace=Path(os.environ.get('APP_KALIBR_WORKSPACE', '/home/wk/wk/cali_tools/kalibr-master'))
        qt_test=workspace/'build/kalibr_teaching_cpp/kalibr_teaching_mode_test'
        qt_env={**environment,'QT_QPA_PLATFORM':'offscreen','KALIBR_TEACHING_SMOKE_API':str(client.base_url).rstrip('/'),
                'KALIBR_TEACHING_SMOKE_USERNAME':'student01','KALIBR_TEACHING_SMOKE_PASSWORD':'Student01!',
                'KALIBR_TEACHING_SCREENSHOT':str(output/'qt-handoff.png')}
        with (output/'qt-handoff.log').open('wb') as log:
            qt=subprocess.run(['/bin/bash','-c','source /opt/ros/humble/setup.bash; source "$1/install/setup.bash"; exec "$2" realWorkspaceHandoff','test',str(workspace),str(qt_test)],env=qt_env,stdout=log,stderr=subprocess.STDOUT,timeout=90)
        if qt.returncode: raise RuntimeError('Qt real handoff failed; see qt-handoff.log')
        lease=api("POST",base+"/editor",{"kind":"web"})
        headers.update({'X-Calibration-Editor':lease['editor_token'],'X-Calibration-Version':str(lease['version'])})
        overview=api("GET",base)
        selected=overview['selection']['frame_ids']
        assert len(selected)==40
        job=next(j for j in overview['jobs'] if j['kind']=='CALIBRATE' and j['status']=='QUEUED')
        solved = run_worker(job, base)
        chart=api("GET",base+"/jobs/"+job['id']+"/plots")
        assert len(chart['training']) == 40 and len(chart['validation']) >= 10
        write(output/'web-plots.json',chart)
        for artifact in solved["result"]["artifacts"]:
            response = client.get(f"/api/v1{base}/jobs/{job['id']}/artifacts/{artifact['id']}", headers=headers)
            response.raise_for_status()
            (output / artifact["name"]).write_bytes(response.content)
        api("PUT", f"/sessions/{sid}/answers", {"answers": [{"question_id": key, "answer_text": answer}
            for key, answer in {"board_spacing": "b", "camera_model": "a", "coverage": "c", "reprojection": "b", "holdout": "a"}.items()]})
        overview = api("GET", base)
        write(output / "overview-before-submit.json", overview)
        submitted = api("POST", f"/sessions/{sid}/submit", {})
        repeated = api("POST", f"/sessions/{sid}/submit", {})
        if repeated["id"] != submitted["id"]:
            raise RuntimeError("Repeated submission was not idempotent")
        write(output / "submission.json", submitted)
        submission_id = submitted["id"]
        report = api("GET", f"/submissions/{submission_id}/report")
        write(output / "report-v1.json", report)
        for kind in ("html", "pdf"):
            url = report.get(kind + "_url")
            if not url:
                raise RuntimeError(f"Submission did not generate {kind} report: {report}")
            response = client.get(url, headers=headers)
            response.raise_for_status()
            (output / f"student-report-v{report['version']}.{kind}").write_bytes(response.content)
        teacher = api("POST", "/auth/login", {"username": "teacher01", "password": "Teacher01!"})
        teacher_headers = {"Authorization": "Bearer " + teacher["access_token"]}
        review = api("POST", f"/teacher/submissions/{submission_id}/review", {
            "final_score": overview["score"]["total"], "adjustment_reason": "真实数据验收复核，保留自动评分",
            "teacher_comment": "本次为隔离测试账号的端到端验收，测量值来自真实Kalibr和固定内参验证。"}, auth=teacher_headers)
        write(output / "teacher-review.json", review)
        reviewed_report = api("GET", f"/submissions/{submission_id}/report", auth=teacher_headers)
        if reviewed_report["version"] <= report["version"]:
            raise RuntimeError("Teacher review did not version the report")
        for kind in ("html", "pdf"):
            response = client.get(reviewed_report[kind + "_url"], headers=teacher_headers)
            response.raise_for_status()
            (output / f"teacher-report-v{reviewed_report['version']}.{kind}").write_bytes(response.content)
        summary.update(succeeded=True, session_id=sid, submission_id=submission_id,
            inspected=inspected["summary"], selection=selected, metrics=solved["result"]["metrics"],
            score=overview["score"], acceptance=overview["acceptance"],
            student_report=report, reviewed_report=reviewed_report,
            checks={"streaming_upload": True, "real_worker": True, "guarded_holdout": True,
                    "fixed_intrinsics_validation": True, "submission_idempotency": True,
                    "html_pdf": True, "teacher_review_report_version": True, "qt_web_handoff":True, "partial_draft":True, "plots_frame_mapping":True})
        print("ACCEPTANCE SUCCESS", json.dumps({"score": overview["score"]["total"], "acceptance": overview["acceptance"],
                                               "metrics": solved["result"]["metrics"]}, ensure_ascii=False), flush=True)
    except Exception as error:
        summary["error"] = str(error)
        raise
    finally:
        client.close()
        server.terminate()
        server.wait(timeout=10)
        server_log.close()
        # Runtime logs are small and useful when an acceptance assertion fails.
        jobs = temporary / "data" / "calibration" / "jobs"
        if jobs.exists():
            for path in jobs.glob("*/runtime.log"):
                shutil.copy2(path, output / f"runtime-{path.parent.name}.log")
        if summary["succeeded"]:
            shutil.rmtree(temporary)
            summary["temporary_materials_cleaned"] = True
            summary["material_note"] = "隔离测试数据库及大Bag/PNG副本已清理；保留下载的冻结报告、验证JSON、评分/验收摘要；原始源Bag未修改。"
        else:
            summary["temporary_materials_cleaned"] = False
        summary["finished_at"] = datetime.now(timezone.utc).isoformat()
        write(output / "acceptance-summary.json", summary)
        print("Saved acceptance evidence:", output, flush=True)


if __name__ == "__main__":
    main()
