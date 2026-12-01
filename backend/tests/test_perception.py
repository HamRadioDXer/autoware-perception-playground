"""Trusted runtime fixtures test policy; real native acceptance is a separate script."""

import copy, json, math, uuid
from pathlib import Path
import numpy as np
import pytest
from sqlalchemy import select
from test_calibration import env
from app.models import (
    ExperimentSession,
    PerceptionJob,
    PerceptionRun,
    PerceptionDataset,
    User,
    Student,
)
from app.perception_metrics import bev_iou, evaluate, match
from app.services.perception import PerceptionService
from app.services.calibration import file_hash, frozen_course
from app.services.common import sha256_json
from app.perception_worker import PerceptionWorker


def box(x=0, y=0, yaw=0, label="CAR"):
    return {
        "id": "b",
        "center": [x, y, 0.5],
        "size": [4.0, 2.0, 1.0],
        "yaw": yaw,
        "label": label,
    }


def test_oriented_geometry_one_to_one_and_class_metric():
    a = box()
    assert bev_iou(a, a) == pytest.approx(1)
    assert bev_iou(a, box(yaw=math.pi / 2)) == pytest.approx(1 / 3)
    assert bev_iou(a, box(x=10)) == 0
    assert bev_iou(a, box(yaw=math.pi)) == pytest.approx(1)
    m = match([a, a], [a])
    assert len(m["matches"]) == 1 and len(m["false_positives"]) == 1
    good = evaluate([{"frame_id": "1", "objects": [a], "truth": [a]}])
    assert good["geometry"]["f1"] == 1 and good["class_macro_f1"] == 1
    wrong = evaluate([{"frame_id": "1", "objects": [box(label="TRUCK")], "truth": [a]}])
    assert (
        wrong["geometry"]["f1"] == 1
        and wrong["class_macro_f1"] == 0
        and wrong["classes"]["BUS"] is None
    )
    moved = evaluate([{"frame_id": "1", "objects": [box(x=3)], "truth": [a]}])
    assert moved["geometry"]["f1"] < good["geometry"]["f1"]
    missing = evaluate([{"frame_id": "1", "objects": [], "truth": [a]}])
    assert missing["geometry"]["fn"] == 1
    with pytest.raises(ValueError):
        bev_iou(a, {**a, "size": [0, 1, 1]})
    with pytest.raises(ValueError):
        bev_iou(a, box(x=float("nan")))


@pytest.fixture
def perception(env):
    client, app, settings, _, h, teacher = env
    root = settings.data_root / "perception/preset"
    root.mkdir(parents=True)
    frames = []
    for i in range(16):
        p = root / f"{i}.npy"
        np.save(p, np.array([[i, 1, 2, 3]], dtype="<f4"))
        frames.append(
            {
                "id": f"f{i}",
                "path": str(p),
                "sha256": file_hash(p),
                "content_sha256": str(i),
                "point_count": 1,
                "timestamp_ns": i * 10**9,
                "scene": "synthetic_fixture",
                "split": "practice" if i < 12 else "evaluation",
                "truth": [box()],
            }
        )
    m = {
        "name": "Synthetic policy fixture",
        "version": "t4-lidar-sample-v1",
        "frames": frames,
        "labelled": True,
        "coordinate_frame": "base_link",
    }
    (root / "manifest.json").write_text(json.dumps(m))
    (root / "release.json").write_text(
        json.dumps(
            {
                "version": "exp06-2026.09-v1",
                "manifest_name": "manifest.json",
                "manifest_sha256": file_hash(root / "manifest.json"),
                "references": {"cluster_f1": 1, "centerpoint_f1": 1, "class_f1": 1},
            }
        )
    )
    r = client.post("/api/v1/experiments/EXP06/sessions", headers=h, json={})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    base = f"/api/v1/sessions/{sid}/perception"
    r = client.post(base + "/preset", headers=h, json={})
    assert r.status_code == 200, r.text
    return client, app, settings, sid, h, teacher, base


