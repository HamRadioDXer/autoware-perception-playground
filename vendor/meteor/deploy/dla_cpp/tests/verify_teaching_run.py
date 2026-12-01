#!/usr/bin/env python3
"""Validate trusted native outputs and persist a separate verification record."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time

import numpy as np


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record_verification(args, count):
    root = args.baseline.parent
    evidence = {}
    modes = []
    for mode in ("baseline", "threshold", "occlusion"):
        output = getattr(args, mode)
        if not output:
            continue
        assert output.parent == root, "Verification modes must share one evidence directory"
        modes.append(mode)
        for path in (output / "native_result.json", root / f"{mode}.raw_manifest.json",
                     root / f"{mode}.frame_proofs.json"):
            if path.exists():
                evidence[str(path.relative_to(root))] = digest(path)
    checks = ["assets_and_structured_contract"]
    if args.baseline_cache:
        checks += ["depth_ego_trajectory_stationary_raw_oracle", "full_occ_at_sequence_endpoints"]
    if args.occlusion:
        checks.append("mask_input_and_raw_changes")
    if args.threshold:
        checks.append("threshold_cache_and_temporal_replay")
    record = {"success": True, "source": "direct_verifier", "verified_at": time.time(),
              "completed_frames": count, "verified_modes": modes,
              "verification_script_sha256": digest(Path(__file__)),
              "input_evidence_sha256": evidence,
              "checks": checks}
    temporary = root / "verification.json.tmp"
    with temporary.open("w") as stream:
        json.dump(record, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(root / "verification.json")
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def verify(output):
    result = read(output / "native_result.json")
    assert result["status"] == "completed" and result["success"]
    assert result["all_19_outputs"]
    assert len(result["tensor_contract"]["tail"]) == 24  # five inputs plus 19 outputs
    count = result["completed_frames"]
    assert count > 0 and count == result["total_frames"]
    for index in range(count):
        frame = read(output / "frames" / f"{index:04d}" / "frame.json")
        assert frame["index"] == frame["frame_index"] == index
        assert frame["frame_id"] == str(frame["source_frame_id"])
        cameras = frame["assets"]["cameras"]
        assert set(cameras) == {
            "CAM_FRONT_LEFT", "CAM_FRONT_WIDE", "CAM_FRONT_RIGHT",
            "CAM_BACK_LEFT", "CAM_BACK_WIDE", "CAM_BACK_RIGHT",
        }
        for name, camera in cameras.items():
            assert set(camera) >= {
                "rgb", "depth", "segmentation", "overlay", "overlay_2d",
                "overlay_3d", "overlay_path", "depth_mean_binary",
            }
            assert all((output / relative).is_file() for relative in camera.values())
            depth = np.fromfile(output / camera["depth_mean_binary"], dtype="<f4")
            meta = frame["cameras"][name]["depth_mean"]
            assert depth.size == meta["width"] * meta["height"] == 96 * 54
            assert meta["unit"] == "m" and np.isfinite(depth).all()
            assert np.isclose(depth.min(), meta["min"]) and np.isclose(depth.max(), meta["max"])
            assert np.isclose(depth.mean(dtype=np.float64), meta["mean"])
        for obj in frame["objects"]:
            assert np.shape(obj["future_paths"]) == (3, 6, 2)
            assert np.isclose(sum(obj["probabilities"]), 1)
            assert obj["future_xy"] == obj["future_paths"][obj["selected_mode"]]
            if obj["stationary_source"] == "trajectory_fallback":
                last = obj["future_xy"][-1]
                assert obj["stationary"] == (np.hypot(last[0] - obj["x"], last[1] - obj["y"]) < .5)
        assert len(frame["ego"]["paths"]) == 3
        assert all(len(path) == 6 for path in frame["ego"]["paths"])
        probabilities = frame["traffic_light"]["probabilities"]
        assert len(probabilities) == 4 and np.isclose(sum(probabilities), 1)
        assert frame["traffic_light"]["state"] == ["none", "green", "yellow", "red"][int(np.argmax(probabilities))]
        binary = output / frame["assets"]["occupancy_binary"]
        points = np.fromfile(binary, dtype=np.uint8).reshape(-1, 4)
        assert len(points) == frame["occupancy"]["voxel_count"]
        assert np.all(points[:, :2] < 200) and np.all(points[:, 2] < 16)
        assert np.all((points[:, 3] > 0) & (points[:, 3] < 10))
        if result["mode"] == "occlusion":
            proof = frame["input_proof"]
            changed_cameras = [name for name, hashes in proof["camera_rgb_chw_sha256"].items() if hashes["before"] != hashes["after"]]
            assert proof["masked_camera_applied"] and changed_cameras == [proof["masked_camera"]]
            assert frame["metrics"]["raw_reused"] is False
    return result


def verify_raw_fields(output, cache):
    """Check exported fields against independent reads of original NPZ heads."""
    camera_order = ["CAM_FRONT_WIDE", "CAM_FRONT_LEFT", "CAM_FRONT_RIGHT", "CAM_BACK_WIDE",
                    "CAM_BACK_LEFT", "CAM_BACK_RIGHT", "CAM_FRONT_NARROW", "CAM_BACK_NARROW"]
    result = read(output / "native_result.json")
    for index in range(result["completed_frames"]):
        frame = read(output / f"frames/{index:04d}/frame.json")
        with np.load(cache / f"predictions/{index:04d}.npz") as raw:
            depth = raw["depth_mean"].astype(np.float32)[0]
            for camera, assets in frame["assets"]["cameras"].items():
                actual = np.fromfile(output / assets["depth_mean_binary"], dtype="<f4").reshape(54, 96)
                assert np.array_equal(actual, depth[camera_order.index(camera)])
            if index in (0, result["completed_frames"] - 1):
                # Check the full grid at both sequence endpoints, including the
                # upper levels/buildings omitted by the original OCC preview.
                classes = np.argmax(raw["occ"][0], axis=0).astype(np.uint8)
                level, row, column = np.nonzero(classes)
                expected_voxels = np.column_stack((row, column, level, classes[level, row, column])).astype(np.uint8)
                actual_voxels = np.fromfile(output / frame["assets"]["occupancy_binary"], dtype=np.uint8).reshape(-1, 4)
                assert np.array_equal(actual_voxels, expected_voxels), f"Full OCC export mismatch at frame {index}"
            ego = raw["ego"].astype(np.float32).reshape(-1)
            assert np.array_equal(np.asarray(frame["ego"]["paths"], dtype=np.float32), ego[:36].reshape(3, 6, 2))
            trajectory = raw["traj"].astype(np.float32)[0]
            stationary = raw["stationary"].astype(np.float64).reshape(400, 250)
            healthy = stationary.std() >= .05 and np.ptp(stationary) >= .20
            for obj in frame["objects"]:
                # Original renderer lookup uses double arithmetic, including at
                # exact grid boundaries. Forecast offsets are float32 outputs.
                row, column = int((80.0 - obj["x"]) / .4), int((50.0 - obj["y"]) / .4)
                offsets = trajectory[:36, row, column].reshape(3, 6, 2)
                expected = offsets + np.asarray([obj["x"], obj["y"]], dtype=np.float32)
                assert np.array_equal(expected, np.asarray(obj["future_paths"], dtype=np.float32))
                selected = int(np.argmax(trajectory[36:39, row, column]))
                assert obj["selected_mode"] == selected
                stationary_expected = bool(stationary[row, column] > 0) if healthy else bool(np.hypot(*offsets[selected, -1]) < .5)
                assert obj["stationary"] == stationary_expected


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--threshold", type=Path)
    parser.add_argument("--occlusion", type=Path)
    parser.add_argument("--baseline-cache", type=Path)
    parser.add_argument("--occlusion-cache", type=Path)
    args = parser.parse_args()
    assert not (args.baseline.parent / "verification.json").exists(), "Refusing to overwrite an existing verification record"
    base = verify(args.baseline)
    assert base["raw_inferred_frames"] == base["completed_frames"]
    if args.baseline_cache:
        verify_raw_fields(args.baseline, args.baseline_cache)
    if args.threshold:
        threshold = verify(args.threshold)
        assert threshold["raw_inferred_frames"] == 0
        assert threshold["raw_reused_frames"] == threshold["completed_frames"]
        for index in range(base["completed_frames"]):
            a = read(args.baseline / f"frames/{index:04d}/frame.json")
            b = read(args.threshold / f"frames/{index:04d}/frame.json")
            assert a["traffic_light"] == b["traffic_light"]
            assert a["ego"] == b["ego"]
            if threshold["thresholds"]["det2d"] < base["thresholds"]["det2d"]:
                assert sum(len(c["boxes2d"]) for c in b["cameras"].values()) >= sum(len(c["boxes2d"]) for c in a["cameras"].values())
    if args.occlusion:
        occlusion = verify(args.occlusion)
        assert occlusion["raw_inferred_frames"] == occlusion["completed_frames"]
        assert occlusion["identity"]["masked_camera"]
        assert occlusion["masked_camera_applied"]
        frame = read(args.occlusion / "frames/0000/frame.json")
        proof = frame["input_proof"]
        changed_cameras = [name for name, hashes in proof["camera_rgb_chw_sha256"].items() if hashes["before"] != hashes["after"]]
        assert proof["masked_camera_applied"] and changed_cameras == [proof["masked_camera"]]
        assert args.baseline_cache and args.occlusion_cache
        verify_raw_fields(args.occlusion, args.occlusion_cache)
        changed = []
        with np.load(args.baseline_cache / "predictions/0000.npz") as a, np.load(args.occlusion_cache / "predictions/0000.npz") as b:
            assert len(a.files) == len(b.files) == 19
            for name in a.files:
                assert a[name].shape == b[name].shape and a[name].dtype == b[name].dtype
                assert np.isfinite(a[name]).all() and np.isfinite(b[name]).all()
                if not np.array_equal(a[name], b[name]):
                    changed.append(name)
        assert changed, "Occlusion did not change any raw model output"
        print("Occlusion changed raw outputs:", ", ".join(changed))
    record_verification(args, base["completed_frames"])
    print("Native teaching artifact acceptance: PASS")


if __name__ == "__main__":
    main()
