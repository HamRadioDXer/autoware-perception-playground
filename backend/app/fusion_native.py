"""Persistent native ROS tracker and extracted C++ kernels, isolated per job."""
import json
import math
import os
from pathlib import Path
import selectors
import subprocess
import time
import numpy as np
from .fusion_geometry import box_transform, transform


class JsonProcess:
    def __init__(self, args, log, control, env=None):
        self.control = control
        self.log = log.open("wb")
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, env=env, bufsize=0)
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.proc.stdout, selectors.EVENT_READ)
        self.buffer = b""

    def receive(self, timeout=90):
        end = time.monotonic()+timeout
        while b"\n" not in self.buffer:
            self.control.check()
            if time.monotonic() > end: raise TimeoutError("算法响应超时")
            if self.proc.poll() is not None: raise RuntimeError(f"算法进程退出 {self.proc.returncode}")
            if self.selector.select(.05):
                chunk = os.read(self.proc.stdout.fileno(), 65536)
                if not chunk: raise RuntimeError("算法输出中断")
                self.buffer += chunk
                if len(self.buffer) > 16*1024**2: raise ValueError("算法输出超过上限")
        line, self.buffer = self.buffer.split(b"\n", 1)
        value = json.loads(line)
        if not value.get("ok"): raise RuntimeError(value.get("error", "算法异常"))
        return value.get("result", value)

    def call(self, value):
        data = json.dumps(value, allow_nan=False).encode()+b"\n"
        self.proc.stdin.write(data)
        self.proc.stdin.flush()
        return self.receive()

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try: self.proc.wait(3)
            except subprocess.TimeoutExpired: self.proc.kill(); self.proc.wait()
        self.selector.close()
        self.proc.stdin.close(); self.proc.stdout.close(); self.log.close()


