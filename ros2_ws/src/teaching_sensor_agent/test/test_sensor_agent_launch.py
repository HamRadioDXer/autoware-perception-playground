import json
from pathlib import Path
import tempfile
import time
import unittest

import launch
import launch_ros.actions
import launch_testing
import pytest

SNAPSHOT_PATH = Path(tempfile.mkdtemp(prefix="teaching_sensor_launch_")) / "status.json"


@pytest.mark.launch_test
def generate_test_description():
    mock = launch_ros.actions.Node(
        package="teaching_sensor_agent",
        executable="teaching_sensor_mock_publisher",
        parameters=[{"camera_topics": ["/test/camera/image_raw"]}],
        sigterm_timeout="3",
        sigkill_timeout="2",
    )
    agent = launch_ros.actions.Node(
        package="teaching_sensor_agent",
        executable="teaching_sensor_agent_node",
        parameters=[
            {
                "sensor_ids": ["test_camera"],
                "sensor_types": ["camera"],
                "sensor_topics": ["/test/camera/image_raw"],
                "sensor_message_types": ["sensor_msgs/msg/Image"],
                "sensor_check_modes": ["data"],
                "sensor_interfaces": [""],
                "sensor_required": [1],
                "sensor_min_hz": [10.0],
                "sensor_max_hz": [60.0],
                "sensor_timeout_ms": [500.0],
                "sensor_window_sizes": [10],
                "publish_period_ms": 100,
                "snapshot_path": str(SNAPSHOT_PATH),
                "network_interfaces": ["lo"],
                "network_expected_ips": ["127.0.0.1"],
                "network_required": [0],
                "serial_devices": ["/dev/null"],
                "serial_probe_modes": ["stat_only"],
                "serial_required": [0],
            }
        ],
        sigterm_timeout="3",
        sigkill_timeout="2",
    )
    shutdown = launch.actions.TimerAction(
        period=4.0,
        actions=[launch.actions.EmitEvent(event=launch.events.Shutdown(reason="test complete"))],
    )
    return launch.LaunchDescription([mock, agent, launch_testing.actions.ReadyToTest(), shutdown])


class TestSensorAgentLaunch(unittest.TestCase):
    def test_real_messages_drive_online_status(self, proc_output):
        # The transition log is emitted by the same status calculation that fills
        # SensorStatusArray.  Waiting for it verifies that real Image messages from
        # the launched mock source crossed DDS and drove the monitor online.
        proc_output.assertWaitFor("sensor test_camera is online", timeout=8.0)
        deadline = time.monotonic() + 2.0
        snapshot = None
        # The transition log can precede the atomic file replacement. Wait for
        # the observed online sample, not the initial UNKNOWN startup snapshot.
        while time.monotonic() < deadline:
            if SNAPSHOT_PATH.is_file():
                snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
                if snapshot.get("sensors") and snapshot["sensors"][0].get("online") is True:
                    break
            time.sleep(0.02)
        self.assertIsNotNone(snapshot, "Sensor agent did not publish a snapshot")
        self.assertEqual(snapshot["schema"], 1)
        self.assertIsInstance(snapshot["generated_at"], int)
        self.assertEqual(snapshot["sensors"][0]["sensor_id"], "test_camera")
        self.assertTrue(snapshot["sensors"][0]["online"])
        self.assertIn("time_sync", snapshot)
        self.assertIn("network", snapshot)
        self.assertIn("serial", snapshot)