def trusted_job(ctx, kind, algorithm=None, poor=False, mutate=None):
    c, app, settings, sid, h, _, base = ctx
    r = c.post(base + "/runs", headers=h, json={"kind": kind, "algorithm": algorithm})
    assert r.status_code == 200, r.text
    jid = r.json()["id"]
    with app.state.session_factory() as db:
        j = db.get(PerceptionJob, jid)
        req = j.payload_json
        j.status = "RUNNING"
        directory = settings.data_root / "perception/jobs" / jid
        directory.mkdir(parents=True)
        metrics = {}
        outputs = {f["id"]: {} for f in req["frames"]}
        for a in (["cluster", "centerpoint"] if kind == "ASSESS" else [algorithm]):
            records = []
            for f in req["frames"]:
                objs = (
                    [] if poor else [box(label="UNKNOWN" if a == "cluster" else "CAR")]
                )
                records.append(
                    {"frame_id": f["id"], "objects": objs, "truth": f["truth"]}
                )
                outputs[f["id"]][a] = {
                    "objects": objs,
                    "duration_ms": 1.0,
                    "point_count": 1,
                }
            metrics[a] = evaluate(records)
            metrics[a]["latency_ms"] = {"mean": 1, "p95": 1}
        out = {
            "dataset_digest": req["dataset_digest"],
            "parameters": req["parameters"],
            "algorithm": algorithm,
            "metrics": metrics,
            "frame_ids": [f["id"] for f in req["frames"]],
            "frames": outputs,
            "runtime": {"source": "SYNTHETIC_POLICY_FIXTURE"},
        }
        if mutate:
            mutate(out)
        artifact = directory / "detections.json"
        artifact.write_text(json.dumps(out))
        out["file_hashes"] = {**req["file_hashes"], str(artifact): file_hash(artifact)}
        PerceptionService(settings).complete_job(db, j, out)
    return c.get(base, headers=h).json()["runs"][-1]


def complete(ctx, poor=False):
    c, app, settings, sid, h, _, base = ctx
    trusted_job(ctx, "PRACTICE", "cluster")
    p = c.get(base, headers=h).json()["parameters"]
    p = {k: p[k] for k in ("dataset_id", "cluster", "centerpoint")}
    p["cluster"]["tolerance"] = 0.8
    assert c.put(base + "/parameters", headers=h, json=p).status_code == 200
    cl = trusted_job(ctx, "PRACTICE", "cluster")
    trusted_job(ctx, "PRACTICE", "centerpoint")
    p["centerpoint"]["confidence"] = 0.4
    assert c.put(base + "/parameters", headers=h, json=p).status_code == 200
    cp = trusted_job(ctx, "PRACTICE", "centerpoint")
    comp = {
        "cluster_run_id": cl["id"],
        "centerpoint_run_id": cp["id"],
        "observations": [
            {"frame_id": "f0", "tag": "same", "note": "这是用于接口测试的合成观察记录"},
            {
                "frame_id": "f1",
                "tag": "false_positive",
                "note": "这是用于接口测试的第二帧观察记录",
            },
        ],
    }
    assert c.put(base + "/comparison", headers=h, json=comp).status_code == 200
    trusted_job(ctx, "ASSESS", poor=poor)
    with app.state.session_factory() as db:
        course = frozen_course(db, db.get(ExperimentSession, sid), settings)
    ans = [
        {
            "question_id": q["id"],
            "answer_text": q.get("correct", "合成测试分析，不代表真实验收"),
        }
        for q in course["answers"]
    ]
    r = c.put(f"/api/v1/sessions/{sid}/answers", headers=h, json={"answers": ans})
    assert r.status_code == 200, r.text
    return p


