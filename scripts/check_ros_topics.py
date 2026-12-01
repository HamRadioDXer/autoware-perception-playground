#!/usr/bin/env python3
"""Read-only startup preflight for the configured EXP01 ROS graph."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

import yaml


def ros_topics() -> dict[str, list[str]]:
    result = subprocess.run(
        ["ros2", "topic", "list", "-t"],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "ros2 topic list failed")
    found: dict[str, list[str]] = {}
    for line in result.stdout.splitlines():
        if " [" not in line or not line.endswith("]"):
            continue
        topic, raw_types = line.rsplit(" [", 1)
        found[topic] = [item.strip() for item in raw_types[:-1].split(",")]
    return found


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "configs" / "topics.yaml",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    graph = ros_topics()
    results: list[dict[str, object]] = []
    failed = False

    for sensor_id, item in config.get("sensors", {}).items():
        topic = item.get("topic")
        expected_type = item.get("msg_type")
        actual_types = graph.get(topic, [])
        status = "GRAPH_READY"
        detail = "topic/type found; message freshness and health are checked by sensor agent"
        if not actual_types:
            status, detail, failed = "MISSING", "topic is absent", True
        elif expected_type not in actual_types:
            status, detail, failed = "TYPE_MISMATCH", f"actual={actual_types}", True
        results.append(
            {
                "sensor_id": sensor_id,
                "topic": topic,
                "expected_type": expected_type,
                "actual_types": actual_types,
                "status": status,
                "detail": detail,
            }
        )

    for kind in ("network", "serial"):
        for check in config.get(f"{kind}_checks", []):
            identity = check.get("interface") or check.get("device")
            if not identity:
                continue
            topic = check.get("diagnostic_topic")
            expected_type = "diagnostic_msgs/msg/DiagnosticArray"
            actual = graph.get(topic, [])
            found = expected_type in actual
            results.append({
                "sensor_id": f"{kind}:{identity}", "topic": topic,
                "diagnostic_name": check.get("diagnostic_name"),
                "expected_type": expected_type, "actual_types": actual,
                "status": "GRAPH_READY" if found else "MISSING",
                "detail": "diagnostic topic/type found; freshness and device identity require messages" if found else "diagnostic topic/type absent",
            })
            failed |= not found

    if args.json:
        print(json.dumps({"status": "FAIL" if failed else "GRAPH_READY", "checks": results}, ensure_ascii=False))
    else:
        print(f"{'RESULT':<14} {'SENSOR':<25} DETAIL")
        for item in results:
            print(f"{item['status']:<14} {item['sensor_id']:<25} {item['detail']}")
        print("\nPreflight:", "FAIL" if failed else "GRAPH_READY")
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.TimeoutExpired, yaml.YAMLError) as exc:
        print(f"preflight error: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

