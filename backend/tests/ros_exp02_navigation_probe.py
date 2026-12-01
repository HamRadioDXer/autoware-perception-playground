"""Exercise the compiled navigation driver through a PTY, never real hardware.

Usage after sourcing ROS and the isolated driver build:
  python ros_exp02_navigation_probe.py /path/to/navi_gps_ros2_driver result.json
"""
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
import threading
import time

os.environ["ROS_DOMAIN_ID"] = "87"
os.environ["ROS_LOCALHOST_ONLY"] = "1"
import rclpy
from rcl_interfaces.srv import GetParameters, SetParameters
from rcl_interfaces.msg import Parameter, ParameterValue, ParameterType
from sensor_msgs.msg import Imu, NavSatFix


def checksum(data):
    crc = 1
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = (crc >> 1) ^ (0xedb88320 if crc & 1 else 0)
    return crc


def packet(index):
    payload = struct.pack("<IHiii15f4BHHII", index, 2000, 312304000, 1214737000, 12000,
                          *([0.] * 10 + [9.81, 0., 0., 0., 25.]), 0, 12, 0, 0, 10, 0, 0, 0)
    data = b"\xaa\x55" + struct.pack("<HH", 0x166, len(payload)) + payload
    return data + struct.pack("<I", checksum(data))


def main():
    exe, result_path = sys.argv[1:]
    master, slave = os.openpty()
    device = os.ttyname(slave)
    namespace = "/teaching/exp02/navigation_probe"
    process = subprocess.Popen([exe, "--ros-args", "-r", "__ns:=" + namespace,
                                "-p", "serial_device:=" + device, "-p", "imu_output_hz:=50.0",
                                "-p", "gnss_output_hz:=5.0", "-p", "generation:=pty_probe"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    rclpy.init()
    node = rclpy.create_node("independent_observer", namespace=namespace)
    samples = {"imu": [], "gnss": []}
    subscriptions = [node.create_subscription(Imu, namespace+"/rtk_imu_data", lambda _:samples["imu"].append(time.monotonic()), 100),
                     node.create_subscription(NavSatFix, namespace+"/rtk_nav_fix_data", lambda _:samples["gnss"].append(time.monotonic()), 100)]
    stop = threading.Event()
    writer = None
    result = {}
    try:
        client = node.create_client(GetParameters, namespace+"/navi_gps_ros2_driver/get_parameters")
        assert client.wait_for_service(timeout_sec=8), "executor did not serve parameter reads"
        future = client.call_async(GetParameters.Request(names=["imu_output_hz", "gnss_output_hz", "generation"]))
        rclpy.spin_until_future_complete(node, future, timeout_sec=3)
        assert future.done()
        result["readback"] = [future.result().values[0].double_value, future.result().values[1].double_value, future.result().values[2].string_value]
        setter = node.create_client(SetParameters, namespace+"/navi_gps_ros2_driver/set_parameters")
        assert setter.wait_for_service(timeout_sec=3)
        future = setter.call_async(SetParameters.Request(parameters=[Parameter(name="imu_output_hz", value=ParameterValue(type=ParameterType.PARAMETER_DOUBLE, double_value=25.0))]))
        rclpy.spin_until_future_complete(node, future, timeout_sec=3)
        result["unsupported_live_write_rejected"] = not future.result().results[0].successful
        # Oversized frame length and corrupt CRC must not emit derived data.
        os.write(master, b"\xaa\x55\x66\x01\xff\x7f" + bytes(16))
        corrupt = bytearray(packet(1)); corrupt[-1] ^= 0xff
        os.write(master, corrupt)
        until = time.monotonic()+.3
        while time.monotonic()<until:
            rclpy.spin_once(node, timeout_sec=.02)
        result["malformed_frames_rejected"] = not any(samples.values())

        def feed():
            deadline = time.monotonic()
            index = 0
            while not stop.is_set():
                index += 1
                os.write(master, packet(index))
                deadline += .01
                stop.wait(max(0,deadline-time.monotonic()))
        writer = threading.Thread(target=feed)
        writer.start()
        until = time.monotonic()+6
        while time.monotonic()<until:
            rclpy.spin_once(node, timeout_sec=.02)
        result["observed_hz"] = {key:(len(ts)-1)/(ts[-1]-ts[0]) for key,ts in samples.items()}
        result["sample_count"] = {key:len(ts) for key,ts in samples.items()}
        assert result["readback"] == [50., 5., "pty_probe"]
        assert result["unsupported_live_write_rejected"] and result["malformed_frames_rejected"]
        assert 45 <= result["observed_hz"]["imu"] <= 55
        assert 4.5 <= result["observed_hz"]["gnss"] <= 5.5
        result["passed"] = True
    finally:
        stop.set()
        if writer:
            writer.join(timeout=3)
        os.killpg(process.pid,signal.SIGINT)
        process.wait(timeout=5)
        os.close(master); os.close(slave)
        node.destroy_node(); rclpy.shutdown()
        Path(result_path).write_text(json.dumps(result,indent=2))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
