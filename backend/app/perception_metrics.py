"""Course metric: oriented BEV IoU matching (not the nuScenes official metric).
Boxes use meters, right-handed x forward/y left/z up, yaw about +z.
"""

from __future__ import annotations
import math

CLASSES = ("CAR", "TRUCK", "BUS", "BICYCLE", "PEDESTRIAN")


def validate_box(box):
    values = [*box["center"], *box["size"], box["yaw"]]
    if (
        len(box["center"]) != 3
        or len(box["size"]) != 3
        or not all(math.isfinite(float(v)) for v in values)
        or min(box["size"]) <= 0
    ):
        raise ValueError(
            "INVALID_BOX: position/dimensions/yaw must be finite; dimensions positive"
        )
    return box


def corners(box):
    validate_box(box)
    x, y, _ = box["center"]
    l, w, _ = box["size"]
    c, s = math.cos(box["yaw"]), math.sin(box["yaw"])
    return [
        (x + c * u - s * v, y + s * u + c * v)
        for u, v in [(-l / 2, -w / 2), (l / 2, -w / 2), (l / 2, w / 2), (-l / 2, w / 2)]
    ]


def cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def area(poly):
    return (
        abs(sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(poly, poly[1:] + poly[:1])))
        / 2
        if len(poly) >= 3
        else 0.0
    )


def bev_iou(a, b):
    poly = corners(a)
    clip = corners(b)
    for p, q in zip(clip, clip[1:] + clip[:1]):
        prev = poly[-1] if poly else None
        output = []
        for cur in poly:
            d0, d1 = cross(p, q, prev), cross(p, q, cur)
            if (d0 >= 0) != (d1 >= 0):
                t = d0 / (d0 - d1)
                output.append(
                    (prev[0] + t * (cur[0] - prev[0]), prev[1] + t * (cur[1] - prev[1]))
                )
            if d1 >= 0:
                output.append(cur)
            prev = cur
        poly = output
    inter = area(poly)
    union = a["size"][0] * a["size"][1] + b["size"][0] * b["size"][1] - inter
    return max(0.0, min(1.0, inter / union)) if union > 0 else 0.0


def match(predictions, truth, threshold=0.25, class_aware=False):
    """Descending IoU, then stable input indices. Each box matches at most once."""
    candidates = []
    for box in truth:
        validate_box(box)
    for i, a in enumerate(predictions):
        validate_box(a)
        for j, b in enumerate(truth):
            if class_aware and a["label"] != b["label"]:
                continue
            iou = bev_iou(a, b)
            if iou >= threshold:
                candidates.append((-iou, i, j))
    used_p, used_t = set(), set()
    matches = []
    for neg, i, j in sorted(candidates):
        if i not in used_p and j not in used_t:
            used_p.add(i)
            used_t.add(j)
            matches.append(
                {
                    "prediction": i,
                    "truth": j,
                    "iou": -neg,
                    "center_error_m": math.dist(
                        predictions[i]["center"][:2], truth[j]["center"][:2]
                    ),
                }
            )
    return {
        "matches": matches,
        "false_positives": [i for i in range(len(predictions)) if i not in used_p],
        "false_negatives": [j for j in range(len(truth)) if j not in used_t],
    }


def rates(tp, fp, fn):
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "recall": tp / (tp + fn) if tp + fn else 0.0,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0,
    }


def evaluate(frames, threshold=0.25):
    total = [0, 0, 0]
    classes = {k: [0, 0, 0] for k in CLASSES}
    per_frame = []
    ious = []
    errors = []
    for frame in frames:
        pred, gt = frame["objects"], frame["truth"]
        m = match(pred, gt, threshold)
        for k, n in enumerate(
            (len(m["matches"]), len(m["false_positives"]), len(m["false_negatives"]))
        ):
            total[k] += n
        ious.extend(x["iou"] for x in m["matches"])
        errors.extend(x["center_error_m"] for x in m["matches"])
        per_frame.append({"frame_id": frame["frame_id"], **m})
        for label in CLASSES:
            c = match(
                [x for x in pred if x["label"] == label],
                [x for x in gt if x["label"] == label],
                threshold,
            )
            for k, n in enumerate(
                (
                    len(c["matches"]),
                    len(c["false_positives"]),
                    len(c["false_negatives"]),
                )
            ):
                classes[label][k] += n
    supported = {k: rates(*v) if v[0] + v[2] > 0 else None for k, v in classes.items()}
    f1 = [v["f1"] for v in supported.values() if v is not None]
    return {
        "geometry": rates(*total),
        "classes": supported,
        "class_macro_f1": sum(f1) / len(f1) if f1 else None,
        "mean_iou": sum(ious) / len(ious) if ious else None,
        "mean_center_error_m": sum(errors) / len(errors) if errors else None,
        "frame_count": len(frames),
        "frames": per_frame,
    }
