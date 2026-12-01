import json
from pathlib import Path
import tempfile
import time
import unittest

import launch
import launch_ros.actions
import launch_testing
import pytest


TEST_ROOT = Path(tempfile.mkdtemp(prefix="teaching_bag_launch_"))
JOB_ROOT = TEST_ROOT / "jobs"
OUTPUT_ROOT = TEST_ROOT / "outputs"
JOB_ID = "launchjob123"
RECOVERY_JOB_ID = "stalejob123"
TOPIC = "/test/camera/image_raw"


@pytest.mark.launch_test
def generate_test_description():
    request_dir = JOB_ROOT / "requests"
    request_dir.mkdir(parents=True, exist_ok=True)
    stale_request = {
        "schema_version": 1,
        "job_id": RECOVERY_JOB_ID,
        "duration_sec": 1,
        "storage_id": "mcap",
        "output_path": str(OUTPUT_ROOT / "stale_dataset"),
        "topics": [TOPIC],
        "read_only": True,
    }
    (request_dir / f"{RECOVERY_JOB_ID}.request.json").write_text(
        json.dumps(stale_request), encoding="utf-8"
    )
    mock = launch_ros.actions.Node(
        package="teaching_sensor_agent",
        executable="teaching_sensor_mock_publisher",
        parameters=[{"camera_topics": [TOPIC]}],
        sigterm_timeout="3",
        sigkill_timeout="2",
    )
    manager = launch_ros.actions.Node(
        package="teaching_bag_manager",
        executable="teaching_bag_manager_node",
        parameters=[
            {
                "root_directory": str(OUTPUT_ROOT),
                "allowed_output_root": str(OUTPUT_ROOT),
                "job_root": str(JOB_ROOT),
                "fixed_topics": [TOPIC],
                "fixed_topic_types": ["sensor_msgs/msg/Image"],
                "default_duration_sec": 1,
                "max_duration_sec": 2,
                "allowed_durations_sec": [1],
                "max_cache_size": 1048576,
            }
        ],
        sigterm_timeout="3",
        sigkill_timeout="2",
    )
    shutdown = launch.actions.TimerAction(
        period=8.0,
        actions=[launch.actions.EmitEvent(event=launch.events.Shutdown(reason="test complete"))],
    )
    return launch.LaunchDescription([mock, manager, launch_testing.actions.ReadyToTest(), shutdown])


class TestBagFileContractLaunch(unittest.TestCase):
    def test_request_records_and_reader_validates_real_message(self, proc_output):
        proc_output.assertWaitFor("controlled MCAP manager ready", timeout=3.0)
        recovery_result = json.loads(
            (JOB_ROOT / "results" / f"{RECOVERY_JOB_ID}.result.json").read_text(encoding="utf-8")
        )
        self.assertEqual(recovery_result["status"], "FAILED")
        self.assertIn("RECOVERY_REQUIRED", recovery_result["error"])
        request_dir = JOB_ROOT / "requests"
        request_dir.mkdir(parents=True, exist_ok=True)
        request = {
            "schema_version": 1,
            "job_id": JOB_ID,
            "duration_sec": 1,
            "storage_id": "mcap",
            "output_path": str(OUTPUT_ROOT / "dataset"),
            "topics": [TOPIC],
            "read_only": True,
        }
        temporary = request_dir / f".{JOB_ID}.tmp"
        final = request_dir / f"{JOB_ID}.request.json"
        temporary.write_text(json.dumps(request), encoding="utf-8")
        temporary.replace(final)

        result_path = JOB_ROOT / "results" / f"{JOB_ID}.result.json"
        deadline = time.monotonic() + 6.0
        result = {}
        while time.monotonic() < deadline:
            if result_path.is_file():
                result = json.loads(result_path.read_text(encoding="utf-8"))
                if result.get("status") in {"COMPLETED", "FAILED"}:
                    break
            time.sleep(0.05)

        self.assertEqual(result.get("status"), "COMPLETED", result)
        self.assertEqual(result.get("job_id"), JOB_ID)
        self.assertTrue(result["validation"]["readable"])
        self.assertGreater(result["validation"]["topics"][TOPIC]["messages"], 0)
        self.assertTrue(result["validation"]["topics"][TOPIC]["sample_valid"])
        self.assertTrue((OUTPUT_ROOT / "dataset" / "metadata.yaml").is_file())
