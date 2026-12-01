#!/usr/bin/env python3
"""Compare FP16 and INT8 UFLDv2 JSON output without third-party packages."""

import argparse
import json
import math
import statistics
from pathlib import Path


def percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[int(fraction * (len(ordered) - 1))]


def timing_summary(frames, warmup):
    selected = frames[min(warmup, len(frames)) :]
    result = {}
    for field in (
        "preprocess_ms",
        "inference_ms",
        "transfer_ms",
        "postprocess_ms",
        "end_to_end_ms",
    ):
        values = [float(frame[field]) for frame in selected if field in frame]
        if values:
            result[field] = {
                "mean": statistics.fmean(values),
                "p95": percentile(values, 0.95),
            }
    return result


def match_points(reference_lane, candidate_lane):
    lane_id = int(reference_lane["id"])
    coordinate = 1 if lane_id in (1, 2) else 0
    candidate_points = list(candidate_lane["points"])
    distances = []
    for reference_point in reference_lane["points"]:
        if not candidate_points:
            break
        match = min(
            candidate_points,
            key=lambda point: abs(point[coordinate] - reference_point[coordinate]),
        )
        if abs(match[coordinate] - reference_point[coordinate]) <= 2.0:
            distances.append(math.dist(reference_point, match))
    return distances


def compare(reference, candidate, warmup):
    reference_frames = reference["frames"]
    candidate_frames = candidate["frames"]
    frame_count = min(len(reference_frames), len(candidate_frames))
    exact_lane_sets = 0
    lane_presence_matches = 0
    lane_presence_total = frame_count * 4
    distances = []
    reference_points = 0
    candidate_points = 0

    for reference_frame, candidate_frame in zip(
        reference_frames[:frame_count], candidate_frames[:frame_count]
    ):
        reference_lanes = {int(lane["id"]): lane for lane in reference_frame["lanes"]}
        candidate_lanes = {int(lane["id"]): lane for lane in candidate_frame["lanes"]}
        if reference_lanes.keys() == candidate_lanes.keys():
            exact_lane_sets += 1
        for lane_id in range(4):
            reference_present = lane_id in reference_lanes
            candidate_present = lane_id in candidate_lanes
            lane_presence_matches += reference_present == candidate_present
            if reference_present:
                reference_points += len(reference_lanes[lane_id]["points"])
            if candidate_present:
                candidate_points += len(candidate_lanes[lane_id]["points"])
            if reference_present and candidate_present:
                distances.extend(
                    match_points(reference_lanes[lane_id], candidate_lanes[lane_id])
                )

    return {
        "frames_compared": frame_count,
        "exact_lane_set_rate": exact_lane_sets / frame_count if frame_count else 0.0,
        "lane_presence_agreement": (
            lane_presence_matches / lane_presence_total if lane_presence_total else 0.0
        ),
        "reference_points": reference_points,
        "candidate_points": candidate_points,
        "matched_points": len(distances),
        "point_distance_px": {
            "mean": statistics.fmean(distances) if distances else None,
            "p95": percentile(distances, 0.95),
            "maximum": max(distances) if distances else None,
        },
        "reference_timing": timing_summary(reference_frames, warmup),
        "candidate_timing": timing_summary(candidate_frames, warmup),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--warmup-frames", type=int, default=20)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    with args.reference.open(encoding="utf-8") as stream:
        reference = json.load(stream)
    with args.candidate.open(encoding="utf-8") as stream:
        candidate = json.load(stream)
    result = compare(reference, candidate, max(args.warmup_frames, 0))
    encoded = json.dumps(result, ensure_ascii=False, indent=2)
    print(encoded)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
