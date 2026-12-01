import copy
import json
import numpy as np
import pytest
from sqlalchemy import select
from test_calibration import env
from test_perception import perception, complete
from app.models import PerceptionJob, PerceptionRun, User, Student
from app.services.perception import PerceptionService
from app.services.calibration import file_hash
from app.perception_preprocessing_runtime import ground_complement


def request(ctx, mode="pipeline", scope="frame"):
    client, _, _, _, headers, _, base = ctx
    configuration = client.get(base, headers=headers).json()["preprocessing"][
        "configuration"
    ]
    return {
        "mode": mode,
        "scope": scope,
        "frame_id": "f0" if scope == "frame" else None,
        "parameters": {k: v["default"] for k, v in configuration["parameters"].items()},
    }


def trusted(ctx, mode="pipeline", mutate=None):
    client, app, settings, sid, headers, _, base = ctx
    response = client.post(
        base + "/preprocessing/runs", headers=headers, json=request(ctx, mode)
    )
    assert response.status_code == 200, response.text
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, response.json()["id"])
        req = job.payload_json
        directory = settings.data_root / "perception/jobs" / job.id
        directory.mkdir(parents=True)
        output, hashes = {"objects": [], "duration_ms": 1.0, "point_count": 1}, dict(
            req["file_hashes"]
        )
        layers = (
            ["roi"]
            + (["downsampled"] if mode != "ground" else [])
            + (["ground", "nonground"] if mode != "downsample" else [])
        )
        stat = {
            "raw_points": 1,
            "output_points": 1,
            "object_count": 0,
            "duration_ms": 1.0,
            "stage_ms": {},
        }
        for layer in layers:
            path = directory / (layer + ".npy")
            points = (
                np.empty((0, 4), dtype="<f4")
                if layer == "ground"
                else np.array([[0, 1, 2, 3]], dtype="<f4")
            )
            np.save(path, points, allow_pickle=False)
            output[layer] = str(path)
            stat[layer + "_points"] = len(points)
            hashes[str(path)] = file_hash(path)
        result = {
            **{
                k: req[k]
                for k in (
                    "algorithm",
                    "parameters",
                    "configuration",
                    "configuration_sha256",
                    "mode",
                    "scope",
                    "dataset_digest",
                )
            },
            "frame_ids": ["f0"],
            "frames": {"f0": {"preprocessing": output}},
            "frame_statistics": {"f0": stat},
            "runtime": {"source": "SYNTHETIC_POLICY_FIXTURE"},
            "metrics": {
                "preprocessing": {
                    "frame_count": 1,
                    "latency_ms": {"mean": 1.0, "p95": 1.0},
                }
            },
        }
        if mutate:
            mutate(result)
        artifact = directory / "preprocessing.json"
        artifact.write_text(json.dumps(result))
        result["file_hashes"] = {**hashes, str(artifact): file_hash(artifact)}
        job.status = "RUNNING"
        PerceptionService(settings).complete_job(db, job, result)
    return client.get(base, headers=headers).json()["preprocessing"]["runs"][-1]


@pytest.mark.parametrize("mode", ["downsample", "ground", "pipeline"])
def test_preprocessing_evidence_and_hashed_layers_are_separate_from_frozen_scoring(
    perception, mode
):
    client, _, _, _, headers, _, base = perception
    before = client.get(base, headers=headers).json()
    run = trusted(perception, mode)
    after = client.get(base, headers=headers).json()
    assert after["score"] == before["score"] and after["runs"] == before["runs"]
    assert run["snapshot"]["mode"] == mode
    assert "file_hashes" not in run["snapshot"] and "frames" not in run["snapshot"]
    did = after["parameters"]["dataset_id"]
    layer = "downsampled" if mode == "downsample" else "nonground"
    r = client.get(
        base + f"/datasets/{did}/frames/f0",
        headers=headers,
        params={"layer": layer, "run_id": run["id"]},
    )
    assert r.status_code == 200 and len(r.content) == 16, r.text
    assert (
        client.get(
            base + f"/datasets/{did}/frames/f1",
            headers=headers,
            params={"layer": layer, "run_id": run["id"]},
        ).status_code
        == 404
    )


