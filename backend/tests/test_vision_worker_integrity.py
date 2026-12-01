"""EXP07 job completion must preserve original identities and terminal states."""
import io
import copy
import errno
import sys
import zipfile
from collections import Counter
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest
import yaml
from PIL import Image
from sqlalchemy import select

from test_calibration import env
from test_vision import vision, complete_job, current, freeze
from app.errors import ConflictError, DomainValidationError
from app.models import PerceptionDataset, PerceptionJob, PerceptionRun, VisionImage, VisionDatasetVersion, VisionModel
from app import perception_worker as worker_module
from app.services.calibration import file_hash
from app.perception_worker import PerceptionWorker
from app.services.vision import VisionService


def test_completion_rejects_changed_original_frame_size(vision):
    def corrupt(result):
        result["frames"][0]["width"] += 10

    with pytest.raises(DomainValidationError):
        complete_job(vision, "lane", result_change=corrupt)


def test_completion_rejects_detection_class_outside_frozen_dictionary(vision):
    version = freeze(vision)

    def corrupt(result):
        result["frames"][0]["detections"] = [{"class_id": 79, "class_name": "unknown",
            "confidence": .8, "bbox_xyxy": [1, 2, 20, 25]}]

    with pytest.raises(DomainValidationError):
        complete_job(vision, "train", version_id=version["id"], result_change=corrupt)


def test_cancelled_queued_job_cannot_publish_late_result(vision):
    client, app, settings, _, headers, _, base, did = vision
    response = client.post(base + "/jobs", headers=headers, json={"kind": "lane", "dataset_id": did, "revision": current(vision)["revision"]})
    assert response.status_code == 200, response.text
    jid = response.json()["id"]
    cancelled = client.post(base + f"/jobs/{jid}/cancel", headers=headers, json={})
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, jid)
        with pytest.raises(ConflictError, match="已经终止"):
            VisionService(settings).complete_job(db, job, {})


def test_restart_interrupts_import_and_keeps_retryable_material(vision):
    client, app, settings, _, headers, _, base, did = vision
    content = io.BytesIO()
    Image.new("RGB", (40, 30), (10, 20, 30)).save(content, format="PNG")
    uploaded = client.put(base + f"/datasets/{did}/files", params={"name": "new.png", "revision": current(vision)["revision"]},
                          headers={**headers, "Content-Type": "application/octet-stream"}, content=content.getvalue())
    assert uploaded.status_code == 200, uploaded.text
    response = client.post(base + f"/datasets/{did}/import", headers=headers,
        json={"revision": uploaded.json()["revision"], "interval_sec": 1})
    assert response.status_code == 200, response.text
    jid = response.json()["id"]
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, jid)
        job.status = "RUNNING"
        payload = job.payload_json
        db.commit()
    worker = PerceptionWorker(settings)
    try:
        worker.recover()
    finally:
        worker.engine.dispose()
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, jid)
        ds = db.get(PerceptionDataset, did)
        assert job.status == "INTERRUPTED" and ds.status == "INTERRUPTED"
        assert job.payload_json == payload and ds.manifest_json["files"]
    retry = client.post(base + f"/datasets/{did}/import", headers=headers,
        json={"revision": current(vision)["revision"], "interval_sec": 1})
    assert retry.status_code == 200 and retry.json()["id"] != jid


def test_first_training_freeze_cannot_open_double_enqueue_window(vision, monkeypatch):
    """Pause a read-only idle check, if present, to exercise the commit window."""
    client, _, _, _, headers, _, base, did = vision
    payload = {"kind": "train", "dataset_id": did, "revision": current(vision)["revision"], "parameters": {"epochs": 1}}
    idle_seen, release = Event(), Event()
    original = VisionService.idle

    def pause_unlocked_check(self, db, session):
        original(self, db, session)
        connection = db.connection()
        if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction and not idle_seen.is_set():
            idle_seen.set()
            assert release.wait(10), "test did not release idle checkpoint"

    monkeypatch.setattr(VisionService, "idle", pause_unlocked_check)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(client.post, base + "/jobs", headers=headers, json=payload)
        idle_seen.wait(.5)
        second = executor.submit(client.post, base + "/jobs", headers=headers, json=payload)
        try:
            second_response = second.result(timeout=10)
        finally:
            release.set()
        first_response = first.result(timeout=10)
    assert sorted([first_response.status_code, second_response.status_code]) == [200, 409], (first_response.text, second_response.text)


