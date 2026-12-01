"""Versioned course-subset metrics; not an official KITTI leaderboard score.

Identity uses global maximum co-occurrence assignment (Identity/IDF1 definition).
Prediction starts require all 30 future 10 Hz labels. Missing tails never become
zero error. Ground truth only appears in this evaluation module.
"""
import math
from collections import Counter, defaultdict
import numpy as np
from scipy.optimize import linear_sum_assignment
from .fusion_geometry import box_transform, project_box
from .perception_metrics import bev_iou

VERSION = "exp08-metrics-v1"
CLASSES = ("CAR", "PEDESTRIAN")


def overlap2d(a, b, ioa=False):
    intersection = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
    area_a, area_b = max(0, a[2]-a[0])*max(0, a[3]-a[1]), max(0, b[2]-b[0])*max(0, b[3]-b[1])
    return intersection/max(1e-9, area_a if ioa else area_a+area_b-intersection)


def assignment(predictions, truth, similarity, threshold):
    matrix = np.zeros((len(predictions), len(truth)))
    for i, a in enumerate(predictions):
        for j, b in enumerate(truth):
            if a["label"] == b["label"]: matrix[i,j] = similarity(a,b)
    if not matrix.size: return [], matrix
    # Prioritize maximum cardinality, then overlap, never an invalid match.
    costs = np.where(matrix >= threshold, 1+matrix, 0)
    pi, gi = linear_sum_assignment(-costs)
    return [(int(i), int(j)) for i,j in zip(pi,gi) if matrix[i,j] >= threshold], matrix


def scoped(predictions, labels, frame, two_d=False):
    valid, ignored = [], []
    for item in labels:
        eligible = item["label"] in CLASSES and item.get("center") and item.get("truncated", 0) <= .5 and item.get("occluded", 0) <= 2 and item["bbox"][3]-item["bbox"][1] >= 25
        (valid if eligible else ignored).append(item)
    result = []
    for original in predictions:
        if original["label"] not in CLASSES: continue
        p = dict(original)
        if not two_d:
            p["bbox"] = project_box(p, frame["calibration"], frame["width"], frame["height"])
            if p["bbox"] is None: continue
        result.append(p)
    similarity = (lambda a,b: overlap2d(a["bbox"], b["bbox"])) if two_d else bev_iou
    threshold = .5 if two_d else .25
    matched, _ = assignment(result, valid, similarity, threshold)
    matched_p = {i for i,_ in matched}
    filtered = []
    for i, p in enumerate(result):
        ignore = False
        if i not in matched_p:
            for g in ignored:
                # DontCare / non-evaluated classes never inflate false positives.
                if g["source_class"] == "DontCare":
                    ignore |= overlap2d(p["bbox"], g["bbox"], ioa=True) >= .5
                elif two_d:
                    ignore |= overlap2d(p["bbox"], g["bbox"]) >= .5
                elif g.get("center"):
                    ignore |= bev_iou(p,g) >= .25
        if not ignore: filtered.append(p)
    return filtered, valid, similarity, threshold


def f1_result(counts):
    by_class = {}
    for label in CLASSES:
        tp, fp, fn = counts[label]
        by_class[label] = {"tp": tp, "fp": fp, "fn": fn, "f1": 2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 0.}
    return {"macro_f1": sum(v["f1"] for v in by_class.values())/len(CLASSES), "classes": by_class}


def identity_score(gt_counts, pred_counts, potential):
    gt_ids, pred_ids = sorted(gt_counts), sorted(pred_counts)
    weights = np.array([[potential.get((g,p),0) for p in pred_ids] for g in gt_ids], dtype=float).reshape(len(gt_ids),len(pred_ids))
    idtp = 0
    if weights.size:
        a,b = linear_sum_assignment(-weights); idtp = int(weights[a,b].sum())
    idfn, idfp = sum(gt_counts.values())-idtp, sum(pred_counts.values())-idtp
    return {"idf1": 2*idtp/(2*idtp+idfn+idfp) if 2*idtp+idfn+idfp else 0., "idtp": idtp, "idfn": idfn, "idfp": idfp}


