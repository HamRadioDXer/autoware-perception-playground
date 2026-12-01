"""Versioned EXP03 parameters and deterministic labelled teaching fixtures."""

from __future__ import annotations
import copy, json, math
from pathlib import Path
from .calibration_runtime import sha256_file as file_hash
import hashlib


def sha256_json(value):
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
    ).hexdigest()


REQUIRED = ("crop", "downsample", "statistical", "ray", "cluster", "pipeline")
EXERCISES = (*REQUIRED, "radius", "ransac")


def defaults(course, exercise):
    groups = list(course["parameters"]) if exercise == "pipeline" else [exercise]
    value = {
        g: {k: v["default"] for k, v in course["parameters"][g].items()} for g in groups
    }
    if exercise in ("downsample", "pipeline"):
        value["sampling"] = "voxel"
    if exercise == "pipeline":
        value.update(
            denoising="statistical",
            ground="ray",
            enabled={"downsample": True, "denoise": True, "ground": True},
        )
    return value


def validate_parameters(course, exercise, value):
    from .errors import DomainValidationError

    if exercise not in EXERCISES:
        raise DomainValidationError("INVALID_EXERCISE", "未知子实验")
    expected = defaults(course, exercise)
    if set(value) != set(expected):
        raise DomainValidationError("INVALID_PARAMETERS", "参数组与子实验不一致")
    for group, values in expected.items():
        if group == "enabled":
            if (
                not isinstance(value[group], dict)
                or set(value[group]) != set(values)
                or any(type(v) != bool for v in value[group].values())
            ):
                raise DomainValidationError("INVALID_PARAMETERS", "步骤开关无效")
        elif isinstance(values, dict):
            if not isinstance(value[group], dict) or set(value[group]) != set(values):
                raise DomainValidationError("INVALID_PARAMETERS", "参数列表不完整")
            for k, v in value[group].items():
                spec = course["parameters"][group][k]
                if (
                    type(v) not in (float, int)
                    or not math.isfinite(v)
                    or not spec["min"] <= v <= spec["max"]
                    or (spec.get("integer") and int(v) != v)
                ):
                    raise DomainValidationError(
                        "INVALID_PARAMETERS", spec["label"] + "超出允许范围"
                    )
        elif (
            value[group]
            not in {
                "sampling": ("voxel", "random"),
                "denoising": ("statistical", "radius"),
                "ground": ("ray", "ransac"),
            }[group]
        ):
            raise DomainValidationError("INVALID_PARAMETERS", "不支持的算法")
    if "crop" in value and any(
        value["crop"]["min_" + a] >= value["crop"]["max_" + a] for a in "xyz"
    ):
        raise DomainValidationError("INVALID_ROI", "裁剪下界必须小于上界")
    return copy.deepcopy(value)


def validate_course(c):
    if (
        c["experiment_code"] != "EXP03"
        or sum(c["weights"].values()) != 100
        or {e["id"] for e in c["exercises"] if e["required"]} != set(REQUIRED)
        or len(c["exercises"]) != len(EXERCISES)
        or {e["id"] for e in c["exercises"]} != set(EXERCISES)
        or sum(e["process_weight"] for e in c["exercises"] if e["required"]) != c["weights"]["process"]
        or sum(e["quality_weight"] for e in c["exercises"] if e["required"]) != c["weights"]["quality"]
    ):
        raise ValueError("Invalid EXP03 course")
    for e in EXERCISES:
        validate_parameters(c, e, defaults(c, e))


def prepare_course(settings):
    from .config import load_yaml

    c = load_yaml(settings.rule_file("EXP03"))
    validate_course(c)
    p = settings.data_root / "perception/exp03/release.json"
    c["release"] = json.loads(p.read_text()) if p.exists() else None
    if c["release"]:
        r = c["release"]
        if r["configuration_sha256"] != sha256_json(
            {k: v for k, v in c.items() if k != "release"}
        ) or not r.get("negative_checks_passed"):
            raise ValueError("EXP03 release does not match the verified course")
        if set(r.get("references", {})) != set(REQUIRED) or any(
            not v
            or any(
                not isinstance(x, (int, float))
                or not math.isfinite(x)
                or not 0 < x <= 1
                for x in v.values()
            )
            for v in r["references"].values()
        ):
            raise ValueError("EXP03 requires nonzero measured reference metrics")
    return c