def test_append_import_preserves_existing_labels_and_frozen_version(vision):
    """Run the real import subprocess, without inference or model fixtures."""
    client, app, settings, _, headers, _, base, did = vision
    version = freeze(vision)
    with app.state.session_factory() as db:
        images = list(db.scalars(select(VisionImage).where(VisionImage.dataset_id == did)))
        before = {i.id: (copy.deepcopy(i.boxes_json), i.revision, i.status, copy.deepcopy(i.source_json)) for i in images}
        frozen = db.get(VisionDatasetVersion, version["id"])
        old_snapshot, old_digest = copy.deepcopy(frozen.snapshot_json), frozen.sha256
        ds = db.get(PerceptionDataset, did)
        # Represent an already imported original file so the next import must
        # consume only the newly uploaded file, not re-import existing labels.
        old = images[0]
        ds.manifest_json = {**ds.manifest_json,
            "files": [{"id": "previous-import", "path": old.path, "name": old.name,
                       "sha256": file_hash(Path(old.path)), "size": Path(old.path).stat().st_size, "kind": "image"}],
            "imported_file_ids": ["previous-import"]}
        db.commit()
    image_bytes = io.BytesIO()
    Image.new("RGB", (48, 32), (43, 94, 131)).save(image_bytes, format="PNG")
    uploaded = client.put(base + f"/datasets/{did}/files", params={"name": "additional.png", "revision": current(vision)["revision"]},
        headers={**headers, "Content-Type": "application/octet-stream"}, content=image_bytes.getvalue())
    assert uploaded.status_code == 200, uploaded.text
    response = client.post(base + f"/datasets/{did}/import", headers=headers,
        json={"revision": uploaded.json()["revision"], "interval_sec": 1})
    assert response.status_code == 200, response.text
    jid = response.json()["id"]
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, jid)
        assert [f["name"] for f in job.payload_json["files"]] == ["additional.png"]
    worker = PerceptionWorker(settings)
    try:
        assert worker.run_once()
    finally:
        worker.engine.dispose()
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, jid)
        assert job.status == "SUCCEEDED", (job.status, job.error)
        ds = db.get(PerceptionDataset, did)
        assert ds.status == "READY"
        images = list(db.scalars(select(VisionImage).where(VisionImage.dataset_id == did)))
        assert len(images) == len(before) + 1
        for image in images:
            if image.id in before:
                assert (image.boxes_json, image.revision, image.status, image.source_json) == before[image.id]
            else:
                assert (image.width, image.height) == (48, 32)
                assert image.status == "unlabelled" and image.boxes_json == []
        frozen = db.get(VisionDatasetVersion, version["id"])
        assert frozen.sha256 == old_digest and frozen.snapshot_json == old_snapshot
        assert set(ds.manifest_json["imported_file_ids"]) == {f["id"] for f in ds.manifest_json["files"]}


def test_frozen_export_contains_readable_images_labels_and_exact_splits(vision):
    client, app, _, _, headers, _, base, did = vision
    version = freeze(vision)
    with app.state.session_factory() as db:
        snapshot = copy.deepcopy(db.get(VisionDatasetVersion, version["id"]).snapshot_json)
    # Later draft edits must not rewrite the labels in an already frozen export.
    image = client.get(base + f"/datasets/{did}/images", headers=headers).json()[0]
    changed = client.put(base + f'/images/{image["id"]}/annotations', headers=headers,
        json={"revision": image["revision"], "status": "empty", "boxes": []})
    assert changed.status_code == 200, changed.text
    response = client.get(base + f'/versions/{version["id"]}/export', headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        config = yaml.safe_load(archive.read("data.yaml"))
        assert config == {"train": "images/train", "val": "images/val", "test": "images/test", "names": {0: "路锥"}}
        counts = Counter()
        for index, frame in enumerate(snapshot["frames"]):
            stem = f'{index:06d}'
            split = frame["split"]
            counts[split] += 1
            content = archive.read(f"images/{split}/{stem}.png")
            with Image.open(io.BytesIO(content)) as image_file:
                image_file.load()
                assert image_file.size == (frame["width"], frame["height"])
            rows = archive.read(f"labels/{split}/{stem}.txt").decode().splitlines()
            assert len(rows) == len(frame["annotations"])
            for row, annotation in zip(rows, frame["annotations"]):
                actual = [float(value) for value in row.split()]
                x1, y1, x2, y2 = annotation["bbox_xyxy"]
                assert actual == pytest.approx([annotation["class_id"], (x1+x2)/2/frame["width"],
                    (y1+y2)/2/frame["height"], (x2-x1)/frame["width"], (y2-y1)/frame["height"]], abs=1e-8)
        assert set(counts) == {"train", "val", "test"}
        assert counts == Counter(f["split"] for f in snapshot["frames"])
        assert len([name for name in archive.namelist() if name.startswith("labels/")]) == len(snapshot["frames"])
        assert version["id"] in archive.read("README.txt").decode()


def queue_training_job(ctx):
    client, _, _, _, headers, _, base, did = ctx
    response = client.post(base + "/jobs", headers=headers, json={"kind": "train", "dataset_id": did,
        "revision": current(ctx)["revision"], "parameters": {"epochs": 1}})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def assert_failed_without_model(ctx, jid, expected_status, expected_error):
    _, app, _, sid, _, _, _, _ = ctx
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, jid)
        assert job.status == expected_status, (job.status, job.error)
        assert expected_error in job.error
        assert job.completed_at is not None
        assert db.scalar(select(VisionModel.id).where(VisionModel.session_id == sid)) is None
        assert db.scalar(select(PerceptionRun.id).where(PerceptionRun.job_id == jid)) is None


