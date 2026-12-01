#!/usr/bin/env python3
"""Run EXP02 through the real isolated ROS2 worker, without touching class records.

PYTHONPATH=backend .venv/bin/python scripts/verify_exp02_ros.py --output /tmp/exp02-verification
The output directory must be new. This is simulation evidence, not a hardware test.
"""
import argparse
import json
from pathlib import Path

from fastapi.testclient import TestClient
from app.config import Settings, load_yaml
from app.main import create_app
from app.sensor_config_worker import SensorConfigWorker


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action="store_true", help="Resume this isolated verification directory after a reporting failure")
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=args.resume)
    project = Path(__file__).resolve().parents[1]
    settings = Settings(environment="test", database_url=f"sqlite:///{root}/platform.db",
        data_root=root / "data", config_root=project / "configs", demo_bootstrap=True,
        report_pdf_enabled=True)
    app = create_app(settings)
    record = json.loads((root/"verification.json").read_text()) if args.resume else {"mode": "simulation", "hardware_verified": False, "operations": []}
    try:
        with TestClient(app) as client:
            def request(method, url, headers=None, **kw):
                r = client.request(method, url, headers=headers, **kw)
                assert r.status_code == 200, (url, r.status_code, r.text)
                return r.json()
            def login(name, password):
                result = request("POST", "/api/v1/auth/login", json={"username":name, "password":password})
                return {"Authorization":"Bearer " + result["access_token"]}
            student = login("student01", "Student01!")
            teacher = login("teacher01", "Teacher01!")
            sid = record.get("session_id") or request("POST", "/api/v1/experiments/EXP02/sessions", student, json={})["id"]
            record["session_id"] = sid
            base = f"/api/v1/sessions/{sid}/sensor-config"
            workspace = request("GET", base, student)["workspace"]
            if workspace["mode"] is None:
                workspace = request("PUT", base + "/workspace", student, json={**workspace, "mode":"simulation"})
            worker = SensorConfigWorker(settings)
            worker.acquire()
            for resource in ("camera", "lidar", "navigation"):
                for action in ("baseline", "apply", "restore"):
                    if any(o["sensor"] == resource and o["action"] == action and o["status"] == "SUCCEEDED" for o in record["operations"]):
                        continue
                    operation = request("POST", base + "/" + action, student,
                        json={"sensor":resource, "version":workspace["version"]})
                    assert worker.run_once()
                    operation = request("GET", base + "/operations/" + operation["id"], student)
                    record["operations"].append(operation)
                    print(json.dumps({"resource":resource,"action":action,"status":operation["status"],
                        "observation":{k:{field:v.get(field) for field in ("observed_hz","sample_count","max_gap_sec")}
                            for k,v in operation.get("result",{}).get("observation",{}).items()}}, ensure_ascii=False), flush=True)
                    assert operation["status"] == "SUCCEEDED", operation
            questions = load_yaml(settings.rule_file("EXP02"))["answers"]
            if not record.get("submission"):
                request("PUT", f"/api/v1/sessions/{sid}/answers", student, json={"answers":[
                    {"question_id":q["id"],"answer_text":str(q.get("correct", "实测对照了基线、参数读回、独立 ROS2 观测及恢复；仿真结果不代表实车验证。"))}
                    for q in questions]})
                record["assessment"] = request("POST", base + "/assessment", student, json={"version":workspace["version"]})
            assert record["assessment"]["verification_complete"], record["assessment"]
            submission = request("POST", f"/api/v1/sessions/{sid}/submit", student, json={})
            assert request("POST", f"/api/v1/sessions/{sid}/submit", student, json={})["id"] == submission["id"]
            record["submission"] = submission
            detail = request("POST", f"/api/v1/teacher/submissions/{submission['id']}/review", teacher,
                json={"final_score":record["assessment"]["score"]["total"], "adjustment_reason":"复核实际 ROS2 观测与恢复记录，维持自动分。", "teacher_comment":"隔离 ROS2 仿真验收：已检查四路实际观测、配置读回和恢复；AGX Orin 实机待现场核验。"})
            record["report"] = detail["report"]
            record["teacher_reviewed"] = True
            assert detail["report"]["status"] == "READY", detail["report"]
            response = client.put(base+"/workspace", json=workspace, headers=student)
            assert response.status_code == 409, response.text
            record["submitted_readonly"] = True
            record["success"] = bool(record["assessment"]["passed"])
            print(json.dumps({"score":record["assessment"]["score"]["total"],"passed":record["assessment"]["passed"], "report":record["report"]}, ensure_ascii=False), flush=True)
    finally:
        (root/"verification.json").write_text(json.dumps(record, ensure_ascii=False, indent=2))
    assert record.get("success"), "Observed quality did not pass; inspect verification.json without relaxing thresholds"


if __name__ == "__main__":
    main()