def generate_standard(directory: Path, seed: int, index: int, split: str):
    import numpy as np

    directory.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    x, y = np.meshgrid(np.arange(-25, 40, 0.3), np.arange(-18, 18, 0.3))
    z = np.maximum(x - 24, 0) * 0.025
    ground = np.c_[x.ravel(), y.ravel(), z.ravel()]
    clouds = [ground]
    labels = [np.zeros(len(ground), dtype=np.int32)]
    truth = []
    definitions = [
        (8.0, 3.0, 3.0, 1.6, 1.6),
        (13.0, 3.0, 3.0, 1.6, 1.6),
        (18.0, -4.0, 1.5, 1.1, 0.6),
        (30.0, 6.0, 2.5, 1.4, 1.4),
    ]
    for i, (cx, cy, l, w, h) in enumerate(definitions, 1):
        cx += rng.uniform(-0.25, 0.25)
        cy += rng.uniform(-0.2, 0.2)
        base = max(cx - 24, 0) * 0.025
        step = 0.16 if i < 4 else 0.24
        xs = np.linspace(-l / 2, l / 2, max(4, int(l / step)))
        ys = np.linspace(-w / 2, w / 2, max(4, int(w / step)))
        zs = np.linspace(0.08, h, max(4, int(h / step)))
        surfaces = []
        for fixed in (-l / 2, l / 2):
            a, b = np.meshgrid(ys, zs)
            surfaces.append(np.c_[np.full(a.size, fixed), a.ravel(), b.ravel()])
        for fixed in (-w / 2, w / 2):
            a, b = np.meshgrid(xs, zs)
            surfaces.append(np.c_[a.ravel(), np.full(a.size, fixed), b.ravel()])
        a, b = np.meshgrid(xs, ys)
        surfaces.append(np.c_[a.ravel(), b.ravel(), np.full(a.size, h)])
        obj = np.unique(np.concatenate(surfaces), axis=0) + [cx, cy, base]
        clouds.append(obj)
        labels.append(np.full(len(obj), i, dtype=np.int32))
        truth.append(
            dict(
                id=str(i),
                center=[cx, cy, base + h / 2],
                size=[l, w, h],
                yaw=0.0,
                label="UNKNOWN",
            )
        )
    # Isolated high points: known noise, never labelled from an algorithm's own output.
    noise = np.c_[
        rng.uniform(-24, 38, 180), rng.uniform(-17, 17, 180), rng.uniform(4, 7, 180)
    ]
    clouds.append(noise)
    labels.append(np.full(len(noise), -1, dtype=np.int32))
    xyz = np.concatenate(clouds).astype("<f4")
    pts = np.c_[xyz, rng.uniform(1, 255, len(xyz)).astype("<f4")].astype("<f4")
    path = directory / f"{split}-{index}.npy"
    lp = directory / f"{split}-{index}-labels.npy"
    np.save(path, pts)
    np.save(lp, np.concatenate(labels))
    return dict(
        id=f"standard-{split}-{index}",
        scene="standard",
        timestamp_ns=(index + 1) * 500000000,
        point_count=len(pts),
        path=str(path.resolve()),
        sha256=file_hash(path),
        labels_path=str(lp.resolve()),
        labels_sha256=file_hash(lp),
        split=split,
        truth=truth,
    )


def effective(exercise, p):
    """Inactive controls cannot manufacture a distinct algorithm run."""
    q = copy.deepcopy(p)
    if exercise in ("downsample", "pipeline"):
        q["downsample"] = {
            k: v
            for k, v in p["downsample"].items()
            if k == ("voxel_size" if p["sampling"] == "voxel" else "sample_count")
        }
    if exercise == "pipeline":
        for g in ("statistical", "radius"):
            if not p["enabled"]["denoise"] or g != p["denoising"]:
                q.pop(g, None)
        for g in ("ray", "ransac"):
            if not p["enabled"]["ground"] or g != p["ground"]:
                q.pop(g, None)
        if not p["enabled"]["downsample"]:
            q.pop("downsample", None)
            q.pop("sampling", None)
        if not p["enabled"]["denoise"]:
            q.pop("denoising", None)
        if not p["enabled"]["ground"]:
            q.pop("ground", None)
    return q
