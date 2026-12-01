"""Trust/lifecycle tests use explicit oracle fixtures; native algorithms have a separate acceptance script."""

import copy
import json
import uuid
from pathlib import Path
import numpy as np
import pytest
from sqlalchemy import select
from test_calibration import env
from app.config import load_yaml
from app.models import ExperimentSession, PerceptionJob, PerceptionRun, User, Student
from app.services.pointcloud import PointCloudService, digest
from app.services.calibration import file_hash, frozen_course
from app.pointcloud_course import defaults, REQUIRED, sha256_json
from app.pointcloud_quality import quality
from app.errors import DomainValidationError
from app.perception_worker import PerceptionWorker


@pytest.fixture
def published(env):
    c, app, settings, _, h, t = env
    root = settings.data_root / "perception/exp03"
    root.mkdir(parents=True)
    # Known point labels, independent of filtering outputs; deliberately small policy fixture.
    source = np.array(
        [[x, y, 0, 20 + x] for x in range(-5, 6) for y in range(-5, 6)]
        + [
            [10 + x * 0.1, 3 + y * 0.1, 1 + z * 0.1, 100 + x + y]
            for x in range(5)
            for y in range(5)
            for z in range(4)
        ]
        + [[-4, 1, 7, 32], [3, 4, 7, 33]],
        dtype="<f4",
    )
    labels = np.array([0] * 121 + [1] * 100 + [-1] * 2, dtype="i4")
    source_path = root / "source.npy"
    label_path = root / "labels.npy"
    np.save(source_path, source)
    np.save(label_path, labels)
    f = dict(
        id="f0",
        scene="policy",
        timestamp_ns=1000000000,
        point_count=len(source),
        path=str(source_path),
        sha256=file_hash(source_path),
        labels_path=str(label_path),
        labels_sha256=file_hash(label_path),
        split="practice",
        truth=[
            dict(
                id="1",
                center=[10.2, 3.2, 1.15],
                size=[0.4, 0.4, 0.3],
                yaw=0,
                label="UNKNOWN",
            )
        ],
    )
    course = load_yaml(settings.rule_file("EXP03"))
    manifest = dict(
        name="POLICY FIXTURE",
        coordinate_frame="base_link",
        units="m",
        frames=[f, {**f, "id": "f1", "timestamp_ns": 2000000000}],
    )
    standard = {**f, "id": "std0", "split": "evaluation"}
    for name, v in [
        ("manifest", manifest),
        ("standards", dict(frames=[standard], examples=[f])),
    ]:
        (root / (name + ".json")).write_text(json.dumps(v))
    refs = dict(
        crop=dict(selection_correctness=1, target_retention=1),
        downsample=dict(geometry_coverage=1, reduction_valid=1),
        statistical=dict(noise_f1=1, target_retention=1),
        ray=dict(ground_f1=1, obstacle_retention=1),
        cluster=dict(geometry_f1=1),
        pipeline=dict(geometry_f1=1),
    )
    release = dict(
        configuration_sha256=sha256_json(course),
        negative_checks_passed=True,
        references=refs,
        manifest_name="exp03/manifest.json",
        manifest_sha256=file_hash(root / "manifest.json"),
        standards_name="exp03/standards.json",
        standards_sha256=file_hash(root / "standards.json"),
    )
    (root / "release.json").write_text(json.dumps(release))
    r = c.post("/api/v1/experiments/EXP03/sessions", json={}, headers=h)
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    base = f"/api/v1/sessions/{sid}/pointcloud"
    r = c.post(base + "/preset", json={}, headers=h)
    assert r.status_code == 200, r.text
    return c, app, settings, sid, h, t, base, r.json()["id"]