def test_ownership_holdout_and_forged_metrics(perception):
    c, app, settings, sid, h, t, base = perception
    o = c.get(base, headers=h).json()
    assert "correct" not in json.dumps(o)
    did = o["parameters"]["dataset_id"]
    frames = c.get(base + f"/datasets/{did}/frames", headers=h).json()
    assert len(frames) == 12
    assert c.get(base + f"/datasets/{did}/frames/f12", headers=h).status_code == 404
    assert (
        c.post(
            base + "/runs",
            headers=h,
            json={"kind": "PREVIEW", "algorithm": "cluster", "frame_id": "f12"},
        ).status_code
        == 404
    )
    assert (
        c.post(
            base + "/runs",
            headers=h,
            json={"kind": "ASSESS", "score": 100, "metrics": {"f1": 1}},
        ).status_code
        == 422
    )
    assert (
        c.post(
            base + "/runs", headers=h, json={"kind": "ASSESS", "frame_id": "f12"}
        ).status_code
        == 422
    )
    assert c.post(f"/api/v1/sessions/{sid}/submit", headers=h).status_code == 422
    with app.state.session_factory() as db:
        u = User(
            username="foreign",
            password_hash="unused",
            role="student",
            display_name="Foreign",
        )
        db.add(u)
        db.flush()
        db.add(Student(user_id=u.id, student_no="999"))
        db.commit()
        from app.errors import ForbiddenError
        from app.security import create_access_token

        foreign = {"Authorization": "Bearer " + create_access_token(u, settings)[0]}

        with pytest.raises(ForbiddenError):
            PerceptionService(settings).session(db, sid, u)
    assert c.get(base, headers=foreign).status_code == 403
    assert (
        c.get(base + f"/datasets/{did}/frames/f0", headers=foreign).status_code == 403
    )
    assert (
        c.post(
            base + "/runs",
            headers=foreign,
            json={"kind": "PRACTICE", "algorithm": "cluster"},
        ).status_code
        == 403
    )
    assert c.get(base, headers=t).status_code == 200


def test_version_invalidation_and_hash_changes(perception):
    c, app, settings, sid, h, _, base = perception
    p = complete(perception)
    assert c.get(base, headers=h).json()["acceptance"]["passed"]
    p["cluster"]["tolerance"] = 0.9
    assert c.put(base + "/parameters", headers=h, json=p).status_code == 200
    assert not c.get(base, headers=h).json()["acceptance"]["completed"]
    assert c.post(f"/api/v1/sessions/{sid}/submit", headers=h).status_code == 422
    (settings.data_root / "perception/preset/0.npy").write_bytes(b"changed")
    assert (
        c.post(
            base + "/runs", headers=h, json={"kind": "PRACTICE", "algorithm": "cluster"}
        ).status_code
        == 422
    )


@pytest.mark.parametrize("poor", [False, True])
def test_submission_review_retry_and_immutability(perception, poor):
    c, app, settings, sid, h, teacher, base = perception
    p = complete(perception, poor)
    o = c.get(base, headers=h).json()
    assert o["acceptance"]["completed"] and o["acceptance"]["passed"] != poor
    r = c.post(f"/api/v1/sessions/{sid}/submit", headers=h)
    assert r.status_code == 200, r.text
    again = c.post(f"/api/v1/sessions/{sid}/submit", headers=h)
    assert again.json()["id"] == r.json()["id"]
    assert c.put(base + "/parameters", headers=h, json=p).status_code == 409
    did = p["dataset_id"]
    assert (
        c.get(base + f"/datasets/{did}/frames/f12/objects", headers=h).status_code
        == 200
    )
    review = c.get(f"/api/v1/teacher/sessions/{sid}", headers=teacher)
    assert review.status_code == 200, review.text
    assert review.json()["perception"]["acceptance"]["completed"]
    report = c.get(f"/api/v1/submissions/{r.json()['id']}/report", headers=h)
    assert report.status_code == 200 and report.json()["status"] == "READY", report.text
    retry = c.post(base + "/retry", headers=h, json={})
    assert retry.status_code == 200 and retry.json()["id"] != sid
    assert (
        c.post(base + "/retry", headers=h, json={}).json()["id"] == retry.json()["id"]
    )
    with app.state.session_factory() as db:
        run = db.scalar(select(PerceptionRun).where(PerceptionRun.session_id == sid))
        run.snapshot_json = {}
        with pytest.raises(ValueError):
            db.flush()


def test_cancel_and_restart_recovery(perception):
    c, app, settings, sid, h, _, base = perception
    j = c.post(
        base + "/runs", headers=h, json={"kind": "PRACTICE", "algorithm": "cluster"}
    ).json()
    assert (
        c.post(base + f"/jobs/{j['id']}/cancel", headers=h, json={}).json()["status"]
        == "CANCELLED"
    )
    j = c.post(
        base + "/runs", headers=h, json={"kind": "PRACTICE", "algorithm": "cluster"}
    ).json()
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, j["id"])
        job.status = "RUNNING"
        db.commit()
    worker = PerceptionWorker(settings)
    worker.acquire()
    worker.recover()
    worker.lock.close()
    worker.engine.dispose()
    assert c.get(base, headers=h).json()["jobs"][0]["status"] == "INTERRUPTED"


