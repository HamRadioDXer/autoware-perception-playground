"""Trusted course splits are preserved without trusting student ZIP directory names."""
import copy
import json
import zipfile
from collections import Counter

import pytest
from sqlalchemy import select

from test_calibration import env
from app.calibration_runtime import Controls, pixel_hash
from app.errors import DomainValidationError
from app.models import PerceptionDataset, PerceptionJob, VisionImage
from app.services.calibration import file_hash
from app.services.vision import VisionService
from app.vision_presets import _boxes_match, load_traffic_sign, verify_imported_course
from app.vision_runtime import execute


@pytest.fixture
def course(env):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    client, app, settings, _, student, teacher = env
    response = client.post("/api/v1/experiments/EXP07/sessions", headers=student, json={})
    assert response.status_code == 200, response.text
    sid = response.json()["id"]
    base = f"/api/v1/sessions/{sid}/vision"
    folder = settings.data_root / "vision-course" / "gtsdb"
    folder.mkdir(parents=True)
    archive = folder / "gtsdb-teaching.zip"
    manifest = {"id": "gtsdb", "version": "gtsdb-4class-v1", "name": "GTSDB test fixture",
                "description": "Generated fixture for split integrity; not real road data",
                "source_url": "https://benchmark.ini.rub.de/gtsdb_dataset.html", "license_note": "Test fixture",
                "classes": [{"id": n, "name": f"class-{n}"} for n in range(4)], "images": []}
    rng = np.random.default_rng(42)
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("data.yaml", "names: [class-0, class-1, class-2, class-3]\n")
        for n in range(20):
            pixels = rng.integers(0, 255, (32, 48, 3), dtype=np.uint8)
            name = f"gtsdb-{n:05d}.png"
            path = folder / name
            assert cv2.imwrite(str(path), pixels)
            split = "train" if n < 12 else "val" if n < 16 else "test"
            z.write(path, f"images/{split}/{name}")
            boxes = [] if n == 0 else [{"class_id": c,
                "bbox_xyxy": [(0.1 + c * 0.2 + n * .0005) * 48, .4 * 32, (0.2 + c * 0.2 + n * .0005) * 48, .6 * 32]}
                for c in range(4)]
            labels = "\n".join(f"{b['class_id']} {(b['bbox_xyxy'][0]+b['bbox_xyxy'][2])/96:.10f} 0.5000000000 0.1000000000 0.2000000000" for b in boxes)
            z.writestr(f"labels/{split}/{path.stem}.txt", labels)
            manifest["images"].append({"name": name, "sha256": file_hash(path), "pixel_sha256": pixel_hash(pixels),
                "split": split, "group_id": path.stem, "width": 48, "height": 32, "boxes": boxes})
            path.unlink()
    manifest["archive"] = {"name": archive.name, "sha256": file_hash(archive), "bytes": archive.stat().st_size}
    manifest["counts"] = {"total": 20, "train": 12, "val": 4, "test": 4, "boxes": 76, "negative": 1}
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return client, app, settings, sid, student, teacher, base, archive, manifest


def imported(course):
    client, app, settings, _, student, _, base, _, _ = course
    response = client.post(base + "/preset", headers=student, json={"kind": "traffic_sign"})
    assert response.status_code == 200, response.text
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, response.json()["id"])
        directory = settings.data_root / "perception" / "jobs" / job.id
        result = execute(job.payload_json, directory, Controls(directory))
        VisionService(settings).complete_job(db, job, result)
        did = job.dataset_id
        db.commit()
    return did


def test_real_runtime_import_preserves_fixed_course_split_and_explicit_negatives(course):
    client, app, settings, _, student, _, base, _, manifest = course
    # The overview returns no per-image manifest or filesystem location.
    available = client.get(base, headers=student).json()["presets"][0]
    assert available["available"] and available["counts"] == manifest["counts"]
    assert "images" not in available and str(settings.data_root) not in json.dumps(available)
    did = imported(course)
    images = client.get(base + f"/datasets/{did}/images", headers=student).json()
    assert Counter(i["split"] for i in images) == {"train": 12, "val": 4, "test": 4}
    negative = next(i for i in images if i["name"] == "gtsdb-00000.png")
    assert negative["status"] == "empty" and negative["boxes"] == []
    dataset = next(d for d in client.get(base, headers=student).json()["datasets"] if d["id"] == did)
    assert dataset["reviewed_count"] == 20 and dataset["source"] == "gtsdb_course"
    version = client.post(base + f"/datasets/{did}/versions", headers=student, json={"revision": dataset["revision"]})
    assert version.status_code == 200, version.text
    assert version.json()["counts"] == {"train": 12, "val": 4, "test": 4}
    with app.state.session_factory() as db:
        image = db.scalar(select(VisionImage).where(VisionImage.dataset_id == did, VisionImage.name == "gtsdb-00019.png"))
        assert image.source_json["group_id"] == "gtsdb-00019"
        assert image.source_json["course_dataset_version"] == manifest["version"]


