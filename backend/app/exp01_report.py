"""EXP01 report projection. Measurements come only from the supplied evidence.

No device, filesystem or live configuration reads are allowed while rendering a
submitted report. The definition is captured with new submissions; legacy ones
are rendered using the sensor inventory already present in their evidence.
"""
from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .config import Settings, load_yaml


STEP_NAMES = {
    "installation": "传感器安装检查", "connectivity": "通信连接确认",
    "capture": "数据采集与验证",
}
MANUAL_NAMES = {
    "camera_orientation": "已配置相机的朝向、安装位置与镜头遮挡",
    "lidar_mount": "LiDAR 固定与视窗保护", "gnss_antenna": "GNSS/RTK 天线安装与遮挡",
    "imu_mount": "IMU 固定与坐标方向", "wiring": "网线、串口与 CAN 线束连接",
    "power": "供电、接地与安全驻车",
}
QUESTION_NAMES = {
    "sensor_types": "本次实验共有多少类传感器接入？",
    "lidar_no_data": "LiDAR Topic 存在但无点云时，可能有哪些原因？",
}
STATUS_NAMES = {
    "PASS": "通过", "EXCELLENT": "优秀", "FAIL": "不通过", "FAILED": "失败",
    "WARNING": "质量异常", "WARN": "质量异常", "UNKNOWN": "未知",
    "COMPLETED": "已完成", "NOT_STARTED": "未检查", "PENDING": "待处理",
    "RUNNING": "进行中", "VALIDATING": "验证中", "PARTIAL": "数据不完整",
    "RECOVERY_REQUIRED": "中断／待恢复", "CANCELLED": "已取消", "READY": "待开始",
}
REASONS = {
    "NATIVE_CAMERA_SYNC_UNVERIFIED": "Hub 仅提供软件帧龄，尚无相机曝光时钟或跨传感器同步证据",
    "AGENT_SNAPSHOT_MISSING": "未取得传感器服务快照",
    "AGENT_SNAPSHOT_INVALID": "传感器服务快照无效",
    "AGENT_SNAPSHOT_STALE": "传感器服务快照已过期",
    "SENSOR_NOT_IN_AGENT_SNAPSHOT": "快照未包含该传感器",
    "CHECK_NOT_IN_AGENT_SNAPSHOT": "快照未包含该接口检查",
    "ROS_TOPIC_AGENT_REQUIRED": "等待统一 ROS 2 监测节点提供有效快照",
    "ROS_TOPIC_SOURCE_MISMATCH": "消息来源或话题与课程配置不一致",
    "ROS_DIAGNOSTIC_UNVERIFIED": "ROS 2 诊断话题或设备标识不一致",
    "ROS_DIAGNOSTIC_MISSING_OR_STALE": "未收到 ROS 2 诊断消息或消息已过期",
    "ROS_DIAGNOSTIC_MISSING": "未收到对应设备的 ROS 2 诊断消息",
    "ROS_DIAGNOSTIC_STALE": "ROS 2 诊断消息已过期",
    "ROS_DIAGNOSTIC_IDENTITY_MISMATCH": "诊断设备标识不一致或同名诊断重复",
    "ROS_DIAGNOSTIC_CONFIG_MISMATCH": "诊断检查的配置与课程要求不一致",
}
CHECK_NAMES = {
    "bag_files_exist": "Bag 文件存在", "minimum_size": "数据量达到最低要求",
    "reader_open": "Bag 可读取", "duration": "录制时长满足要求",
    "required_topics": "必需 Topic 消息数与样本有效性",
}


def freeze_definition(settings: Settings) -> dict[str, Any]:
    vehicle = load_yaml(settings.config_file("vehicle.yaml"))
    topics_doc = load_yaml(settings.config_file("topics.yaml"))
    topics = topics_doc.get("sensors", topics_doc)
    course = load_yaml(settings.rule_file("EXP01"))
    sensors = []
    for sensor in vehicle.get("sensors", []):
        config = topics.get(sensor["id"], {})
        sensors.append({
            "sensor_id": sensor["id"], "name": sensor.get("name", sensor["id"]),
            "sensor_type": sensor.get("type"), "required": sensor.get("required", False),
            "topic": next((config[k] for k in ("topic", "image_topic", "fix_topic", "navsat_topic") if config.get(k)), None),
            "interface": config.get("interface"), "expected_min_hz": config.get("min_hz"),
            "expected_max_hz": config.get("max_hz"),
        })
    if settings.camera_check_provider == "native_hub":
        from .native_camera_checks import descriptors
        sensors = descriptors(settings) + [s for s in sensors if s['sensor_type'] != 'camera']
    return {
        "sensors": sensors, "steps": course.get("steps", []), "questions": course.get("answers", []),
        "manual_items": [{"id": key, "name": MANUAL_NAMES.get(key, key)} for key in course.get("manual_installation_items", [])],
    }


def mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def records(value: Any) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def number(value: Any, digits: int = 2, *, nonnegative: bool = False) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return "—"
    if nonnegative and value < 0:
        return "—"
    return f"{value:.{digits}f}".rstrip("0").rstrip(".") if digits else str(round(value))


def timestamp(value: Any) -> str:
    if not value:
        return "未记录"
    try:
        dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        # SQLAlchemy's SQLite DateTime adapter drops the UTC timezone.
        dt = dt if dt.tzinfo else dt.replace(tzinfo=ZoneInfo("UTC"))
        return dt.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return str(value)


def outcome(value: Any) -> dict[str, str]:
    code = "PASS" if value is True else "FAIL" if value is False else str(value or "UNKNOWN").upper()
    tone = "pass" if code in {"PASS", "EXCELLENT", "COMPLETED"} else "fail" if code in {"FAIL", "FAILED"} else "warn" if code in {"WARNING", "WARN", "PARTIAL"} else "unknown"
    return {"code": code, "label": STATUS_NAMES.get(code, code), "tone": tone}


def reason(value: Any) -> str:
    return REASONS.get(str(value), str(value)) if value else ""


def score_reason(text: str) -> str:
    """Localize known score explanations without changing frozen scores/reasons."""
    labels = {
        "No installation evidence": "尚无安装检查证据", "No connectivity evidence": "尚无通信检查证据",
        "Required sensor status is UNKNOWN": "必需传感器状态未知", "No time-sync evidence": "尚无时间同步证据",
        "Maximum time offset is UNKNOWN": "最大时间偏差未知", "No capture attempt": "尚无采集记录",
        "ordered steps": "已按顺序完成步骤", "valid dataset name": "数据集命名符合要求",
        "required answers complete": "必答题已填写", "valid capture saved": "已保存有效采集数据",
        "read-only experiment control policy": "实验控制符合只读操作要求", "No compliance evidence": "尚无操作规范证据",
    }
    if match := re.fullmatch(r"(\d+)/(\d+) required sensors online", text):
        return f"必需传感器已连通 {match[1]} / {match[2]} 台"
    if match := re.fullmatch(r"Frequency quality points ([\d.]+)/([\d.]+)", text):
        return f"频率质量计分 {match[1]} / {match[2]}（正常计 1，警告计 0.5，异常或未知计 0）"
    if text.startswith("Maximum offset "):
        return "最大时间偏差 " + text.removeprefix("Maximum offset ")
    if text.startswith("Capture validation: "):
        return "采集验证：" + outcome(text.removeprefix("Capture validation: "))["label"]
    return "；".join(labels.get(part, part) for part in text.split(", "))


def _latest(evidences: list[dict], kind: str) -> dict:
    # New snapshots contain monotonically increasing IDs. Do not depend on the
    # caller's list order (old exports may list the newest evidence first).
    matches = [e for e in evidences if e.get("type") == kind]
    return max(matches, key=lambda e: (int(e.get("id") or 0), str(e.get("created_at") or "")), default={})


