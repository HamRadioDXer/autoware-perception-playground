"""Render EXP02 from frozen operation chains, never from live device state."""
from __future__ import annotations
import math

NAMES = {"camera": "相机", "lidar": "激光雷达", "imu": "IMU", "gnss": "GNSS"}


def observation_chart(sensor: str, operations: list[dict]) -> dict:
    """Only plot complete one-second ROS receive bins frozen in this submission."""
    series = []
    for operation, label, color in zip(operations, ["基线", "参数变更后", "恢复后"], ["#7c8798", "#1463d6", "#0b927c"]):
        rows = operation.get("result", {}).get("observation", {}).get(sensor, {}).get("curve", [])
        points = [(float(p["t"]), float(p["value"])) for p in rows
            if isinstance(p, dict) and isinstance(p.get("t"), (int, float)) and isinstance(p.get("value"), (int, float))
            and math.isfinite(p["t"]) and math.isfinite(p["value"]) and p["value"] >= 0]
        if points:
            series.append({"label": label, "color": color, "values": points})
    maximum = max((y for s in series for _, y in s["values"]), default=1) * 1.15 or 1
    duration = max((x for s in series for x, _ in s["values"]), default=1) or 1
    for s in series:
        s["points"] = " ".join(f"{44+x/duration*550:.1f},{160-y/maximum*140:.1f}" for x,y in s.pop("values"))
    return {"series": series, "maximum": round(maximum, 1), "duration": duration,
        "ticks": [{"y":160-i*35,"value":round(maximum*i/4,1)} for i in range(5)]}


def build_results(snapshot: dict) -> dict:
    data = snapshot.get("sensor_config") or {}
    course = data.get("course") or {}
    assessment = data.get("assessment") or {}
    operations = {o["id"]: o for o in data.get("operations", [])}
    sensors = []
    for sensor, name in NAMES.items():
        resource = sensor if sensor in {"camera", "lidar"} else "navigation"
        chain = assessment.get("chains", {}).get(sensor, {})
        baseline = operations.get(chain.get("baseline_id"), {})
        applied = operations.get(chain.get("apply_id"), {})
        restored = operations.get(chain.get("restore_id"), {})
        parameters = []
        for p in course.get("resources", {}).get(resource, {}).get("parameters", []):
            if p.get("sensor") and p["sensor"] != sensor:
                continue
            key = p["id"]
            parameters.append({"name": p.get("name", key), "unit": p.get("unit", ""),
                "baseline": baseline.get("result", {}).get("readback", {}).get(key),
                "requested": applied.get("parameters", {}).get(key),
                "actual": applied.get("result", {}).get("readback", {}).get(key),
                "restored": restored.get("result", {}).get("readback", {}).get(key)})
        observation = applied.get("result", {}).get("observation", {}).get(sensor, {})
        sensors.append({"id": sensor, "name": name, "parameters": parameters,
            "chain": chain, "baseline": baseline, "applied": applied, "restored": restored,
            "observation": observation,
            "chart": observation_chart(sensor, [baseline, applied, restored]),
            "quality": chain.get("quality", {"passed": False, "reasons": ["缺少完整观测材料"]})})
    mode = data.get("workspace", {}).get("mode")
    return {"mode": mode, "mode_label": "仿真验收" if mode == "simulation" else "实机验收" if mode == "hardware" else "未选择模式",
        "course": course, "assessment": assessment, "sensors": sensors,
        "status": "验收通过" if assessment.get("passed") else "验收已完成，存在未达标项" if assessment.get("verification_complete") else "验收未完成"}