def run(ctx, e="crop", scope="clip", p=None, mutate=None, poor=False):
    c, app, settings, sid, h, t, base, did = ctx
    course = load_yaml(settings.rule_file("EXP03"))
    p = p or defaults(course, e)
    r = c.put(
        base + "/parameters",
        headers=h,
        json=dict(dataset_id=did, exercise=e, parameters=p),
    )
    assert r.status_code == 200, r.text
    r = c.post(
        base + "/runs",
        headers=h,
        json=dict(
            exercise=e, scope=scope, **({"frame_id": "f0"} if scope == "frame" else {})
        ),
    )
    assert r.status_code == 200, r.text
    with app.state.session_factory() as db:
        j = db.get(PerceptionJob, r.json()["id"])
        req = j.payload_json
        assert req["kind"] == j.kind and req["experiment_code"] == "EXP03"
        directory = settings.data_root / "perception/jobs" / j.id
        directory.mkdir(parents=True)
        result = {
            k: copy.deepcopy(req[k])
            for k in (
                "exercise",
                "scope",
                "parameters",
                "parameter_digest",
                "dataset_digest",
                "configuration_sha256",
                "file_hashes",
            )
        }
        result.update(
            frame_ids=[f["id"] for f in req["frames"]],
            frames={},
            frame_statistics={},
            runtime={"source": "ORACLE_POLICY_FIXTURE"},
        )
        qs = []
        for f in req["frames"]:
            pts = np.load(f["path"])
            labels = np.load(f["labels_path"])
            objects = []
            layers = {}
            values = {}
            if e == "crop":
                mask = np.ones(len(pts), bool)
                for i, a in enumerate("xyz"):
                    mask &= (pts[:, i] >= p["crop"]["min_" + a]) & (
                        pts[:, i] <= p["crop"]["max_" + a]
                    )
                out = pts[mask]
                values.update(roi=out, cropped=pts[~mask])
            elif e == "downsample":
                out = pts[np.arange(len(pts)) != 0]
                values["downsampled"] = out
            elif e in ("statistical", "radius"):
                out = pts[labels >= 0]
                values.update(denoised=out, noise=pts[labels < 0])
            else:
                out = pts[labels > 0]
                values.update(ground=pts[labels <= 0], nonground=out)
                if e in ("cluster", "pipeline"):
                    objects = copy.deepcopy(f["truth"])
                    values.update(clusters=out, roi=pts)
            if poor:
                out = np.empty((0, 4), dtype="<f4")
                objects = []
            values["output"] = out
            for name, cloud in values.items():
                path = directory / (f["id"] + "-" + name + ".npy")
                np.save(path, cloud)
                layers[name] = str(path)
                result["file_hashes"][str(path)] = file_hash(path)
            stats = dict(
                raw_points=len(pts),
                output_points=len(out),
                object_count=len(objects),
                duration_ms=1.0,
                stage_ms={},
                layer_points={k: len(v) for k, v in values.items()},
            )
            result["frames"][f["id"]] = dict(
                layers=layers, objects=objects, plane=None, statistics=stats
            )
            result["frame_statistics"][f["id"]] = stats
            qs.append(
                quality(e, p, pts, labels, out, objects, f["truth"], req["course"])
            )
        result["quality"] = {k: min(q[k] for q in qs) for k in qs[0]}
        if mutate:
            mutate(result, req)
        j.status = "RUNNING"
        PointCloudService(settings).complete_job(db, j, result)
        return db.scalar(select(PerceptionRun).where(PerceptionRun.job_id == j.id)).id


@pytest.mark.parametrize(
    "attack", ["statistics", "quality", "hash", "frame", "parameters"]
)
def test_worker_recomputes_evidence(published, attack):
    def mutate(r, req):
        if attack == "statistics":
            r["frames"]["f0"]["statistics"]["raw_points"] = 1000000
        if attack == "quality":
            r["quality"]["target_retention"] = 0.5
        if attack == "hash":
            r["file_hashes"].pop(req["frames"][0]["path"])
        if attack == "frame":
            r["frame_ids"] = ["invented"]
        if attack == "parameters":
            r["parameters"]["crop"]["max_x"] = 40

    with pytest.raises(DomainValidationError):
        run(published, mutate=mutate)
    c, _, _, _, h, _, base, _ = published
    assert c.get(base, headers=h).json()["runs"] == []


