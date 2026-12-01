"""Trusted EXP02 configuration evidence and grading.

Only the isolated ROS runtime may complete operations. Browser requests contain
draft parameters, never observed values or scores.
"""
from __future__ import annotations
import copy
import hashlib
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..config import Settings, load_yaml
from ..errors import ConflictError, DomainValidationError, ForbiddenError, NotFoundError
from ..models import Evidence, ExperimentSession, StudentAnswer, User, Capture, CalibrationJob
from ..sensor_config_models import DeviceResourceLease, SensorConfigOperation, SensorConfigWorkspace
from .calibration import lock_session, latest_evidence
from .common import assert_session_access, audit, get_session_or_404, sha256_json
from .evidence import EvidenceService

RESOURCES = ("camera", "lidar", "navigation")
SENSORS = ("camera", "lidar", "imu", "gnss")
RESOURCE_FOR = {"camera": "camera", "lidar": "lidar", "imu": "navigation", "gnss": "navigation"}
ACTIVE = {"QUEUED", "RUNNING"}
EDITABLE = {"CREATED", "READY", "RUNNING", "SUBMITTABLE", "VALIDATION_FAILED"}

def now():
    return datetime.now(timezone.utc)

def validate_course(course: dict) -> None:
    if course.get("experiment_code") != "EXP02" or sum(course.get("weights", {}).values()) != 100:
        raise ValueError("EXP02 requires its own course definition and weights totaling 100")
    if set(course.get("resources", {})) != set(RESOURCES):
        raise ValueError("EXP02 requires camera, lidar and navigation resources")
    for name in RESOURCES:
        resource = course["resources"][name]
        if not resource.get("parameters") or not resource.get("baseline") or not resource.get("defaults"):
            raise ValueError("EXP02 requires explicit parameter bounds and baseline/default profiles")
        ids = [p.get("id") for p in resource["parameters"]]
        if None in ids or len(ids) != len(set(ids)):
            raise ValueError("EXP02 parameter identifiers must be unique")
        SensorConfigurationService._validate_parameters(course, name, resource["baseline"])
        SensorConfigurationService._validate_parameters(course, name, resource["defaults"])

def freeze_course(db, session, settings):
    course = load_yaml(settings.rule_file("EXP02"))
    validate_course(course)
    EvidenceService.create(db, session_id=session.id, evidence_type="SENSOR_CONFIG_RULES", source="course_configuration", data=course, immutable=True)

def public_course(course):
    value = copy.deepcopy(course)
    for answer in value.get("answers", []):
        answer.pop("correct", None)
    value.pop("runtime", None)
    for resource in value.get("resources", {}).values():
        for key in ("node", "topic", "driver", "command", "device", "launch_file"):
            resource.pop(key, None)
    # Deployment mappings are never browser-controlled.
    value["hardware"] = {k: v for k, v in value.get("hardware", {}).items() if k in {"enabled", "verification_status", "reason", "name"}}
    return value

def public_evidence(kind, data):
    if kind == "SENSOR_CONFIG_RULES": return public_course(data)
    def clean(value):
        if isinstance(value, list): return [clean(v) for v in value]
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if k not in {"correct", "output_dir", "cancel_path", "resource_keys", "node", "topic", "command", "launch_file", "device"}}
        return value
    return clean(copy.deepcopy(data))

def hardware_capability(course):
    hw = course.get("hardware", {})
    if not (hw.get("enabled") is True and hw.get("verification_status") == "verified"):
        return {"available": False, "reason": hw.get("reason", "实机能力待核验")}
    from ..sensor_config_runtime import hardware_capability as runtime_capability
    profiles = [runtime_capability(course, resource) for resource in RESOURCES]
    enabled = all(profile.get("enabled") is True for profile in profiles)
    return {"available": enabled, "reason": "已核验实机能力" if enabled else next(p["reason"] for p in profiles if not p.get("enabled"))}

def resource_keys(session, resource, camera_id="cam_front", mode="hardware"):
    prefix = f"simulation:{session.id}" if mode == "simulation" else f"vehicle:{session.vehicle_id or 'default'}"
    return [f"{prefix}:{resource}"]

def assert_capture_allowed(db, session, resources):
    lock_session(db, session.id)
    keys = [key for resource in resources for key in resource_keys(session, resource)]
    assert_resources_available(db, keys)

def acquire_capture_resources(db, session, job_id, resources):
    # Capture callers already hold the edit lock and may have advanced the
    # session revision. Persist that change in this transaction before the
    # repeated lock refreshes ORM state (sessions disable autoflush).
    db.flush()
    lock_session(db, session.id)
    keys = [key for resource in resources for key in resource_keys(session, resource)]
    acquire_resources(db, keys, session_id=session.id, operation_id=job_id, owner_kind="capture")

