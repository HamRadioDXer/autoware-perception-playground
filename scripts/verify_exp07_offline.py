#!/usr/bin/env python3
"""Real EXP07 API + GPU acceptance in an isolated database, never modifies student records."""
from __future__ import annotations
import argparse
import platform
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def resume_acceptance(target: Path, session_id: int) -> None:
    """Finish acceptance from already trained frozen materials without any GPU jobs."""
    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from app.config import Settings
    from app.main import create_app
    from app.models import Evidence, ExperimentSession, PerceptionJob, PerceptionRun, Report, Submission, VisionImage, VisionReview
    from app.services.calibration import file_hash
    from app.services.common import sha256_json
    from app.services.vision import VisionService
    if not (target / 'acceptance.db').is_file():
        raise FileNotFoundError('Resume requires the existing acceptance.db')
    settings = Settings(environment='test', database_url=f"sqlite:///{target/'acceptance.db'}", data_root=target/'data', config_root=ROOT/'configs', demo_bootstrap=True, report_pdf_enabled=True)
    app = create_app(settings)
    output = target / 'verification.json'
    record = json.loads(output.read_text()) if output.exists() else {}
    record.update(scope=f'{platform.machine()} offline API/GPU acceptance; generated images are not real-world quality validation; teacher actions are isolated test fixtures', resumed_existing_database=True, session_id=session_id)
    record.setdefault('checks', [])
    def note(message):
        print(message, flush=True)
        if message not in record['checks']:
            record['checks'].append(message)
        output.write_text(json.dumps(record, ensure_ascii=False, indent=2, default=str))
    with TestClient(app) as client:
        def login(username, password):
            result = client.post('/api/v1/auth/login', json={'username':username,'password':password})
            assert result.status_code == 200, result.text
            return {'Authorization':'Bearer '+result.json()['access_token']}
        student = login('student01','Student01!')
        teacher = login('teacher01','Teacher01!')
        def request(method, path, value=None, headers=student):
            result = client.request(method, path, json=value, headers=headers)
            assert result.status_code == 200, f'{path}: {result.status_code} {result.text[:1600]}'
            return result.json()
        base = f'/api/v1/sessions/{session_id}/vision'
        with app.state.session_factory() as db:
            session = db.get(ExperimentSession, session_id)
            assert session is not None and session.experiment_code == 'EXP07' and session.submission is not None
            submission = session.submission
            submitted_id = submission.id
            frozen_hash = submission.snapshot_sha256
            assert sha256_json(submission.snapshot_json) == frozen_hash
            snapshot = submission.snapshot_json
            jobs = list(db.scalars(select(PerceptionJob).where(PerceptionJob.session_id == session_id).order_by(PerceptionJob.created_at)))
            assert jobs and all(job.status == 'SUCCEEDED' for job in jobs)
            before_job_ids = [job.id for job in jobs]
            train_jobs = [job for job in jobs if job.kind == 'VISION_TRAIN']
            assert len(train_jobs) == 1
            runs = list(db.scalars(select(PerceptionRun).where(PerceptionRun.session_id == session_id)))
            svc = VisionService(settings)
            for run in runs:
                assert sha256_json(run.snapshot_json) == run.sha256
                svc.hashes(run.snapshot_json['file_hashes'])
                svc.hashes(run.snapshot_json['input_hashes'])
            training = snapshot['vision']['training']
            evaluation = snapshot['vision']['evaluation']
            lane = snapshot['vision']['lane']
            assert train_jobs[0].payload_json['parameters']['epochs'] == 30
            assert len(training['snapshot']['history']) == 30
            assert evaluation['snapshot']['evaluation_split'] == 'test'
            images = snapshot['vision'].get('representative_views', [])
            assert len(images) >= 3 and all(v['image_data'].startswith('data:image/jpeg;base64,') for v in images)
            initial_reports = list(db.scalars(select(Report).where(Report.submission_id == submitted_id).order_by(Report.version)))
            old_report_hashes = {str(path): file_hash(Path(path)) for r in initial_reports for path in [r.html_path,r.pdf_path] if path}
            existing_reviews = list(db.scalars(select(VisionReview).where(VisionReview.submission_id == submitted_id).order_by(VisionReview.version)))
            assert existing_reviews and existing_reviews[0].final_score == 91
            old_image = db.scalar(select(VisionImage).where(VisionImage.dataset_id == snapshot['vision']['dataset']['id']))
            image_id, image_revision = old_image.id, old_image.revision
            record.update(course_version=snapshot['vision']['course']['version'], snapshot_sha256=frozen_hash,
                          requested_epochs=30, actual_epochs=len(training['snapshot']['history']), training_run_id=training['id'],
                          evaluation_run_id=evaluation['id'], lane_run_id=lane['id'], training_metrics=training['snapshot']['metrics'],
                          test_metrics=evaluation['snapshot']['metrics'], lane_metrics=lane['snapshot']['metrics'],
                          dataset_counts=snapshot['vision']['dataset']['counts'], representative_image_count=len(images),
                          jobs=[{'id':j.id,'kind':j.kind,'status':j.status} for j in jobs])
        note('Reused the existing 30-epoch run; all original input/output hashes and frozen snapshot verified; no jobs started')
        duplicate = request('POST',f'/api/v1/sessions/{session_id}/submit')
        assert duplicate['id'] == submitted_id and duplicate['snapshot_sha256'] == frozen_hash
        immutable = client.put(base+f'/images/{image_id}/annotations', json={'revision':image_revision,'status':'empty','boxes':[]},headers=student)
        assert immutable.status_code == 409
        note('Repeated submission is idempotent; submitted annotations remain read-only')
        detail = request('GET',f'/api/v1/teacher/sessions/{session_id}',headers=teacher)
        assert detail['submission']['auto_score'] == 70
        review = {'expected_review_version':1, 'annotation_score':8, 'recognition_score':4, 'analysis_score':8,
                  'annotation_reason':'隔离验收重评：生成标注与冻结版本一致。',
                  'recognition_reason':'隔离验收重评测试：仅验证量表历史，不代表实拍识别水平。',
                  'analysis_reason':'明确记录生成数据限制和真实多场景补采要求。',
                  'comment':'自动化软件验收重评记录，保留原始30轮训练与原91分报告。'}
        if detail['vision_review']['version'] < 2:
            detail = request('POST',f'/api/v1/teacher/submissions/{submitted_id}/vision-review',review,teacher)
        assert detail['vision_review']['version'] >= 2 and detail['vision_review']['final_score'] == 90
        stale = client.post(f'/api/v1/teacher/submissions/{submitted_id}/vision-review',json=review,headers=teacher)
        assert stale.status_code == 409
        old_endpoint = client.post(f'/api/v1/teacher/submissions/{submitted_id}/review',json={'final_score':100,'adjustment_reason':'不允许绕过三项量表'},headers=teacher)
        assert old_endpoint.status_code == 422
        note('Teacher rereview computed 70 + 20 = 90; previous 91-point review retained; stale review and legacy total override rejected')
        # Generate an explicit current-template revision while preserving all prior report bytes.
        latest = request('POST',f'/api/v1/teacher/submissions/{submitted_id}/reports',headers=teacher)
        assert latest['status'] == 'READY' and latest['pdf_url'] and latest['html_url']
        for key in ('html_url','pdf_url'):
            response = client.get(latest[key],headers=teacher)
            assert response.status_code == 200 and response.content
        detail = request('GET',f'/api/v1/teacher/sessions/{session_id}',headers=teacher)
        record['reports'] = detail['report_history']
        record['review'] = detail['vision_review']
        record['submission'] = detail['submission']
        with app.state.session_factory() as db:
            for path,digest in old_report_hashes.items():
                assert file_hash(Path(path)) == digest
            links = list(db.scalars(select(Evidence).where(Evidence.evidence_type=='EXP07_RETAKE_OF')))
            link = next((e for e in links if e.json_data.get('parent_session_id') == session_id), None)
            retry_id = link.session_id if link else None
        if retry_id is None:
            retry = request('POST',base+'/retry',{})
            retry_id = retry['id']
        with app.state.session_factory() as db:
            link = db.scalar(select(Evidence).where(Evidence.session_id==retry_id,Evidence.evidence_type=='EXP07_RETAKE_OF'))
            assert link and link.json_data == {'parent_session_id':session_id,'parent_submission_id':submitted_id}
            after_ids = [j.id for j in db.scalars(select(PerceptionJob).where(PerceptionJob.session_id==session_id).order_by(PerceptionJob.created_at))]
            assert after_ids == before_job_ids
            submission = db.get(Submission,submitted_id)
            assert submission.snapshot_sha256 == frozen_hash and submission.auto_score == 70
            reports = list(db.scalars(select(Report).where(Report.submission_id==submitted_id).order_by(Report.version)))
            record['report_files'] = [{'version':r.version,'html_path':r.html_path,'pdf_path':r.pdf_path,'html_sha256':file_hash(Path(r.html_path)),'pdf_sha256':file_hash(Path(r.pdf_path))} for r in reports]
            record['retry_session_id'] = retry_id
            record['no_retraining_verified'] = True
        note('Historical HTML/PDF bytes unchanged; new report and linked retry verified; original 30-epoch task set unchanged')
    record['status'] = 'passed'
    output.write_text(json.dumps(record,ensure_ascii=False,indent=2,default=str))
    print(str(output),flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT/"data"/"verification"/f"exp07-{datetime.now():%Y%m%d-%H%M%S}")
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--training-only", action="store_true", help="Verify real training/evaluation/prediction only; does not certify lane inference or submission")
    parser.add_argument("--resume", action="store_true", help="Continue report/review checks against an existing isolated database; never train again")
    parser.add_argument("--session-id", type=int, default=1)
    args = parser.parse_args()
    target = args.output.resolve()
    if args.resume:
        return resume_acceptance(target, args.session_id)
    target.mkdir(parents=True, exist_ok=False)
    from fastapi.testclient import TestClient
    from app.config import Settings, load_yaml
    from app.main import create_app
    from app.perception_worker import PerceptionWorker
    from app.models import PerceptionJob
    settings = Settings(environment="test", database_url=f"sqlite:///{target/'acceptance.db'}", data_root=target/"data", config_root=ROOT/"configs", demo_bootstrap=True, report_pdf_enabled=True)
    app = create_app(settings)
    record = {"scope": f"{platform.machine()} offline API/GPU acceptance; generated images are not real-world quality validation; teacher actions are test fixtures", "checks": []}
    def note(message):
        print(message, flush=True)
        record["checks"].append(message)
    with TestClient(app) as client:
        def login(name, password):
            r = client.post("/api/v1/auth/login", json={"username": name, "password": password})
            assert r.status_code == 200, r.text
            return {"Authorization": "Bearer "+r.json()["access_token"]}
        student = login("student01", "Student01!")
        teacher = login("teacher01", "Teacher01!")
        def request(method, route, body=None, headers=student):
            result = client.request(method, route, json=body, headers=headers)
            assert result.status_code == 200, f"{method} {route}: {result.status_code} {result.text[:1600]}"
            return result.json()
        session = request("POST", "/api/v1/experiments/EXP07/sessions", {})
        sid = session["id"]
        base = f"/api/v1/sessions/{sid}/vision"
        worker = PerceptionWorker(settings)
        worker.acquire()
        def execute(job):
            note(f"Running {job['kind']} {job['id']}")
            worker.run_once()
            with app.state.session_factory() as db:
                stored = db.get(PerceptionJob, job["id"])
                assert stored.status == "SUCCEEDED", f"{stored.status}: {stored.error}; job={stored.id}"
                return dict(stored.result_json)
        execute(request("POST", base+"/preset", {"kind": "example"}))
        overview = request("GET", base)
        dataset = overview["datasets"][0]
        images = request("GET", base+f"/datasets/{dataset['id']}/images")
        image = images[0]
        draft = {"revision": image["revision"], "status": "labelled", "boxes": image["boxes"]}
        draft["boxes"][0]["x1"] += .0001
        request("PUT", base+f"/images/{image['id']}/annotations", draft)
        conflict = client.put(base+f"/images/{image['id']}/annotations", json=draft, headers=student)
        assert conflict.status_code == 409
        note("Annotation save and stale-write conflict passed")
        dataset = request("GET", base)["datasets"][0]
        version = request("POST", base+f"/datasets/{dataset['id']}/versions", {"revision": dataset["revision"]})
        train = execute(request("POST", base+"/jobs", {"kind": "train", "dataset_id": dataset["id"], "revision": dataset["revision"], "version_id": version["id"], "parameters": {"epochs": args.epochs}}))
        evaluation = execute(request("POST", base+"/jobs", {"kind": "evaluate", "dataset_id": dataset["id"], "revision": dataset["revision"], "version_id": version["id"], "model_id": train["model_id"]}))
        inference = execute(request("POST", base+"/jobs", {"kind": "predict", "dataset_id": dataset["id"], "revision": dataset["revision"], "model_id": train["model_id"], "image_ids": [image["id"]]}))
        if args.training_only:
            record.update(status="training_pipeline_passed", session_id=sid, requested_epochs=args.epochs,
                          training=request("GET", base+f"/runs/{train['run_id']}"),
                          evaluation=request("GET", base+f"/runs/{evaluation['run_id']}"),
                          inference=request("GET", base+f"/runs/{inference['run_id']}"), version=version,
                          pending_checks=["UFLD road video", "submission", "teacher review", "reports"])
            note("Real GPU training, heldout test evaluation and student-model prediction passed; full EXP07 acceptance remains pending")
            (target/"verification.json").write_text(json.dumps(record, ensure_ascii=False, indent=2, default=str))
            print(str(target/"verification.json"), flush=True)
            return
        execute(request("POST", base+"/preset", {"kind": "lane"}))
        lane_dataset = next(d for d in request("GET", base)["datasets"] if d["source"] == "lane_preset")
        lane_image = request("GET", base+f"/datasets/{lane_dataset['id']}/images")[0]
        lane = execute(request("POST", base+"/jobs", {"kind": "lane", "dataset_id": lane_dataset["id"], "revision": lane_dataset["revision"], "source_id": lane_dataset["source_files"][0]["id"]}))
        lane_run = request("GET", base+f"/runs/{lane['run_id']}")
        # Exercise exact original-frame retrieval, video playback and content authorization.
        frame_url = lane_run["snapshot"]["frames"][0]["content_url"]
        assert client.get(frame_url, headers=student).status_code == 200
        assert client.get(lane_run["snapshot"]["video_url"], headers=student).status_code == 200
        course = load_yaml(settings.rule_file("EXP07"))
        answers = [{"question_id": q["id"], "answer_text": q.get("correct", "自动化离线验收：数据为生成交通锥，仅证明训练流程；记录漏检，继续补充真实多场景图片。车道线结果存在局部断线，不能把耗时当准确率。")} for q in course["answers"]]
        request("PUT", f"/api/v1/sessions/{sid}/answers", {"answers": answers})
        assessed = request("POST", base+"/assess", {"model_id": train["model_id"], "evaluation_run_id": evaluation["run_id"], "lane_run_id": lane["run_id"], "lane_frame_id": lane_run["snapshot"]["frames"][0]["id"], "observation": "道路样例车道线叠加与弯道变化观察；此条是隔离自动化验收记录。"})
        assert assessed["score"]["total"] == 70 and assessed["acceptance"]["completed"]
        submitted = request("POST", f"/api/v1/sessions/{sid}/submit")
        record["submission"] = submitted
        duplicate = request("POST", f"/api/v1/sessions/{sid}/submit")
        assert duplicate["id"] == submitted["id"]
        assert submitted.get("final_score") is None
        note("Real GPU training, heldout evaluation, inference, UFLD video, score 70/70 and idempotent immutable submission passed")
        review = {"expected_review_version": 0, "annotation_score": 8, "annotation_reason": "隔离测试复核夹具：生成框坐标与版本关联完整。", "recognition_score": 5, "recognition_reason": "测试夹具评分，不代表实际教学评价或真实场景效果。", "analysis_score": 8, "analysis_reason": "明确说明生成数据限制与真实样本补充要求。", "comment": "此记录仅用于软件验收，不是学生真实课程成绩。"}
        reviewed = request("POST", f"/api/v1/teacher/submissions/{submitted['id']}/vision-review", review, teacher)
        record["review"] = reviewed
        assert reviewed["submission"]["final_score"] == 91
        detail = request("GET", f"/api/v1/teacher/sessions/{sid}", headers=teacher)
        record["reports"] = detail["report_history"]
        assert len(detail["report_history"]) >= 2
        immutable = client.put(base+f"/images/{image['id']}/annotations", json={**draft, "revision": image["revision"]+1}, headers=student)
        assert immutable.status_code == 409
        request("POST", base+"/retry", {})
        record.update(session_id=sid, training=request("GET", base+f"/runs/{train['run_id']}"), evaluation=request("GET", base+f"/runs/{evaluation['run_id']}"), lane=lane_run, inference_run=inference["run_id"], version=version)
        note("Teacher rubric, historical PDF reports, post-submit immutability and linked retry passed")
    record["status"] = "passed"
    (target/"verification.json").write_text(json.dumps(record, ensure_ascii=False, indent=2, default=str))
    print(str(target/"verification.json"), flush=True)


if __name__ == "__main__":
    main()