def evaluate(frames, results, truth):
    if [f["id"] for f in frames] != [r["frame_id"] for r in results]: raise ValueError("评价帧集合或顺序不一致")
    counts = {name: {c: [0,0,0] for c in CLASSES} for name in ("image", "fusion")}
    gt_counts, pred_counts, potential = Counter(), Counter(), Counter()
    previous, was_matched, ever_matched = {}, {}, set()
    switches = fragments = 0
    ade, fde, origins, eligible_tracks, moving_tracks = [], [], 0, set(), set()
    lookup = {(f["scene"], f["index"]): f for f in frames}
    future_by_frame = {f["id"]: {g["track_id"]: g for g in truth[f["id"]] if g["label"] in CLASSES and g.get("center")} for f in frames}
    frame_metrics = []
    for f, r in zip(frames, results):
        for name, field in (("image","detections"), ("fusion","fused")):
            predictions, labels, similarity, threshold = scoped(r[field], truth[f["id"]], f, name == "image")
            pairs, _ = assignment(predictions, labels, similarity, threshold)
            for c in CLASSES:
                tp = sum(labels[j]["label"] == c for _,j in pairs)
                counts[name][c][0] += tp
                counts[name][c][1] += sum(p["label"] == c for p in predictions)-tp
                counts[name][c][2] += sum(g["label"] == c for g in labels)-tp
        tracks, labels, similarity, threshold = scoped(r["tracks"], truth[f["id"]], f)
        pairs, matrix = assignment(tracks, labels, similarity, threshold)
        matches = {j:i for i,j in pairs}
        for g in labels: gt_counts[(g["label"],g["track_id"])] += 1
        for p in tracks: pred_counts[(p["label"],p["id"])] += 1
        for i,j in zip(*np.where(matrix >= threshold)):
            potential[((labels[j]["label"],labels[j]["track_id"]),(tracks[i]["label"],tracks[i]["id"]))] += 1
        for j, g in enumerate(labels):
            gid = (g["label"],g["track_id"])
            p = tracks[matches[j]] if j in matches else None
            if p:
                if gid in previous and previous[gid] != p["id"]: switches += 1
                if gid in ever_matched and not was_matched.get(gid): fragments += 1
                previous[gid] = p["id"]; ever_matched.add(gid)
            was_matched[gid] = p is not None
            future = []
            for delta in range(1,31):
                target = lookup.get((f["scene"], f["index"]+delta))
                gt = future_by_frame.get(target["id"], {}).get(g["track_id"]) if target else None
                if not gt: break
                future.append(box_transform(gt, target["world_from_lidar"])["center"][:2])
            if len(future) != 30: continue
            origins += 1; eligible_tracks.add(gid)
            center = box_transform(g,f["world_from_lidar"])["center"][:2]
            if np.linalg.norm(np.array(future[-1])-center) >= 1.5: moving_tracks.add(gid)
            if not p: continue
            world_track = next((t for t in r["tracks_world"] if t["id"] == p["id"]), None)
            path = world_track.get("prediction", []) if world_track else []
            if not path or path[-1]["t"] < 3-1e-6: continue
            ts = [point["t"] for point in path]
            values = np.asarray([point["position"][:2] for point in path])
            sample_times = np.arange(1,31)/10
            predicted = np.c_[np.interp(sample_times,ts,values[:,0]), np.interp(sample_times,ts,values[:,1])]
            errors = np.linalg.norm(predicted-np.asarray(future),axis=1)
            ade.append(float(errors.mean())); fde.append(float(errors[-1]))
        frame_metrics.append({"frame_id": f["id"], "tracked_matches": len(pairs), "truth_count": len(labels)})
    return {"version": VERSION, "image": f1_result(counts["image"]), "fusion": f1_result(counts["fusion"]),
        "tracking": {**identity_score(gt_counts,pred_counts,potential), "id_switches": switches, "fragmentations": fragments},
        "prediction": {"ade": float(np.mean(ade)) if ade else None, "fde": float(np.mean(fde)) if fde else None,
            "coverage": len(ade)/origins if origins else 0., "eligible_origins": origins, "evaluated_origins": len(ade),
            "eligible_tracks": len(eligible_tracks), "moving_tracks": len(moving_tracks), "horizon_sec": 3}, "frames": frame_metrics}


def quality_ratios(metrics, reference):
    def ratio(group,field,inverse=False):
        try:
            a,b=metrics[group][field],reference[group][field]
            if not all(type(v) in (int,float) and math.isfinite(v) and v>=0 for v in (a,b)): return 0.
            v=max(.05,b)/max(.05,a) if inverse else a/b
            return max(0.,min(1.,v))
        except (KeyError,TypeError,ZeroDivisionError): return 0.
    return {"detection_quality":min(ratio("image","macro_f1"),ratio("fusion","macro_f1")),
        "tracking_quality":ratio("tracking","idf1"),
        "prediction_quality":min(ratio("prediction","coverage"),ratio("prediction","ade",True),ratio("prediction","fde",True))}


def validate_reference(metrics):
    p = metrics.get("prediction", {})
    return bool(metrics.get("version") == VERSION and metrics["image"]["macro_f1"] > 0 and metrics["fusion"]["macro_f1"] > 0
                and metrics["tracking"]["idf1"] > 0 and p.get("eligible_tracks",0) >= 3 and p.get("moving_tracks",0) >= 3
                and p.get("evaluated_origins",0) >= 20 and p.get("coverage",0) > 0
                and p.get("ade") is not None and p.get("fde") is not None)