@pytest.mark.parametrize("failure", ["missing", "hash", "manifest"])
def test_bad_installed_course_never_creates_placeholder_dataset(course, failure):
    client, app, settings, sid, student, _, base, archive, manifest = course
    if failure == "missing":
        archive.unlink()
    elif failure == "hash":
        data = bytearray(archive.read_bytes())
        data[50] ^= 1
        archive.write_bytes(data)
    else:
        manifest["images"][1]["pixel_sha256"] = manifest["images"][0]["pixel_sha256"]
        (archive.parent / "manifest.json").write_text(json.dumps(manifest))
    response = client.post(base + "/preset", headers=student, json={"kind": "traffic_sign"})
    assert response.status_code == 422, response.text
    with app.state.session_factory() as db:
        assert not list(db.scalars(select(PerceptionDataset).where(PerceptionDataset.session_id == sid)))


def test_course_result_requires_every_original_and_matching_class_mapping(course):
    _, _, _, _, _, _, _, _, manifest = course
    frames = [{"source_name": i["name"], "pixel_sha256": i["pixel_sha256"], "width": i["width"], "height": i["height"],
               "annotation_status": "reviewed", "annotations": copy.deepcopy(i["boxes"])}
              for n, i in enumerate(manifest["images"])]
    names = [c["name"] for c in manifest["classes"]]
    assert len(verify_imported_course(manifest, frames, names)) == 20
    for mutate in (lambda f: f.pop(), lambda f: f[0].update(pixel_sha256="f" * 64),
                   lambda f: f[1].update(source_name=f[0]["source_name"]),
                   lambda f: f[0].update(annotation_status="unreviewed"),
                   lambda f: f[1].update(annotations=[])):
        wrong = copy.deepcopy(frames)
        mutate(wrong)
        with pytest.raises(DomainValidationError, match="课程"):
            verify_imported_course(manifest, wrong, names)
    with pytest.raises(DomainValidationError):
        verify_imported_course(manifest, frames, list(reversed(names)))


@pytest.mark.parametrize("failure", ["class_swap", "image_swap", "coordinate", "redistribute"])
def test_equal_total_box_counts_cannot_hide_changed_course_labels(course, failure):
    manifest = course[-1]
    frames = [{"source_name": i["name"], "pixel_sha256": i["pixel_sha256"], "width": i["width"], "height": i["height"],
               "annotation_status": "reviewed", "annotations": copy.deepcopy(i["boxes"])} for i in manifest["images"]]
    if failure == "class_swap":
        frames[1]["annotations"][0]["class_id"], frames[1]["annotations"][1]["class_id"] = 1, 0
    elif failure == "image_swap":
        frames[1]["annotations"], frames[2]["annotations"] = frames[2]["annotations"], frames[1]["annotations"]
    elif failure == "coordinate":
        frames[1]["annotations"][0]["bbox_xyxy"][0] += .01
    else:
        frames[2]["annotations"].append(frames[1]["annotations"].pop())
    assert sum(len(f["annotations"]) for f in frames) == manifest["counts"]["boxes"]
    with pytest.raises(DomainValidationError, match="逐图"):
        verify_imported_course(manifest, frames, [c["name"] for c in manifest["classes"]])


def test_course_label_comparison_accepts_yolo_roundoff_and_ignores_annotation_order(course):
    manifest = course[-1]
    frames = [{"source_name": i["name"], "pixel_sha256": i["pixel_sha256"], "width": i["width"], "height": i["height"],
               "annotation_status": "reviewed", "annotations": list(reversed(copy.deepcopy(i["boxes"])))} for i in manifest["images"]]
    for frame in frames:
        for annotation in frame["annotations"]:
            x1, y1, x2, y2 = annotation["bbox_xyxy"]
            cx, cy = round((x1+x2)/96, 10), round((y1+y2)/64, 10)
            w, h = round((x2-x1)/48, 10), round((y2-y1)/32, 10)
            annotation["bbox_xyxy"] = [(cx-w/2)*48, (cy-h/2)*32, (cx+w/2)*48, (cy+h/2)*32]
    assert len(verify_imported_course(manifest, frames, [c["name"] for c in manifest["classes"]])) == 20


