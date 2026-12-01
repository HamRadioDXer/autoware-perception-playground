"""EXP03 policy and quality checks. Native offline acceptance is a separate script."""

import copy, json
import numpy as np
import pytest
from sqlalchemy import select
from test_calibration import env
from app.pointcloud_course import (
    defaults,
    validate_parameters,
    effective,
    REQUIRED,
    generate_standard,
)
from app.pointcloud_quality import quality, subset_mask
from app.config import load_yaml
from app.errors import DomainValidationError
from app.services.pointcloud import PointCloudService
from app.models import ExperimentSession, User, PerceptionDataset
from app.pointcloud_import_runtime import read_pcd


@pytest.fixture
def pointcloud(env):
    client, app, settings, _, headers, teacher = env
    result = client.post("/api/v1/experiments/EXP03/sessions", json={}, headers=headers)
    assert result.status_code == 200, result.text
    sid = result.json()["id"]
    return client, app, settings, sid, headers, teacher


def test_independent_course_permissions_and_no_answer_leak(pointcloud):
    c, app, settings, sid, h, t = pointcloud
    base = f"/api/v1/sessions/{sid}/pointcloud"
    r = c.get(base, headers=h)
    assert r.status_code == 200, r.text
    v = r.json()
    assert len(v["course"]["exercises"]) == 8
    assert sum(e["required"] for e in v["course"]["exercises"]) == 6
    assert v["course"]["weights"] == dict(data=10, process=40, quality=30, questions=20)
    assert not any("correct" in q for q in v["course"]["answers"])
    assert c.get(f"/api/v1/sessions/{sid}/perception", headers=h).status_code == 404
    assert c.post(base + "/preset", json={}, headers=t).status_code == 403
    assert (
        c.post(
            base + "/runs",
            json={"exercise": "crop", "scope": "clip", "score": 100},
            headers=h,
        ).status_code
        == 422
    )
    assert (
        c.get(f"/api/v1/teacher/sessions/{sid}", headers=t).json()["pointcloud"][
            "session_id"
        ]
        == sid
    )
    assert c.post(f"/api/v1/sessions/{sid}/submit", headers=h).status_code == 422
    assert c.post(base + "/example", json={}, headers=h).status_code == 404
    rejected = c.post(base + "/datasets", headers=h, json={"name": "bag", "files": [{"name": "data.mcap", "size_bytes": 100}]})
    assert rejected.status_code == 422
    assert ".pcd" in rejected.text


def test_local_pcd_reader_supports_ascii_and_binary(tmp_path):
    ascii_path = tmp_path / "frame-ascii.pcd"
    ascii_path.write_text(
        "# .PCD v0.7\nVERSION 0.7\nFIELDS x y z intensity\nSIZE 4 4 4 4\n"
        "TYPE F F F F\nCOUNT 1 1 1 1\nWIDTH 2\nHEIGHT 1\nPOINTS 2\nDATA ascii\n"
        "1 2 3 4\n5 6 7 8\n"
    )
    assert read_pcd(ascii_path).tolist() == [[1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0]]
    binary_path = tmp_path / "frame-binary.pcd"
    header = (
        "VERSION 0.7\nFIELDS x y z\nSIZE 4 4 4\nTYPE F F F\nCOUNT 1 1 1\n"
        "WIDTH 2\nHEIGHT 1\nPOINTS 2\nDATA binary\n"
    ).encode()
    values = np.array([[1, 2, 3], [4, 5, 6]], dtype="<f4")
    binary_path.write_bytes(header + values.tobytes())
    assert read_pcd(binary_path).tolist() == [[1.0, 2.0, 3.0, 0.0], [4.0, 5.0, 6.0, 0.0]]


