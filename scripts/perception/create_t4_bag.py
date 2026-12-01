"""Pack genuine T4 point arrays into ROS Bags for import-format verification."""

import argparse, json, pathlib, sys
import numpy as np
import rosbag2_py
from rclpy.serialization import serialize_message
from sensor_msgs.msg import PointCloud2, PointField
from std_msgs.msg import Header
from builtin_interfaces.msg import Time

p = argparse.ArgumentParser()
p.add_argument("--source", type=pathlib.Path, required=True)
p.add_argument("--output", type=pathlib.Path, required=True)
p.add_argument("--storage", choices=["sqlite3", "mcap"], default="sqlite3")
a = p.parse_args()
calibrations = json.loads((a.source / "annotation/calibrated_sensor.json").read_text())
data = json.loads((a.source / "annotation/sample_data.json").read_text())
cs = {c["token"]: c for c in calibrations}
frames = [
    d
    for d in data
    if d["fileformat"] == "pcd.bin" and (a.source / d["filename"]).is_file()
][:12]
writer = rosbag2_py.SequentialWriter()
writer.open(
    rosbag2_py.StorageOptions(uri=str(a.output.resolve()), storage_id=a.storage),
    rosbag2_py.ConverterOptions("cdr", "cdr"),
)
writer.create_topic(
    rosbag2_py.TopicMetadata(
        name="/course/points",
        type="sensor_msgs/msg/PointCloud2",
        serialization_format="cdr",
    )
)
for d in frames:
    c = cs[d["calibrated_sensor_token"]]
    if c["translation"] != [0.0, 0.0, 0.0] or c["rotation"] != [1.0, 0.0, 0.0, 0.0]:
        raise ValueError("This sample needs actual transform conversion before packing")
    pts = np.ascontiguousarray(
        np.fromfile(a.source / d["filename"], dtype="<f4").reshape(-1, 5)[:, :4]
    )
    stamp = int(d["timestamp"]) * 1000
    msg = PointCloud2(
        header=Header(
            frame_id="base_link", stamp=Time(sec=stamp // 10**9, nanosec=stamp % 10**9)
        ),
        height=1,
        width=len(pts),
        fields=[
            PointField(name=n, offset=i * 4, datatype=7, count=1)
            for i, n in enumerate(("x", "y", "z", "intensity"))
        ],
        point_step=16,
        row_step=16 * len(pts),
        is_bigendian=False,
        is_dense=False,
        data=pts.tobytes(),
    )
    writer.write("/course/points", serialize_message(msg), stamp)
del writer
print("packed", len(frames), "genuine frames", a.storage)