def release_capture_resources(db, job_id):
    for lease in db.scalars(select(DeviceResourceLease).where(DeviceResourceLease.operation_id == job_id, DeviceResourceLease.owner_kind == "capture")):
        db.delete(lease)

def assert_resources_available(db, keys, *, session_id=None, owner_kind=None):
    for key in sorted(set(keys)):
        lease = db.get(DeviceResourceLease, key)
        if lease and not (session_id == lease.session_id and owner_kind == lease.owner_kind and lease.status == "HELD"):
            raise ConflictError("DEVICE_BUSY", "设备正在被其他实验使用或等待恢复", {"resource": key, "status": lease.status})

def acquire_resources(db, keys, *, session_id, operation_id, owner_kind="sensor_config"):
    # Caller holds the session/SQLite write lock. Primary keys serialize competing
    # PostgreSQL insertions as well; a conflict never grants two owners.
    assert_resources_available(db, keys, session_id=session_id, owner_kind=owner_kind)
    for key in sorted(set(keys)):
        lease = db.get(DeviceResourceLease, key)
        if lease is not None and owner_kind == "capture" and lease.operation_id != operation_id:
            raise ConflictError("DEVICE_BUSY", "设备已被其他采集任务占用")
        if lease is None:
            lease = DeviceResourceLease(resource_key=key, session_id=session_id, operation_id=operation_id, owner_kind=owner_kind, status="HELD")
            db.add(lease)
        else:
            lease.operation_id, lease.heartbeat_at = operation_id, now()
    db.flush()

def release_resources(db, *, operation_id=None, session_id=None, keys=None, verified_restored=False):
    query = select(DeviceResourceLease)
    if operation_id is not None: query = query.where(DeviceResourceLease.operation_id == operation_id)
    if session_id is not None: query = query.where(DeviceResourceLease.session_id == session_id)
    if keys is not None: query = query.where(DeviceResourceLease.resource_key.in_(keys))
    if operation_id is None and session_id is None:
        raise ValueError("A resource owner is required")
    for lease in db.scalars(query):
        if lease.status == "RECOVERY_REQUIRED" and not verified_restored:
            raise ConflictError("RECOVERY_REQUIRED", "恢复尚未核验，不能释放设备")
        db.delete(lease)

def operation_out(item):
    def utc_iso(value):
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()

    return {"id": item.id, "sensor": item.sensor, "action": item.action, "mode": item.mode,
            "status": item.status, "stage": item.stage, "workspace_version": item.workspace_version,
            "baseline_id": item.payload_json.get("baseline_id"),
            "parameters": item.payload_json.get("parameters", {}), "result": item.result_json,
            "error": item.error, "evidence_id": item.evidence_id,
            "created_at": utc_iso(item.created_at),
            "started_at": utc_iso(item.started_at),
            "completed_at": utc_iso(item.completed_at)}