def _sensor_row(expected: dict, observed: dict, source: dict) -> dict:
    row = {**expected, **observed}
    online = observed.get("online")
    # A stale/unavailable parent never proves a child online, even for old data.
    if source.get("available") is False:
        online = None
    state = {"label": "已连通", "tone": "pass"} if online is True else {"label": "未连通", "tone": "fail"} if online is False else {"label": "未知", "tone": "unknown"}
    quality = outcome("FAIL" if online is False else observed.get("quality") if online is True else "UNKNOWN")
    notes = []
    if online is None:
        notes.append(reason(source.get("reason") or observed.get("detail")) or "缺少有效通信证据，不能判定连通")
    elif online is False:
        notes.append("未收到有效消息或消息已超时")
    hz = observed.get("hz")
    lower, upper = row.get("expected_min_hz"), row.get("expected_max_hz")
    if online is True and number(hz, nonnegative=True) != "—":
        if isinstance(lower, (int, float)) and hz < lower:
            notes.append(f"频率低于下限 {number(lower)} Hz")
        if isinstance(upper, (int, float)) and hz > upper:
            notes.append(f"频率高于上限 {number(upper)} Hz")
    detail = reason(observed.get("detail"))
    if detail and detail not in notes:
        notes.append(detail)
    if not notes:
        notes.append("有效消息已接收，通信质量检查通过" if quality["code"] == "PASS" else "有效消息已接收，质量结果见本行")
    source_kind = observed.get("source_kind")
    sensor_type = row.get("sensor_type", row.get("type"))
    if source_kind == "native_hub":
        detail_json = observed.get("detail_json") if isinstance(observed.get("detail_json"), dict) else {}
        source_size = f"{number(observed.get('width'), 0)}×{number(observed.get('height'), 0)}"
        preview_size = f"{number(detail_json.get('preview_width'), 0)}×{number(detail_json.get('preview_height'), 0)}"
        notes.append(f"原始图像 {source_size}；网页预览 {preview_size}")
        measurement = f"采集 {number(hz)} FPS · 原始 {source_size} · 网页 {preview_size}"
        timing = observed.get("frame_age_ms")
        timing_label = "数据时效"
    elif sensor_type == "lidar":
        detail_json = observed.get("detail_json") if isinstance(observed.get("detail_json"), dict) else {}
        timing = observed.get("age_ms", detail_json.get("age_ms"))
        timing_label = "消息帧龄"
        raw = str(detail_json.get("detail") or observed.get("detail") or "")
        point_match = re.search(r"points=(\d+).*frame_id=(\S+)", raw)
        measurement = f"{int(point_match.group(1)):,} 点 · 坐标系 {point_match.group(2)}" if point_match else f"点云 {number(hz)} Hz"
    else:
        timing = observed.get("latency_ms")
        timing_label = "数据时效"
        measurement = f"有效数据 {number(hz)} Hz"
    frequency_range = f"{number(lower)}–{number(upper)}" if lower is not None and upper is not None else f"≥ {number(lower)}" if lower is not None else f"≤ {number(upper)}" if upper is not None else "未记录"
    return {
        "id": row.get("sensor_id", row.get("id", "未知设备")),
        "name": row.get("name") or row.get("sensor_id") or row.get("id") or "未知设备",
        "required": row.get("required") is True, "topic": "Hub 原生采集" if observed.get("source_kind") == "native_hub" else row.get("topic") or "未记录",
        "interface": row.get("interface") or "—", "state": state, "online": online, "quality": quality,
        "hz": number(hz, nonnegative=True), "frequency_range": frequency_range,
        "latency": number(timing, nonnegative=True),
        "timing_label": timing_label,
        "measurement": measurement,
        "message_count": number(observed.get("message_count"), 0, nonnegative=True),
        "offset": number(observed.get("time_offset_ms")), "reason": "；".join(notes),
    }


def _sensor_check(evidence: dict, data: dict, inventory: list[dict], title: str) -> dict:
    observed = {str(s.get("sensor_id", s.get("id"))): s for s in records(data.get("sensors"))}
    expected = {str(s.get("sensor_id", s.get("id"))): s for s in inventory}
    for key, item in observed.items():
        expected.setdefault(key, item)
    rows = [_sensor_row(item, observed.get(key, {}), data) for key, item in expected.items()]
    links = []
    for kind in ("network", "serial"):
        for link in records(data.get(kind)):
            status = outcome(link.get("quality") or link.get("status") or link.get("passed", link.get("pass")))
            links.append({
                "kind": "网络" if kind == "network" else "串口",
                "name": link.get("name") or link.get("interface") or link.get("device") or link.get("target") or "未记录",
                "interface": link.get("interface") or link.get("device") or link.get("target") or "—",
                "topic": link.get("topic") or link.get("diagnostic_topic"),
                "diagnostic_name": link.get("diagnostic_name"),
                "expected": link.get("expected_ip") or link.get("expected") or link.get("probe_mode") or "未记录",
                "result": status, "reason": reason(link.get("reason") or link.get("detail")) or "未提供详细说明",
            })
    result = outcome(data.get("status", data.get("passed")))
    required = [r for r in rows if r["required"]]
    if not rows or data.get("available") is False or any(r["online"] is None or r["quality"]["code"] == "UNKNOWN" for r in required):
        result = outcome("UNKNOWN")
    elif any(r["online"] is False or r["quality"]["code"] == "FAIL" for r in required):
        result = outcome("FAIL")
    return {
        "title": title, "evidence_id": evidence.get("id"), "checked_at": timestamp(evidence.get("created_at")),
        "sampled_at": timestamp(data.get("generated_at")), "source": evidence.get("source") or "未记录",
        "result": result, "rows": rows, "links": links,
        "online": sum(r["online"] is True for r in rows), "offline": sum(r["online"] is False for r in rows),
        "unknown": sum(r["online"] is None for r in rows), "total": len(rows),
        "warning": sum(r["quality"]["code"] in {"WARN", "WARNING"} for r in rows),
        "required_online": sum(r["online"] is True for r in required),
        "required_total": len(required),
        "required_issues": [r["name"] for r in required if r["online"] is not True or r["quality"]["code"] != "PASS"],
    }