def test_pcd_upload_runs_in_independent_worker_module(pointcloud, monkeypatch):
    """Exercise upload -> durable queue -> real parser subprocess -> ready dataset."""
    import os, subprocess, sys
    from pathlib import Path
    from app.perception_worker import PerceptionWorker

    client, app, settings, sid, headers, _ = pointcloud
    base = f"/api/v1/sessions/{sid}/pointcloud"
    content = ("VERSION 0.7\nFIELDS x y z\nSIZE 4 4 4\nTYPE F F F\n"
               "COUNT 1 1 1\nWIDTH 2\nHEIGHT 1\nPOINTS 2\nDATA ascii\n1 2 3\n4 5 6\n").encode()
    response = client.post(base + "/datasets", headers=headers, json={
        "name": "PCD parser regression", "files": [{"name": "sample.pcd", "size_bytes": len(content)}]})
    assert response.status_code == 200, response.text
    did = response.json()["id"]
    assert client.put(base + f"/datasets/{did}/files/0", content=content, headers=headers).status_code == 200
    response = client.post(base + f"/datasets/{did}/commit", headers=headers, json={})
    assert response.status_code == 200, response.text
    jid = response.json()["id"]
    original = subprocess.Popen
    modules = []

    def cpu_process(command, **kwargs):
        # Replace only the machine-specific ROS shell setup, keeping the worker's
        # selected module, request/result files, exit status and real parser intact.
        module = kwargs["env"]["APP_PERCEPTION_RUNTIME_MODULE"]
        modules.append(module)
        kwargs["env"]["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
        return original([sys.executable, "-m", module, *command[2:]], **kwargs)

    monkeypatch.setattr("app.perception_worker.subprocess.Popen", cpu_process)
    worker = PerceptionWorker(settings)
    try:
        assert worker.run_once()
    finally:
        worker.engine.dispose()
    assert modules == ["app.pointcloud_import_runtime"]
    overview = client.get(base, headers=headers).json()
    job = next(j for j in overview["jobs"] if j["id"] == jid)
    assert job["status"] == "SUCCEEDED", job
    data = next(d for d in overview["datasets"] if d["id"] == did)
    assert data["status"] == "READY"
    frames = client.get(base + f"/datasets/{did}/frames", headers=headers).json()
    assert len(frames) == 1 and frames[0]["point_count"] == 2


def test_parameter_bounds_and_inactive_changes(env):
    course = load_yaml(env[2].rule_file("EXP03"))
    p = defaults(course, "pipeline")
    assert validate_parameters(course, "pipeline", p) == p
    for bad in (float("nan"), float("inf"), -1, 2):
        v = copy.deepcopy(p)
        v["downsample"]["voxel_size"] = bad
        with pytest.raises(DomainValidationError):
            validate_parameters(course, "pipeline", v)
    v = copy.deepcopy(p)
    v["statistical"]["mean_k"] = 20.5
    with pytest.raises(DomainValidationError):
        validate_parameters(course, "pipeline", v)
    v = copy.deepcopy(p)
    v["enabled"]["ground"] = 1
    with pytest.raises(DomainValidationError):
        validate_parameters(course, "pipeline", v)
    v = defaults(course, "crop")
    v["crop"]["min_x"] = v["crop"]["max_x"]
    with pytest.raises(DomainValidationError):
        validate_parameters(course, "crop", v)
    a = defaults(course, "downsample")
    b = copy.deepcopy(a)
    b["downsample"]["sample_count"] += 100
    assert effective("downsample", a) == effective("downsample", b)
    b["sampling"] = "random"
    assert effective("downsample", a) != effective("downsample", b)


def test_standard_truth_detects_fake_good_outcomes(env, tmp_path):
    course = load_yaml(env[2].rule_file("EXP03"))
    f = generate_standard(tmp_path, 314159, 0, "evaluation")
    source = np.load(f["path"])
    labels = np.load(f["labels_path"])
    assert (
        quality(
            "statistical",
            defaults(course, "statistical"),
            source,
            labels,
            source,
            [],
            f["truth"],
            course,
        )["noise_f1"]
        == 0
    )
    assert (
        quality(
            "ray",
            defaults(course, "ray"),
            source,
            labels,
            np.empty((0, 4)),
            [],
            f["truth"],
            course,
        )["obstacle_retention"]
        == 0
    )
    assert (
        quality(
            "downsample",
            defaults(course, "downsample"),
            source,
            labels,
            np.empty((0, 4)),
            [],
            f["truth"],
            course,
        )["geometry_coverage"]
        == 0
    )
    assert (
        quality(
            "cluster",
            defaults(course, "cluster"),
            source,
            labels,
            source,
            [],
            f["truth"],
            course,
        )["geometry_f1"]
        == 0
    )
    with pytest.raises(ValueError):
        subset_mask(source, np.array([[999, 999, 999, 1]], dtype="f4"))
    a = np.array([[1, 2, 3, 10], [1, 2, 3, 11]], dtype="f4")
    mask = subset_mask(a, a[:1])
    assert mask.tolist() == [True, False]
    g = generate_standard(tmp_path / "repeat", 314159, 0, "evaluation")
    np.testing.assert_array_equal(source, np.load(g["path"]))


def test_upload_no_score_and_parameter_isolation(pointcloud):
    c, app, settings, sid, h, t = pointcloud
    with app.state.session_factory() as db:
        svc = PointCloudService(settings)
        s = db.get(ExperimentSession, sid)
        u = db.scalar(select(User).where(User.username == "student01"))
        ds = PerceptionDataset(
            id="upload",
            session_id=sid,
            name="practice",
            source="upload",
            status="READY",
            manifest_json={"coordinate_frame": "base_link", "frames": []},
        )
        db.add(ds)
        db.flush()
        svc.configure(db, s, {"dataset_id": ds.id}, u)
        p = svc.parameters(db, s)
        original = copy.deepcopy(p["exercises"]["ray"])
        crop = copy.deepcopy(p["exercises"]["crop"])
        crop["crop"]["min_x"] = -45
        svc.configure(
            db, s, {"dataset_id": ds.id, "exercise": "crop", "parameters": crop}, u
        )
        assert svc.parameters(db, s)["exercises"]["ray"] == original
        assert svc.score(db, s)[0]["items"][0]["score"] == 0
    base = f"/api/v1/sessions/{sid}/pointcloud"
    assert (
        c.post(
            base + "/runs", json={"exercise": "crop", "scope": "assessment"}, headers=h
        ).status_code
        == 422
    )
    assert (
        c.post(
            base + "/runs",
            json={"exercise": "crop", "scope": "clip", "frame_id": "fake"},
            headers=h,
        ).status_code
        == 422
    )
    assert (
        c.put(
            base + "/comparison",
            json={
                "exercise": "crop",
                "run_a": "fake",
                "run_b": "fake",
                "frame_ids": ["f"],
                "note": "虚构运行对比",
            },
            headers=h,
        ).status_code
        == 404
    )


def test_full_intensity_lineage_and_voxel_means():
    from app.pointcloud_lineage import restore_intensity
    source=np.array([[.1,.2,.3,12.125],[.3,.2,.3,301.625],[1.1,0,0,-2.5]],dtype='<f4')
    filtered=source[[1,2]].copy();filtered[:,3]=0
    np.testing.assert_array_equal(restore_intensity(source,filtered),source[[1,2]])
    centroids=np.array([[.2,.2,.3,0],[1.1,0,0,0]],dtype='<f4')
    result=restore_intensity(source,centroids,.5)
    np.testing.assert_allclose(result[:,3],[156.875,-2.5])
    with pytest.raises(ValueError,match='LINEAGE_MISMATCH'):
        restore_intensity(source,np.array([[100,0,0,0]],dtype='<f4'))