class SensorConfigurationService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.root = settings.data_root / "sensor_config"

    def freeze_course(self, db, session):
        return freeze_course(db, session, self.settings)

    def session(self, db, session_id, user, edit=False):
        if edit: lock_session(db, session_id)
        session = get_session_or_404(db, session_id)
        assert_session_access(db, session, user)
        if session.experiment_code != "EXP02": raise NotFoundError("该会话不是传感器配置实验")
        if edit and (session.status not in EDITABLE or user.role != "student"):
            raise ConflictError("SESSION_IMMUTABLE", "实验已提交或当前账号只能查看")
        return session

    def course(self, db, session):
        e = latest_evidence(db, session.id, "SENSOR_CONFIG_RULES")
        if e is None: raise DomainValidationError("COURSE_SNAPSHOT_MISSING", "缺少冻结课程，请重新领取实验")
        return copy.deepcopy(e.json_data)

    def workspace(self, db, session, create=False):
        w = db.get(SensorConfigWorkspace, session.id)
        if w is None:
            c = self.course(db, session)
            cameras = c.get("cameras", [{"id": "cam_front"}])
            w = SensorConfigWorkspace(session_id=session.id, version=1, mode=None,
                camera_id=cameras[0]["id"], drafts={r: copy.deepcopy(c["resources"][r]["defaults"]) for r in RESOURCES})
            if create: db.add(w); db.flush()
        return w

    @staticmethod
    def workspace_out(w):
        return {"version": w.version, "mode": w.mode, "camera_id": w.camera_id, "drafts": w.drafts}

    @staticmethod
    def check_version(w, version):
        if w.version != version:
            raise ConflictError("WORKSPACE_CHANGED", "实验配置已有更新，请刷新后重试", {"version": w.version})

    def operations(self, db, session):
        return list(db.scalars(select(SensorConfigOperation).where(SensorConfigOperation.session_id == session.id).order_by(SensorConfigOperation.created_at, SensorConfigOperation.id)))

    def operation(self, db, session, operation_id):
        item = db.get(SensorConfigOperation, operation_id)
        if item is None or item.session_id != session.id: raise NotFoundError("操作记录不存在")
        return item

    @staticmethod
    def _validate_parameters(course, resource, values):
        descriptors = {p["id"]: p for p in course["resources"][resource]["parameters"]}
        if set(values) != set(descriptors):
            raise DomainValidationError("INVALID_PARAMETERS", "参数必须与课程白名单一致", {"resource": resource, "allowed": sorted(descriptors)})
        for key, value in values.items():
            p = descriptors[key]
            if p.get("type") in {"number", "float", "integer", "int"}:
                if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
                    raise DomainValidationError("INVALID_PARAMETERS", f"{key} 必须是有限数值")
                if p.get("type") in {"integer", "int"} and not isinstance(value, int):
                    raise DomainValidationError("INVALID_PARAMETERS", f"{key} 必须是整数")
                if value < p.get("min", -math.inf) or value > p.get("max", math.inf):
                    raise DomainValidationError("PARAMETER_OUT_OF_RANGE", f"{key} 超出课程范围")
            elif not isinstance(value, str):
                raise DomainValidationError("INVALID_PARAMETERS", f"{key} 必须是课程选项")
            options = p.get("options", [])
            allowed = [o.get("value") if isinstance(o, dict) else o for o in options]
            if allowed and value not in allowed:
                raise DomainValidationError("PARAMETER_NOT_ALLOWED", f"{key} 不属于课程选项")
            if p.get("read_only") and value != course["resources"][resource]["baseline"].get(key):
                raise DomainValidationError("PARAMETER_READ_ONLY", f"{key} 由教学部署配置管理")
        if resource == "lidar" and values["min_range"] >= values["max_range"]:
            raise DomainValidationError("INVALID_RANGE", "最小距离必须小于最大距离")

    def save_workspace(self, db, session, data, user):
        w = self.workspace(db, session, True)
        self.check_version(w, data["version"])
        if any(o.status in ACTIVE for o in self.operations(db, session)):
            raise ConflictError("OPERATION_ACTIVE", "请等待当前操作完成再修改参数")
        if w.mode and w.mode != data["mode"]:
            raise ConflictError("MODE_FROZEN", "本次实验模式已固定，切换模式请新建实验")
        c = self.course(db, session)
        if data["camera_id"] not in {x["id"] for x in c.get("cameras", [{"id": "cam_front"}])}:
            raise DomainValidationError("CAMERA_NOT_ALLOWED", "相机不属于课程配置")
        if set(data["drafts"]) != set(RESOURCES):
            raise DomainValidationError("INVALID_PARAMETERS", "必须保存相机、雷达和导航配置")
        for resource in RESOURCES: self._validate_parameters(c, resource, data["drafts"][resource])
        changed = (w.mode, w.camera_id, w.drafts) != (data["mode"], data["camera_id"], data["drafts"])
        if changed:
            if w.camera_id != data["camera_id"] and db.scalar(select(DeviceResourceLease).where(DeviceResourceLease.session_id == session.id)):
                raise ConflictError("RESTORE_REQUIRED", "更换相机前请恢复当前设备")
            w.mode, w.camera_id, w.drafts = data["mode"], data["camera_id"], copy.deepcopy(data["drafts"])
            w.version += 1
            if session.status == "SUBMITTABLE": session.status = "RUNNING"
            audit(db, action="SENSOR_CONFIG_DRAFT", user_id=user.id, session_id=session.id, detail={"version": w.version, "mode": w.mode})
        db.commit()
        return self.workspace_out(w)

    def queue_operation(self, db, session, sensor, action, version, user):
        w = self.workspace(db, session, True)
        self.check_version(w, version)
        if not w.mode: raise DomainValidationError("MODE_REQUIRED", "请先选择并保存实验模式")
        if sensor not in RESOURCES or action not in {"baseline", "apply", "restore"}: raise DomainValidationError("INVALID_OPERATION", "不支持的操作")
        operations = self.operations(db, session)
        if any(o.status in ACTIVE for o in operations): raise ConflictError("OPERATION_ACTIVE", "已有操作正在执行")
        course = self.course(db, session)
        capability = hardware_capability(course)
        if w.mode == "hardware" and not capability["available"]:
            raise ConflictError("CAPABILITY_UNVERIFIED", capability["reason"])
        if w.mode == "hardware":
            # Protect captures started before deployment of shared resource leases.
            vehicle_sessions = select(ExperimentSession.id).where(ExperimentSession.vehicle_id == session.vehicle_id)
            active_capture = db.scalar(select(Capture.id).where(Capture.session_id.in_(vehicle_sessions), Capture.status.in_({"PENDING", "RUNNING", "VALIDATING"})))
            active_calibration = db.scalar(select(CalibrationJob.id).where(CalibrationJob.session_id.in_(vehicle_sessions), CalibrationJob.kind.in_({"CAPTURE", "LC_CAPTURE"}), CalibrationJob.status.in_(ACTIVE)))
            if active_capture or active_calibration: raise ConflictError("DEVICE_BUSY", "该教学设备正在采集，不能更改输出配置")
        previous = [o for o in operations if o.sensor == sensor]
        baselines = [o for o in previous if o.action == "baseline" and o.status == "SUCCEEDED" and o.result_json.get("verification_complete") and (sensor != "camera" or o.payload_json.get("camera_id") == w.camera_id)]
        baseline = baselines[-1] if baselines else None
        if action != "baseline" and baseline is None:
            raise DomainValidationError("BASELINE_REQUIRED", "请先完成基线读取与观测")
        if action == "apply" and any(not self._stream_check(baseline, stream, course)["passed"] for stream in ((sensor,) if sensor != "navigation" else ("imu", "gnss"))):
            raise DomainValidationError("BASELINE_INVALID", "基线输出未通过核验，请先重新读取基线")
        if action == "baseline" and any(o.action == "apply" and o.status == "SUCCEEDED" and (not baseline or o.created_at > baseline.created_at) for o in previous):
            if db.scalar(select(DeviceResourceLease).where(DeviceResourceLease.session_id == session.id, DeviceResourceLease.resource_key.in_(resource_keys(session, sensor, w.camera_id, w.mode)))):
                raise ConflictError("RESTORE_REQUIRED", "重新读取基线前请恢复原配置")
        parameters = course["resources"][sensor]["baseline"] if action == "baseline" else w.drafts[sensor] if action == "apply" else baseline.result_json.get("readback", {})
        self._validate_parameters(course, sensor, parameters)
        if action == "apply" and parameters == baseline.result_json.get("readback"):
            raise DomainValidationError("NO_PARAMETER_CHANGE", "请改变教学参数后运行，重复基线不计调参证据")
        operation_id = uuid.uuid4().hex
        keys = resource_keys(session, sensor, w.camera_id, w.mode)
        # Recovery is allowed only for the same session and physical resource.
        if action == "restore":
            for key in keys:
                lease = db.get(DeviceResourceLease, key)
                if lease and lease.session_id == session.id and lease.owner_kind == "sensor_config": lease.status = "HELD"
        acquire_resources(db, keys, session_id=session.id, operation_id=operation_id)
        payload = {"operation_id": operation_id, "session_id": session.id, "mode": w.mode, "sensor": sensor,
            "action": action, "camera_id": w.camera_id, "parameters": copy.deepcopy(parameters),
            "baseline": copy.deepcopy(baseline.result_json.get("readback", {})) if baseline else {},
            "baseline_id": baseline.id if baseline else None, "course": course, "resource_keys": keys}
        operation = SensorConfigOperation(id=operation_id, session_id=session.id, sensor=sensor, action=action, mode=w.mode,
            workspace_version=w.version, status="QUEUED", stage="等待配置服务", parameters_hash=sha256_json(parameters), payload_json=payload, result_json={})
        db.add(operation)
        session.status = "RUNNING"
        session.start_time = session.start_time or now()
        audit(db, action="SENSOR_CONFIG_" + action.upper(), user_id=user.id, session_id=session.id, detail={"operation_id": operation_id, "sensor": sensor, "mode": w.mode})
        db.commit()
        return operation_out(operation)

    def cancel(self, db, session, operation_id, user):
        o = self.operation(db, session, operation_id)
        if o.status in ACTIVE:
            o.cancel_requested = True
            audit(db, action="SENSOR_CONFIG_CANCEL", user_id=user.id, session_id=session.id, detail={"operation_id": o.id})
            db.commit()
        return operation_out(o)

    def _artifact(self, operation, item):
        root = (self.root / "operations" / operation.id).resolve()
        raw = Path(item.get("path", ""))
        supplied = raw if raw.is_absolute() else root / raw
        path = supplied.resolve()
        if root not in path.parents or not path.is_file() or supplied.is_symlink():
            raise DomainValidationError("ARTIFACT_INVALID", "操作材料缺失或路径不合法")
        digest = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""): digest.update(block)
        return path, digest.hexdigest()

    def complete_operation(self, db, operation, result):
        if operation.status != "RUNNING":
            raise ConflictError("OPERATION_NOT_RUNNING", "操作已终止或尚未执行，不能写入运行结果")
        if not isinstance(result, dict) or result.get("operation_id") != operation.id or result.get("mode") != operation.mode or result.get("sensor") != operation.sensor or result.get("action") != operation.action:
            raise DomainValidationError("RESULT_IDENTITY_INVALID", "执行结果与本次操作不匹配")
        if result.get("source") not in ({"ros2_simulation"} if operation.mode == "simulation" else {"ros2_hardware"}):
            raise DomainValidationError("RESULT_SOURCE_INVALID", "执行结果来源未核验")
        values = copy.deepcopy(result)
        self._validate_parameters(operation.payload_json["course"], operation.sensor, values.get("readback", {}))
        values["readback_matches"] = values["readback"] == operation.payload_json["parameters"]
        artifacts = []
        for index, item in enumerate(values.get("artifacts", [])):
            if not isinstance(item, dict): raise DomainValidationError("ARTIFACT_INVALID", "材料描述无效")
            path, digest = self._artifact(operation, item)
            artifact_id = str(item.get("id", index))
            if not artifact_id.replace("_", "").replace("-", "").isalnum(): artifact_id = str(index)
            artifacts.append({"id": artifact_id, "path": str(path.relative_to(self.root / "operations" / operation.id)),
                "sha256": digest, "kind": item.get("kind", "data"), "label": item.get("label", path.name)})
        values["artifacts"] = artifacts
        values["input_hash"] = operation.parameters_hash
        values["course_hash"] = sha256_json(operation.payload_json["course"])
        operation.result_json = values
        operation.status = "RECOVERY_REQUIRED" if values.get("recovery_required") else "CANCELLED" if operation.cancel_requested else "SUCCEEDED" if values.get("verification_complete") else "FAILED"
        operation.error = values.get("error") or (None if operation.status == "SUCCEEDED" else values.get("reason", "执行未完成"))
        operation.stage = "观测已完成" if operation.status == "SUCCEEDED" else operation.error or operation.status
        operation.completed_at = operation.heartbeat_at = now()
        evidence = EvidenceService.create(db, session_id=operation.session_id, evidence_type="SENSOR_CONFIG_OPERATION", source=values["source"],
            data={"operation_id": operation.id, "sensor": operation.sensor, "action": operation.action, "mode": operation.mode,
                  "parameters": operation.payload_json["parameters"], "parameters_hash": operation.parameters_hash,
                  "baseline_id": operation.payload_json.get("baseline_id"), "result": values})
        operation.evidence_id = evidence.id
        leases = list(db.scalars(select(DeviceResourceLease).where(DeviceResourceLease.operation_id == operation.id)))
        streams = (operation.sensor,) if operation.sensor != "navigation" else ("imu", "gnss")
        restore_verified = values.get("restored") is True and values.get("readback_matches") and all(self._stream_check(operation, stream, operation.payload_json["course"])["passed"] for stream in streams)
        cleanup_verified = operation.mode == "simulation" and operation.status != "SUCCEEDED" and values.get("restored") is True and values.get("simulator_stopped") is True
        if (operation.action == "restore" and restore_verified) or cleanup_verified:
            release_resources(db, operation_id=operation.id, verified_restored=True)
        elif operation.status in {"RECOVERY_REQUIRED", "FAILED", "CANCELLED"}:
            for lease in leases: lease.status = "RECOVERY_REQUIRED"
        db.flush()
        return operation

    def _stream_check(self, operation, sensor, course):
        result = operation.result_json
        observation = result.get("observation", {}).get(sensor, {})
        limits = course.get("acceptance", {})
        count, valid = observation.get("sample_count", 0), observation.get("valid_count", 0)
        reasons = []
        def number(v): return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        if not isinstance(count, int) or isinstance(count, bool) or count < int(limits.get("min_samples", 10)): reasons.append("有效观测样本不足")
        if not number(valid) or not number(count) or count <= 0 or not 0 <= valid <= count or valid / max(count, 1) < limits.get("min_valid_ratio", .95): reasons.append("数据有效比例不足")
        params = operation.payload_json["parameters"]
        target = params.get("output_hz") if sensor == "camera" else params.get("imu_output_hz") if sensor == "imu" else params.get("gnss_output_hz") if sensor == "gnss" else course.get("simulation", {}).get("lidar_source_hz", 10)
        hz, gap = observation.get("observed_hz"), observation.get("max_gap_sec")
        if not number(hz) or not number(target) or target <= 0 or abs(hz - target) / target > limits.get("frequency_tolerance", .1): reasons.append("输出频率未达到配置要求")
        if not number(gap) or gap < 0 or gap > limits.get("max_gap_periods", 3) / max(target or 1, 1): reasons.append("观测期间存在超限断流")
        if observation.get("duplicate_count") != 0: reasons.append("来源帧重复或缺少去重证明")
        if not result.get("readback_matches"): reasons.append("实际读回与请求参数不一致")
        checks = result.get("checks", [])
        if not isinstance(checks, list) or not checks: reasons.append("缺少运行检查记录")
        else:
            for check in checks:
                if check.get("sensor") in (None, sensor, operation.sensor) and check.get("passed", check.get("pass")) is not True:
                    reasons.append(str(check.get("reason", "运行检查未通过")))
        if sensor == "lidar":
            if not number(observation.get("point_count")) or observation["point_count"] <= 0: reasons.append("没有保留有效点云")
            if operation.action == "apply" and (not number(observation.get("excluded_count")) or observation["excluded_count"] <= 0): reasons.append("场景不能证明距离过滤效果")
            low, high = observation.get("min_distance"), observation.get("max_distance")
            if not number(low) or not number(high) or low < params["min_range"] - .0001 or high > params["max_range"] + .0001: reasons.append("点云距离超出配置范围")
        return {"passed": not reasons, "reasons": list(dict.fromkeys(reasons)), "observation": observation, "target_hz": target}

    def _chains(self, db, session):
        c, w = self.course(db, session), self.workspace(db, session)
        operations = self.operations(db, session)
        chains = {}
        for sensor in SENSORS:
            r = RESOURCE_FOR[sensor]
            candidates = [o for o in operations if o.sensor == r and o.action == "apply"]
            apply = candidates[-1] if candidates else None
            baseline = next((o for o in operations if apply and o.id == apply.payload_json.get("baseline_id")), None)
            restores = [o for o in operations if apply and o.sensor == r and o.action == "restore" and o.created_at > apply.created_at and o.payload_json.get("baseline_id") == apply.payload_json.get("baseline_id")]
            restore = restores[-1] if restores else None
            if baseline is None:
                base_candidates = [o for o in operations if o.sensor == r and o.action == "baseline"]
                baseline = base_candidates[-1] if base_candidates else None
            current = bool(apply and apply.parameters_hash == sha256_json(w.drafts[r]) and apply.mode == w.mode and (r != "camera" or apply.payload_json.get("camera_id") == w.camera_id))
            if apply and any(o.sensor == r and o.action == "baseline" and o.created_at > apply.created_at for o in operations): current = False
            baseline_ok = bool(baseline and baseline.status == "SUCCEEDED" and baseline.result_json.get("verification_complete") and self._stream_check(baseline, sensor, c)["passed"])
            apply_ok = bool(apply and current and apply.status == "SUCCEEDED" and apply.result_json.get("verification_complete"))
            restore_ok = bool(restore and restore.status == "SUCCEEDED" and restore.result_json.get("restored") is True and self._stream_check(restore, sensor, c)["passed"])
            changed = False
            if baseline and apply:
                keys = ["imu_output_hz"] if sensor == "imu" else ["gnss_output_hz"] if sensor == "gnss" else list(apply.payload_json["parameters"])
                changed = any(apply.payload_json["parameters"].get(k) != baseline.result_json.get("readback", {}).get(k) for k in keys)
            quality = self._stream_check(apply, sensor, c) if apply_ok else {"passed": False, "reasons": ["缺少当前参数的完整观测"], "observation": {}}
            chains[sensor] = {"baseline_id": baseline.id if baseline else None, "apply_id": apply.id if apply else None, "restore_id": restore.id if restore else None,
                "baseline_ok": baseline_ok, "apply_ok": apply_ok, "restore_ok": restore_ok, "changed": changed, "current": current,
                "configured": bool(apply_ok and apply.result_json.get("readback_matches")),
                "complete": baseline_ok and apply_ok and restore_ok, "quality": quality,
                "evidence_ids": [o.evidence_id for o in (baseline, apply, restore) if o and o.evidence_id]}
        return chains

    def score(self, db, session):
        if session.submission is not None:
            return copy.deepcopy(session.submission.snapshot_json.get("score", {}))
        c, chains = self.course(db, session), self._chains(db, session)
        weights = c["weights"]
        items = []
        for sensor, chain in chains.items():
            components = {"baseline": chain["baseline_ok"], "configuration": chain["configured"] and chain["changed"],
                "verification": chain["quality"]["passed"], "restore": chain["restore_ok"]}
            for kind, passed in components.items():
                maximum = float(weights[kind]) / 4
                reason = "已核验" if passed else "；".join(chain["quality"]["reasons"]) if kind == "verification" else "缺少当前参数对应的有效操作证据"
                sensor_name = {"camera": "相机", "lidar": "激光雷达", "imu": "IMU", "gnss": "GNSS"}[sensor]
                kind_name = {"baseline": "基线观测", "configuration": "配置生效", "verification": "输出核验", "restore": "恢复验证"}[kind]
                items.append({"id": f"{sensor}_{kind}", "name": f"{sensor_name} · {kind_name}", "score": maximum if passed else 0, "max_score": maximum,
                    "reason": reason, "evidence_ids": chain["evidence_ids"]})
        answers = {a.question_id: a.answer_text for a in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == session.id))}
        questions = [a for a in c.get("answers", []) if a.get("kind") == "choice" or "correct" in a]
        maximum = float(weights["understanding"])
        earned = maximum * sum(answers.get(q["id"]) == str(q.get("correct")) for q in questions) / max(len(questions), 1)
        items.append({"id": "understanding", "name": "实验理解", "score": round(earned, 2), "max_score": maximum, "reason": "按冻结课程客观题答案计算；分析文字供教师复核", "evidence_ids": []})
        return {"total": round(sum(i["score"] for i in items), 2), "max_score": 100, "items": items}

    def _verify_materials(self, db, session, chains):
        ids = {chain[k] for chain in chains.values() for k in ("baseline_id", "apply_id", "restore_id") if chain[k]}
        for oid in ids:
            o = self.operation(db, session, oid)
            if o.parameters_hash != sha256_json(o.payload_json["parameters"]) or o.result_json.get("input_hash") != o.parameters_hash:
                raise DomainValidationError("MATERIAL_CHANGED", "参数材料哈希不一致")
            if o.payload_json.get("course") != self.course(db, session) or o.result_json.get("course_hash") != sha256_json(self.course(db, session)):
                raise DomainValidationError("MATERIAL_CHANGED", "操作课程快照与冻结规则不一致")
            e = db.get(Evidence, o.evidence_id)
            if not e or sha256_json(e.json_data) != e.sha256 or e.json_data.get("result") != o.result_json:
                raise DomainValidationError("MATERIAL_CHANGED", "操作证据已改变")
            if not o.result_json.get("artifacts"):
                raise DomainValidationError("MATERIAL_MISSING", "缺少后台观测材料")
            for item in o.result_json["artifacts"]:
                _, digest = self._artifact(o, item)
                if digest != item["sha256"]: raise DomainValidationError("MATERIAL_CHANGED", "操作材料哈希不一致")

    def assess(self, db, session, version, user):
        w = self.workspace(db, session, True)
        self.check_version(w, version)
        chains = self._chains(db, session)
        if any(o.status in ACTIVE for o in self.operations(db, session)):
            raise ConflictError("OPERATION_ACTIVE", "请等待操作完成后验收")
        self._verify_materials(db, session, chains)
        complete = all(ch["complete"] for ch in chains.values())
        score = self.score(db, session)
        passed = complete and all(ch["changed"] and ch["quality"]["passed"] for ch in chains.values()) and score["total"] >= self.course(db, session).get("acceptance", {}).get("pass_score", 80)
        result = {"verification_complete": complete, "passed": passed, "workspace_version": w.version, "mode": w.mode,
            "chains": chains, "score": score, "reason": "验收通过" if passed else "验收已完成，存在未达标项" if complete else "验收未完成：操作或材料不足"}
        e = EvidenceService.create(db, session_id=session.id, evidence_type="SENSOR_CONFIG_ASSESSMENT", source="backend_sensor_configuration", data=result)
        result = {**result, "evidence_id": e.id}
        self._refresh_steps(db, session, chains, complete, e.id)
        audit(db, action="SENSOR_CONFIG_ASSESSED", user_id=user.id, session_id=session.id, detail={"evidence_id": e.id, "complete": complete, "passed": passed})
        db.commit()
        return result

    def _answers(self, db, session):
        return list(db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == session.id)))

    def _answers_complete(self, db, session):
        required = {q["id"] for q in self.course(db, session).get("answers", []) if q.get("required")}
        return required <= {a.question_id for a in self._answers(db, session) if a.answer_text.strip()}

    def _refresh_steps(self, db, session, chains, complete, evidence_id=None):
        flags = {"baseline": all(x["baseline_ok"] for x in chains.values()),
            "configuration": all(x["apply_ok"] for x in chains.values()), "verification": complete,
            "submission": complete and self._answers_complete(db, session)}
        for step in session.steps:
            step.status = "COMPLETED" if flags.get(step.step_code, False) else "PENDING"
            step.completed_at = now() if step.status == "COMPLETED" else None
            if evidence_id and step.status == "COMPLETED": step.evidence_id = evidence_id
        if session.status in EDITABLE: session.status = "SUBMITTABLE" if flags["submission"] else "RUNNING"
        session.score_preview = self.score(db, session)["total"]

    def refresh_answers(self, db, session):
        e = latest_evidence(db, session.id, "SENSOR_CONFIG_ASSESSMENT")
        w = self.workspace(db, session)
        chains = self._chains(db, session)
        complete = bool(e and e.json_data.get("workspace_version") == w.version and e.json_data.get("verification_complete") and e.json_data.get("chains") == chains)
        if complete:
            self._verify_materials(db, session, chains)
            score = self.score(db, session)
            result = copy.deepcopy(e.json_data)
            result["score"] = score
            result["passed"] = all(ch["changed"] and ch["quality"]["passed"] for ch in chains.values()) and score["total"] >= self.course(db, session).get("acceptance", {}).get("pass_score", 80)
            result["reason"] = "验收通过" if result["passed"] else "验收已完成，存在未达标项"
            if result != e.json_data:
                e = EvidenceService.create(db, session_id=session.id, evidence_type="SENSOR_CONFIG_ASSESSMENT", source="backend_answer_refresh", data=result)
        self._refresh_steps(db, session, chains, complete, e.id if e else None)

    def snapshot(self, db, session):
        if session.submission is not None:
            return copy.deepcopy(session.submission.snapshot_json.get("sensor_config", {}))
        w = self.workspace(db, session)
        assessment = latest_evidence(db, session.id, "SENSOR_CONFIG_ASSESSMENT")
        return {"course": public_course(self.course(db, session)), "workspace": self.workspace_out(w),
                "operations": [operation_out(o) for o in self.operations(db, session)],
                "assessment": assessment.json_data if assessment else None, "score": self.score(db, session)}

    def preflight(self, db, session):
        if any(o.status in ACTIVE for o in self.operations(db, session)):
            raise ConflictError("OPERATION_ACTIVE", "有未完成的配置操作，不能提交")
        e = latest_evidence(db, session.id, "SENSOR_CONFIG_ASSESSMENT")
        w = self.workspace(db, session)
        if not e or e.json_data.get("workspace_version") != w.version or not e.json_data.get("verification_complete"):
            raise DomainValidationError("ASSESSMENT_REQUIRED", "需要完成当前配置的正式验收")
        if not self._answers_complete(db, session): raise DomainValidationError("REQUIRED_ANSWERS_MISSING", "请完成必答题与分析")
        chains = self._chains(db, session)
        if chains != e.json_data.get("chains") or not all(ch["complete"] for ch in chains.values()):
            raise ConflictError("ASSESSMENT_STALE", "操作记录发生变化，请重新验收")
        if db.scalar(select(DeviceResourceLease).where(DeviceResourceLease.session_id == session.id, DeviceResourceLease.owner_kind == "sensor_config")):
            raise ConflictError("RESTORE_REQUIRED", "设备尚未恢复并释放")
        self._verify_materials(db, session, chains)
        return self.snapshot(db, session), self._answers(db, session)

    def overview(self, db, session):
        if session.submission is not None:
            frozen = self.snapshot(db, session)
            observations = {}
            for operation in frozen.get("operations", []): observations.update(operation.get("result", {}).get("observation", {}))
            return {"session_id": session.id, "session_status": session.status, "course": frozen.get("course", {}),
                "workspace": frozen.get("workspace", {}), "operations": frozen.get("operations", []), "observations": observations,
                "score": self.score(db, session), "acceptance": frozen.get("assessment"), "can_edit": False,
                "capabilities": {"simulation": {"available": False, "reason": "提交记录只读"}, "hardware": {"available": False, "reason": "提交记录只读"}},
                "steps": [{"code": s.step_code, "status": s.status, "evidence_id": s.evidence_id} for s in session.steps]}
        course = self.course(db, session)
        w = self.workspace(db, session)
        operations = self.operations(db, session)
        e = latest_evidence(db, session.id, "SENSOR_CONFIG_ASSESSMENT")
        acceptance = {**e.json_data, "evidence_id": e.id, "stale": e.json_data.get("workspace_version") != w.version or e.json_data.get("chains") != self._chains(db, session)} if e else None
        if acceptance and any(o.status in ACTIVE for o in operations): acceptance["stale"] = True
        observations = {}
        for o in operations:
            if o.status == "SUCCEEDED": observations.update(o.result_json.get("observation", {}))
        return {"session_id": session.id, "session_status": session.status, "course": public_course(course),
            "workspace": self.workspace_out(w), "capabilities": {"simulation": {"available": True, "reason": "隔离 ROS2 仿真，证据独立标记"},
            "hardware": hardware_capability(course)},
            "operations": [operation_out(o) for o in operations], "observations": observations, "score": self.score(db, session),
            "acceptance": acceptance, "can_edit": session.status in EDITABLE,
            "steps": [{"code": s.step_code, "status": s.status, "evidence_id": s.evidence_id} for s in session.steps]}