def test_real_gtsdb_00758_equal_left_edges_survive_yolo_roundoff(course):
    manifest = copy.deepcopy(course[-1])
    source = manifest["images"][-1]
    source.update(name="gtsdb-00758.png", width=1360, height=800, boxes=[
        {"class_id": 0, "bbox_xyxy": [982, 521, 1015, 554]},
        {"class_id": 0, "bbox_xyxy": [374, 515, 407, 548]},
        {"class_id": 0, "bbox_xyxy": [376, 548, 408, 580]},
        {"class_id": 0, "bbox_xyxy": [982, 553, 1016, 587]},
    ])
    frames = [{"source_name": i["name"], "pixel_sha256": i["pixel_sha256"], "width": i["width"], "height": i["height"],
               "annotation_status": "reviewed", "annotations": copy.deepcopy(i["boxes"])} for i in manifest["images"]]
    for annotation in frames[-1]["annotations"]:
        x1, y1, x2, y2 = annotation["bbox_xyxy"]
        cx, cy = float(f"{(x1+x2)/2720:.10f}"), float(f"{(y1+y2)/1600:.10f}")
        w, h = float(f"{(x2-x1)/1360:.10f}"), float(f"{(y2-y1)/800:.10f}")
        annotation["bbox_xyxy"] = [(cx-w/2)*1360, (cy-h/2)*800, (cx+w/2)*1360, (cy+h/2)*800]
    assert frames[-1]["annotations"][0]["bbox_xyxy"][0] > frames[-1]["annotations"][3]["bbox_xyxy"][0]
    names = [c["name"] for c in manifest["classes"]]
    assert len(verify_imported_course(manifest, frames, names)) == 20
    # One prediction cannot satisfy both of the true boxes sharing x=982.
    frames[-1]["annotations"][3] = copy.deepcopy(frames[-1]["annotations"][0])
    with pytest.raises(DomainValidationError, match="逐图"):
        verify_imported_course(manifest, frames, names)


def test_box_match_uses_augmenting_path_for_overlapping_tolerance_candidates():
    wanted = [(0, .1, .2, .3, .4), (0, .1 + 1.5e-9, .2, .3, .4)]
    actual = [(0, .1 + .75e-9, .2, .3, .4), (0, .1 - .5e-9, .2, .3, .4)]
    assert _boxes_match(wanted, actual)
    assert not _boxes_match(wanted, [actual[1], actual[1]])


def test_untrusted_zip_cannot_set_fixed_splits(course):
    client, app, settings, _, student, _, base, archive, _ = course
    response = client.post(base + "/datasets", headers=student, json={"name": "Student upload"})
    did = response.json()["id"]
    response = client.put(base + f"/datasets/{did}/files", headers=student,
                          params={"name": "student.zip", "revision": 1}, content=archive.read_bytes())
    revision = response.json()["revision"]
    response = client.post(base + f"/datasets/{did}/import", headers=student, json={"revision": revision})
    assert response.status_code == 200, response.text
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, response.json()["id"])
        assert "course_manifest" not in job.payload_json
        directory = settings.data_root / "perception" / "jobs" / job.id
        result = execute(job.payload_json, directory, Controls(directory))
        VisionService(settings).complete_job(db, job, result)
        db.commit()
    assert all(i["split"] is None for i in client.get(base + f"/datasets/{did}/images", headers=student).json())


def test_appended_images_do_not_reimport_course_or_reassign_test_images(course):
    client, app, _, _, student, _, base, _, _ = course
    did = imported(course)
    dataset = next(d for d in client.get(base, headers=student).json()["datasets"] if d["id"] == did)
    with app.state.session_factory() as db:
        original = db.scalar(select(VisionImage).where(VisionImage.dataset_id == did))
        from pathlib import Path
        pixels = Path(original.path).read_bytes()
    response = client.put(base + f"/datasets/{did}/files", headers=student,
                          params={"name": "append.png", "revision": dataset["revision"]}, content=pixels)
    response = client.post(base + f"/datasets/{did}/import", headers=student, json={"revision": response.json()["revision"]})
    assert response.status_code == 200, response.text
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, response.json()["id"])
        assert "course_manifest" not in job.payload_json and len(job.payload_json["files"]) == 1
