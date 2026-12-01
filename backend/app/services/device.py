from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import Settings, load_yaml
from ..enums import Quality


class DeviceBridge:
    """Read-only bridge to atomic ROS agent and optional native camera evidence.

    The Agent subscribes to ROS 2 data/diagnostic topics. Hardware adapters own
    physical access. Native cameras use the explicitly selected teaching Hub adapter.
    This backend never fabricates online state and
    never executes ROS or shell commands. Missing, malformed, or stale snapshots
    are represented as UNKNOWN.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _expected(self) -> list[dict[str, Any]]:
        vehicle_config = load_yaml(self.settings.config_file("vehicle.yaml"))
        topic_config = load_yaml(self.settings.config_file("topics.yaml"))
        topics = topic_config.get("sensors", topic_config)
        expected: list[dict[str, Any]] = []
        for item in vehicle_config.get("sensors", []):
            if not isinstance(item, dict) or "id" not in item:
                continue
            sensor_id = str(item["id"])
            expected.append({**item, "topic_config": topics.get(sensor_id, {})})
        return expected

    def _expected_links(self, kind: str) -> list[dict[str, Any]]:
        config = load_yaml(self.settings.config_file("topics.yaml"))
        key = "network_checks" if kind == "network" else "serial_checks"
        values = config.get(key, [])
        checks = [dict(item) for item in values if isinstance(item, dict)]
        if kind == "serial" and self.settings.nav680_enabled and checks:
            checks[0]["device"] = self.settings.nav680_serial_port
            checks[0]["diagnostic_name"] = f"serial/{self.settings.nav680_serial_port}"
        if kind == "network":
            # A target with ping:false is descriptive topology, not an enabled
            # connectivity probe. Interface checks remain mandatory.
            checks = [item for item in checks if item.get("interface") or item.get("ping") is True]
        return checks

    @staticmethod
    def _topic(topic_config: dict[str, Any]) -> str | None:
        for key in ("topic", "image_topic", "fix_topic", "navsat_topic"):
            value = topic_config.get(key)
            if isinstance(value, str):
                return value
        return None

    @staticmethod
    def _normalize_detail_json(item: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        value = item.get("detail_json")
        if isinstance(value, dict):
            return value, None
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
                if isinstance(parsed, dict):
                    return parsed, None
            except json.JSONDecodeError:
                return None, "detail_json is not valid JSON"
        return None, None

    @staticmethod
    def _check_identity(item: dict[str, Any], kind: str) -> str:
        keys = ("interface", "target", "name") if kind == "network" else ("device", "name")
        return "|".join(str(item.get(key, "")) for key in keys)

    def _normalize_links(self, raw: Any, kind: str, snapshot_age_ms: float = 0.0) -> list[dict[str, Any]]:
        raw_items = raw if isinstance(raw, list) else []
        by_identity = {
            self._check_identity(item, kind): item
            for item in raw_items
            if isinstance(item, dict)
        }
        result: list[dict[str, Any]] = []
        for expected in self._expected_links(kind):
            identity = self._check_identity(expected, kind)
            item = by_identity.get(identity)
            if item is None:
                result.append({**expected, "required": True, "quality": Quality.UNKNOWN.value, "passed": False, "reason": "CHECK_NOT_IN_AGENT_SNAPSHOT"})
                continue
            if expected.get("diagnostic_topic"):
                valid_source = (
                    item.get("source_kind") == "ros2_topic"
                    and item.get("topic") == expected["diagnostic_topic"]
                    and item.get("diagnostic_name") == expected.get("diagnostic_name")
                )
                age = item.get("age_ms")
                effective_age = age + max(0.0, snapshot_age_ms) if isinstance(age, (int, float)) and not isinstance(age, bool) and age >= 0 else None
                fresh = effective_age is not None and effective_age <= float(expected.get("diagnostic_timeout_ms", 2000))
                item = {**item, "age_ms": effective_age}
                if not valid_source or not fresh:
                    result.append({**expected, **item, "required": bool(expected.get("required", True)), "quality": Quality.UNKNOWN.value,
                                   "passed": False, "reason": "ROS_DIAGNOSTIC_UNVERIFIED" if not valid_source else "ROS_DIAGNOSTIC_MISSING_OR_STALE"})
                    continue
            raw_quality = str(item.get("quality", item.get("status", ""))).upper()
            if raw_quality == "WARN":
                raw_quality = Quality.WARNING.value
            # The C++ snapshot contract uses `pass`; accept `passed` as a
            # compatibility spelling for fixtures/older bridges.
            passed_value = item.get("pass", item.get("passed"))
            if raw_quality in {q.value for q in Quality}:
                quality = raw_quality
            elif isinstance(passed_value, bool):
                quality = Quality.PASS.value if passed_value else Quality.FAIL.value
            else:
                boolean_state = next(
                    (item.get(key) for key in ("online", "up", "exists", "openable") if isinstance(item.get(key), bool)),
                    None,
                )
                quality = Quality.PASS.value if boolean_state is True else Quality.FAIL.value if boolean_state is False else Quality.UNKNOWN.value
            result.append(
                {
                    **expected,
                    **{key: value for key, value in item.items() if key not in {"command", "shell"}},
                    "required": True,
                    "quality": quality,
                    "passed": quality == Quality.PASS.value,
                }
            )
        return result

    @staticmethod
    def _parse_time(value: Any) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, (int, float)):
            timestamp = float(value)
            if timestamp > 1e15:
                timestamp /= 1e9
            elif timestamp > 1e12:
                timestamp /= 1e3
            return datetime.fromtimestamp(timestamp, timezone.utc)
        if isinstance(value, str):
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
            except ValueError:
                return None
        return None

    def _unknown(self, reason: str) -> dict[str, Any]:
        snapshot = {
            "available": False,
            "quality": Quality.UNKNOWN.value,
            "reason": reason,
            "generated_at": None,
            "sensors": [
                {
                    "sensor_id": item["id"],
                    "sensor_type": item.get("type", "unknown"),
                    "name": item.get("name", item["id"]),
                    "required": bool(item.get("required", False)),
                    "online": None,
                    "quality": Quality.UNKNOWN.value,
                    "hz": None,
                    "expected_min_hz": item.get("topic_config", {}).get("min_hz"),
                    "expected_max_hz": item.get("topic_config", {}).get("max_hz"),
                    "topic": self._topic(item.get("topic_config", {})),
                    "interface": item.get("topic_config", {}).get("interface"),
                    "detail_json": None,
                    "detail": reason,
                }
                for item in self._expected()
            ],
        }
        snapshot["network"] = self._normalize_links([], "network")
        snapshot["serial"] = self._normalize_links([], "serial")
        snapshot["time_sync"] = {}
        return snapshot

    def read_snapshot(self, *, sample_cameras: bool = False) -> dict[str, Any]:
        snapshot = self._read_ros_snapshot()
        if self.settings.camera_check_provider == "native_hub":
            from ..native_camera_checks import camera_rows
            cameras = camera_rows(self.settings, sample=sample_cameras)
            snapshot["ros_available"] = snapshot["available"]
            snapshot["sensors"] = cameras + [s for s in snapshot["sensors"] if s["sensor_type"] != "camera"]
            snapshot["source"] = "native_hub_and_ros2"
            snapshot["available"] = snapshot["available"] or any(s["online"] is not None for s in cameras)
            snapshot["generated_at"] = datetime.now(timezone.utc).isoformat()
        return snapshot

    def _read_ros_snapshot(self) -> dict[str, Any]:
        path = self.settings.agent_snapshot_path
        if not path.is_file():
            return self._unknown("AGENT_SNAPSHOT_MISSING")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return self._unknown("AGENT_SNAPSHOT_INVALID")
        if not isinstance(raw, dict):
            return self._unknown("AGENT_SNAPSHOT_INVALID")
        require_ros = load_yaml(self.settings.config_file("topics.yaml")).get("acquisition_mode") == "ros2_topics"
        if require_ros and raw.get("acquisition_mode") != "ros2_topics":
            return self._unknown("ROS_TOPIC_AGENT_REQUIRED")
        generated_at = self._parse_time(raw.get("generated_at"))
        if generated_at is None:
            generated_at = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        age = (datetime.now(timezone.utc) - generated_at).total_seconds()
        if age < -2 or age > self.settings.agent_stale_after_sec:
            return self._unknown("AGENT_SNAPSHOT_STALE")

        raw_sensors = raw.get("sensors", [])
        if not isinstance(raw_sensors, list):
            return self._unknown("AGENT_SNAPSHOT_INVALID")
        by_id = {
            str(item.get("sensor_id", item.get("id"))): item
            for item in raw_sensors
            if isinstance(item, dict) and item.get("sensor_id", item.get("id"))
        }
        sensors: list[dict[str, Any]] = []
        for expected in self._expected():
            sensor_id = str(expected["id"])
            item = by_id.get(sensor_id)
            topic_config = expected.get("topic_config", {})
            source_mismatch = bool(item) and require_ros and (
                item.get("source_kind") != "ros2_topic" or item.get("topic") != self._topic(topic_config)
            )
            if source_mismatch:
                item = None
            if item is None:
                sensors.append(
                    {
                        "sensor_id": sensor_id,
                        "sensor_type": expected.get("type", "unknown"),
                        "name": expected.get("name", sensor_id),
                        "required": bool(expected.get("required", False)),
                        "online": None,
                        "quality": Quality.UNKNOWN.value,
                        "hz": None,
                        "expected_min_hz": topic_config.get("min_hz"),
                        "expected_max_hz": topic_config.get("max_hz"),
                        "topic": self._topic(topic_config),
                        "interface": topic_config.get("interface"),
                        "detail_json": None,
                        "detail": "ROS_TOPIC_SOURCE_MISMATCH" if source_mismatch else "SENSOR_NOT_IN_AGENT_SNAPSHOT",
                    }
                )
                continue
            online = item.get("online") if isinstance(item.get("online"), bool) else None
            hz = item.get("hz") if isinstance(item.get("hz"), (int, float)) else None
            min_hz = topic_config.get("min_hz")
            max_hz = topic_config.get("max_hz")
            raw_quality = str(item.get("quality", "")).upper()
            if raw_quality == "WARN":
                raw_quality = Quality.WARNING.value
            if online is None:
                quality = Quality.UNKNOWN.value
            elif not online:
                quality = Quality.FAIL.value
            elif raw_quality in {Quality.FAIL.value, Quality.UNKNOWN.value}:
                # Invalid ROS payloads remain invalid even when the frequency is
                # also out of range; a rate warning must not hide a data failure.
                quality = raw_quality
            elif isinstance(min_hz, (int, float)) and (hz is None or hz < float(min_hz)):
                quality = Quality.WARNING.value
            elif isinstance(max_hz, (int, float)) and hz is not None and hz > float(max_hz):
                quality = Quality.WARNING.value
            elif raw_quality in {q.value for q in Quality}:
                quality = raw_quality
            else:
                quality = Quality.PASS.value
            safe_fields = {
                key: item[key]
                for key in (
                    "latency_ms", "last_timestamp_ns", "message_count", "packet_loss_percent",
                    "width", "height", "encoding", "points", "frame_id", "fix_status",
                    "satellites", "rx_fps", "time_offset_ms", "source_kind",
                )
                if key in item
            }
            detail_json, detail_error = self._normalize_detail_json(item)
            detail = item.get("detail", item.get("reason"))
            # The ROS agent historically copied its structured diagnostic JSON
            # into both fields.  Keep the structured evidence, but expose the
            # human-readable diagnostic and steady-clock message age directly.
            if detail_json:
                structured_detail = detail_json.get("detail")
                if isinstance(structured_detail, str) and structured_detail.strip():
                    detail = structured_detail.strip()
                age_ms = detail_json.get("age_ms")
                if isinstance(age_ms, (int, float)) and not isinstance(age_ms, bool) and age_ms >= 0:
                    safe_fields["age_ms"] = float(age_ms)
            if detail_error:
                detail = f"{detail}; {detail_error}" if detail else detail_error
            sensors.append(
                {
                    "sensor_id": sensor_id,
                    "sensor_type": expected.get("type", item.get("sensor_type", "unknown")),
                    "name": expected.get("name", sensor_id),
                    "required": bool(expected.get("required", False)),
                    "online": online,
                    "quality": quality,
                    "hz": float(hz) if hz is not None else None,
                    "expected_min_hz": min_hz,
                    "expected_max_hz": max_hz,
                    "topic": self._topic(topic_config),
                    "interface": topic_config.get("interface", item.get("interface")),
                    "detail": detail,
                    "detail_json": detail_json,
                    **safe_fields,
                }
            )
        return {
            "available": True,
            "quality": Quality.PASS.value,
            "reason": None,
            "generated_at": generated_at.isoformat(),
            "age_sec": age,
            "sensors": sensors,
            "time_sync": raw.get("time_sync") if isinstance(raw.get("time_sync"), dict) else {},
            "network": self._normalize_links(raw.get("network"), "network", age * 1000),
            "serial": self._normalize_links(raw.get("serial"), "serial", age * 1000),
        }

    def connectivity_result(self) -> dict[str, Any]:
        snapshot = self.read_snapshot(sample_cameras=True)
        required = [item for item in snapshot["sensors"] if item["required"]]
        links = [*snapshot.get("network", []), *snapshot.get("serial", [])]
        sensors_pass = bool(required) and all(
            item["online"] is True and item["quality"] in {Quality.PASS.value, Quality.WARNING.value}
            for item in required
        )
        links_pass = all(item.get("quality") == Quality.PASS.value for item in links)
        passed = bool(snapshot["available"]) and sensors_pass and links_pass
        unknown = any(item["quality"] == Quality.UNKNOWN.value for item in required) or any(
            item.get("quality") == Quality.UNKNOWN.value for item in links
        )
        return {
            **snapshot,
            "sensors_pass": sensors_pass,
            "infrastructure_pass": links_pass,
            "passed": passed,
            "status": "UNKNOWN" if unknown else ("PASS" if passed else "FAIL"),
        }

    def time_sync_result(self) -> dict[str, Any]:
        snapshot = self._read_ros_snapshot()
        if self.settings.camera_check_provider == "native_hub":
            snapshot.update(available=False, time_sync={}, reason="NATIVE_CAMERA_SYNC_UNVERIFIED")
        config = load_yaml(self.settings.config_file("topics.yaml")).get("time_sync", {})
        sync = snapshot.get("time_sync", {})
        offsets = sync.get("offsets_ms", {}) if isinstance(sync, dict) else {}
        values = [float(value) for value in offsets.values() if isinstance(value, (int, float))]
        reported_max = sync.get("max_offset_ms") if isinstance(sync, dict) else None
        max_offset = float(reported_max) if isinstance(reported_max, (int, float)) else (max(values) if values else None)
        pass_ms = float(config.get("pass_ms", 20.0))
        excellent_ms = float(config.get("excellent_ms", 5.0))
        if not snapshot["available"] or max_offset is None:
            status, passed = "UNKNOWN", False
        elif max_offset <= excellent_ms:
            status, passed = "EXCELLENT", True
        elif max_offset <= pass_ms:
            status, passed = "PASS", True
        else:
            status, passed = "FAIL", False
        return {
            "status": status,
            "passed": passed,
            "mode": config.get("mode", "ros_timestamp"),
            "max_offset_ms": max_offset,
            "excellent_ms": excellent_ms,
            "pass_ms": pass_ms,
            "block_submission_on_failure": bool(config.get("block_submission_on_failure", True)),
            "offsets_ms": offsets,
            "snapshot_generated_at": snapshot.get("generated_at"),
            "reason": snapshot.get("reason") if status == "UNKNOWN" else None,
        }

    def topology(self) -> dict[str, Any]:
        config = load_yaml(self.settings.config_file("vehicle.yaml"))
        vehicle = config.get("vehicle", {})
        topology = config.get("topology", {})
        if self.settings.camera_check_provider == "native_hub":
            from ..native_camera_checks import descriptors
            camera_ids = {s['id'] for s in config.get('sensors', []) if s.get('type') == 'camera'}
            topology = {
                'nodes': [n for n in topology.get('nodes', []) if n.get('id') not in camera_ids] +
                    [dict(id=c['sensor_id'], type='camera', name=c['name'], required=c['required'],
                          x=10 if i % 2 == 0 else 90, y=20 + (i // 2)*30, unplaced=True) for i,c in enumerate(descriptors(self.settings))],
                'edges': [e for e in topology.get('edges', []) if e.get('from') not in camera_ids and e.get('to') not in camera_ids] +
                    [dict(**{'from': c['sensor_id'], 'to': 'computer'}, link='GMSL / Hub') for c in descriptors(self.settings)]}
        return {
            "vehicle": str(vehicle.get("id", "UNKNOWN")),
            "nodes": list(topology.get("nodes", [])),
            "edges": list(topology.get("edges", [])),
        }
