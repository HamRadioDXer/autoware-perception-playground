"""EXP02 ROS 2 execution boundary, independent of ORM and the web server.

The simulation is an actual separate ROS publisher process. All measurements
come from an independent subscriber, never from a requested frequency. Every
operation reconstructs an isolated simulator; this is explicitly not a claim
that a hardware driver persisted between operations.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
import time
import uuid
import zlib


DEFAULTS = {
    "camera": {"output_hz": 15},
    "lidar": {"min_range": 0.15, "max_range": 200.0},
    "navigation": {"imu_output_hz": 100, "gnss_output_hz": 10, "serial_profile": "default"},
}
STREAMS = {"camera": ("camera",), "lidar": ("lidar",), "navigation": ("imu", "gnss")}
ADAPTERS = {
    "camera": {"package": "v4l2_camera", "executable": "nvv4l2_camera_node",
               "parameters": {"output_hz": "publish_rate"}},
    "lidar": {"package": "nebula_ros", "component": "nebula::ros::LeishenRosWrapper",
              "parameters": {"min_range": "min_range", "max_range": "max_range"}},
    "navigation": {"package": "navi_gps_ros2_driver", "executable": "navi_gps_ros2_driver",
                   "parameters": {"imu_output_hz": "imu_output_hz", "gnss_output_hz": "gnss_output_hz"}},
}


class Cancelled(RuntimeError):
    pass


def write_json(path, value):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".partial")
    tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False))
    tmp.replace(path)


def validate_parameters(sensor, parameters):
    if sensor not in DEFAULTS or set(parameters) != set(DEFAULTS[sensor]):
        raise ValueError("Unsupported sensor or parameter keys")
    for key, value in parameters.items():
        if key == "serial_profile":
            if value != "default":
                raise ValueError("Serial profile is deployment controlled and read-only")
        elif isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
            raise ValueError("Parameters must be finite numbers")
    if sensor == "camera" and not 1 <= parameters["output_hz"] <= 60:
        raise ValueError("Camera output frequency out of range")
    if sensor == "lidar" and not 0 <= parameters["min_range"] < parameters["max_range"] <= 200:
        raise ValueError("LiDAR requires 0 <= min_range < max_range <= 200")
    if sensor == "navigation" and not (1 <= parameters["imu_output_hz"] <= 200 and 1 <= parameters["gnss_output_hz"] <= 30):
        raise ValueError("Navigation output frequency out of range")
    return dict(parameters)


def hardware_capability(course, sensor):
    """Candidates are discoverable, but commissioning is never inferred.

    Drivers in this repository do not yet provide hardware generation/readback
    diagnostics. Therefore an enabled JSON flag cannot authorize their writes.
    A deployment must implement and test the exclusive driver supervisor first.
    This fail-closed boundary prevents a course edit from restarting a live car.
    """
    hardware = course.get("hardware", {})
    return {"sensor": sensor, "candidate_adapter": ADAPTERS[sensor],
            "enabled": False, "configured_enabled": bool(hardware.get("enabled", False)),
            "reason": "实机适配待部署验收：缺少已验证的独占驱动监督、生效身份和恢复读回。未执行硬件写入。",
            "required": ["exclusive_resource", "effective_generation", "source_observation", "verified_restore"]}


def stamp_ns(message):
    return message.header.stamp.sec * 1_000_000_000 + message.header.stamp.nanosec


def fill_header(message, ns, frame):
    message.header.stamp.sec, message.header.stamp.nanosec = divmod(ns, 1_000_000_000)
    message.header.frame_id = frame


class RateGate:
    """Source-driven limit: retain phase, never republish a cached sample."""
    def __init__(self, hz):
        self.period = 1.0 / hz
        self.next = None

    def accept(self, now):
        if self.next is None:
            self.next = now + self.period
            return True
        if now + min(self.period * 0.1, 0.001) < self.next:
            return False
        self.next += self.period
        if self.next < now - self.period:
            self.next = now + self.period
        return True


def configure_ros(request):
    course = request.get("course", {})
    domain = int(course.get("simulation", {}).get("ros_domain_id", 86))
    if not 1 <= domain <= 100:
        raise ValueError("Simulation ROS domain must be an isolated domain in [1, 100]")
    os.environ["ROS_DOMAIN_ID"] = str(domain)
    os.environ["ROS_LOCALHOST_ONLY"] = "1"
    # Never inherit a discovery server used by the vehicle.
    os.environ.pop("ROS_DISCOVERY_SERVER", None)
    return domain


def make_cloud(points, ns, frame):
    from sensor_msgs.msg import PointCloud2, PointField
    msg = PointCloud2()
    fill_header(msg, ns, frame)
    msg.height, msg.width = 1, len(points)
    msg.fields = [PointField(name=name, offset=i * 4, datatype=PointField.FLOAT32, count=1)
                  for i, name in enumerate(("x", "y", "z", "intensity", "distance"))]
    msg.point_step, msg.row_step = 20, 20 * len(points)
    msg.is_dense = True
    msg.data = b"".join(struct.pack("<5f", *p) for p in points)
    return msg


def cloud_points(msg):
    if msg.is_bigendian or msg.point_step != 20 or msg.height != 1 or len(msg.data) != msg.width * 20:
        raise ValueError("Unexpected point cloud structure")
    expected = (("x", 0), ("y", 4), ("z", 8), ("intensity", 12), ("distance", 16))
    if [(f.name, f.offset) for f in msg.fields] != list(expected):
        raise ValueError("Point cloud distance provenance is missing")
    return list(struct.iter_unpack("<5f", bytes(msg.data)))


def publisher(request):
    configure_ros(request)
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from rcl_interfaces.msg import ParameterDescriptor
    from sensor_msgs.msg import Image, PointCloud2, Imu, NavSatFix
    rclpy.init()
    node = rclpy.create_node("source", namespace=request["namespace"])
    p = validate_parameters(request["sensor"], request["parameters"])
    for key, value in {**p, "generation": request["generation"]}.items():
        node.declare_parameter(key, value, ParameterDescriptor(read_only=True))
    types = {"camera": Image, "lidar": PointCloud2, "imu": Imu, "gnss": NavSatFix}
    pubs = {stream: (node.create_publisher(types[stream], "raw/" + stream, qos_profile_sensor_data),
                     node.create_publisher(types[stream], "output/" + stream, qos_profile_sensor_data))
            for stream in STREAMS[request["sensor"]]}
    settings = request.get("course", {}).get("simulation", {})
    source_hz = float(settings.get(request["sensor"] + "_source_hz", {"camera": 30, "lidar": 10, "navigation": 100}[request["sensor"]]))
    if not 0 < source_hz <= 500:
        raise ValueError("Invalid simulator source frequency")
    gates = {stream: RateGate(float(p.get("output_hz", p.get(stream + "_output_hz", source_hz)))) for stream in pubs}
    count = 0
    frame = "exp02_" + request["generation"]
    width, height = int(settings.get("camera_width", 640)), int(settings.get("camera_height", 360))
    if not (16 <= width <= 1920 and 16 <= height <= 1080):
        raise ValueError("Invalid simulator image dimensions")

    def tick():
        nonlocal count
        count += 1
        ns = time.time_ns()
        now = time.monotonic()
        for stream, (raw_pub, out_pub) in pubs.items():
            msg = types[stream]()
            fill_header(msg, ns, frame)
            if stream == "camera":
                msg.width, msg.height, msg.encoding, msg.step = width, height, "mono8", width
                # A moving teaching target. mono8 avoids excessive Python ROS
                # conversion overhead while retaining the actual 640x360 frames.
                row = bytearray(width)
                for x in range(width):
                    row[x] = (x + count * 3) % 256
                msg.data = bytes(row) * height
            elif stream == "lidar":
                points = []
                for distance in (0.2, 0.5, 0.9, 2.0, 5.0, 15.0, 35.0, 60.0, 100.0, 180.0):
                    for i in range(72):
                        a = i * math.tau / 72 + count * 0.001
                        points.append((distance * math.cos(a), distance * math.sin(a), 0.05 * math.sin(i), float(i % 255), distance))
                msg = make_cloud(points, ns, frame)
            elif stream == "imu":
                msg.orientation.w = 1.0
                msg.linear_acceleration.x = 0.1 * math.sin(count * .02)
                msg.linear_acceleration.z = 9.81
                msg.angular_velocity.z = 0.02 * math.cos(count * .02)
            else:
                msg.latitude, msg.longitude, msg.altitude = 31.2304 + 1e-7 * math.sin(count * .01), 121.4737, 12.0
                msg.status.status, msg.status.service = 0, 1
                msg.position_covariance_type = 2
                msg.position_covariance = [0.1, 0., 0., 0., 0.1, 0., 0., 0., 0.2]
            raw_pub.publish(msg)
            if gates[stream].accept(now):
                if stream == "lidar":
                    msg = make_cloud([point for point in points if p["min_range"] <= point[4] <= p["max_range"]], ns, frame)
                out_pub.publish(msg)
    timer = node.create_timer(1.0 / source_hz, tick)
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        node.destroy_timer(timer)
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


def image_png(path, image):
    width, height = image.width, image.height
    data = bytes(image.data)
    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff)
    channels, colour = (1, 0) if image.encoding == "mono8" else (3, 2)
    rows = b"".join(b"\x00" + data[y * image.step:y * image.step + width * channels] for y in range(height))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, colour, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


class Observer:
    def __init__(self, request):
        import rclpy
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import Image, PointCloud2, Imu, NavSatFix
        self.request = request
        self.node = rclpy.create_node("observer", namespace=request["namespace"])
        self.rows = {name: [] for name in STREAMS[request["sensor"]]}
        self.raw = {name: {} for name in self.rows}
        self.raw_times = {name: [] for name in self.rows}
        self.samples = {name: [] for name in self.rows}
        self.example = {}
        self.start = float("inf")
        self.end = float("inf")
        self.subs = []
        types = {"camera": Image, "lidar": PointCloud2, "imu": Imu, "gnss": NavSatFix}
        for stream in self.rows:
            self.subs.append(self.node.create_subscription(types[stream], "raw/" + stream, lambda msg, s=stream: self.receive(s, msg, True), qos_profile_sensor_data))
            self.subs.append(self.node.create_subscription(types[stream], "output/" + stream, lambda msg, s=stream: self.receive(s, msg, False), qos_profile_sensor_data))

    def receive(self, stream, msg, raw):
        now = time.monotonic()
        ns = stamp_ns(msg)
        if raw:
            # Retain warmup and drained raw identities: DDS may deliver the raw
            # and corresponding output on opposite sides of a window boundary.
            if self.start <= now <= self.end and ns not in self.raw[stream]:
                self.raw_times[stream].append(now)
            self.raw[stream][ns] = self.fingerprint(stream, msg)
            return
        if not self.start <= now <= self.end:
            return
        valid = msg.header.frame_id == "exp02_" + self.request["generation"]
        details = {}
        try:
            if stream == "camera":
                channels = {"mono8": 1, "rgb8": 3}.get(msg.encoding, 0)
                valid &= msg.width > 0 and msg.height > 0 and channels > 0 and msg.step == msg.width * channels and len(msg.data) == msg.step * msg.height
                details = {"width": msg.width, "height": msg.height, "encoding": msg.encoding}
            elif stream == "lidar":
                points = cloud_points(msg)
                valid &= bool(points) and all(math.isfinite(x) for point in points for x in point)
                details = {"points": points, "point_count": len(points)}
            elif stream == "imu":
                details = {"ax": msg.linear_acceleration.x, "ay": msg.linear_acceleration.y, "az": msg.linear_acceleration.z,
                           "gx": msg.angular_velocity.x, "gy": msg.angular_velocity.y, "gz": msg.angular_velocity.z}
                valid &= all(math.isfinite(x) for x in details.values())
                q = msg.orientation
                valid &= abs(q.x*q.x + q.y*q.y + q.z*q.z + q.w*q.w - 1) < 0.01
            else:
                details = {"latitude": msg.latitude, "longitude": msg.longitude, "altitude": msg.altitude, "status": msg.status.status}
                valid &= all(math.isfinite(x) for x in details.values()) and -90 <= msg.latitude <= 90 and -180 <= msg.longitude <= 180 and -1 <= msg.status.status <= 2
        except (ValueError, TypeError, struct.error):
            valid = False
        self.rows[stream].append({"at": now, "stamp_ns": ns, "valid": bool(valid), "fingerprint": self.fingerprint(stream, msg)})
        if valid:
            self.example[stream] = (msg, details)
            if stream in ("imu", "gnss") and (not self.samples[stream] or now - self.samples[stream][-1]["at"] >= .1):
                self.samples[stream].append({"at": now, "t": round(now - self.start, 4), **details})

    @staticmethod
    def fingerprint(stream, msg):
        if stream == "lidar":
            try:
                return cloud_points(msg)
            except ValueError:
                return []
        if stream == "camera":
            return hashlib.sha256(bytes(msg.data)).hexdigest()
        if stream == "imu":
            return tuple(getattr(v, key) for v in (msg.linear_acceleration, msg.angular_velocity) for key in ("x", "y", "z"))
        return msg.latitude, msg.longitude, msg.altitude, msg.status.status

    def summaries(self):
        result = {}
        for stream, rows in self.rows.items():
            times = [r["at"] for r in rows]
            unique = len({r["stamp_ns"] for r in rows})
            gaps = [b-a for a,b in zip(times,times[1:])]
            if times:
                gaps += [times[0]-self.start, self.end-times[-1]]
            source = self.raw_times[stream]
            matched = 0
            out_of_range = 0
            excluded = 0
            p = self.request["parameters"]
            for row in rows:
                raw = self.raw[stream].get(row["stamp_ns"])
                if stream == "lidar":
                    expected = [x for x in (raw or []) if p["min_range"] <= x[4] <= p["max_range"]]
                    matched += raw is not None and expected == row["fingerprint"]
                    excluded += len(raw or []) - len(expected)
                    out_of_range += sum(x[4] < p["min_range"] - 1e-5 or x[4] > p["max_range"] + 1e-5 for x in row["fingerprint"])
                else:
                    matched += raw is not None and raw == row["fingerprint"]
            hz = (len(times)-1)/(times[-1]-times[0]) if len(times)>1 and times[-1]>times[0] else 0
            summary = {"hz": round(hz, 3), "sample_count": len(rows), "unique_samples": unique,
                       "valid_ratio": sum(r["valid"] for r in rows)/len(rows) if rows else 0,
                       "source_match_ratio": matched/len(rows) if rows else 0,
                       "source_hz": round((len(source)-1)/(source[-1]-source[0]),3) if len(source)>1 else 0,
                       "source_sample_count": len(source), "max_gap_sec": round(max(gaps, default=0), 4),
                       "first_stamp_ns": rows[0]["stamp_ns"] if rows else None,
                       "last_stamp_ns": rows[-1]["stamp_ns"] if rows else None,
                       "curve": [{"t": i, "value": sum(i <= t-self.start < i+1 for t in times)} for i in range(max(1, math.floor(min(self.end, time.monotonic())-self.start)))]}
            summary.update(observed_hz=summary["hz"], valid_count=sum(r["valid"] for r in rows),
                           duplicate_count=len(rows)-unique, generation=self.request["generation"])
            if stream == "lidar":
                points = self.example.get(stream, (None, {"points": []}))[1]["points"]
                bins = (0., 1., 5., 20., 50., 100., 201.)
                summary.update(points=points[:2000], point_count=len(points), out_of_range_count=out_of_range, excluded_source_points=excluded,
                               min_distance=min((p[4] for p in points), default=None), max_distance=max((p[4] for p in points), default=None), excluded_count=excluded,
                               distance_histogram=[{"min": a, "max": b, "count": sum(a <= x[4] < b for x in points)} for a,b in zip(bins,bins[1:])])
            elif stream == "camera":
                summary.update(self.example.get(stream, (None, {}))[1])
            else:
                summary["samples"] = [{k:v for k,v in row.items() if k != "at"} for row in self.samples[stream]]
            result[stream] = summary
        return result


def checks_for(request, observation, readback):
    p = request["parameters"]
    acceptance = request.get("course", {}).get("acceptance", {})
    checks = []
    def add(name, passed, measured, expected, reason):
        check_sensor = next((s for s in ("camera", "lidar", "imu", "gnss") if name.startswith(s + "_")), None)
        checks.append({"id": name, "sensor": check_sensor, "passed": bool(passed), "measured": measured, "expected": expected, "reason": reason})
    add("readback", readback == p, readback, p, "运行实例参数独立读回与本次快照一致")
    for stream, obs in observation.items():
        expected = p.get("output_hz", p.get(stream + "_output_hz", obs["source_hz"]))
        tolerance = float(acceptance.get("frequency_tolerance", .1))
        add(stream+"_frequency", abs(obs["hz"]-expected) <= expected*tolerance, obs["hz"], expected, "单调到达时钟实测输出频率")
        add(stream+"_source_capacity", obs["source_hz"] >= expected*(1-tolerance), obs["source_hz"], expected, "源消息不足时不能重复旧样本补频率")
        minimum = int(acceptance.get("min_samples", 10))
        add(stream+"_samples", obs["unique_samples"] >= minimum and obs["unique_samples"] == obs["sample_count"], obs["unique_samples"], minimum, "至少规定数量的不同源样本，拒绝重复发布")
        add(stream+"_valid", obs["valid_ratio"] >= float(acceptance.get("min_valid_ratio", .95)), obs["valid_ratio"], acceptance.get("min_valid_ratio", .95), "消息结构和数值有效率")
        # DDS can deliver raw/output in either order; all correlations resolve after observation.
        add(stream+"_lineage", obs["source_match_ratio"] >= .99, obs["source_match_ratio"], .99, "输出与同一 generation 的原始样本匹配")
        max_gap = float(acceptance.get("max_gap_periods", 3))/expected
        add(stream+"_continuous", obs["max_gap_sec"] <= max_gap, obs["max_gap_sec"], max_gap, "观察窗口无超过允许周期的断流")
        if stream == "lidar":
            add("lidar_range", obs["out_of_range_count"] == 0 and obs["point_count"] > 0, obs["out_of_range_count"], 0, "依据驱动 distance 字段核验边界且输出非空")
            baseline = request.get("baseline") or DEFAULTS["lidar"]
            changed = p != baseline
            add("lidar_effect", not changed or obs["excluded_source_points"] > 0, obs["excluded_source_points"], ">0 for changed range", "变更范围必须在同一源窗口产生可区分的剔除效果")
    return checks


def read_parameters(observer, request, check):
    import rclpy
    from rcl_interfaces.srv import GetParameters
    from rcl_interfaces.msg import ParameterType
    client = observer.node.create_client(GetParameters, request["namespace"] + "/source/get_parameters")
    deadline = time.monotonic()+10
    while not client.wait_for_service(timeout_sec=.1):
        check()
        if time.monotonic() > deadline:
            raise RuntimeError("ROS parameter readback service unavailable")
    req = GetParameters.Request(names=list(request["parameters"])+["generation"])
    future = client.call_async(req)
    while not future.done():
        check()
        rclpy.spin_once(observer.node, timeout_sec=.05)
        if time.monotonic() > deadline:
            raise RuntimeError("ROS parameter readback timed out")
    values = {}
    for key,value in zip(req.names,future.result().values):
        field = {ParameterType.PARAMETER_INTEGER:"integer_value", ParameterType.PARAMETER_DOUBLE:"double_value", ParameterType.PARAMETER_STRING:"string_value"}.get(value.type)
        if field is None:
            raise RuntimeError("Invalid actual parameter type")
        values[key] = getattr(value,field)
    if values.pop("generation") != request["generation"]:
        raise RuntimeError("Readback belongs to another driver generation")
    observer.node.destroy_client(client)
    return values


def execute(request, result_path):
    directory = Path(request["output_dir"]).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    sensor = request["sensor"]
    p = validate_parameters(sensor, request["parameters"])
    if request["action"] not in ("baseline", "apply", "restore"):
        raise ValueError("Unsupported configuration action")
    baseline = validate_parameters(sensor, request.get("baseline") or DEFAULTS[sensor])
    if request["action"] == "restore" and p != baseline:
        raise ValueError("Restore must use the complete original baseline")
    result = {"operation_id": request["operation_id"], "mode": request["mode"], "sensor": sensor, "action": request["action"],
              "readback": {}, "observation": {}, "baseline": baseline, "restored": False, "artifacts": [],
              "source": "ros2_simulation" if request["mode"] == "simulation" else "ros2_hardware",
              "passed": False, "metrics": {}, "reason": "", "verification_complete": False, "recovery_required": False}
    if request["mode"] == "hardware":
        result.update(reason=hardware_capability(request.get("course", {}), sensor)["reason"], restored=True,
                      capability=hardware_capability(request.get("course", {}), sensor), error_code="HARDWARE_NOT_COMMISSIONED")
        write_json(result_path, {"ok": False, "result": result})
        return 2
    if request["mode"] != "simulation":
        raise ValueError("Unsupported mode")
    domain = configure_ros(request)
    request = dict(request)
    generation = uuid.uuid4().hex
    request.update(generation=generation, namespace="/teaching/exp02/s" + str(int(request.get("session_id", 0))) + "/o" + hashlib.sha256(str(request["operation_id"]).encode()).hexdigest()[:12] + "_" + generation[:8])
    result.update(generation=generation, namespace=request["namespace"], ros_domain_id=domain,
                  simulator_lifecycle="reconstructed_per_operation", parameters=p)
    process = None
    observer = None
    cancelled = False
    log = None
    exit_code = 0
    def signal_cancel(signum, frame):
        nonlocal cancelled
        cancelled = True
    old_handlers = {s: signal.signal(s, signal_cancel) for s in (signal.SIGTERM, signal.SIGINT)}
    def check():
        paths = [directory / "cancel"]
        if request.get("cancel_path"):
            paths.append(Path(request["cancel_path"]))
        if cancelled or any(path.exists() for path in paths):
            raise Cancelled("任务已取消；隔离仿真实例已停止")
        if process is not None and process.poll() is not None:
            raise RuntimeError("ROS publisher exited unexpectedly")
    def stage(name):
        write_json(directory / "stage.json", {"stage":name, "operation_id":request["operation_id"], "generation":generation, "updated_at":time.time()})
    try:
        import rclpy
        rclpy.init()
        observer = Observer(request)
        runtime_request = directory / "ros_request.json"
        write_json(runtime_request, request)
        log = (directory / "ros_source.log").open("wb")
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--publisher", str(runtime_request)], stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        # Process start-time identity prevents a restarted worker killing a reused PID.
        process_stat = Path(f"/proc/{process.pid}/stat").read_text().rsplit(")", 1)[1].split()
        write_json(directory / "source_process.json", {"pid": process.pid, "identity": process_stat[19],
                                                      "generation": generation, "namespace": request["namespace"]})
        stage("reading_parameters")
        readback = read_parameters(observer, request, check)
        result["readback"] = readback
        if request["action"] == "baseline":
            result["baseline"] = dict(readback)
        acceptance = request.get("course", {}).get("acceptance", {})
        warmup = float(acceptance.get("warmup_sec", 2))
        duration = float(acceptance.get("observation_sec", 10))
        maximum = float(acceptance.get("max_observation_sec", 30))
        if not (0 <= warmup <= 10 and 0 < duration <= maximum <= 60):
            raise ValueError("Invalid observation window")
        stage("warming_up")
        until = time.monotonic()+warmup
        while time.monotonic()<until:
            check()
            rclpy.spin_once(observer.node, timeout_sec=.02)
        observer.start = time.monotonic()
        observer.end = observer.start + maximum
        stage("observing")
        while time.monotonic()<observer.end:
            check()
            rclpy.spin_once(observer.node, timeout_sec=.02)
            if time.monotonic()-observer.start >= duration and all(len(rows)>=int(acceptance.get("min_samples",10)) for rows in observer.rows.values()):
                break
        observer.end = time.monotonic()
        # Drain already queued raw matches without extending the observation window.
        for _ in range(20):
            rclpy.spin_once(observer.node, timeout_sec=.001)
        observation = observer.summaries()
        result.update(observation=observation, observation_sec=round(observer.end-observer.start,3))
        checks = checks_for(request, observation, readback)
        result.update(checks=checks, passed=all(x["passed"] for x in checks), verification_complete=all(o["sample_count"]>0 for o in observation.values()))
        result["reason"] = "所有配置与输出检查通过" if result["passed"] else "；".join(x["reason"] for x in checks if not x["passed"])
        result["metrics"] = {s+"_hz":v["hz"] for s,v in observation.items()}
        if "camera" in observer.example:
            path = directory / "camera_preview.png"
            image_png(path, observer.example["camera"][0])
            result["artifacts"].append({"id":"camera_preview", "path":path.name, "kind":"image", "label":"本次 ROS 实测代表帧"})
        write_json(directory / "observations.json", observation)
        result["artifacts"].append({"id":"observations", "path":"observations.json", "kind":"json", "label":"观测曲线与代表数据"})
        # Source stamps and exact callback arrival times are evidence, not just summary numbers.
        write_json(directory / "sample_evidence.json", {stream:[{k:v for k,v in row.items() if k!="fingerprint"} for row in rows] for stream,rows in observer.rows.items()})
        result["artifacts"].append({"id":"sample_evidence", "path":"sample_evidence.json", "kind":"json", "label":"逐样本身份与到达时间证据"})
        result["restored"] = request["action"] == "restore" and result["passed"]
        stage("completed")
    except BaseException as error:
        exit_code = 2
        result.update(reason=str(error), error_code="CANCELLED" if isinstance(error, Cancelled) else "RUNTIME_ERROR", verification_complete=False, passed=False)
        stage("cancelled" if isinstance(error, Cancelled) else "failed")
    finally:
        stopped = True
        if process is not None:
            try:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGINT)
                    process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
            stopped = process.poll() is not None
        result["simulator_stopped"] = stopped
        if exit_code:
            result["restored"] = stopped  # No real hardware was touched; isolated process is gone.
        result["recovery_required"] = not stopped
        if observer:
            observer.node.destroy_node()
        try:
            import rclpy
            if rclpy.ok():
                rclpy.shutdown()
        except ImportError:
            pass
        if log:
            log.close()
        for s,h in old_handlers.items():
            signal.signal(s,h)
        result["runtime_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        write_json(result_path, {"ok": exit_code == 0, "result": result})
    return exit_code


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--request")
    parser.add_argument("--result")
    parser.add_argument("--publisher")
    args = parser.parse_args()
    if args.publisher:
        publisher(json.loads(Path(args.publisher).read_text()))
        return 0
    if not args.request or not args.result:
        parser.error("--request and --result are required")
    try:
        return execute(json.loads(Path(args.request).read_text()), Path(args.result))
    except Exception as error:
        write_json(args.result, {"ok": False, "result": {"reason": str(error), "verification_complete": False, "passed":False, "restored":True, "error_code":"INVALID_REQUEST"}})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