def test_comparisons_require_same_frames_and_actual_parameter_change(published):
    c, _, settings, _, h, _, base, _ = published
    a = run(published)
    b = run(published)
    body = dict(
        exercise="crop",
        run_a=a,
        run_b=b,
        frame_ids=["f0"],
        note="没有改变参数的运行不能充当调参。",
    )
    assert (
        c.put(base + "/comparison", headers=h, json=body).json()["error"]["code"]
        == "NO_PARAMETER_CHANGE"
    )
    p = defaults(load_yaml(settings.rule_file("EXP03")), "crop")
    p["crop"]["min_x"] = -49
    b = run(published, scope="frame", p=p)
    body["run_b"] = b
    assert c.put(base + "/comparison", headers=h, json=body).status_code == 422
    b = run(published, p=p)
    body["run_b"] = b
    body["frame_ids"] = ["no-such-frame"]
    assert c.put(base + "/comparison", headers=h, json=body).status_code == 422
    body["frame_ids"] = ["f0"]
    assert c.put(base + "/comparison", headers=h, json=body).status_code == 200


def test_cancel_restart_and_cross_student_are_closed(published):
    c, app, settings, sid, h, _, base, did = published
    with app.state.session_factory() as db:
        u = User(
            username="exp03-other",
            password_hash="unused",
            role="student",
            display_name="Another",
        )
        db.add(u)
        db.flush()
        db.add(Student(user_id=u.id, student_no="exp03-other"))
        db.commit()
        from app.security import create_access_token

        foreign = {"Authorization": "Bearer " + create_access_token(u, settings)[0]}
    assert c.get(base, headers=foreign).status_code == 403
    j = c.post(
        base + "/runs", headers=h, json=dict(exercise="crop", scope="clip")
    ).json()
    assert (
        c.post(base + f'/jobs/{j["id"]}/cancel', headers=h, json={}).json()["status"]
        == "CANCELLED"
    )
    j = c.post(
        base + "/runs", headers=h, json=dict(exercise="crop", scope="clip")
    ).json()
    with app.state.session_factory() as db:
        db.get(PerceptionJob, j["id"]).status = "RUNNING"
        db.commit()
    w = PerceptionWorker(settings)
    w.recover()
    w.engine.dispose()
    v = c.get(base, headers=h).json()
    assert v["jobs"][0]["status"] == "INTERRUPTED"
    assert not v["runs"]


def test_unrelated_edit_keeps_assessment_but_failed_retry_blocks_it(published):
    c, _, settings, _, h, _, base, did = published
    run(published, scope="assessment")
    p = defaults(load_yaml(settings.rule_file("EXP03")), "ray")
    p["ray"]["local_max_slope"] = 7
    c.put(
        base + "/parameters",
        headers=h,
        json=dict(dataset_id=did, exercise="ray", parameters=p),
    )
    item = lambda: next(
        i
        for i in c.get(base, headers=h).json()["score"]["items"]
        if i["id"] == "crop_quality"
    )
    assert item()["score"] == 5
    j = c.post(
        base + "/runs", headers=h, json=dict(exercise="crop", scope="assessment")
    ).json()
    c.post(base + f'/jobs/{j["id"]}/cancel', headers=h, json={})
    assert item()["score"] == 0
    run(published, scope="assessment")
    assert item()["score"] == 5
    p = defaults(load_yaml(settings.rule_file("EXP03")), "crop")
    p["crop"]["max_x"] = 40
    c.put(
        base + "/parameters",
        headers=h,
        json=dict(dataset_id=did, exercise="crop", parameters=p),
    )
    assert item()["score"] == 0


