"""Material integrity and dataset isolation at the real image runtime boundary."""
import json
import errno
from pathlib import Path
from types import SimpleNamespace
import zipfile

import pytest

from app.calibration_runtime import Controls, sha256_file
from app.vision_runtime import execute, prepare_dataset, safe_zip


@pytest.fixture
def image(tmp_path):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    path = tmp_path / "input.png"
    pixels = np.zeros((32, 48, 3), np.uint8)
    pixels[5:21, 10:25] = [80, 160, 220]
    assert cv2.imwrite(str(path), pixels)
    return path


def run_import(tmp_path, files, **extra):
    directory = tmp_path / "job"
    directory.mkdir()
    req = {"kind": "VISION_IMPORT", "files": [{"path": str(p)} for p in files],
           "input_hashes": {str(p): sha256_file(p) for p in files}, **extra}
    return execute(req, directory, Controls(directory))


def test_import_preserves_pixels_and_detects_duplicate_encoding(tmp_path, image):
    import cv2
    second = tmp_path / "same.bmp"
    assert cv2.imwrite(str(second), cv2.imread(str(image)))
    result = run_import(tmp_path, [image, second])
    assert result["frame_count"] == 1
    assert result["duplicate_count"] == 1
    frame = result["frames"][0]
    assert frame["width"] == 48 and frame["height"] == 32
    assert len(frame["dhash"]) == 16
    assert frame["annotation_status"] == "unreviewed"
    assert result["file_hashes"][frame["path"]] == sha256_file(Path(frame["path"]))


@pytest.mark.parametrize("name", ["../outside.png", "/outside.png", "a\\outside.png"])
def test_zip_rejects_unsafe_paths(tmp_path, name):
    archive = tmp_path / "invalid.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(name, b"unsafe")
    with pytest.raises(ValueError, match="ZIP_PATH_INVALID"):
        safe_zip(archive, tmp_path / "out", Controls(tmp_path))


def test_yolo_zip_never_runs_download(tmp_path, image):
    archive = tmp_path / "yolo.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("data.yaml", "names: [object]\ndownload: 'echo unsafe'\n")
        z.write(image, "images/train/example.png")
    with pytest.raises(ValueError, match="download"):
        run_import(tmp_path, [archive])


def test_yolo_zip_reads_ground_truth_and_split(tmp_path, image):
    archive = tmp_path / "yolo.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("data.yaml", "names: [object]\n")
        z.write(image, "images/train/example.png")
        z.writestr("labels/train/example.txt", "0 0.5 0.5 0.5 0.5\n")
    result = run_import(tmp_path, [archive])
    frame = result["frames"][0]
    assert result["classes"] == ["object"]
    assert frame["split"] == "train"
    assert frame["annotation_status"] == "reviewed"
    assert frame["annotations"] == [{"class_id": 0, "bbox_xyxy": [12., 8., 36., 24.]}]


def test_dataset_refuses_cross_split_duplicate_pixels(tmp_path, image):
    frame = {"id": "a", "path": str(image), "sha256": sha256_file(image),
             "split": "train", "annotations": [{"class_id": 0, "bbox_xyxy": [1, 2, 20, 25]}]}
    req = {"classes": ["object"], "frames": [frame, {**frame, "id": "b", "split": "test"}]}
    with pytest.raises(ValueError, match="SPLIT_LEAKAGE"):
        prepare_dataset(req, tmp_path / "job")


def test_dataset_refuses_modified_input(tmp_path, image):
    req = {"classes": ["object"], "frames": [{"id": "a", "path": str(image), "sha256": "0"*64,
        "split": "train", "annotations": []}]}
    with pytest.raises(ValueError, match="INPUT_CHANGED"):
        prepare_dataset(req, tmp_path / "job")


def test_dataset_refuses_invalid_labels(tmp_path, image):
    req = {"classes": ["object"], "frames": [{"id": "a", "path": str(image), "sha256": sha256_file(image),
        "split": "train", "annotations": [{"class_id": 0, "bbox_xyxy": [-1, 2, 20, 25]}]}]}
    with pytest.raises(ValueError, match="LABEL_INVALID"):
        prepare_dataset(req, tmp_path / "job")


def test_dataset_exports_explicit_fixed_splits(tmp_path, image):
    import yaml
    frame = {"id": "a", "path": str(image), "sha256": sha256_file(image),
             "split": "test", "annotations": [{"class_id": 0, "bbox_xyxy": [12., 8., 36., 24.]}]}
    path, splits, _ = prepare_dataset({"classes": ["object"], "frames": [frame]}, tmp_path / "job")
    spec = yaml.safe_load(path.read_text())
    assert spec["test"] == "images/test"
    assert len(splits["test"]) == 1 and not splits["train"]
    assert (path.parent / "labels/test/image-000000.txt").read_text().strip() == "0 0.500000000 0.500000000 0.500000000 0.500000000"


def test_runtime_refuses_low_space_before_loading_or_writing_model(tmp_path, monkeypatch):
    monkeypatch.setattr("app.vision_runtime.shutil.disk_usage", lambda _: SimpleNamespace(free=255 * 1024**2))
    directory = tmp_path / "job"
    with pytest.raises(OSError) as error:
        execute({"kind": "VISION_TRAIN"}, directory, Controls(directory))
    assert error.value.errno == errno.ENOSPC
    assert not list(directory.iterdir())
