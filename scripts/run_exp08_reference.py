#!/usr/bin/env python3
"""Prepare and run a real reference without creating a student's grade.

Publication is explicit. Existing output directories are never overwritten.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from datetime import datetime

PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLATFORM / "backend"))
from app.config import get_settings, load_yaml
from app.calibration_runtime import sha256_file, verify_hashes, write_json
from app.fusion_course import defaults
from app.services.common import sha256_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    root = settings.data_root / "perception/fusion"
    manifest_path = root / "preset/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    verify_hashes(manifest["file_hashes"])
    frames = [f for f in manifest["frames"] if f["split"] == "evaluation"]
    if len(frames) != 200:
        raise ValueError("正式参考需要固定 200 帧验收片段")
    course = load_yaml(settings.rule_file("EXP08"))
    model = settings.vision_model_root / "yolo26n.pt"
    output = (args.output or settings.data_root / "perception/jobs" /
              ("exp08-reference-" + datetime.now().strftime("%Y%m%d-%H%M%S"))).resolve()
    output.mkdir(parents=True, exist_ok=False)
    request = {"kind": "FUSION_ASSESS", "node": "prediction", "source": "kitti_offline",
        "reference": True, "frames": frames, "course": course, "parameters": defaults(course),
        "dataset_digest": sha256_json(manifest), "truth_path": manifest["truth_path"],
        "file_hashes": {**manifest["file_hashes"], str(manifest_path): sha256_file(manifest_path)},
        "model_root": str(settings.perception_model_root), "cache_root": str(settings.data_root / "perception/engines"),
        "autoware_root": str(settings.perception_autoware_root), "fusion_root": str(root),
        "vision_python": str(settings.vision_python), "yolo_model": str(model), "yolo_sha256": sha256_file(model),
        "model_hashes": {p.name: sha256_file(p) for p in settings.perception_model_root.glob("*_centerpoint_tiny.onnx")},
        "source_manifest_sha256": sha256_file(PLATFORM / "fusion_ws/sources.json")}
    write_json(output / "request.json", request)
    print(f"Reference input: {output / 'request.json'}", flush=True)
    if args.prepare_only:
        return
    with (output / "runtime.log").open("wb") as log:
        subprocess.run(["bash", str(PLATFORM / "scripts/start_fusion_runtime.sh"), "--request",
            str(output / "request.json"), "--result", str(output / "result.json")],
            stdout=log, stderr=subprocess.STDOUT, check=True, timeout=1800)
    result = json.loads((output / "result.json").read_text())
    if not result.get("ok"):
        raise ValueError("参考运行失败，不能发布")
    print(json.dumps({k: v for k, v in result["result"]["metrics"].items() if k != "frames"}, indent=2))
    if args.publish:
        subprocess.run([sys.executable, str(PLATFORM / "scripts/publish_exp08_reference.py"),
                        "--run", str(output)], check=True)


if __name__ == "__main__":
    main()
