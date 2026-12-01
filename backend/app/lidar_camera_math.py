"""EXP05 numerical contracts. No ROS, GUI, filesystem or database dependencies."""
from __future__ import annotations
import math
import numpy as np


def array(value, shape):
    a = np.asarray(value, dtype=np.float64)
    if a.shape != shape or not np.isfinite(a).all():
        raise ValueError(f'Expected finite array of shape {shape}')
    return a


def rigid(value):
    t = array(value, (4, 4))
    if not np.allclose(t[3], [0, 0, 0, 1], atol=1e-9) or not np.allclose(t[:3, :3].T @ t[:3, :3], np.eye(3), atol=1e-6) or abs(np.linalg.det(t[:3, :3])-1) > 1e-6:
        raise ValueError('Invalid rigid transform')
    return t


def solve(lidar, camera):
    a, b = array(lidar, (4, 3)), array(camera, (4, 3))
    if np.linalg.matrix_rank(a-a.mean(0), tol=1e-6) < 2 or np.linalg.matrix_rank(b-b.mean(0), tol=1e-6) < 2:
        raise ValueError('Degenerate calibration centers')
    u, _, vt = np.linalg.svd((a-a.mean(0)).T @ (b-b.mean(0)))
    correction = np.eye(3)
    correction[2, 2] = np.linalg.det(vt.T @ u.T)
    t = np.eye(4)
    t[:3, :3] = vt.T @ correction @ u.T
    t[:3, 3] = b.mean(0) - t[:3, :3] @ a.mean(0)
    return rigid(t)


def residuals(transform, lidar, camera):
    t = rigid(transform).copy()
    a, b = array(lidar, (4, 3)), array(camera, (4, 3))
    diff = (a @ t[:3, :3].T + t[:3, 3] - b) * 1000
    norms = np.linalg.norm(diff, axis=1)
    return {'rms_mm': float(np.sqrt(np.mean(norms**2))), 'max_mm': float(norms.max()),
            'per_center': [{'id': i, 'xyz_mm': d.tolist(), 'error_mm': float(n)} for i, (d, n) in enumerate(zip(diff, norms))]}


def geometry(centers, board):
    a = array(centers, (4, 3))
    w, h = board['delta_width_circles'], board['delta_height_circles']
    expected = sorted([w, w, h, h, math.hypot(w, h), math.hypot(w, h)])
    measured = sorted(float(np.linalg.norm(a[i]-a[j])) for i in range(4) for j in range(i+1, 4))
    errors = (np.asarray(measured)-expected)*1000
    return {'rms_mm': float(np.sqrt(np.mean(errors**2))), 'max_mm': float(np.abs(errors).max()), 'distance_errors_mm': errors.tolist()}


def pose_difference(a, b):
    n, m = array(a['board_normal'], (3,)), array(b['board_normal'], (3,))
    if np.linalg.norm(n) < .9 or np.linalg.norm(m) < .9:
        raise ValueError('Invalid board normal')
    return {'translation_m': float(np.linalg.norm(array(a['board_translation_m'], (3,))-array(b['board_translation_m'], (3,)))),
            'angle_deg': math.degrees(math.acos(float(np.clip(np.dot(n,m)/np.linalg.norm(n)/np.linalg.norm(m), -1, 1))))}


def valid_detection(d, course):
    if len(set(d.get('marker_ids', [])) & set(course['marker_ids'])) < course['min_markers'] or d.get('center_ids') != [0,1,2,3] or d.get('correspondence') != 'fixed_mount_clockwise_v1':
        raise ValueError('Incomplete or ambiguous target detection')
    if d.get('image_size') != course['resolution']:
        raise ValueError('Image resolution differs from the frozen course')
    array(d['lidar_centers_m'], (4, 3))
    c = array(d['camera_centers_m'], (4, 3))
    if (c[:,2] <= 0).any():
        raise ValueError('Target is behind the camera')
    pose_difference(d, d)


def tier(value, limits):
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        return 0.0
    return 1.0 if value <= limits['excellent'] else .8 if value <= limits['pass'] else 0.0


def autoware_extrinsic(transform, parent_frame, child_frame):
    """Individual-parameter YAML: Camera-FLU child pose in the LiDAR parent."""
    t=rigid(transform)
    optical_from_flu=np.eye(4)
    optical_from_flu[:3,:3]=[[0,-1,0],[0,0,-1],[1,0,0]]
    pose=np.linalg.inv(t)@optical_from_flu
    rotation=pose[:3,:3]
    horizontal=math.hypot(rotation[0,0],rotation[1,0])
    pitch=math.atan2(-rotation[2,0],horizontal)
    if horizontal>1e-9:
        roll=math.atan2(rotation[2,1],rotation[2,2])
        yaw=math.atan2(rotation[1,0],rotation[0,0])
    else:
        roll=math.atan2(-rotation[1,2],rotation[1,1]);yaw=0.
    values={**dict(zip(('x','y','z'),map(float,pose[:3,3]))),'roll':roll,'pitch':pitch,'yaw':yaw}
    return {parent_frame:{child_frame:values}}
