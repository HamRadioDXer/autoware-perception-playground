"""KITTI rectified camera / lidar / IMU / world geometry. Units: metres, radians.

Only current OXTS pose enters inference. Labels are read by the evaluator, never
by the detector, tracker, or predictor. KITTI's bottom-centre boxes are converted
to geometric centres here, once.
"""
import math
import numpy as np


def transform(points, matrix):
    p = np.asarray(points, dtype=float)
    m = np.asarray(matrix, dtype=float)
    return p @ m[:3, :3].T + m[:3, 3]


def calibration(text):
    rows = {}
    for line in text.splitlines():
        key, *values = line.replace(":", " ").split()
        rows[key] = np.asarray(values, dtype=float)
    rect = np.eye(4)
    rect[:3, :3] = rows["R_rect"].reshape(3, 3)
    camera = np.eye(4)
    camera[:3] = rows["Tr_velo_cam"].reshape(3, 4)
    imu = np.eye(4)
    imu[:3] = rows["Tr_imu_velo"].reshape(3, 4)
    return {"projection": rows["P2"].reshape(3, 4).tolist(),
            "camera_from_lidar": (rect @ camera).tolist(),
            "lidar_from_imu": imu.tolist()}


def oxts_poses(text):
    rows = np.asarray([[float(v) for v in line.split()] for line in text.splitlines() if line.strip()])
    scale = math.cos(math.radians(rows[0, 0]))
    poses = []
    for lat, lon, alt, roll, pitch, yaw in rows[:, :6]:
        cr, sr, cp, sp, cy, sy = math.cos(roll), math.sin(roll), math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw)
        rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
        ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
        rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
        pose = np.eye(4)
        pose[:3, :3] = rz @ ry @ rx
        pose[:3, 3] = [scale * lon * math.pi * 6378137 / 180,
                         scale * 6378137 * math.log(math.tan((90 + lat) * math.pi / 360)), alt]
        poses.append(pose)
    origin = np.linalg.inv(poses[0])
    return [(origin @ p).tolist() for p in poses]


def box_transform(box, matrix):
    m = np.asarray(matrix)
    heading = m[:3, :3] @ np.array([math.cos(box["yaw"]), math.sin(box["yaw"]), 0])
    return {**box, "center": transform([box["center"]], m)[0].tolist(),
            "yaw": math.atan2(heading[1], heading[0])}


def corners(box):
    x, y, z = np.asarray(box["size"]) / 2
    p = np.array([[sx*x, sy*y, sz*z] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])
    c, s = math.cos(box["yaw"]), math.sin(box["yaw"])
    return p @ np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]]).T + box["center"]


def project_box(box, calib, width, height):
    camera = transform(corners(box), calib["camera_from_lidar"])
    # Clip crossing edges at the camera near plane, not at a negative depth.
    clipped = [p for p in camera if p[2] >= .1]
    for i in range(8):
        for bit in (1, 2, 4):
            j = i ^ bit
            if j > i and (camera[i, 2] >= .1) != (camera[j, 2] >= .1):
                a, b = camera[i], camera[j]
                clipped.append(a + ((.1-a[2])/(b[2]-a[2]))*(b-a))
    if not clipped:
        return None
    p = np.asarray(clipped)
    uvw = np.c_[p, np.ones(len(p))] @ np.asarray(calib["projection"]).T
    uv = uvw[:, :2] / uvw[:, 2:3]
    lo, hi = uv.min(axis=0), uv.max(axis=0)
    if hi[0] <= 0 or hi[1] <= 0 or lo[0] >= width or lo[1] >= height:
        return None
    return [float(max(0, lo[0])), float(max(0, lo[1])), float(min(width, hi[0])), float(min(height, hi[1]))]


def parse_labels(text, calib):
    by_frame = {}
    lidar_from_cam = np.linalg.inv(np.asarray(calib["camera_from_lidar"]))
    names = {"Car": "CAR", "Pedestrian": "PEDESTRIAN"}
    for line in text.splitlines():
        a = line.split()
        if len(a) < 17:
            continue
        frame, tid, kind = int(a[0]), a[1], a[2]
        bbox = list(map(float, a[6:10]))
        item = {"track_id": tid, "source_class": kind, "label": names.get(kind, "IGNORE"),
                "bbox": bbox, "truncated": float(a[3]), "occluded": int(a[4])}
        if kind != "DontCare" and min(map(float, a[10:13])) > 0:
            h, w, l = map(float, a[10:13])
            x, y, z, ry = map(float, a[13:17])
            center = transform([[x, y-h/2, z]], lidar_from_cam)[0]
            heading = lidar_from_cam[:3, :3] @ np.array([math.cos(ry), 0, -math.sin(ry)])
            item.update(center=center.tolist(), size=[l, w, h], yaw=math.atan2(heading[1], heading[0]))
        by_frame.setdefault(str(frame), []).append(item)
    return by_frame
