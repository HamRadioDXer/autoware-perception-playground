"""Exercise actual DDS inputs, without any vehicle hardware or student evidence."""
import json
from pathlib import Path
import tempfile
import time
import unittest

import launch
import launch_ros.actions
import launch_testing
import pytest
import rclpy
from can_msgs.msg import Frame
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from rclpy.qos import qos_profile_sensor_data

SNAPSHOT = Path(tempfile.mkdtemp(prefix='exp01_ros_inputs_')) / 'status.json'


@pytest.mark.launch_test
def generate_test_description():
    agent = launch_ros.actions.Node(
        package='teaching_sensor_agent', executable='teaching_sensor_agent_node',
        parameters=[{
            'sensor_ids': ['can_test'], 'sensor_types': ['can'],
            'sensor_topics': ['/test/exp01/can'], 'sensor_message_types': ['can_msgs/msg/Frame'],
            'sensor_check_modes': ['connectivity'], 'sensor_interfaces': ['does_not_exist'],
            'sensor_required': [1], 'sensor_min_hz': [1.0], 'sensor_max_hz': [200.0],
            'sensor_timeout_ms': [500.0], 'sensor_window_sizes': [10], 'publish_period_ms': 50,
            'snapshot_path': str(SNAPSHOT), 'network_interfaces': ['lo'],
            'network_expected_ips': ['127.0.0.1'], 'network_required': [1],
            'network_diagnostic_names': ['network/lo'],
            'serial_devices': ['/dev/null'], 'serial_probe_modes': ['stat_only'],
            'serial_required': [1], 'serial_diagnostic_names': ['serial/null'],
            'interface_diagnostics_topic': '/test/exp01/interfaces',
            'interface_diagnostics_timeout_ms': 500.0,
        }], sigterm_timeout='3', sigkill_timeout='2',
    )
    return launch.LaunchDescription([agent, launch_testing.actions.ReadyToTest()])


class TestRosInputContract(unittest.TestCase):
    def test_messages_are_the_only_health_source(self):
        rclpy.init()
        node = rclpy.create_node('exp01_contract_publisher')
        can = node.create_publisher(Frame, '/test/exp01/can', qos_profile_sensor_data)
        diagnostic = node.create_publisher(DiagnosticArray, '/test/exp01/interfaces', 10)

        def sample():
            return json.loads(SNAPSHOT.read_text()) if SNAPSHOT.is_file() else {}

        def until(predicate, publish=None, timeout=6):
            deadline = time.monotonic() + timeout
            last = {}
            while time.monotonic() < deadline:
                if publish:
                    publish()
                rclpy.spin_once(node, timeout_sec=0.04)
                last = sample()
                if last and predicate(last):
                    return last
            self.fail(f'ROS transition did not occur: {last}')

        def emit(level=DiagnosticStatus.OK, old_stamp=False, bad_can=False, hardware='lo'):
            stamp = node.get_clock().now().to_msg()
            frame = Frame()
            frame.header.stamp = stamp
            frame.id = 0x123
            frame.dlc = 9 if bad_can else 8
            can.publish(frame)
            message = DiagnosticArray()
            message.header.stamp = stamp
            if old_stamp:
                message.header.stamp.sec -= 5
            message.status = [
                DiagnosticStatus(name='network/lo', hardware_id=hardware, level=level,
                                 message='controlled ROS diagnostic', values=[KeyValue(key='expected', value='127.0.0.1')]),
                DiagnosticStatus(name='serial/null', hardware_id='/dev/null', level=level,
                                 message='controlled ROS diagnostic', values=[KeyValue(key='expected', value='stat_only')]),
            ]
            diagnostic.publish(message)

        try:
            initial = until(lambda s: s['sensors'][0]['quality'] == 'UNKNOWN')
            self.assertIsNone(initial['sensors'][0]['online'])
            # lo and /dev/null exist, but the monitor must not probe them itself.
            self.assertEqual(initial['network'][0]['quality'], 'UNKNOWN')
            self.assertEqual(initial['serial'][0]['quality'], 'UNKNOWN')
            success = until(lambda s: s['sensors'][0]['quality'] == 'PASS' and s['network'][0]['pass'] and s['serial'][0]['pass'], emit)
            self.assertEqual(success['acquisition_mode'], 'ros2_topics')
            self.assertEqual(success['sensors'][0]['topic'], '/test/exp01/can')
            self.assertEqual(success['network'][0]['source_kind'], 'ros2_topic')
            # A valid ROS CAN message works even with no physical CAN interface.
            self.assertTrue(success['sensors'][0]['online'])
            until(lambda s: s['sensors'][0]['quality'] == 'FAIL' and s['network'][0]['quality'] == 'FAIL',
                  lambda: emit(DiagnosticStatus.ERROR, bad_can=True))
            until(lambda s: s['network'][0]['quality'] == 'UNKNOWN' and 'STALE' in s['network'][0]['detail'],
                  lambda: emit(old_stamp=True))
            until(lambda s: 'IDENTITY_MISMATCH' in s['network'][0]['detail'],
                  lambda: emit(hardware='wrong-device'))
            until(lambda s: s['network'][0]['pass'] and s['sensors'][0]['quality'] == 'PASS', emit)
            expired = until(lambda s: not s['sensors'][0]['online'] and s['network'][0]['quality'] == 'UNKNOWN')
            self.assertFalse(expired['network'][0]['pass'])
            self.assertFalse(expired['serial'][0]['pass'])
        finally:
            node.destroy_node()
            rclpy.shutdown()