class NativeTracker:
    def __init__(self, parameters, directory, control):
        import rclpy
        import yaml
        from ament_index_python.packages import get_package_prefix, get_package_share_directory
        from autoware_perception_msgs.msg import DetectedObjects, TrackedObjects
        from nav_msgs.msg import Odometry
        from rosgraph_msgs.msg import Clock
        from .calibration_runtime import sha256_file
        self.control, self.messages = control, {}
        self.node = rclpy.create_node("exp08_tracker_bridge")
        self.topic = "/exp08/job_"+__import__("hashlib").sha256(str(directory.resolve()).encode()).hexdigest()[:16]
        self.pub = self.node.create_publisher(DetectedObjects, self.topic+"/input", 10)
        self.odom = self.node.create_publisher(Odometry, self.topic+"/odom", 10)
        self.clock = self.node.create_publisher(Clock, "/clock", 10)
        self.sub = self.node.create_subscription(TrackedObjects, self.topic+"/tracks", lambda msg: self.messages.__setitem__(msg.header.stamp.sec*10**9+msg.header.stamp.nanosec, msg), 10)
        package = "teaching_multi_object_tracker"
        share = Path(get_package_share_directory(package))
        config = {}
        for name in ("multi_object_tracker_node", "data_association_matrix", "input_channels"):
            config.update(yaml.safe_load((share/f"config/{name}.param.yaml").read_text())["/**"]["ros__parameters"])
        def scale(value):
            for k, v in value.items():
                if isinstance(v, dict): scale(v)
                elif k == "max_dist": value[k] = float(v)*parameters["association_scale"]
        scale(config)
        config.update(world_frame_id="map", ego_frame_id="base_link", ego_source="odometry", use_sim_time=True,
                      publish_on_timer=False, publish_merged_objects=False, delay_compensation="none",
                      teaching_maximum_lost_sec=float(parameters["max_lost_sec"]))
        for i in range(1, 13): config[f"input/detection{i:02d}/channel"] = "lidar_centerpoint" if i == 1 else "none"
        cfg = directory/"tracker.yaml"
        cfg.write_text(yaml.safe_dump({"/**": {"ros__parameters": config}}))
        executable = Path(get_package_prefix(package))/"lib"/package/"multi_object_tracker_node"
        self.identity = {"executable_sha256": sha256_file(executable),
                         "library_sha256": sha256_file(executable.parents[1]/f"lib{package}.so"), "configuration": config}
        self.log = (directory/"tracker.log").open("wb")
        self.proc = subprocess.Popen([str(executable), "--ros-args", "--params-file", str(cfg),
              "-r", "~/input/detection01/objects:="+self.topic+"/input",
              "-r", "~/input/odometry:="+self.topic+"/odom", "-r", "~/output/objects:="+self.topic+"/tracks"], stdout=self.log, stderr=subprocess.STDOUT)
        self.history = {}
        self.trace_offset = 0
        self.trace_path = directory/"tracker.log"

    def infer(self, objects, frame):
        import rclpy
        from autoware_perception_msgs.msg import DetectedObjects, DetectedObject, ObjectClassification
        from nav_msgs.msg import Odometry
        from rosgraph_msgs.msg import Clock
        from scipy.spatial.transform import Rotation
        from .perception_runtime import LABELS, object_dict
        deadline = time.monotonic()+60
        while self.pub.get_subscription_count() == 0 or self.odom.get_subscription_count() == 0 or self.node.count_publishers(self.topic+"/tracks") == 0:
            self.check(); rclpy.spin_once(self.node, timeout_sec=.03)
            if time.monotonic() > deadline: raise TimeoutError("等待原生跟踪节点超时")
        stamp = int(frame["timestamp_ns"])+100*10**9
        msg = DetectedObjects()
        msg.header.frame_id = "map"
        msg.header.stamp.sec, msg.header.stamp.nanosec = divmod(stamp, 10**9)
        world = np.asarray(frame["world_from_lidar"])
        for box in objects:
            b = box_transform(box, world)
            o = DetectedObject()
            o.existence_probability = float(b["confidence"])
            label = next((k for k, v in LABELS.items() if v == b["label"]), 0)
            o.classification = [ObjectClassification(label=label, probability=1.)]
            pose = o.kinematics.pose_with_covariance.pose
            pose.position.x, pose.position.y, pose.position.z = map(float, b["center"])
            pose.orientation.z, pose.orientation.w = math.sin(b["yaw"]/2), math.cos(b["yaw"]/2)
            o.kinematics.orientation_availability = 1
            o.shape.type = 0
            o.shape.dimensions.x, o.shape.dimensions.y, o.shape.dimensions.z = map(float, b["size"])
            msg.objects.append(o)
        odom = Odometry()
        odom.header = msg.header; odom.child_frame_id = "base_link"
        pose = odom.pose.pose
        pose.position.x, pose.position.y, pose.position.z = map(float, world[:3, 3])
        pose.orientation.x, pose.orientation.y, pose.orientation.z, pose.orientation.w = map(float, Rotation.from_matrix(world[:3,:3]).as_quat())
        clock = Clock(clock=msg.header.stamp)
        self.clock.publish(clock); self.odom.publish(odom)
        # Deliver odometry and simulation clock before its associated measurement.
        until = time.monotonic()+.035
        while time.monotonic() < until: rclpy.spin_once(self.node, timeout_sec=.005)
        self.pub.publish(msg)
        start = time.monotonic()
        while stamp not in self.messages:
            self.check(); rclpy.spin_once(self.node, timeout_sec=.01)
            if time.monotonic()-start > 15: raise TimeoutError("跟踪器没有返回本帧；停止而不是静默跳帧")
        out = self.messages.pop(stamp)
        self.messages.clear()
        assignments = {}
        with self.trace_path.open() as trace:
            trace.seek(self.trace_offset)
            for line in trace:
                if line.startswith("EXP08_ASSOC "):
                    _, ts, native_uuid, measurement_index = line.split()
                    if int(ts) == stamp: assignments[native_uuid] = int(measurement_index)
            self.trace_offset = trace.tell()
        result = []
        for obj in out.objects:
            # Native UUID's counter is stable within one run. Preserve full UUID as evidence.
            uid = bytes(obj.object_id.uuid)
            tid = "T"+str(int.from_bytes(uid[:8], "little"))
            box = object_dict(obj, tid)
            v = obj.kinematics.twist_with_covariance.twist.linear
            box.update(velocity_body=[float(v.x), float(v.y)], native_uuid=uid.hex())
            measurement = assignments.get(uid.hex(), -1)
            box["source_object_id"] = objects[measurement]["id"] if 0 <= measurement < len(objects) else None
            box["state"] = "updated" if box["source_object_id"] is not None else "coasting"
            history = self.history.setdefault(tid, [])
            history.append({"timestamp_ns": frame["timestamp_ns"], "position": box["center"]})
            self.history[tid] = history[-50:]
            box["history"] = self.history[tid]
            box["speed_mps"] = math.hypot(v.x, v.y)
            result.append(box)
        return result

    def check(self):
        self.control.check()
        if self.proc.poll() is not None: raise RuntimeError(f"原生跟踪器退出 {self.proc.returncode}")

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try: self.proc.wait(3)
            except subprocess.TimeoutExpired: self.proc.kill(); self.proc.wait()
        self.node.destroy_node(); self.log.close()
