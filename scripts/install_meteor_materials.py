#!/usr/bin/env python3
"""Copy approved existing course materials without touching the source project.

Two phases: copy; finalize after the native course bundle passes inspection.
The generated model ZIP is also the documented student import template.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.meteor_runtime import CAMERAS, MODEL_FILES, PLUGINS, installed_identity
from app.calibration_runtime import sha256_file, write_json


def source_file(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("Missing/outside course source: " + str(relative))
    return path


def copy_verified(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    expected = sha256_file(source)
    if destination.exists() and sha256_file(destination) == expected:
        return expected
    tmp = destination.with_name(destination.name + ".partial")
    shutil.copyfile(source, tmp)
    if sha256_file(tmp) != expected:
        raise ValueError("Copy integrity failure")
    tmp.replace(destination)
    return expected


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", type=Path, default=Path("/home/jetson/meteor"))
    parser.add_argument("--scene", default="data/valday/Pct6CqsV_2026-01-23T15-26-01+0900_142")
    parser.add_argument("--inspect-result", type=Path)
    args = parser.parse_args()
    source = args.source_root.resolve()
    model = ROOT / "models/meteor/course"
    data = ROOT / "data/meteor/course"
    state = ROOT / "var/deployment/meteor"
    for directory in (model, data, state):
        directory.mkdir(parents=True, exist_ok=True)
    source_hashes = {}
    for name in MODEL_FILES:
        original = source_file(source, "out/dla_cpp_v3/" + name)
        source_hashes[str(original)] = copy_verified(original, model / name)
    scene = source_file(source, args.scene + "/manifest.json").parent
    manifest = json.loads((scene / "manifest.json").read_text())
    if len(manifest["frames"]) != 147 or set(manifest["cams"]) != set(CAMERAS):
        raise ValueError("Expected the approved 147-frame eight-camera course scene")
    paths = {"manifest.json", "ego_motion.npz"}
    for frame in manifest["frames"]:
        for cam in CAMERAS:
            paths.add(frame["imgs"][cam])
    hashes = {}
    for relative in sorted(paths):
        original = source_file(scene, relative)
        hashes[relative] = copy_verified(original, data / relative)
        source_hashes[str(original)] = hashes[relative]
    release = {"schema_version": 1, "name": "METEOR 八路课程片段", "source": str(scene),
               "files": hashes, "source_manifest_sha256": hashes["manifest.json"],
               "frame_count": 147, "frame_ids": [str(f["frame"]) for f in manifest["frames"]],
               "camera_order": list(CAMERAS), "human_ground_truth_validated": False}
    write_json(data / "course_manifest.json", release)
    snapshot = json.loads((ROOT / "vendor/meteor/SOURCE_MANIFEST.json").read_text())
    for entry in snapshot["files"]:
        original = source / entry["path"]
        if original.is_file():
            source_hashes[str(original)] = sha256_file(original)
    # Do not overwrite the first pre-deployment record on subsequent finalize calls.
    original_record = state / "original-source-before.json"
    if not original_record.exists():
        write_json(original_record, source_hashes)
    if args.inspect_result:
        inspected = json.loads(args.inspect_result.read_text())
        tensors = inspected.get("tensor_contract")
        if not tensors or len(tensors.get("tail", {})) < 19:
            raise ValueError("Native engine tensor inspection is incomplete")
        runtime = installed_identity(ROOT / "var/meteor/bin/meteor_teaching", ROOT / "var/meteor/lib")
        model_manifest = {"schema_version": 1, "semantic_contract_version": "meteor-bevlane-v1", "name": "METEOR v157 · 双 DLA＋GPU", "source": "existing validated METEOR v157 DLA pipeline",
                          "camera_order": list(CAMERAS), "calibration_domain": "dataset_replay",
                          "files": {n: sha256_file(model / n) for n in MODEL_FILES},
                          "runtime": {k: runtime[k] for k in ("architecture", "tensorrt_version", "plugin_hashes")},
                          "tensors": tensors}
        write_json(model / "model_manifest.json", model_manifest)
        archive = state / "meteor-course-model-v1.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as bundle:
            for name in (*MODEL_FILES, "model_manifest.json"):
                bundle.write(model / name, name)
        (state / "meteor-course-model-v1.zip.sha256").write_text(sha256_file(archive) + "  " + archive.name + "\n")
    print(json.dumps({"model_root": str(model), "dataset_root": str(data), "frames": 147, "copied_files": len(paths) + 3,
                      "model_manifest_ready": (model / "model_manifest.json").is_file()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
