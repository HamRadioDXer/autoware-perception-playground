#!/usr/bin/env python3
"""Publish a bounded display sample of one administrator-configured PointCloud2 topic.

The browser never talks to DDS directly.  This process writes one complete binary
frame followed by an atomic status record; the authenticated API relays those
files.  The display sample is deliberately separate from EXP01 scoring evidence.
"""
from __future__ import annotations

import argparse
from collections import deque
import json
import math
import os
from pathlib import Path
import struct
import time

import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import PointCloud2, PointField


MAGIC = b"ATPL"
HEADER = struct.Struct("<4sQI")
FLOAT_TYPES = {PointField.FLOAT32: "f4", PointField.FLOAT64: "f8"}
NUMERIC_TYPES = {
    PointField.INT8: "i1", PointField.UINT8: "u1",
    PointField.INT16: "i2", PointField.UINT16: "u2",
    PointField.INT32: "i4", PointField.UINT32: "u4",
    **FLOAT_TYPES,
}


def atomic_write(path: Path, data: bytes) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("wb") as stream:
        stream.write(data)
        stream.flush()
    temporary.replace(path)


def process_identity() -> dict[str, object]:
    return {
        "pid": os.getpid(),
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "start_ticks": Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19],
    }


def decode_cloud(message: PointCloud2, max_points: int) -> tuple[np.ndarray, int, list[str]]:
    if message.point_step <= 0 or message.width <= 0 or message.height <= 0:
        raise ValueError("点云尺寸无效")
    fields = {field.name: field for field in message.fields if field.count == 1}
    if not all(name in fields for name in ("x", "y", "z")):
        raise ValueError("PointCloud2 缺少 x/y/z 字段")
    endian = ">" if message.is_bigendian else "<"
    names, formats, offsets = [], [], []
    for name in ("x", "y", "z", "intensity"):
        field = fields.get(name)
        if field is None:
            continue
        scalar = NUMERIC_TYPES.get(field.datatype)
        if scalar is None or field.offset < 0 or field.offset + np.dtype(scalar).itemsize > message.point_step:
            raise ValueError(f"字段 {name} 的类型或偏移不受支持")
        names.append(name); formats.append(endian + scalar); offsets.append(field.offset)
    dtype = np.dtype({"names": names, "formats": formats, "offsets": offsets, "itemsize": message.point_step})
    expected = message.row_step * message.height
    if expected <= 0 or len(message.data) < expected:
        raise ValueError("PointCloud2 数据长度不足")
    rows = np.ndarray(
        shape=(message.height, message.width), dtype=dtype, buffer=message.data,
        strides=(message.row_step, message.point_step),
    ).reshape(-1)
    total = int(rows.size)
    xyz = np.column_stack((rows["x"], rows["y"], rows["z"])).astype(np.float32, copy=False)
    valid = np.isfinite(xyz).all(axis=1)
    xyz = xyz[valid]
    if "intensity" in names:
        intensity = np.asarray(rows["intensity"][valid], dtype=np.float32)
        intensity[~np.isfinite(intensity)] = 0
    else:
        intensity = np.zeros(len(xyz), dtype=np.float32)
    if len(xyz) > max_points:
        # Evenly spaced, deterministic selection preserves the full scan order
        # and avoids a random-looking shimmer between otherwise static frames.
        selected = np.linspace(0, len(xyz) - 1, max_points, dtype=np.int64)
        xyz, intensity = xyz[selected], intensity[selected]
    display = np.empty((len(xyz), 4), dtype="<f4")
    display[:, :3] = xyz
    display[:, 3] = intensity
    return display, total, names


