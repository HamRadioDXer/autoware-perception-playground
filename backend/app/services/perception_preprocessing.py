"""Additional, durable EXP06 preprocessing practice; published scoring stays frozen."""

from __future__ import annotations

import math
from sqlalchemy import select
from ..config import load_yaml
from ..errors import DomainValidationError
from ..models import PerceptionRun
from .calibration import frozen_course, safe_path
from .common import sha256_json


def configuration(settings):
    return load_yaml(settings.rule_file("EXP06_PREPROCESSING"))


def records(svc, db, session):
    return list(
        db.scalars(
            select(PerceptionRun)
            .where(
                PerceptionRun.session_id == session.id,
                PerceptionRun.kind == "PREPROCESS",
            )
            .order_by(PerceptionRun.created_at)
        )
    )


def overview(svc, db, session):
    from .perception import run_out

    return {
        "configuration": configuration(svc.settings),
        "runs": [run_out(r) for r in records(svc, db, session)],
    }


def enqueue(svc, db, session, value, user):
    parameters = svc.parameters(db, session)
    if not parameters:
        raise DomainValidationError("PARAMETERS_REQUIRED", "请先选择实验数据")
    config = configuration(svc.settings)
    supplied = value["parameters"]
    if set(supplied) != set(config["parameters"]):
        raise DomainValidationError("INVALID_PARAMETERS", "预处理参数与实验配置不一致")
    for name, spec in config["parameters"].items():
        v = supplied[name]
        if not math.isfinite(v) or not spec["min"] <= v <= spec["max"]:
            raise DomainValidationError(
                "INVALID_PARAMETERS", f"{spec['label']}超出允许范围"
            )
    ds = svc.dataset(db, session, parameters["dataset_id"])
    if ds.status != "READY":
        raise DomainValidationError("DATASET_NOT_READY", "请先完成点云解析")
    course = frozen_course(db, session, svc.settings)
    if value["scope"] == "frame":
        frames = [svc.frame(ds, value.get("frame_id"))]
    else:
        if value.get("frame_id"):
            raise DomainValidationError("FIXED_PRACTICE", "片段运行不能指定单帧")
        frames = [f for f in ds.manifest_json["frames"] if f["split"] == "practice"][
            : course["practice_frame_limit"]
        ]
    if not frames:
        raise DomainValidationError("EMPTY_DATA", "没有可处理的练习帧")
    hashes = {str(safe_path(svc.root, f["path"])): f["sha256"] for f in frames}
    svc.hashes(hashes)
    return svc.enqueue(
        db,
        session,
        ds,
        "PREPROCESS",
        {
            "kind": "PREPROCESS",
            "algorithm": "preprocessing",
            "mode": value["mode"],
            "scope": value["scope"],
            "parameters": {
                "preprocessing": dict(supplied),
                "cluster": dict(parameters["cluster"]),
            },
            "configuration": config,
            "configuration_sha256": sha256_json(config),
            "course": course,
            "frames": frames,
            "file_hashes": hashes,
            "dataset_digest": sha256_json(ds.manifest_json),
        },
        user,
    )


def validate_result(job, result):
    import numpy as np
    from pathlib import Path

    req = job.payload_json
    expected_layers = {"roi"}
    if req["mode"] != "ground":
        expected_layers.add("downsampled")
    if req["mode"] != "downsample":
        expected_layers.update(("ground", "nonground"))
    if any(
        result.get(k) != req[k]
        for k in ("mode", "scope", "configuration_sha256", "configuration", "algorithm")
    ):
        raise DomainValidationError("RESULT_INPUT_MISMATCH", "预处理配置与任务不一致")
    if set(result.get("frame_statistics", {})) != set(result["frame_ids"]):
        raise DomainValidationError("RESULT_INCOMPLETE", "预处理缺少逐帧统计")
    # Hash validation by the caller precedes these reads. Do not trust only the
    # reported counts, even from a native child process.
    for fid in result["frame_ids"]:
        output = result["frames"][fid]["preprocessing"]
        stat = result["frame_statistics"][fid]
        for layer in expected_layers:
            path = output.get(layer)
            if not path or path not in result["file_hashes"]:
                raise DomainValidationError("RESULT_INCOMPLETE", "预处理缺少点云产物")
            points = np.load(Path(path), mmap_mode="r", allow_pickle=False)
            if (
                points.ndim != 2
                or points.shape[1] != 4
                or not np.isfinite(points).all()
                or len(points) != stat.get(layer + "_points")
            ):
                raise DomainValidationError(
                    "RESULT_INCOMPLETE", "预处理点云与统计不一致"
                )
        if "ground" in expected_layers:
            incoming = stat.get("downsampled_points", stat["roi_points"])
            if stat["ground_points"] + stat["nonground_points"] != incoming:
                raise DomainValidationError(
                    "RESULT_INCOMPLETE", "地面与非地面点数不守恒"
                )
        if (
            "downsampled" in expected_layers
            and stat["downsampled_points"] > stat["roi_points"]
        ):
            raise DomainValidationError("RESULT_INCOMPLETE", "降采样后点数异常")
        source = next(f for f in req["frames"] if f["id"] == fid)
        final_layer = "downsampled" if req["mode"] == "downsample" else "nonground"
        duration = stat.get("duration_ms")
        if (
            stat.get("raw_points") != source["point_count"]
            or stat["roi_points"] > source["point_count"]
            or stat.get("output_points") != stat[final_layer + "_points"]
            or stat.get("object_count") != len(output.get("objects", []))
            or not isinstance(duration, (int, float))
            or not math.isfinite(duration)
            or duration < 0
        ):
            raise DomainValidationError(
                "RESULT_INCOMPLETE", "预处理统计与源帧或产物不一致"
            )