def completed(ctx, poor=False):
    c, _, settings, sid, h, _, base, _ = ctx
    course = load_yaml(settings.rule_file("EXP03"))
    changes = {
        "crop": ("crop", "min_x", -49),
        "downsample": ("downsample", "voxel_size", 0.35),
        "statistical": ("statistical", "mean_k", 21),
        "ray": ("ray", "local_max_slope", 7),
        "cluster": ("cluster", "tolerance", 0.8),
        "pipeline": ("downsample", "voxel_size", 0.35),
    }
    for e in REQUIRED:
        a = run(ctx, e)
        p = defaults(course, e)
        g, k, v = changes[e]
        p[g][k] = v
        b = run(ctx, e, p=p)
        r = c.put(
            base + "/comparison",
            headers=h,
            json=dict(
                exercise=e,
                run_a=a,
                run_b=b,
                frame_ids=["f0"],
                note="相同帧比较调参前后的目标细节与噪声。",
            ),
        )
        assert r.status_code == 200, r.text
        run(ctx, e, "assessment", p=p, poor=poor and e == "cluster")
    ans = [
        dict(
            question_id=q["id"],
            answer_text=q.get(
                "correct",
                "点数减少并不代表准确率提高，需要检查目标结构和标准样本质量。",
            ),
        )
        for q in course["answers"]
    ]
    c.put(f"/api/v1/sessions/{sid}/answers", headers=h, json={"answers": ans})


def test_poor_quality_can_submit_immutable_idempotent_report(published):
    completed(published, poor=True)
    c, _, _, sid, h, t, base, did = published
    before = c.get(base, headers=h).json()
    assert before["acceptance"]["completed"] and not before["acceptance"]["passed"]
    r = c.post(f"/api/v1/sessions/{sid}/submit", headers=h, json={})
    assert r.status_code == 200, r.text
    assert (
        c.post(f"/api/v1/sessions/{sid}/submit", headers=h, json={}).json()["id"]
        == r.json()["id"]
    )
    assert (
        c.post(
            base + "/runs", headers=h, json={"exercise": "crop", "scope": "clip"}
        ).status_code
        == 409
    )
    frozen = c.get(f"/api/v1/teacher/sessions/{sid}", headers=t).json()["pointcloud"][
        "score"
    ]
    assert frozen["total"] == before["score"]["total"]
    assert [(i["id"], i["score"]) for i in frozen["items"]] == [
        (i["id"], i["score"]) for i in before["score"]["items"]
    ]
    child = c.post(base + "/retry", headers=h, json={})
    assert child.status_code == 200, child.text
    assert child.json()["id"] != sid
    assert (
        c.post(base + "/retry", headers=h, json={}).json()["id"] == child.json()["id"]
    )


def test_changed_material_cannot_be_submitted(published):
    completed(published)
    c, app, settings, sid, h, t, base, did = published
    with app.state.session_factory() as db:
        r = db.scalar(
            select(PerceptionRun).where(
                PerceptionRun.session_id == sid, PerceptionRun.kind == "PC_ASSESS"
            )
        )
        p = Path(r.snapshot_json["frames"]["std0"]["layers"]["output"])
        p.write_bytes(b"tampered")
    r = c.post(f"/api/v1/sessions/{sid}/submit", headers=h, json={})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "MATERIAL_CHANGED"


def test_repeating_same_parameters_preserves_selected_comparison(published):
    c, app, settings, sid, h, t, base, did = published
    a = run(published)
    p = defaults(load_yaml(settings.rule_file('EXP03')), 'crop')
    p['crop']['min_x'] = -49
    b = run(published, p=p)
    response = c.put(base+'/comparison', headers=h, json=dict(exercise='crop', run_a=a, run_b=b, frame_ids=['f0'], note='比较相同帧中范围变化对目标保留的影响。'))
    assert response.status_code == 200, response.text
    repeat = run(published, p=p)
    assert repeat != b
    with app.state.session_factory() as db:
        selected = PointCloudService(settings).process(db, db.get(ExperimentSession, sid), 'crop')
        assert selected[1].id == b and selected[2]


def test_switching_data_requires_new_assessment_even_when_returning_to_course(published):
    c, app, settings, sid, h, t, base, did = published
    run(published, scope='assessment')
    def grade():
        return next(i['score'] for i in c.get(base, headers=h).json()['score']['items'] if i['id']=='crop_quality')
    assert grade() == 5
    assert c.post(base+'/example', headers=h, json={}).status_code == 404
    assert grade() == 5
