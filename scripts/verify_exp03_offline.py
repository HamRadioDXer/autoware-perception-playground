#!/usr/bin/env python3
"""Real native algorithm + HTTP student/teacher lifecycle in an isolated database."""

import os, sys, json, copy, time, hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from fastapi.testclient import TestClient
from app.config import Settings, load_yaml
from app.main import create_app
from app.services.calibration import file_hash
from app.pointcloud_course import defaults, REQUIRED
from app.perception_worker import PerceptionWorker
from app.models import PerceptionJob, ExperimentSession, User, Student, Report
from app.security import hash_password
from sqlalchemy import select


def main():
    output = (
        Path(sys.argv[1]).resolve()
        if len(sys.argv) > 1
        else ROOT / "data/verification/exp03-native"
    )
    output.mkdir(parents=True, exist_ok=True)
    root = output / "data"
    dest = root / "perception/exp03"
    dest.mkdir(parents=True, exist_ok=True)
    original = ROOT / "data/perception/exp03"
    release = json.loads((original / "release.json").read_text())

    def material(frame):
        f = copy.deepcopy(frame)
        for k in ("path", "labels_path"):
            if k not in f:
                continue
            source = Path(f[k])
            target = dest / "sources" / source.name
            target.parent.mkdir(exist_ok=True)
            if not target.exists():
                os.link(source, target)
            f[k] = str(target)
        return f

    manifest = json.loads((original / "manifest.json").read_text())
    manifest["frames"] = [material(f) for f in manifest["frames"]]
    standards = json.loads((original / "standards.json").read_text())
    standards["frames"] = [material(f) for f in standards["frames"]]
    standards["examples"] = [material(f) for f in standards["examples"]]
    for name, v in [("manifest", manifest), ("standards", standards)]:
        path = dest / (name + ".json")
        path.write_text(json.dumps(v))
        release[name + "_sha256"] = file_hash(path)
    (dest / "release.json").write_text(json.dumps(release))
    settings = Settings(
        environment="test",
        database_url=f"sqlite:///{output}/acceptance.db",
        data_root=root,
        config_root=ROOT / "configs",
        bag_job_root=output / "bagjobs",
        demo_bootstrap=True,
        report_pdf_enabled=True,
    )
    app = create_app(settings)
    worker = PerceptionWorker(settings)
    summary = {
        "scope": "offline native algorithms; isolated QA database; no hardware claim",
        "runs": [],
    }
    with TestClient(app) as client:

        def login(name, pw):
            r = client.post(
                "/api/v1/auth/login", json={"username": name, "password": pw}
            )
            assert r.status_code == 200, r.text
            return {"Authorization": "Bearer " + r.json()["access_token"]}

        h = login("student01", "Student01!")
        teacher = login("teacher01", "Teacher01!")

        def request(method, path, body=None, headers=h, expected=200):
            r = client.request(method, "/api/v1" + path, json=body, headers=headers)
            assert r.status_code == expected, (path, r.status_code, r.text[:2000])
            return r.json()

        sid = request("POST", "/experiments/EXP03/sessions", {})["id"]
        base = f"/sessions/{sid}/pointcloud"
        did = request("POST", base + "/preset", {})["id"]
        course = request("GET", base)["course"]

        def run(e, scope, p=None):
            if p:
                request(
                    "PUT",
                    base + "/parameters",
                    {"dataset_id": did, "exercise": e, "parameters": p},
                )
            j = request(
                "POST",
                base + "/runs",
                {
                    "exercise": e,
                    "scope": scope,
                    **(
                        {"frame_id": manifest["frames"][0]["id"]}
                        if scope == "frame"
                        else {}
                    ),
                },
            )
            start = time.monotonic()
            worker.run_once()
            with app.state.session_factory() as db:
                job = db.get(PerceptionJob, j["id"])
                assert job.status == "SUCCEEDED", (e, job.status, job.error)
            v = request("GET", base)
            r = next(
                r
                for r in v["runs"]
                if r["snapshot"]["exercise"] == e
                and r["id"] not in {x["id"] for x in summary["runs"]}
            )
            summary["runs"].append(r)
            print(
                e,
                scope,
                "success",
                round(time.monotonic() - start, 1),
                "s",
                r["snapshot"]["quality"],
                flush=True,
            )
            return r

        changes = {
            "crop": ("crop", "min_x", -49),
            "downsample": ("downsample", "voxel_size", 0.35),
            "statistical": ("statistical", "mean_k", 21),
            "ray": ("ray", "local_max_slope", 7.0),
            "cluster": ("cluster", "tolerance", 0.8),
            "pipeline": ("downsample", "voxel_size", 0.35),
        }
        for e in REQUIRED:
            p = defaults(course, e)
            a = run(e, "clip", p)
            g, k, value = changes[e]
            p[g][k] = value
            b = run(e, "clip", p)
            request(
                "PUT",
                base + "/comparison",
                {
                    "exercise": e,
                    "run_a": a["id"],
                    "run_b": b["id"],
                    "frame_ids": [manifest["frames"][0]["id"]],
                    "note": f"{e} 调整 {g}.{k} 后，比较相同帧点数与目标结构，观察参数对处理结果的影响。",
                },
            )
            run(e, "assessment")
        for e in ("radius", "ransac"):
            run(e, "frame", defaults(course, e))
        p = defaults(course, "downsample")
        p["sampling"] = "random"
        p["downsample"]["sample_count"] = 30000
        r1 = run("downsample", "frame", p)
        r2 = run("downsample", "frame", p)
        with app.state.session_factory() as db:
            from app.models import PerceptionRun

            r = [db.get(PerceptionRun, x["id"]).snapshot_json for x in (r1, r2)]
            paths = [
                v["frames"][manifest["frames"][0]["id"]]["layers"]["output"] for v in r
            ]
            assert file_hash(Path(paths[0])) == file_hash(Path(paths[1]))
        # Restore the selected core parameters; the earlier matching standard run is valid.
        p = defaults(course, "downsample")
        p["downsample"]["voxel_size"] = 0.35
        request(
            "PUT",
            base + "/parameters",
            {"dataset_id": did, "exercise": "downsample", "parameters": p},
        )
        raw = load_yaml(settings.rule_file("EXP03"))
        ans = [
            {
                "question_id": q["id"],
                "answer_text": q.get(
                    "correct",
                    "观察到点数减少不等于质量提升，应保留低矮和远处目标，再检查标准样本。",
                ),
            }
            for q in raw["answers"]
        ]
        request("PUT", f"/sessions/{sid}/answers", {"answers": ans})
        before = request("GET", base)
        summary["before_submission"] = before
        assert before["acceptance"]["completed"], before["acceptance"]
        assert before["acceptance"]["passed"], before["acceptance"]
        submitted = request("POST", f"/sessions/{sid}/submit", {})
        again = request("POST", f"/sessions/{sid}/submit", {})
        assert again["id"] == submitted["id"]
        request(
            "PUT",
            base + "/parameters",
            {
                "dataset_id": did,
                "exercise": "crop",
                "parameters": defaults(course, "crop"),
            },
            expected=409,
        )
        request(
            "POST",
            base + "/runs",
            {"exercise": "crop", "scope": "clip"},
            headers=teacher,
            expected=403,
        )
        detail = request("GET", f"/teacher/sessions/{sid}", headers=teacher)
        assert detail["pointcloud"]["score"]["total"] == before["score"]["total"]
        review = request(
            "POST",
            f'/teacher/submissions/{submitted["id"]}/review',
            {
                "final_score": before["score"]["total"],
                "adjustment_reason": "离线自动验收实测复核，保留自动成绩。",
                "teacher_comment": "真实点云与标准样本完成；未接入实车。",
            },
            headers=teacher,
        )
        child = request("POST", base + "/retry", {})
        assert child["id"] != sid
        assert request("POST", base + "/retry", {})["id"] == child["id"]
        report = request("GET", f'/submissions/{submitted["id"]}/report')
        assert report["status"] == "READY" and report["pdf_url"], report
        summary.update(
            session_id=sid,
            submission=submitted,
            review=review,
            report=report,
            retry_session_id=child["id"],
            idempotent=True,
            submitted_read_only=True,
            teacher_read_only=True,
            random_repeatable=True,
        )
        with app.state.session_factory() as db:
            summary["report_paths"] = [
                {"html": r.html_path, "pdf": r.pdf_path, "version": r.version}
                for r in db.scalars(select(Report))
            ]
        (output / "acceptance.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, default=str)
        )
        print("PASS", output / "acceptance.json", flush=True)


if __name__ == "__main__":
    main()
