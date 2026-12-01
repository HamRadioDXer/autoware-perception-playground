"""Runtime contracts; ROS transport acceptance is opt-in on the ROS host."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from app.sensor_config_runtime import DEFAULTS, RateGate, checks_for, hardware_capability, validate_parameters


@pytest.mark.parametrize("hz,expected", [(15, 150), (30, 300), (5, 50)])
def test_rate_gate_retains_phase_under_capture_jitter(hz, expected):
    gate = RateGate(hz)
    assert sum(gate.accept(i/30 + (.0001 if i % 2 else -.0001)) for i in range(300)) == expected


def test_rate_gate_never_fills_missing_source_samples():
    gate = RateGate(30)
    assert sum(gate.accept(i/5) for i in range(50)) == 50


@pytest.mark.parametrize("sensor,parameters", [
    ("camera", {"output_hz": float("nan")}),
    ("camera", {"output_hz": True}),
    ("camera", {"output_hz": 30, "command": "anything"}),
    ("lidar", {"min_range": 50, "max_range": 1}),
    ("navigation", {"imu_output_hz": 50, "gnss_output_hz": 5, "serial_profile": "/dev/ttyUSB0"}),
])
def test_unsafe_or_invalid_configuration_rejected(sensor, parameters):
    with pytest.raises(ValueError):
        validate_parameters(sensor, parameters)


def test_course_flag_cannot_commission_hardware():
    capability = hardware_capability({"hardware": {"enabled": True}}, "camera")
    assert not capability["enabled"]
    assert "恢复" in capability["reason"]


def test_good_mean_frequency_cannot_hide_duplicates_or_slow_source():
    request = {"sensor": "camera", "parameters": {"output_hz": 30}}
    obs = {"camera": {"hz": 30, "source_hz": 15, "unique_samples": 150, "sample_count":300,
                      "valid_ratio":1, "source_match_ratio":1, "max_gap_sec":.033}}
    checks = checks_for(request, obs, request["parameters"])
    assert not next(c for c in checks if c["id"] == "camera_source_capacity")["passed"]
    assert not next(c for c in checks if c["id"] == "camera_samples")["passed"]


def test_empty_or_indistinguishable_range_does_not_pass():
    request = {"sensor":"lidar", "parameters":{"min_range":1,"max_range":50}}
    obs = {"lidar":{"hz":10, "source_hz":10, "unique_samples":100,"sample_count":100,
                    "valid_ratio":1,"source_match_ratio":1,"max_gap_sec":.1,
                    "out_of_range_count":0,"point_count":0,"excluded_source_points":0}}
    checks = checks_for(request,obs,request["parameters"])
    assert not next(c for c in checks if c["id"]=="lidar_range")["passed"]
    assert not next(c for c in checks if c["id"]=="lidar_effect")["passed"]


@pytest.mark.skipif(os.getenv("RUN_SENSOR_CONFIG_ROS2") != "1", reason="requires sourced ROS system Python")
@pytest.mark.parametrize("sensor,parameters", [
    ("camera", {"output_hz":30}),
    ("lidar", {"min_range":1,"max_range":50}),
    ("navigation", {"imu_output_hz":50,"gnss_output_hz":5,"serial_profile":"default"}),
])
def test_ros_independent_observer(tmp_path, sensor, parameters):
    req = {"operation_id":"pytest", "session_id":99881,"mode":"simulation", "sensor":sensor,"action":"apply",
           "parameters":parameters,"baseline":DEFAULTS[sensor],"course":{},"output_dir":str(tmp_path)}
    request = tmp_path/"request.json"
    request.write_text(json.dumps(req))
    result = tmp_path/"result.json"
    subprocess.run([sys.executable,"-m","app.sensor_config_runtime","--request",str(request),"--result",str(result)],check=True,timeout=50)
    data=json.loads(result.read_text())["result"]
    assert data["passed"] and data["verification_complete"] and data["simulator_stopped"]
    assert data["readback"] == parameters
    assert all(o["source_match_ratio"] >= .99 for o in data["observation"].values())