def test_timeout_low_disk_and_stopped_heartbeat(perception, monkeypatch):
    import subprocess
    from types import SimpleNamespace
    from datetime import datetime, timezone

    c, app, settings, sid, h, _, base = perception
    job = c.post(
        base + "/runs", headers=h, json={"kind": "PRACTICE", "algorithm": "cluster"}
    ).json()
    worker = PerceptionWorker(
        settings.model_copy(update={"perception_job_timeout_sec": 0})
    )
    real_popen = subprocess.Popen
    monkeypatch.setattr(
        "app.perception_worker.subprocess.Popen",
        lambda _args, **kwargs: real_popen(["/bin/sleep", "1"], **kwargs),
    )
    worker.run_once()
    worker.engine.dispose()
    o = c.get(base, headers=h).json()
    assert o["jobs"][0]["id"] == job["id"] and o["jobs"][0]["status"] == "TIMED_OUT"
    assert not o["acceptance"]["completed"]
    monkeypatch.setattr(
        "app.api.perception.shutil.disk_usage", lambda _: SimpleNamespace(free=0)
    )
    r = c.post(
        base + "/datasets",
        headers=h,
        json={"name": "No space", "files": [{"name": "input.db3", "size_bytes": 100}]},
    )
    assert r.status_code == 422 and r.json()["code"] == "DISK_SPACE_LOW"
    (settings.data_root / "perception/worker.json").write_text(
        json.dumps(
            {
                "heartbeat_at": datetime.now(timezone.utc).isoformat(),
                "status": "stopping",
            }
        )
    )
    assert not c.get(base, headers=h).json()["capabilities"]["worker_online"]


def test_submit_rechecks_material_and_whitespace_observations(perception):
    c, app, settings, sid, h, _, base = perception
    complete(perception)
    comp = c.get(base, headers=h).json()["comparison"]
    value = {
        k: comp[k] for k in ("cluster_run_id", "centerpoint_run_id", "observations")
    }
    value["observations"][0]["note"] = "     "
    assert c.put(base + "/comparison", headers=h, json=value).status_code == 422
    (settings.data_root / "perception/preset/12.npy").write_bytes(
        b"changed after inference"
    )
    r = c.post(f"/api/v1/sessions/{sid}/submit", headers=h)
    assert r.status_code == 422 and r.json()["code"] == "MATERIAL_CHANGED"


def test_malformed_and_big_endian_pointcloud_layout():
    from types import SimpleNamespace
    from app.perception_runtime import decode_points

    # XYZ fields are not required to be first or contiguous; rows may be padded.
    data = bytearray(64)
    import struct

    struct.pack_into(">fff", data, 4, 1.0, 2.0, 3.0)
    struct.pack_into(">fff", data, 36, 4.0, 5.0, 6.0)
    fields = [
        SimpleNamespace(name=name, offset=4 + i * 4, datatype=7, count=1)
        for i, name in enumerate(("x", "y", "z"))
    ]
    msg = SimpleNamespace(
        fields=fields,
        point_step=20,
        row_step=32,
        height=2,
        width=1,
        data=data,
        is_bigendian=True,
    )
    decoded = decode_points(msg)
    assert np.array_equal(decoded, [[1, 2, 3, 0], [4, 5, 6, 0]])
    msg.data = data[:-1]
    with pytest.raises(ValueError, match="POINT_LAYOUT_INVALID"):
        decode_points(msg)
    msg.data = data
    msg.fields[0].offset = 20
    with pytest.raises(ValueError, match="POINT_FIELDS_INVALID"):
        decode_points(msg)


def test_display_truth_matches_evaluator_roi(perception):
    c, app, settings, sid, h, _, base = perception
    did = c.get(base, headers=h).json()["parameters"]["dataset_id"]
    with app.state.session_factory() as db:
        ds = db.get(PerceptionDataset, did)
        manifest = copy.deepcopy(ds.manifest_json)
        manifest["frames"][0]["truth"] = [box(x=90), box()]
        ds.manifest_json = manifest
        db.commit()
    r = c.get(base + f"/datasets/{did}/frames/f0/objects", headers=h)
    assert r.status_code == 200
    assert len(r.json()["truth"]) == 1 and r.json()["truth"][0]["center"][0] == 0