class PreviewBridge(Node):
    def __init__(self, topic: str, output: Path, max_points: int, max_hz: float) -> None:
        super().__init__("teaching_lidar_preview")
        self.topic, self.output = topic, output
        self.max_points, self.period_ns = max_points, int(1e9 / max_hz)
        # A sensor advertised as 10 Hz does not arrive at exactly 100.000 ms.
        # Requiring the full nominal period would drop a frame arriving a few
        # microseconds early and then wait another complete scan, producing a
        # visibly uneven 5-7 Hz stream.  A small scheduling tolerance preserves
        # a nominal-rate source while the bounded single-frame output still
        # prevents backlog and unbounded browser traffic.
        self.minimum_interval_ns = int(self.period_ns * 0.85)
        self.identity = process_identity()
        self.sequence = 0
        self.received = 0
        self.last_received_ns = 0
        self.last_published_ns = 0
        self.last_error: str | None = None
        self.last_metadata: dict[str, object] = {}
        self.arrivals: deque[int] = deque(maxlen=60)
        output.mkdir(parents=True, exist_ok=True)
        (output / "frame.bin").unlink(missing_ok=True)
        self.subscription = self.create_subscription(PointCloud2, topic, self.receive, qos_profile_sensor_data)
        self.timer = self.create_timer(0.5, self.publish_status)
        self.publish_status()

    def receive(self, message: PointCloud2) -> None:
        now = time.monotonic_ns()
        self.received += 1
        self.last_received_ns = now
        self.arrivals.append(now)
        if now - self.last_published_ns < self.minimum_interval_ns:
            return
        try:
            points, source_count, fields = decode_cloud(message, self.max_points)
            if not len(points):
                raise ValueError("本帧没有有限坐标点")
            sequence = self.sequence + 1
            packet = HEADER.pack(MAGIC, sequence, len(points)) + points.tobytes(order="C")
            atomic_write(self.output / "frame.bin", packet)
            self.sequence = sequence
            self.last_published_ns = now
            self.last_error = None
            self.last_metadata = {
                "sequence": sequence,
                "source_points": source_count,
                "display_points": len(points),
                "frame_id": message.header.frame_id,
                "stamp_ns": int(message.header.stamp.sec) * 1_000_000_000 + int(message.header.stamp.nanosec),
                "fields": fields,
            }
        except (ValueError, TypeError, BufferError) as error:
            self.last_error = str(error)
        self.publish_status()

    def publish_status(self) -> None:
        now = time.monotonic_ns()
        age_ms = (now - self.last_received_ns) / 1e6 if self.last_received_ns else None
        publishers = len(self.get_publishers_info_by_topic(self.topic))
        if self.last_error:
            state, message = "invalid", self.last_error
        elif age_ms is not None and age_ms <= 2000 and self.sequence:
            state, message = "live", "ROS2 点云持续到达"
        elif publishers:
            state, message = "stalled", "话题存在，但超过 2 秒没有有效点云"
        else:
            state, message = "waiting_topic", "等待学生启动 RoboSense launch"
        hz = 0.0
        if len(self.arrivals) > 1:
            duration = (self.arrivals[-1] - self.arrivals[0]) / 1e9
            hz = (len(self.arrivals) - 1) / duration if duration > 0 else 0.0
        status = {
            **self.identity,
            "schema": 1,
            "state": state,
            "message": message,
            "topic": self.topic,
            "msg_type": "sensor_msgs/msg/PointCloud2",
            "publisher_count": publishers,
            "received": self.received,
            "observed_hz": round(hz, 3) if math.isfinite(hz) else 0.0,
            "frame_age_ms": round(age_ms, 3) if age_ms is not None else None,
            "updated_monotonic_ns": now,
            "max_display_points": self.max_points,
            **self.last_metadata,
        }
        atomic_write(self.output / "status.json", json.dumps(status, ensure_ascii=False).encode())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--topic", default="/rslidar_points")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-points", type=int, default=12000)
    parser.add_argument("--max-hz", type=float, default=8.0)
    args = parser.parse_args()
    if not args.topic.startswith("/") or not 1000 <= args.max_points <= 100000 or not 1 <= args.max_hz <= 20:
        parser.error("invalid controlled preview configuration")
    rclpy.init()
    node = PreviewBridge(args.topic, args.output, args.max_points, args.max_hz)
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node(); rclpy.shutdown()


if __name__ == "__main__":
    main()
