"""Administrator release gate: actual native algorithms on every held-out frame.
Never synthesize labels, tune references per student, or publish zero references.
"""

import argparse, hashlib, json, os, pathlib, signal, subprocess, sys, time
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.calibration_runtime import sha256_file, write_json


def canonical_json(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )


p = argparse.ArgumentParser()
p.add_argument("--root", type=pathlib.Path, default=ROOT / "data/perception/preset")
p.add_argument("--repeat", action="store_true")
a = p.parse_args()
root = a.root.resolve()
manifest = json.loads((root / "manifest.json").read_text())
course = yaml.safe_load((ROOT / "configs/exp06.yaml").read_text())
directory = root / ("baseline-repeat" if a.repeat else "baseline")
directory.mkdir(exist_ok=True)
if (directory / "result.json").exists():
    raise SystemExit(
        "This baseline directory already has a result. Review it before rerunning."
    )
frames = [f for f in manifest["frames"] if f["split"] == "evaluation"]
practice = [f for f in manifest["frames"] if f["split"] == "practice"]
if (
    not frames
    or not practice
    or {f["content_sha256"] for f in frames} & {f["content_sha256"] for f in practice}
):
    raise ValueError("Invalid/overlapping split")
params = {
    a: {k: v["default"] for k, v in spec.items()}
    for a, spec in course["parameters"].items()
}
req = {
    "kind": "ASSESS",
    "algorithm": None,
    "parameters": params,
    "course": course,
    "frames": frames,
    "labelled": True,
    "file_hashes": {f["path"]: f["sha256"] for f in frames},
    "dataset_digest": hashlib.sha256(canonical_json(manifest).encode()).hexdigest(),
    "autoware_root": os.environ.get("APP_PERCEPTION_AUTOWARE_ROOT", "/home/wk/autoware"),
    "model_root": os.environ.get("APP_PERCEPTION_MODEL_ROOT", "/home/wk/autoware_data/lidar_centerpoint"),
    "cache_root": str(root.parent / "engines"),
}
write_json(directory / "request.json", req)
with (directory / "runtime.log").open("wb") as log:
    result = subprocess.Popen(
        [
            str(ROOT / "scripts/start_perception_runtime.sh"),
            "--request",
            str(directory / "request.json"),
            "--result",
            str(directory / "result.json"),
        ],
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        result.wait(timeout=1800)
    except BaseException:
        os.killpg(result.pid, signal.SIGTERM)
        try:
            result.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(result.pid, signal.SIGKILL)
            result.wait()
        raise
response = json.loads((directory / "result.json").read_text())
if result.returncode or not response.get("ok"):
    raise RuntimeError(response.get("error", "native baseline failed"))
r = response["result"]
m = r["metrics"]
refs = {
    "cluster_f1": m["cluster"]["geometry"]["f1"],
    "centerpoint_f1": m["centerpoint"]["geometry"]["f1"],
    "class_f1": m["centerpoint"]["class_macro_f1"],
}
if any(v is None or not 0 < v <= 1 for v in refs.values()):
    raise RuntimeError("Zero or missing quality reference: course cannot be published")
release = {
    "version": course["version"],
    "manifest_name": "manifest.json",
    "manifest_sha256": sha256_file(root / "manifest.json"),
    "course_configuration_sha256": hashlib.sha256(
        canonical_json(course).encode()
    ).hexdigest(),
    "references": refs,
    "model_hashes": r["runtime"]["centerpoint"]["model_hashes"],
    "runtime_fingerprints": {
        a: hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()
        for a, v in r["runtime"].items()
    },
    "baseline_sha256": sha256_file(directory / "result.json"),
    "baseline_frame_count": len(frames),
    "published_at": time.time(),
    "source": "actual native Autoware inference, human T4 annotations",
}
if a.repeat:
    old = json.loads((root / "baseline-candidate.json").read_text())
    if any(
        old.get(k) != release[k]
        for k in (
            "manifest_sha256",
            "course_configuration_sha256",
            "model_hashes",
            "runtime_fingerprints",
        )
    ):
        raise RuntimeError("Course inputs/runtime changed between baseline runs")
    delta = {k: abs(v - old["references"][k]) for k, v in refs.items()}
    if any(v > 0.005 for v in delta.values()):
        raise RuntimeError(
            "Metric repeatability exceeds 0.005; inspect the runtime before releasing"
        )
    write_json(
        root / "repeatability.json",
        {
            "absolute_metric_deltas": delta,
            "repeat_result_sha256": sha256_file(directory / "result.json"),
        },
    )
    if (root / "release.json").exists():
        raise RuntimeError(
            "Published releases are immutable; create a new course version"
        )
    old["published_at"] = time.time()
    old["repeat_result_sha256"] = sha256_file(directory / "result.json")
    write_json(root / "release.json", old)
    print("repeatability", delta)
else:
    if (root / "release.json").exists():
        raise RuntimeError(
            "Do not overwrite a published course release; bump the course version"
        )
    write_json(root / "baseline-candidate.json", release)
    print(json.dumps(release, indent=2))