def test_runtime_fingerprint_freezes_nonstudent_config():
    from app.perception_runtime import configuration_fingerprint

    package = "autoware_lidar_centerpoint"
    cfg = {
        "encoder_onnx_path": "/fixed/model.onnx",
        "encoder_engine_path": "/cache/a",
        "post_process_params": {"iou_nms_threshold": 0.1},
        "model_params": {
            "range": [-50, 50],
            "detection_score_thresholds": {
                "min_confidence_scores": {"car": [0.35] * 4}
            },
        },
        "densification_params": {"num_past_frames": 0},
    }
    original = configuration_fingerprint(package, cfg)
    cfg["encoder_engine_path"] = "/other/cache"
    cfg["post_process_params"]["iou_nms_threshold"] = 0.3
    cfg["model_params"]["detection_score_thresholds"]["min_confidence_scores"][
        "car"
    ] = [0.6] * 4
    assert configuration_fingerprint(package, cfg) == original
    cfg["densification_params"]["num_past_frames"] = 1
    assert configuration_fingerprint(package, cfg) != original


@pytest.mark.parametrize("algorithm,attempts", [("cluster", 2), ("centerpoint", 1)])
def test_missing_transport_retries_without_mixing_frames_or_retrying_empty_results(
    monkeypatch, algorithm, attempts
):
    import sys
    from types import SimpleNamespace
    import app.perception_runtime as runtime

    clock = [0.0]
    published = []
    pipeline = runtime.NativePipeline.__new__(runtime.NativePipeline)
    pipeline.algorithm = algorithm
    pipeline.messages = {}
    pipeline.clouds = {}
    pipeline.processes = []
    pipeline.control = SimpleNamespace(check=lambda: None)
    pipeline.topic = lambda suffix: suffix
    pipeline.node = SimpleNamespace(count_publishers=lambda _: 1)
    pipeline.pub = SimpleNamespace(
        get_subscription_count=lambda: 1, publish=published.append
    )
    monkeypatch.setattr(runtime, "native_cloud", lambda _p, stamp: stamp)
    monkeypatch.setattr(
        runtime, "decode_points", lambda _: np.empty((0, 4), dtype="<f4")
    )
    monkeypatch.setattr(
        runtime,
        "time",
        SimpleNamespace(monotonic=lambda: clock[0], perf_counter=lambda: clock[0]),
    )

    def spin(_node, timeout_sec):
        clock[0] += 0.1
        stamp = published[-1]
        pipeline.messages[stamp] = SimpleNamespace(objects=[], feature_objects=[])
        if len(published) > 1:
            # Late output from the previous attempt must not be paired with a new one.
            pipeline.clouds[published[0]] = SimpleNamespace()
            pipeline.clouds[stamp] = SimpleNamespace()

    monkeypatch.setitem(sys.modules, "rclpy", SimpleNamespace(spin_once=spin))
    result = pipeline.infer(np.empty((0, 4)), 2000000000)
    assert result[0] == [] and result[-1] == attempts
    assert len(published) == attempts and len(set(published)) == attempts
    if attempts > 1:
        assert result[1] >= 5000


@pytest.mark.parametrize("missing", ["frame", "algorithm"])
def test_partial_native_result_is_incomplete(perception, missing):
    from app.errors import DomainValidationError

    def mutate(out):
        if missing == "frame":
            out["frames"].pop(out["frame_ids"][0])
        else:
            out["metrics"].pop("centerpoint")

    with pytest.raises(DomainValidationError, match="缺帧或缺少指标"):
        trusted_job(perception, "ASSESS", mutate=mutate)
    c, app, settings, sid, h, _, base = perception
    assert not c.get(base, headers=h).json()["acceptance"]["completed"]


def test_failed_new_assessment_never_falls_back_to_previous_pass(perception):
    c, app, settings, sid, h, _, base = perception
    complete(perception)
    assert c.get(base, headers=h).json()["acceptance"]["passed"]
    j = c.post(base + "/runs", headers=h, json={"kind": "ASSESS"}).json()
    assert not c.get(base, headers=h).json()["acceptance"]["completed"]
    c.post(base + f"/jobs/{j['id']}/cancel", headers=h, json={})
    assert not c.get(base, headers=h).json()["acceptance"]["completed"]
    assert c.post(f"/api/v1/sessions/{sid}/submit", headers=h).status_code == 422
