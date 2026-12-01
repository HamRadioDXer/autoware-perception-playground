"""Read-only chart statistics from the same solver report used by the Qt UI."""
from __future__ import annotations

import math
import numpy as np

from ..errors import ConflictError


def pairs(values: list) -> np.ndarray:
    try:
        data = np.asarray(values, dtype=float)
        if data.size == 0:
            return np.empty((0, 2), dtype=float)
        if data.ndim != 2 or data.shape[1] != 2 or not np.isfinite(data).all():
            raise ValueError()
        return data
    except (TypeError, ValueError, OverflowError) as exc:
        raise ConflictError('REPORT_DATA_INVALID', '报告中的角点或误差数据无效，无法生成图表') from exc


def sample_points(data: np.ndarray, limit: int = 3000) -> list:
    """Cover the entire sequence and retain its largest residual for display."""
    if len(data) <= limit:
        return data.tolist()
    indices = set(np.linspace(0, len(data) - 1, limit - 1, dtype=int).tolist())
    indices.add(int(np.argmax(np.linalg.norm(data, axis=1))))
    return data[sorted(indices)].tolist()


def summary(values: np.ndarray) -> dict:
    return {
        'count': len(values),
        'rms': float(np.sqrt(np.mean(values ** 2))) if len(values) else None,
        'median': float(np.median(values)) if len(values) else None,
        'p95': float(np.percentile(values, 95)) if len(values) else None,
        'maximum': float(np.max(values)) if len(values) else None,
    }


def histogram(values: np.ndarray, edges: np.ndarray | None = None) -> dict:
    if not len(values) and edges is None:
        return {'edges': [], 'counts': [], 'sample_count': 0}
    if edges is None:
        low, high = float(values.min()), float(values.max())
        # Equal-angle observations still have a visible, nonzero bin width.
        if high == low:
            low, high = low - 0.5, high + 0.5
        edges = np.linspace(low, high, 31)
        # Match Qt PlotCanvas::setHistogramData, including its upper-edge guard.
        indices = np.clip(((values - low) / (high - low + 1e-9) * 30).astype(int), 0, 29)
        counts = np.bincount(indices, minlength=30)
    else:
        counts, edges = np.histogram(values, bins=edges)
    return {'edges': edges.tolist(), 'counts': counts.tolist(), 'sample_count': len(values)}


def angle_plot(camera: dict, key: str, title: str) -> dict:
    empty = {'points': [], 'histogram': histogram(np.array([])), 'summary': summary(np.array([]))}
    if not camera.get(key):
        return {**empty, 'available': False, 'reason': f'本次求解器报告未包含{title}观测数据。'}
    try:
        data = pairs(camera[key])
        lower, upper = (0, 180) if key == 'polar_error' else (-180, 180)
        if (data[:, 0] < lower).any() or (data[:, 0] > upper).any() or (data[:, 1] < 0).any():
            raise ValueError()
    except (ConflictError, ValueError):
        return {**empty, 'available': False, 'reason': f'本次报告的{title}数据无效，无法生成图表。'}
    # Qt sorts the error curve by angle; the histogram uses all observations.
    data = data[np.argsort(data[:, 0], kind='stable')]
    if len(data) > 3000:
        indices = set(np.linspace(0, len(data) - 1, 2999, dtype=int).tolist())
        indices.add(int(np.argmax(data[:, 1])))
        points = data[sorted(indices)].tolist()
    else:
        points = data.tolist()
    return {'available': True, 'reason': None, 'points': points,
            'histogram': histogram(data[:, 0]), 'summary': summary(data[:, 1])}


def chart_statistics(camera: dict, validation: dict) -> dict:
    residuals = pairs(camera['reprojection']['errors'])
    indices = camera['reprojection']['view_index']
    if len(indices) != len(residuals) or any(
        not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(camera['poses'])
        for index in indices
    ):
        raise ConflictError('FRAME_MAPPING_INVALID', '报告中的角点与视角索引无法一一关联')
    training = np.linalg.norm(residuals, axis=1)
    successful = [frame for frame in validation['frames'] if frame.get('success')]
    # Older reports without per-corner validation residuals must not invent a distribution from RMS.
    available = bool(successful) and all(
        frame.get('residuals') and len(frame['residuals']) == frame.get('corner_count') for frame in successful
    )
    heldout = np.linalg.norm(pairs([r for frame in successful for r in frame['residuals']]), axis=1) if available else np.array([])
    upper = max(0.5, float(training.max()) if len(training) else 0, float(heldout.max()) if len(heldout) else 0)
    edges = np.linspace(0, math.ceil(upper * 2) / 2, 31)
    return {
        'residuals': sample_points(residuals),
        'distributions': {
            'training': histogram(training, edges), 'validation': histogram(heldout, edges),
            'training_summary': summary(training), 'validation_summary': summary(heldout),
            'validation_available': available,
            'validation_reason': None if available else '本次报告缺少独立验证逐角点残差，无法绘制其分布。',
        },
        'polar': angle_plot(camera, 'polar_error', '极角'),
        'azimuthal': angle_plot(camera, 'azimuthal_error', '方位角'),
    }
