from __future__ import annotations

from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]


def load(relative: str) -> dict:
    with (ROOT / relative).open(encoding="utf-8") as stream:
        value = yaml.safe_load(stream)
    assert isinstance(value, dict)
    return value


def ros_parameters(relative: str, node: str) -> dict:
    document = load(relative)
    return document[node]["ros__parameters"]


def test_experiment_configuration_is_complete_and_scores_one_hundred() -> None:
    vehicle = load("configs/vehicle.yaml")
    topics = load("configs/topics.yaml")
    experiment = load("configs/exp01.yaml")

    sensor_ids = [item["id"] for item in vehicle["sensors"]]
    assert len(sensor_ids) == len(set(sensor_ids)) == 10
    assert set(sensor_ids) == set(topics["sensors"])
    assert [item["code"] for item in experiment["steps"]] == [
        "installation",
        "connectivity",
        "capture",
    ]
    assert sum(float(rule["max_score"]) for rule in experiment["rules"]) == 100
    assert experiment["capture"]["storage_id"] == "mcap"
    assert 10 in experiment["capture"]["allowed_duration_sec"]


def test_ros_nodes_match_the_platform_configuration() -> None:
    vehicle = load("configs/vehicle.yaml")
    topics = load("configs/topics.yaml")["sensors"]
    sensor_contract = load("configs/sensors.yaml")
    experiment = load("configs/exp01.yaml")
    agent = ros_parameters(
        "ros2_ws/src/teaching_sensor_agent/config/sensors.yaml", "teaching_sensor_agent"
    )
    bag = ros_parameters(
        "ros2_ws/src/teaching_bag_manager/config/capture.yaml", "teaching_bag_manager"
    )
    preview = ros_parameters(
        "ros2_ws/src/teaching_preview_gateway/config/previews.yaml",
        "teaching_preview_gateway",
    )

    expected_ids = [item["id"] for item in vehicle["sensors"]]
    assert agent["sensor_ids"] == expected_ids
    for index, sensor_id in enumerate(expected_ids):
        assert agent["sensor_topics"][index] == topics[sensor_id]["topic"]
        assert bool(agent["sensor_required"][index]) is bool(
            next(item["required"] for item in vehicle["sensors"] if item["id"] == sensor_id)
        )
        assert agent["sensor_min_hz"][index] == float(topics[sensor_id].get("min_hz", 0.0))
        assert agent["sensor_max_hz"][index] == float(topics[sensor_id].get("max_hz", 0.0))
        assert agent["sensor_timeout_ms"][index] == float(topics[sensor_id]["timeout_ms"])
        assert agent["sensor_window_sizes"][index] == int(topics[sensor_id]["window_size"])
        assert agent["sensor_check_modes"][index] == topics[sensor_id].get("check_mode", "data")
        assert agent["sensor_message_types"][index] == topics[sensor_id]["msg_type"]
        if sensor_id == "can_main":
            assert agent["sensor_interfaces"][index] == topics[sensor_id]["interface"]

    agent_source = (
        ROOT / "ros2_ws/src/teaching_sensor_agent/src/sensor_agent_node.cpp"
    ).read_text(encoding="utf-8")
    assert f'"{sensor_contract["status_topic"]}"' in agent_source
    assert f'"{sensor_contract["connectivity_service"]}"' in agent_source
    assert f'"{sensor_contract["time_sync_service"]}"' in agent_source

    network = [item for item in load("configs/topics.yaml")["network_checks"] if item.get("interface")]
    assert agent["network_interfaces"] == [item["interface"] for item in network]
    assert agent["network_expected_ips"] == [item.get("expected_ip", "") for item in network]
    serial = load("configs/topics.yaml")["serial_checks"]
    assert agent["serial_devices"] == [item["device"] for item in serial]
    assert agent["serial_probe_modes"] == [item["probe_mode"] for item in serial]
    driver = ros_parameters("ros2_ws/src/teaching_sensor_agent/config/io_bridge.yaml", "teaching_io_bridge")
    assert load("configs/topics.yaml")["acquisition_mode"] == "ros2_topics"
    assert driver["can_topic"] == topics["can_main"]["topic"]
    assert driver["can_interface"] == topics["can_main"]["interface"]
    assert driver["network_interfaces"] == agent["network_interfaces"]
    assert driver["network_expected_ips"] == agent["network_expected_ips"]
    assert driver["serial_devices"] == agent["serial_devices"]
    for kind, checks in (("network", network), ("serial", serial)):
        names = [item["diagnostic_name"] for item in checks]
        assert agent[f"{kind}_diagnostic_names"] == driver[f"{kind}_diagnostic_names"] == names
        for item in checks:
            assert item["diagnostic_topic"] == agent["interface_diagnostics_topic"] == driver["diagnostics_topic"]
            assert item["diagnostic_timeout_ms"] == agent["interface_diagnostics_timeout_ms"]
    assert agent["time_sync.max_skew_ms"] == load("configs/topics.yaml")["time_sync"]["pass_ms"]

    capture_topics = [topics[sensor_id]["topic"] for sensor_id in expected_ids]
    capture_topics.extend(experiment["capture"].get("include_optional_topics", []))
    assert bag["fixed_topics"] == capture_topics
    capture_types = [topics[sensor_id]["msg_type"] for sensor_id in expected_ids]
    capture_types.extend("tf2_msgs/msg/TFMessage" for _ in experiment["capture"].get("include_optional_topics", []))
    assert bag["fixed_topic_types"] == capture_types

    camera_ids = [item["id"] for item in vehicle["sensors"] if item["type"] == "camera"]
    assert preview["camera_ids"] == camera_ids
    assert preview["camera_topics"] == [topics[sensor_id]["topic"] for sensor_id in camera_ids]
    assert preview["require_six_cameras"] is True


def test_experiment_one_has_no_can_write_surface() -> None:
    topics = load("configs/topics.yaml")
    sensors = load("configs/sensors.yaml")
    source = (ROOT / "ros2_ws/src/teaching_sensor_agent/src/sensor_agent_node.cpp").read_text(
        encoding="utf-8"
    )
    interfaces = "\n".join(
        path.name for path in (ROOT / "ros2_ws/src/teaching_interfaces/srv").glob("*.srv")
    )

    assert topics["sensors"]["can_main"]["read_only"] is True
    assert sensors["can_write_enabled"] is False
    driver = (ROOT / "ros2_ws/src/teaching_sensor_agent/src/io_bridge_node.cpp").read_text(encoding="utf-8")
    assert "::recv(" in driver
    for direct_io in ("::recv(", "::socket(", "::getifaddrs(", "::stat(", "probe_serial_stat_only("):
        assert direct_io not in source
    assert "create_subscription<can_msgs::msg::Frame>" in source
    assert "create_subscription<diagnostic_msgs::msg::DiagnosticArray>" in source
    assert "::send(" not in source + driver
    assert "SendCan" not in interfaces
