#!/usr/bin/env python3
"""Run only an administrator-selected trusted course, retaining resource evidence.

This native test does not claim to validate model isolation. It never accepts a
student upload. Production imports must use the platform sandbox coordinator.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(stream.read()).hexdigest()


def write_json(path, value):
    """Keep complete evidence across termination; never expose partial JSON."""
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w") as stream:
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def frame_proofs(output, completed):
    proofs = []
    for index in range(completed):
        path = output / f"frames/{index:04d}/frame.json"
        frame = json.loads(path.read_text())
        proofs.append({"index": index, "frame_id": frame["frame_id"],
                       "frame_json_sha256": digest(path),
                       "input_proof": frame["input_proof"],
                       "raw_reused": frame["metrics"]["raw_reused"]})
    return proofs


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--platform", type=Path, required=True)
    p.add_argument("--assets", type=Path, required=True)
    p.add_argument("--scene", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--reference", type=Path)
    p.add_argument("--groups", type=int, default=1)
    p.add_argument("--start-group", type=int, default=1,
                   help="Explicitly resume numbered groups through --groups; existing targets are rejected")
    p.add_argument("--modes", nargs="+", choices=("baseline", "threshold", "occlusion"),
                   default=("baseline", "threshold", "occlusion"))
    p.add_argument("--first-threshold", action="store_true")
    p.add_argument("--render-parity", type=Path)
    p.add_argument("--frames", type=int)
    p.add_argument("--discard-repeat-artifacts", action="store_true")
    a = p.parse_args()
    assert 1 <= a.start_group <= a.groups
    sys.path.insert(0, str(a.platform / "backend"))
    from app.meteor_runtime import resource_sample
    binary = a.platform / "var/meteor/bin/meteor_teaching"
    binary_hash = digest(binary)
    a.output.mkdir(parents=True, exist_ok=True)
    summary_path = a.output / "summary.json"
    summaries = json.loads(summary_path.read_text()) if a.start_group > 1 else []
    if summaries:
        assert {row["binary_sha256"] for row in summaries} == {binary_hash}, "Resume executable differs"
        assert all(row["group"] < a.start_group for row in summaries), "Resume would overwrite a completed group"
        assert {row["group"] for row in summaries} == set(range(1, a.start_group)), "Resume has a missing group"
        for number in range(1, a.start_group):
            assert {row["mode"] for row in summaries if row["group"] == number} >= {"baseline", "occlusion"}, "Resume requires complete earlier pairs"
    elif summary_path.exists():
        raise AssertionError("Existing acceptance summary: use explicit --start-group with new targets")
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    for group in range(a.start_group - 1, a.groups):
        work = a.output if a.groups == 1 else a.output / f"group-{group + 1:02d}"
        if work != a.output:
            work.mkdir(parents=True, exist_ok=False)
        modes = list(a.modes)
        if group == 0 and a.first_threshold and "threshold" not in modes:
            modes.insert(modes.index("baseline") + 1, "threshold")
        for mode in modes:
            assert digest(binary) == binary_hash, "Frozen executable changed during acceptance"
            output = work / mode
            cache = work / ("cache-occlusion" if mode == "occlusion" else "cache-baseline")
            assert not output.exists(), f"Refusing to overwrite existing native output: {output}"
            assert not (work / f"{mode}.log").exists(), "Refusing to overwrite existing run log"
            cmd = ["flock", "-n", "-F", f"/tmp/autonomous-teaching-exp06-native-{os.getuid()}.lock",
                   str(binary), "--assets", str(a.assets), "--scene", str(a.scene),
                   "--output", str(output), "--raw-cache", str(cache), "--mode", mode]
            if a.frames:
                cmd += ["--frames", str(a.frames)]
            if mode == "baseline" and a.reference:
                cmd += ["--reference", str(a.reference)]
            if mode == "threshold":
                cmd += ["--th2d", ".15", "--th-vehicle", ".2", "--th-vru", ".1"]
            if mode == "occlusion":
                cmd += ["--mask-camera", "CAM_FRONT_LEFT"]
            samples = []
            started = time.monotonic()
            last_checkpoint = started
            write_json(work / f"{mode}.attempt.json", {
                "status": "running", "started_at": time.time(), "boot_id": boot_id,
                "binary_sha256": binary_hash, "command": cmd,
                "trusted_course_only": True, "isolation_validated": False})
            with (work / f"{mode}.log").open("w") as log:
                child = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
                while True:
                    try:
                        sample = resource_sample()
                    except (OSError, ValueError, TypeError) as error:
                        # Transient sysfs reads must not orphan the test process.
                        sample = {"at": time.time(), "sampling_error": str(error)}
                    sample["disk_free_bytes"] = shutil.disk_usage(work).free
                    try:
                        status = dict(line.split(":", 1) for line in Path(f"/proc/{child.pid}/status").read_text().splitlines() if ":" in line)
                        sample["native_rss_bytes"] = int(status.get("VmRSS", "0 kB").split()[0]) * 1024
                        sample["native_peak_rss_bytes"] = int(status.get("VmHWM", "0 kB").split()[0]) * 1024
                    except (OSError, ValueError):
                        pass
                    samples.append(sample)
                    if time.monotonic() - last_checkpoint >= 10:
                        write_json(work / f"{mode}.resources.json", samples)
                        live = output / "live.json"
                        if live.exists():
                            completed = json.loads(live.read_text()).get("completed_frames", 0)
                            write_json(work / f"{mode}.frame_proofs.partial.json", frame_proofs(output, completed))
                        raw_manifest = cache / "raw_manifest.json"
                        if raw_manifest.exists():
                            write_json(work / f"{mode}.raw_manifest.partial.json", json.loads(raw_manifest.read_text()))
                        last_checkpoint = time.monotonic()
                    if child.poll() is not None:
                        break
                    time.sleep(.5)
            write_json(work / f"{mode}.resources.json", samples)
            assert child.returncode == 0, f"{mode} exited {child.returncode}: {work / (mode + '.log')}"
            result = json.loads((output / "native_result.json").read_text())
            assert result["status"] == "completed" and result["success"]
            keys = ("status", "completed_frames", "raw_reused_frames", "raw_inferred_frames",
                    "inference_fps", "inference_total_ms", "elapsed_s", "reference_bit_exact",
                    "reference_tensors_compared", "masked_camera_applied")
            summary = {key: result[key] for key in keys}
            summary.update(group=group + 1, mode=mode, wall_s=time.monotonic()-started,
                           binary_sha256=binary_hash, sample_count=len(samples),
                           boot_id=boot_id,
                           isolation_validated=False, trusted_course_only=True)
            manifest = json.loads((cache / "raw_manifest.json").read_text())
            write_json(work / f"{mode}.frame_proofs.json", frame_proofs(output, result["completed_frames"]))
            write_json(work / f"{mode}.raw_manifest.json", manifest)
            summaries.append(summary)
            write_json(summary_path, summaries)
            write_json(work / f"{mode}.attempt.json", {
                **summary, "finished_at": time.time(), "command": cmd})
            print(json.dumps(summary), flush=True)
            if group == 0 and mode == "baseline" and a.render_parity:
                subprocess.run([str(a.render_parity), str(a.assets), str(a.scene), str(cache),
                                str(output), str(work / "render_parity.json")], check=True)
        verify = [sys.executable, str(Path(__file__).with_name("verify_teaching_run.py")),
                        "--baseline", str(work / "baseline"),
                        "--occlusion", str(work / "occlusion"), "--baseline-cache", str(work / "cache-baseline"),
                        "--occlusion-cache", str(work / "cache-occlusion")]
        if (work / "threshold").exists():
            verify += ["--threshold", str(work / "threshold")]
        subprocess.run(verify, check=True)
        if a.discard_repeat_artifacts and group > 0:
            # This test owns these exact subdirectories; compact JSON/log evidence remains.
            for mode in modes:
                shutil.rmtree(work / mode / "frames")
            for cache_name in ("cache-baseline", "cache-occlusion"):
                shutil.rmtree(work / cache_name)


if __name__ == "__main__":
    main()