def test_bounds_forbidden_metrics_and_heldout_previews(perception):
    client, _, _, _, headers, teacher, base = perception
    body = request(perception)
    for key, value in (
        ("voxel_size", 0),
        ("general_max_slope", 90),
        ("local_max_slope", -1),
        ("ground_height", 999),
    ):
        bad = copy.deepcopy(body)
        bad["parameters"][key] = value
        assert (
            client.post(
                base + "/preprocessing/runs", headers=headers, json=bad
            ).status_code
            == 422
        )
    assert (
        client.post(
            base + "/preprocessing/runs",
            headers=headers,
            json={**body, "metrics": {"passed": True}},
        ).status_code
        == 422
    )
    assert (
        client.post(
            base + "/preprocessing/runs",
            headers=headers,
            json={**body, "frame_id": "f12"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            base + "/preprocessing/runs", headers=teacher, json=body
        ).status_code
        == 403
    )


def test_counts_and_configuration_are_rechecked_against_artifacts(perception):
    from app.errors import DomainValidationError

    with pytest.raises(DomainValidationError, match="统计"):
        trusted(
            perception,
            mutate=lambda r: r["frame_statistics"]["f0"].update(downsampled_points=100),
        )
    client, app, _, sid, headers, _, base = perception
    # Failed callbacks cannot produce a valid result or teaching completion.
    assert not client.get(base, headers=headers).json()["preprocessing"]["runs"]
    with app.state.session_factory() as db:
        job = db.scalar(select(PerceptionJob).where(PerceptionJob.session_id == sid))
        job.status = "FAILED"
        db.commit()
    with pytest.raises(DomainValidationError, match="配置"):
        trusted(perception, mutate=lambda r: r.update(mode="ground"))


def test_ownership_cancellation_and_changed_material(perception):
    client, app, settings, sid, headers, _, base = perception
    run = trusted(perception)
    o = client.get(base, headers=headers).json()
    did = o["parameters"]["dataset_id"]
    with app.state.session_factory() as db:
        u = User(
            username="another-preprocessor",
            password_hash="unused",
            role="student",
            display_name="Another",
        )
        db.add(u)
        db.flush()
        db.add(Student(user_id=u.id, student_no="preprocess-other"))
        db.commit()
        from app.security import create_access_token

        foreign = {"Authorization": "Bearer " + create_access_token(u, settings)[0]}
        record = db.get(PerceptionRun, run["id"])
        from pathlib import Path

        Path(
            record.snapshot_json["frames"]["f0"]["preprocessing"]["nonground"]
        ).write_bytes(b"changed")
    path = base + f"/datasets/{did}/frames/f0"
    assert (
        client.get(
            path, headers=foreign, params={"layer": "nonground", "run_id": run["id"]}
        ).status_code
        == 403
    )
    assert (
        client.get(
            path, headers=headers, params={"layer": "nonground", "run_id": run["id"]}
        ).status_code
        == 422
    )
    assert (
        client.post(
            base + "/preprocessing/runs", headers=foreign, json=request(perception)
        ).status_code
        == 403
    )
    queued = client.post(
        base + "/preprocessing/runs", headers=headers, json=request(perception)
    ).json()
    assert (
        client.post(
            base + f"/jobs/{queued['id']}/cancel", headers=headers, json={}
        ).json()["status"]
        == "CANCELLED"
    )


def test_submission_freezes_preprocessing_and_teacher_can_review(perception):
    client, app, _, sid, headers, teacher, base = perception
    run = trusted(perception)
    complete(perception)
    response = client.post(f"/api/v1/sessions/{sid}/submit", headers=headers)
    assert response.status_code == 200, response.text
    assert (
        client.post(
            base + "/preprocessing/runs", headers=headers, json=request(perception)
        ).status_code
        == 409
    )
    review = client.get(f"/api/v1/teacher/sessions/{sid}", headers=teacher).json()
    assert review["perception"]["preprocessing"]["runs"][0]["id"] == run["id"]
    report = client.get(
        f"/api/v1/submissions/{response.json()['id']}/report", headers=headers
    )
    assert report.json()["status"] == "READY", report.text
    from app.models import ExperimentSession

    with app.state.session_factory() as db:
        s = db.get(ExperimentSession, sid)
        assert (
            s.submission.snapshot_json["perception"]["preprocessing"][0]["id"]
            == run["id"]
        )


def test_ground_partition_handles_duplicate_xyz_and_native_intensity_quantization():
    source = np.array([[1, 2, 3, 10.5], [1, 2, 3, 50.5], [9, 8, 0, 20]], dtype="<f4")
    kept = np.array([[1, 2, 3, 10]], dtype="<f4")
    ground = ground_complement(source, kept)
    assert len(ground) == 2 and ground[:, 3].tolist() == [50.5, 20.0]
    with pytest.raises(ValueError, match="MISMATCH"):
        ground_complement(source, np.array([[100, 2, 3, 0]], dtype="<f4"))
