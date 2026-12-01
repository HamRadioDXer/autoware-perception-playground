"""Quality is recomputed from persisted outputs and independent point labels."""

import numpy as np
from scipy.spatial import cKDTree
from .perception_metrics import match


def subset_mask(source, output):
    from collections import Counter

    keys = lambda x: np.ascontiguousarray(x[:, :3], dtype="<f4").view("V12").reshape(-1)
    remaining = Counter(bytes(x) for x in keys(output))
    mask = np.zeros(len(source), dtype=bool)
    for i, x in enumerate(keys(source)):
        key = bytes(x)
        if remaining[key]:
            mask[i] = True
            remaining[key] -= 1
    if any(remaining.values()):
        raise ValueError("OUTPUT_NOT_SUBSET")
    return mask


def f1(tp, fp, fn):
    return 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0


def quality(exercise, parameters, source, labels, output, objects, truth, course):
    if exercise == "crop":
        p = parameters["crop"]
        expected = np.ones(len(source), dtype=bool)
        for i, a in enumerate("xyz"):
            expected &= (source[:, i] >= p["min_" + a]) & (
                source[:, i] <= p["max_" + a]
            )
        keep = subset_mask(source, output)
        return dict(
            selection_correctness=float(np.array_equal(keep, expected)),
            target_retention=min(
                float(keep[labels == i].mean()) for i in np.unique(labels[labels > 0])
            ),
        )
    if exercise == "downsample":
        target = source[labels > 0, :3]
        d = (
            cKDTree(output[:, :3]).query(target)[0]
            if len(output)
            else np.full(len(target), np.inf)
        )
        return dict(
            geometry_coverage=float(np.mean(d <= course["coverage_distance"])),
            reduction_valid=float(0 < len(output) < len(source)),
        )
    if exercise in ("statistical", "radius"):
        keep = subset_mask(source, output)
        removed = ~keep
        noise = labels < 0
        return dict(
            noise_f1=f1(
                int((removed & noise).sum()),
                int((removed & ~noise).sum()),
                int((keep & noise).sum()),
            ),
            target_retention=min(
                float(keep[labels == i].mean()) for i in np.unique(labels[labels > 0])
            ),
        )
    if exercise in ("ray", "ransac"):
        keep = subset_mask(source, output)
        ground = labels == 0
        return dict(
            ground_f1=f1(
                int((~keep & ground).sum()),
                int((~keep & ~ground).sum()),
                int((keep & ground).sum()),
            ),
            obstacle_retention=min(
                float(keep[labels == i].mean()) for i in np.unique(labels[labels > 0])
            ),
        )
    matched = match(objects, truth, threshold=course["iou_threshold"])
    return dict(
        geometry_f1=f1(
            len(matched["matches"]),
            len(matched["false_positives"]),
            len(matched["false_negatives"]),
        )
    )