def build_results(snapshot: dict) -> dict:
    evidences = records(snapshot.get("evidence_index"))
    definition = mapping(snapshot.get("exp01_definition"))
    installation = _latest(evidences, "INSTALLATION_CHECK")
    install_data = mapping(installation.get("data"))
    connectivity = _latest(evidences, "CONNECTIVITY_SNAPSHOT")
    final = _latest(evidences, "SENSOR_STATUS_SNAPSHOT")
    inventory = records(definition.get("sensors"))
    if not inventory:
        # Recover only descriptors from historical evidence, never measurements.
        descriptors = {}
        for e in sorted(evidences, key=lambda e: int(e.get("id") or 0)):
            d = mapping(e.get("data"))
            if e.get("type") == "INSTALLATION_CHECK":
                d = mapping(d.get("sensor_snapshot"))
            for sensor in records(d.get("sensors")):
                if sensor.get("sensor_id"):
                    descriptors[sensor["sensor_id"]] = {k: sensor.get(k) for k in ("sensor_id", "name", "sensor_type", "required", "topic", "interface", "expected_min_hz", "expected_max_hz")}
        inventory = list(descriptors.values())
    sensor_names = {s["sensor_id"]: s.get("name") or s["sensor_id"] for s in inventory if s.get("sensor_id")}
    if connectivity:
        observed = _sensor_check(connectivity, mapping(connectivity.get("data")), inventory, "通信检查结果")
    elif installation:
        observed = _sensor_check(installation, mapping(install_data.get("sensor_snapshot")), inventory, "安装检查时的通信快照")
    else:
        observed = _sensor_check({}, {}, inventory, "通信检查结果")
    final_check = _sensor_check(final, mapping(final.get("data")), inventory, "提交前复检") if final else None
    primary = final_check or observed
    manual = records(definition.get("manual_items")) or [{"id": k, "name": MANUAL_NAMES.get(k, k)} for k in mapping(install_data.get("manual_items"))]
    steps = records(snapshot.get("steps"))
    step_names = {**STEP_NAMES, **{s["code"]: s["name"] for s in records(definition.get("steps")) if s.get("code") and s.get("name")}}
    capture = mapping(snapshot.get("capture"))
    validation = mapping(capture.get("validation"))
    topic_rows = []
    for topic, raw in mapping(validation.get("topics")).items():
        data = mapping(raw)
        notes = []
        messages, required = data.get("messages"), data.get("required_messages")
        if not isinstance(messages, (int, float)):
            notes.append("消息数缺失")
        elif isinstance(required, (int, float)) and messages < required:
            notes.append("消息数不足")
        if data.get("sample_valid") is not True:
            notes.append("样本无效" if data.get("sample_valid") is False else "缺少样本有效性证据")
        if data.get('pipeline_errors',0): notes.append('采集链路帧数不一致或发生丢帧')
        if data.get('timestamps_monotonic') is False: notes.append('时间戳不递增')
        if data.get('max_gap_ms',0)>100 and data.get('format')=='JPEG': notes.append('最大帧间隔超过 100 ms')
        topic_rows.append({"topic": topic, "name": data.get('name') or sensor_names.get(data.get("sensor_id"), data.get("sensor_id") or "未关联设备"),
                           "messages": number(messages, 0, nonnegative=True), "required": number(required),
                           "fps":number(data.get('fps'),2),"target_hz":number(data.get('target_hz'),1),
                           "image":f"{data['width']}×{data['height']} · JPEG" if data.get('format')=='JPEG' and data.get('width') else '—',
                           "sample": outcome(data.get("sample_valid")), "result": outcome(data.get("pass")),
                           "reason": data.get('reason') or "；".join(notes) or "消息数及样本验证通过"})
    checks = []
    for check in records(validation.get("checks")):
        detail = check.get("detail")
        detail = "、".join(str(v) for v in detail) if isinstance(detail, list) else str(detail or "")
        if check.get("id") == "required_topics":
            detail = "逐路结果见下表"
        elif "actual" in check or "required" in check:
            unit = " s" if check.get("id") == "duration" else " bytes" if check.get("id") == "minimum_size" else ""
            detail = f"实测 {number(check.get('actual'))}{unit}；最低要求 {number(check.get('required'))}{unit}"
        checks.append({"name": {'selected_topics':'本次所选话题','bag_readable':'Bag 回读与有效负载'}.get(check.get('id'), CHECK_NAMES.get(check.get("id"), check.get("id"))), "result": outcome(check.get("passed")), "detail": detail})
    prompts = {**QUESTION_NAMES, **{q["id"]: q.get("prompt", q["id"]) for q in records(definition.get("questions")) if q.get("id")}}
    answers = {a.get("question_id"): a.get("answer_text") for a in records(snapshot.get("answers"))}
    question_ids = [q["id"] for q in records(definition.get("questions")) if q.get("id")]
    if not question_ids:
        question_ids = [key for key in answers if key not in {"sync_reason", "max_offset"}]
    grouped_issues: dict[str, list[str]] = {}
    for row in primary["rows"]:
        if row["online"] is not True or row["quality"]["code"] != "PASS":
            grouped_issues.setdefault(row["reason"], []).append(row["name"])
    problems = [f"{'、'.join(names)}：{detail}" for detail, names in grouped_issues.items()]
    problems += [f"{link['name']}：{link['result']['label']}；{link['reason']}" for link in primary["links"] if link["result"]["code"] != "PASS"]
    if not connectivity:
        problems.insert(0, "尚无独立的通信检查记录，请执行通信检查。")
    if install_data.get("passed") is not True:
        problems.append("安装检查尚未通过；人工确认和后台核验结果见安装章节。")
    if not capture:
        problems.append("尚无数据采集与验证记录。")
    elif validation.get("status") != "PASS":
        problems.append(f"数据采集：{outcome(validation.get('status') or capture.get('status'))['label']}")
    history = []
    for e in sorted(evidences, key=lambda e: int(e.get("id") or 0)):
        if e.get("type") not in {"INSTALLATION_CHECK", "CONNECTIVITY_SNAPSHOT", "SENSOR_STATUS_SNAPSHOT"}:
            continue
        data = mapping(e.get("data"))
        history.append({"id": e.get("id"), "time": timestamp(e.get("created_at")), "kind": {"INSTALLATION_CHECK": "安装检查", "CONNECTIVITY_SNAPSHOT": "通信检查", "SENSOR_STATUS_SNAPSHOT": "提交前复检"}[e["type"]], "result": outcome(data.get("status", data.get("passed")))})
    return {
        "observed": observed, "final": final_check, "summary": primary, "problems": problems,
        "has_connectivity": bool(connectivity), "has_definition": bool(definition), "history": history,
        "steps": [{**s, "name": step_names.get(s.get("code"), s.get("code")), "result": outcome(s.get("status")), "time": timestamp(s.get("completed_at"))} for s in steps if s.get("code") in {"installation", "connectivity", "capture"}],
        "installation": {"evidence_id": installation.get("id"), "time": timestamp(installation.get("created_at")), "result": outcome(install_data.get("passed")),
                         "manual": [{"name": m.get("name", m.get("id")), "confirmed": mapping(install_data.get("manual_items")).get(m.get("id"))} for m in manual]},
        "capture": {**capture, "exists": bool(capture), "result": outcome(validation.get("status") or capture.get("status")),
                    "requested": number(capture.get("requested_duration_sec")), "actual": number(capture.get("actual_duration_sec")), "size": number(capture.get("size_bytes"), 0, nonnegative=True),
                    "checks": checks, "topics": topic_rows, "hashes": mapping(validation.get("file_hashes")),
                    "selection":records(validation.get('selection')),
                    "window":mapping(validation.get('recording_window')),
                    "unselected":[s.get('name') or s.get('sensor_id') for s in inventory if s.get('sensor_id') not in {x.get('sensor_id') for x in records(validation.get('selection'))}] if validation.get('selection') else []},
        "answers": [{"id": key, "prompt": prompts.get(key, key), "text": answers.get(key) or "尚未填写"} for key in question_ids],
        "score_items": [{**item, "reason_display": score_reason(str(item.get("reason") or "未提供评分依据"))} for item in records(mapping(snapshot.get("score")).get("items"))],
        "evidence_index": [item for item in evidences if item.get("type") != "TIME_SYNC_SNAPSHOT"],
    }
