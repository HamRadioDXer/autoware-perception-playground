#!/usr/bin/env python3
"""Summarize completed native evidence without reading or executing engines."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics


def read(path):
    return json.loads(path.read_text())


def resources(samples):
    samples = [s for s in samples if "cpu_ticks" in s]
    assert samples, "Missing CPU/memory/IO resource evidence"
    first, last = samples[0], samples[-1]
    gaps = [b["at"] - a["at"] for a, b in zip(samples, samples[1:])]
    ticks = [b - a for a, b in zip(first["cpu_ticks"], last["cpu_ticks"])]
    temperatures = {}
    for sample in samples:
        for sensor, value in sample.get("temperature_c", {}).items():
            temperatures[sensor] = max(value, temperatures.get(sensor, value))
    result = {
        "sample_count": len(samples),
        "sampling_gap_median_s": statistics.median(gaps) if gaps else None,
        "sampling_gap_max_s": max(gaps) if gaps else None,
        "cpu_busy_percent": 100 * (sum(ticks) - ticks[3] - ticks[4]) / max(sum(ticks), 1),
        "native_peak_rss_bytes": max(s.get("native_peak_rss_bytes", 0) for s in samples),
        "minimum_available_memory_bytes": min(s["available_memory_bytes"] for s in samples),
        "minimum_disk_free_bytes": min(s["disk_free_bytes"] for s in samples),
        "maximum_temperature_c": temperatures,
    }
    for name in ("network_bytes", "disk_bytes"):
        result[name] = {
            device: {metric: final - first[name][device][metric] for metric, final in values.items()}
            for device, values in last.get(name, {}).items() if device in first.get(name, {})
        }
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--expected-pairs", type=int, default=10)
    p.add_argument("--expected-continuous-pairs", type=int, default=10)
    a = p.parse_args()
    summary = read(a.root / "summary.json")
    binaries = {row["binary_sha256"] for row in summary}
    assert len(binaries) == 1, "Acceptance mixed executable versions"
    all_runs = []
    verified_keys = set()
    verification_sources = {}
    historical_attestations = []
    black_camera_sha256 = hashlib.sha256(bytes(3 * 432 * 768)).hexdigest()
    for group in sorted(a.root.glob("group-*")):
        verification = read(group / "verification.json")
        assert verification["success"] and verification["completed_frames"] == 147
        verification_sources[group.name] = verification["source"]
        if verification["source"] != "direct_verifier":
            historical_attestations.append({"group": group.name, "source": verification["source"],
                                           "source_detail": verification.get("source_detail"),
                                           "limitations": verification.get("limitations", [])})
        for relative, expected in verification["input_evidence_sha256"].items():
            assert hashlib.sha256((group / relative).read_bytes()).hexdigest() == expected, "Evidence changed after oracle verification"
        baseline_manifest = group / "baseline.raw_manifest.json"
        occlusion_manifest = group / "occlusion.raw_manifest.json"
        if baseline_manifest.exists() and occlusion_manifest.exists():
            baseline_frames = read(baseline_manifest)["frames"]
            occlusion_frames = read(occlusion_manifest)["frames"]
            assert len(baseline_frames) == len(occlusion_frames) == 147
            assert all(b["sha256"] != o["sha256"] for b, o in zip(baseline_frames, occlusion_frames)), "A masked run preserved a complete raw frame unexpectedly"
        for mode in ("baseline", "threshold", "occlusion"):
            path = group / mode / "native_result.json"
            if not path.exists():
                continue
            native = read(path)
            assert native["status"] == "completed" and native["completed_frames"] == 147
            recorded = [row for row in summary if row["group"] == int(group.name.split("-")[-1]) and row["mode"] == mode]
            assert len(recorded) == 1, "Native result missing or duplicated in the durable summary"
            recorded = recorded[0]
            verified_keys.add((recorded["group"], mode))
            assert mode in verification["verified_modes"]
            required_evidence = {f"{mode}/native_result.json", f"{mode}.raw_manifest.json", f"{mode}.frame_proofs.json"}
            assert required_evidence <= set(verification["input_evidence_sha256"])
            assert recorded["completed_frames"] == native["completed_frames"]
            proof = read(group / f"{mode}.frame_proofs.json")
            raw_manifest = read(group / f"{mode}.raw_manifest.json")
            assert len(proof) == raw_manifest["completed_frames"] == 147
            for item in proof:
                pixel = item["input_proof"]
                changed = [cam for cam, hashes in pixel["camera_rgb_chw_sha256"].items()
                           if hashes["before"] != hashes["after"]]
                assert changed == (["CAM_FRONT_LEFT"] if mode == "occlusion" else [])
                if mode == "occlusion":
                    assert pixel["camera_rgb_chw_sha256"]["CAM_FRONT_LEFT"]["after"] == black_camera_sha256, "Masked input is not the promised all-black uint8 RGB camera"
                assert item["raw_reused"] == (mode == "threshold")
            latency = [f["inference_ms"] for f in native["frames"]]
            report = {key: native[key] for key in (
                "completed_frames", "elapsed_s", "inference_fps", "raw_reused_frames",
                "raw_inferred_frames", "reference_bit_exact", "reference_tensors_compared")}
            report.update(group=group.name, mode=mode,
                          end_to_end_fps=147/native["elapsed_s"],
                          test_wrapper_wall_s=recorded["wall_s"],
                          inference_median_ms=statistics.median(latency),
                          inference_min_ms=min(latency), inference_max_ms=max(latency),
                          resources=resources(read(group / f"{mode}.resources.json")))
            all_runs.append(report)
    pairs = {mode: len([r for r in all_runs if r["mode"] == mode]) for mode in ("baseline", "occlusion")}
    assert pairs == {"baseline": a.expected_pairs, "occlusion": a.expected_pairs}, pairs
    summary_keys = [(row["group"], row["mode"]) for row in summary]
    assert len(summary_keys) == len(set(summary_keys)) and set(summary_keys) == verified_keys, "Summary and verified native runs differ"
    segments = []
    for number in sorted({row["group"] for row in summary}):
        rows = [row for row in summary if row["group"] == number and row["mode"] in ("baseline", "occlusion")]
        assert len(rows) == 2 and {row["mode"] for row in rows} == {"baseline", "occlusion"}
        assert all(row["status"] == "completed" and row["completed_frames"] == 147 for row in rows)
        boots = {row.get("boot_id") for row in rows}
        # Old records lacking a captured boot ID remain valid single-run
        # evidence, but cannot establish an uninterrupted acceptance segment.
        if len(boots) != 1 or None in boots:
            continue
        boot = boots.pop()
        if segments and segments[-1]["boot_id"] == boot and segments[-1]["last_group"] == number - 1:
            segments[-1]["last_group"] = number
            segments[-1]["pairs"] += 1
        else:
            segments.append({"boot_id": boot, "first_group": number, "last_group": number, "pairs": 1})
    continuous = max(segments, key=lambda segment: segment["pairs"], default={"pairs": 0})
    assert continuous["pairs"] >= a.expected_continuous_pairs, continuous
    parity = read(a.root / "group-01/render_parity.json")
    assert parity["success"] and len(parity["frames"]) == 147 and parity["checks"] == 2058
    baselines = [r for r in all_runs if r["mode"] == "baseline"]
    assert all(r["reference_bit_exact"] and r["reference_tensors_compared"] == 2793 for r in baselines)
    interruptions = [read(path) for path in sorted(a.root.glob("interruption-*.json"))]
    boot_ids = {row.get("boot_id") for row in summary}
    known_boot_ids = boot_ids - {None}
    uninterrupted = not interruptions and len(known_boot_ids) == 1 and None not in boot_ids
    report = {"success": True, "completion_validated": True,
              "uninterrupted": uninterrupted,
              "stability_result": "host_restart_interrupted_series" if interruptions or len(known_boot_ids) > 1 else ("one_verified_boot" if uninterrupted else "boot_history_incomplete"),
              "binary_sha256": binaries.pop(), "pairs": a.expected_pairs,
              "continuous_segment": continuous,
              "required_continuous_pairs": a.expected_continuous_pairs,
              "oracle_verification_sources": verification_sources,
              "historical_oracle_attestations": historical_attestations,
              "black_camera_rgb_chw_sha256": black_camera_sha256,
              "full_frames_per_run": 147, "reference_tensor_comparisons": 2793*a.expected_pairs,
              "render_parity_checks": 2058, "native_runs": len(all_runs), "runs": all_runs,
              "trusted_course_only": True, "isolation_validated": False,
              "interrupted_attempts": interruptions,
              "concurrent_workloads": [read(path) for path in sorted(a.root.glob("workload-*.json"))],
              "timing_scope": "inference excludes startup/JPEG decode/render/disk; end_to_end_fps includes them"}
    (a.root / "acceptance_report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k != "runs"}, indent=2))


if __name__ == "__main__":
    main()
