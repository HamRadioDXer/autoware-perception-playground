"""Actual student-to-teacher acceptance against an isolated demo deployment.

Requires a published, measured course; does not write grades/metrics directly.
Run after download, prepare_t4 and benchmark_course. Never point at a real class.
"""

import argparse
import hashlib
import json
import pathlib
import time

import httpx

ROOT = pathlib.Path(__file__).resolve().parents[2]
p = argparse.ArgumentParser()
p.add_argument("--api", default="http://127.0.0.1:8006/api/v1")
p.add_argument(
    "--output", type=pathlib.Path, default=ROOT / "data/verification/exp06-20260926"
)
a = p.parse_args()
client = httpx.Client(base_url=a.api, timeout=180, trust_env=False)


def call(method, path, **kwargs):
    r = client.request(method, path, **kwargs)
    if r.status_code >= 400:
        raise RuntimeError((method, path, r.status_code, r.text))
    return r.json()


def login(username, password):
    token = call(
        "POST", "/auth/login", json={"username": username, "password": password}
    )["access_token"]
    return {"Authorization": "Bearer " + token}


student = login("student01", "Student01!")
teacher = login("teacher01", "Teacher01!")
client.headers.update(student)
s = call("POST", "/experiments/EXP06/sessions", json={})
sid = s["id"]
base = f"/sessions/{sid}/perception"
o = call("GET", base)
if not o["course"]["release"] or s.get("submission_id"):
    s = call("POST", base + "/retry", json={})
    sid = s["id"]
    base = f"/sessions/{sid}/perception"
    o = call("GET", base)
if not o["course"]["release"]:
    raise RuntimeError("Publish actual course references first")
call("POST", base + "/preset", json={})
o = call("GET", base)
params = {k: o["parameters"][k] for k in ("dataset_id", "cluster", "centerpoint")}
frames = call("GET", base + f"/datasets/{params['dataset_id']}/frames")
checks = {}


def run(kind, algorithm=None):
    j = call("POST", base + "/runs", json={"kind": kind, "algorithm": algorithm})
    last_stage = None
    for _ in range(1800):
        current = call("GET", base)
        job = next(x for x in current["jobs"] if x["id"] == j["id"])
        if job["stage"] != last_stage:
            print(sid, kind, algorithm, job["stage"], flush=True)
            last_stage = job["stage"]
        if job["status"] not in ("QUEUED", "RUNNING"):
            if job["status"] != "SUCCEEDED":
                raise RuntimeError(job)
            return current["runs"][-1]
        time.sleep(1)
    raise TimeoutError("Actual native job failed to finish")


# Run default and changed parameters independently for both real algorithms.
cl_base = run("PRACTICE", "cluster")
cp_base = run("PRACTICE", "centerpoint")
params["cluster"]["tolerance"] = 0.8
call("PUT", base + "/parameters", json=params)
cl_variant = run("PRACTICE", "cluster")
params["centerpoint"]["confidence"] = 0.4
call("PUT", base + "/parameters", json=params)
cp_variant = run("PRACTICE", "centerpoint")
# Return to the measured default for the formal reference reproduction.
params["cluster"]["tolerance"] = 0.7
params["centerpoint"]["confidence"] = 0.35
call("PUT", base + "/parameters", json=params)
observations = []
for index, tag in enumerate(("merge", "false_negative")):
    fid = frames[index]["id"]
    snapshots = {}
    for key, alg, record in [
        ("cluster_default", "cluster", cl_base),
        ("cluster_changed", "cluster", cl_variant),
        ("model_default", "centerpoint", cp_base),
        ("model_changed", "centerpoint", cp_variant),
    ]:
        snapshots[key] = call(
            "GET",
            base + f"/datasets/{params['dataset_id']}/frames/{fid}/objects",
            params={"run_id": record["id"], "algorithm": alg},
        )
    counts = {k: len(v["objects"]) for k, v in snapshots.items()}
    note = (
        "实施验收记录：聚类距离由 0.7 调到 0.8 m，目标数由 "
        + str(counts["cluster_default"])
        + " 变为 "
        + str(counts["cluster_changed"])
        + "；模型置信阈值由 0.35 调到 0.4，目标数由 "
        + str(counts["model_default"])
        + " 变为 "
        + str(counts["model_changed"])
        + "。这些是实际输出数量，对误检和漏检的判断以人工标注匹配为准。"
    )
    metric = snapshots["model_changed"]["evaluation"]
    tag = (
        "false_positive"
        if metric["false_positives"]
        else "false_negative" if metric["false_negatives"] else "same"
    )
    note += f" 当前模型输出匹配中有 {len(metric['false_positives'])} 个误检和 {len(metric['false_negatives'])} 个漏检。"
    observations.append({"frame_id": fid, "tag": tag, "note": note})
