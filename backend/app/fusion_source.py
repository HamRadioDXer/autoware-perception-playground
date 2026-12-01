"""Frame source contract. ROS2 support is an explicit integration boundary.

Live adapters must produce synchronized image/cloud/calibration/current-pose
packets, respect cancellation, and report gaps. They must not provide labels.
Only the validated offline source is enabled in this release.
"""
from dataclasses import dataclass
from typing import Iterator, Protocol
import numpy as np


@dataclass(frozen=True)
class SensorFrame:
    metadata: dict
    points: np.ndarray


class FrameSource(Protocol):
    def __iter__(self) -> Iterator[SensorFrame]: ...
    def close(self) -> None: ...


class KittiFrameSource:
    def __init__(self, frames, control):
        self.frames, self.control = frames, control

    def __iter__(self):
        last = None
        for frame in self.frames:
            self.control.check()
            if last is not None and frame["timestamp_ns"] <= last:
                raise ValueError("连续运行不允许乱序或重复时间戳")
            if any(key in frame for key in ("truth", "labels", "future")):
                raise ValueError("真值不得进入推理输入")
            last = frame["timestamp_ns"]
            points = np.fromfile(frame["path"], dtype="<f4").reshape(-1, 4)
            if not len(points) or not np.isfinite(points).all(): raise ValueError("空点云或非有限坐标")
            yield SensorFrame(frame, points)

    def close(self): pass


def create_source(kind, frames, control):
    if kind == "kitti_offline": return KittiFrameSource(frames, control)
    if kind == "ros2": raise ValueError("ROS2 在线适配器已预留，本版未启用；需要同步、坐标与现场采集验收")
    raise ValueError("未知数据源")
