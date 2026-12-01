"""Preserve full XYZI despite native Autoware nodes exposing XYZ/uint8 intensity.

Geometric filters map exact XYZ multisets to source rows. Voxel outputs map to
source voxel centroids and use the arithmetic mean of original intensities.
Display-only cluster layers explicitly replace intensity with the cluster ID.
"""

from collections import defaultdict, deque
import numpy as np
from scipy.spatial import cKDTree


def restore_intensity(source, output, voxel_size=None):
    result = np.asarray(output, dtype="<f4").copy()
    if not len(result):
        return result
    if voxel_size is None:
        rows = defaultdict(deque)
        for point in np.asarray(source, dtype="<f4"):
            rows[point[:3].tobytes()].append(point[3])
        for point in result:
            values = rows.get(point[:3].tobytes())
            if not values:
                raise ValueError("POINT_LINEAGE_MISMATCH: 输出点无法关联原始点")
            point[3] = values.popleft()
        return result
    # PCL VoxelGrid uses floor(x * inverse_leaf_size), in float32 arithmetic.
    cells = np.floor(source[:, :3] * np.float32(1.0 / voxel_size)).astype(np.int64)
    _, inverse, counts = np.unique(
        cells, axis=0, return_inverse=True, return_counts=True
    )
    means = np.column_stack(
        [np.bincount(inverse, weights=source[:, i]) / counts for i in range(4)]
    )
    distances, indices = cKDTree(means[:, :3]).query(result[:, :3])
    if (
        len(result) != len(means)
        or len(np.unique(indices)) != len(result)
        or np.any(distances > 1e-3)
    ):
        raise ValueError("VOXEL_LINEAGE_MISMATCH: 体素输出与输入分组无法对应")
    result[:, 3] = means[indices, 3]
    return result