call(
    "PUT",
    base + "/comparison",
    json={
        "cluster_run_id": cl_variant["id"],
        "centerpoint_run_id": cp_variant["id"],
        "observations": observations,
    },
)
assessment = run("ASSESS")
answers = {
    "distance": "a",
    "ground": "b",
    "confidence": "c",
    "nms": "a",
    "labels": "b",
    "analysis": "本记录用于实施验收。两种算法在相同片段完成了默认与变更参数运行，并在独立保留帧上验收。聚类仅输出几何未知目标，模型类别需与人工标注比较；提高阈值会抑制部分低分框，数量变化本身不能证明更准确。",
}
call(
    "PUT",
    f"/sessions/{sid}/answers",
    json={
        "answers": [{"question_id": k, "answer_text": v} for k, v in answers.items()]
    },
)
o = call("GET", base)
assert o["acceptance"]["completed"] and o["acceptance"]["passed"], o["acceptance"]
sub = call("POST", f"/sessions/{sid}/submit")
again = call("POST", f"/sessions/{sid}/submit")
checks["idempotent_submit"] = sub["id"] == again["id"]
assert checks["idempotent_submit"]
report = call("GET", f"/submissions/{sub['id']}/report")
assert report["status"] == "READY" and report["pdf_url"], report
first_pdf = client.get(f"/reports/{report['id']}/pdf").content
checks["post_submit_readonly"] = (
    client.put(base + "/parameters", json=params).status_code == 409
)
assert checks["post_submit_readonly"]
checks["teacher_reason_required"] = (
    client.post(
        f"/teacher/submissions/{sub['id']}/review",
        headers=teacher,
        json={"final_score": 98, "adjustment_reason": ""},
    ).status_code
    == 422
)
assert checks["teacher_reason_required"]
review = call(
    "POST",
    f"/teacher/submissions/{sub['id']}/review",
    headers=teacher,
    json={
        "final_score": 98,
        "adjustment_reason": "实施验收：验证教师调分原因与历史报告留存。",
        "teacher_comment": "本条为系统实施验收记录；已核对真实 T4 数据、两种算法的完整运行与冻结指标。",
    },
)
second = call("GET", f"/submissions/{sub['id']}/report")
assert second["version"] > report["version"]
checks["original_report_unchanged"] = (
    first_pdf == client.get(f"/reports/{report['id']}/pdf").content
)
assert checks["original_report_unchanged"]
retry = call("POST", base + "/retry", json={})
assert retry["id"] != sid
checks["retry_id"] = retry["id"]
a.output.mkdir(parents=True, exist_ok=True)
(a.output / "course-acceptance.json").write_text(
    json.dumps(
        {
            "session_id": sid,
            "submission": sub,
            "report": report,
            "reviewed_report": second,
            "original_pdf_sha256": hashlib.sha256(first_pdf).hexdigest(),
            "checks": checks,
            "overview": o,
            "teacher_review": review,
        },
        ensure_ascii=False,
        indent=2,
    )
)
(a.output / "EXP06-actual-course-v1.pdf").write_bytes(first_pdf)
(a.output / "EXP06-actual-course-v2.pdf").write_bytes(
    client.get(f"/reports/{second['id']}/pdf").content
)
print("COMPLETE", sid, sub["id"], checks, flush=True)