@pytest.mark.parametrize("failure", ["directory", "request", "request_and_heartbeat", "disk_preflight"])
def test_disk_full_before_launch_is_terminal_and_queue_survives(vision, monkeypatch, failure):
    _, _, settings, _, _, _, _, _ = vision
    jid = queue_training_job(vision)
    worker = PerceptionWorker(settings)
    original_mkdir, original_write = Path.mkdir, worker_module.write_json

    def mkdir(path, *args, **kwargs):
        if failure == "directory" and path.parent == worker.root / "jobs":
            raise OSError(errno.ENOSPC, "simulated full output disk")
        return original_mkdir(path, *args, **kwargs)

    def write(path, data):
        if failure in ("request", "request_and_heartbeat") and (Path(path).name == "request.json" or failure == "request_and_heartbeat" and Path(path).name == "worker.json"):
            raise OSError(errno.ENOSPC, "simulated full output disk")
        return original_write(path, data)

    monkeypatch.setattr(Path, "mkdir", mkdir)
    monkeypatch.setattr(worker_module, "write_json", write)
    if failure == "disk_preflight":
        monkeypatch.setattr(worker_module.shutil, "disk_usage", lambda _: SimpleNamespace(free=255 * 1024**2))
    try:
        assert worker.run_once()
        assert_failed_without_model(vision, jid, "FAILED", "DISK_FULL")
        # Keep the same consumer alive. The failed task must release the session
        # slot and subsequent jobs must also receive an explicit terminal state.
        retry = queue_training_job(vision)
        assert worker.run_once()
        assert_failed_without_model(vision, retry, "FAILED", "DISK_FULL")
        assert not worker.run_once()
    finally:
        worker.engine.dispose()


@pytest.mark.parametrize("failure", ["timeout", "cuda_oom"])
def test_runtime_failures_have_terminal_state_and_publish_no_model(vision, monkeypatch, failure):
    _, _, settings, _, _, _, _, _ = vision
    jid = queue_training_job(vision)
    if failure == "timeout":
        settings = settings.model_copy(update={"vision_job_timeout_sec": .05})
    worker = PerceptionWorker(settings)
    original_popen = worker_module.subprocess.Popen
    children = []
    if failure == "timeout":
        code = "import time; time.sleep(60)"
    else:
        # Exercise the actual runtime CLI exception mapping in an isolated child
        # without allocating GPU memory or importing a training model.
        code = "from app import vision_runtime as r\ndef fail(*a): raise RuntimeError('CUDA out of memory. simulated allocation')\nr.execute=fail\nraise SystemExit(r.main())"

    def child(args, **kwargs):
        proc = original_popen([sys.executable, "-c", code, *args[2:]], **kwargs)
        children.append(proc)
        return proc

    monkeypatch.setattr(worker_module.subprocess, "Popen", child)
    try:
        assert worker.run_once()
        assert children and children[0].poll() is not None
        if failure == "timeout":
            assert children[0].returncode < 0
            assert_failed_without_model(vision, jid, "TIMED_OUT", "超过允许执行时间")
        else:
            assert_failed_without_model(vision, jid, "FAILED", "CUDA_OUT_OF_MEMORY")
        assert not worker.run_once()
    finally:
        worker.engine.dispose()
