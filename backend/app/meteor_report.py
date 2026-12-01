"""Self-contained native camera/BEV/OCC evidence frozen into submissions."""
import base64
import copy
import io
import json
import math
from pathlib import Path
from PIL import Image
from .meteor_course import CAMERAS, checked_child

CAMERA_LABELS = dict(zip(CAMERAS, ('左前相机', '前视广角相机', '右前相机', '左后相机', '后视广角相机', '右后相机')))


def number(value, unit='', digits=1):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return '暂无记录'
    return f'{value:.{digits}f}{unit}'


def traffic_display(value):
    probabilities = value.get('probabilities') if isinstance(value, dict) else None
    if (not isinstance(value, dict) or value.get('available') is not True or not isinstance(probabilities, list)
            or len(probabilities) != 4 or any(isinstance(p, bool) or not isinstance(p, (float, int)) or not math.isfinite(p) or not 0 <= p <= 1 for p in probabilities)
            or abs(sum(probabilities) - 1) > .01):
        return '暂无结果'
    index = max(range(4), key=probabilities.__getitem__)
    return ('无相关信号', '绿灯', '黄灯', '红灯')[index] + ' · 置信度 ' + number(100 * probabilities[index], '%')


def report_context(value):
    """Translate frozen numbers into readable labels without changing evidence."""
    value = copy.deepcopy(value)
    def present(item, frame=False):
        thresholds = item.get('parameters', {})
        item['threshold_text'] = '；'.join(label + ' ' + number(thresholds.get(key), digits=2) for key, label in
            (('det2d', '二维检测'), ('vehicle', '车辆三维检测'), ('vru', '行人与骑行者三维检测')))
        item['threshold_compact'] = ' / '.join(number(thresholds.get(key), digits=2) for key in ('det2d', 'vehicle', 'vru'))
        item['mask_label'] = CAMERA_LABELS.get(item.get('masked_camera'), '无遮挡')
        item['mode_label'] = {'baseline': '默认推理', 'threshold': '阈值调整', 'occlusion': '实际遮挡'}.get(item.get('mode'), '暂无记录')
        metrics = item.get('metrics', {})
        if frame:
            item['traffic_display'] = traffic_display(item.get('traffic_light'))
            item['metric_rows'] = [('实际模型推理时延', '复用已保存输出' if metrics.get('raw_reused') is True else number(metrics.get('inference_ms'), ' 毫秒')),
                                   ('结果绘制时延', number(metrics.get('render_ms'), ' 毫秒'))]
        else:
            inferred = metrics.get('raw_inferred_frames')
            total = metrics.get('inference_total_ms')
            latency = total / inferred if isinstance(total, (float, int)) and isinstance(inferred, (float, int)) and inferred > 0 else None
            item['elapsed_display'] = number(item.get('elapsed_sec'), ' 秒')
            item['metric_rows'] = [('实际模型推理速度', number(metrics.get('inference_fps'), ' 帧/秒')),
                ('平均单帧模型推理时延', number(latency, ' 毫秒')), ('主机 CPU 平均占用', number(metrics.get('cpu_percent'), '%')),
                ('主机内存峰值', number(metrics.get('memory_mb'), ' MiB')), ('主机最高温度', number(metrics.get('temperature_c'), ' °C'))]
            if item.get('mode') == 'threshold' and inferred == 0 and isinstance(metrics.get('raw_reused_frames'), (float, int)) and metrics['raw_reused_frames'] > 0:
                item['metric_rows'][:2] = [('执行方式', '复用完整原始输出，按调整后的阈值重新筛选')]
            item['metric_rows'].extend([('实际模型推理帧数', number(inferred, ' 帧', 0)),
                                       ('复用原始输出帧数', number(metrics.get('raw_reused_frames'), ' 帧', 0))])
        item['metric_values'] = dict(item['metric_rows'])
        return item
    value['runs'] = [present(r) for r in value.get('runs', [])]
    value['representative_frame'] = present(value.get('representative_frame', {}), True)
    for comparison in value.get('comparisons', []):
        comparison['mask_label'] = CAMERA_LABELS.get(comparison.get('masked_camera'), '无遮挡')
        comparison['views'] = [present(v, True) for v in comparison.get('views', [])]
    return value


def frame_evidence(settings, run, frame_id=None, *, full=True, camera='CAM_FRONT_WIDE'):
    frames = run.snapshot_json['frames']
    record = next((f for f in frames if f['id'] == frame_id), None) if frame_id is not None else frames[len(frames) // 2]
    if record is None:
        raise ValueError('Report frame is absent from the validated run')
    root = settings.data_root / 'perception/jobs' / run.job_id / 'native'
    frame = json.loads(Path(record['path']).read_text())
    assets = frame['assets']
    images = [(CAMERA_LABELS[c], assets['cameras'][c]['overlay']) for c in (CAMERAS if full else (camera,))]
    images.extend([('BEV 鸟瞰融合', assets['bev']), ('OCC 占据预览', assets['occupancy_preview'])])
    result = {'run_id': run.id, 'frame_id': record['id'], 'mode': run.snapshot_json['mode'],
              'parameters': copy.deepcopy(run.snapshot_json['parameters']), 'masked_camera': run.snapshot_json.get('masked_camera'),
              'traffic_light': copy.deepcopy(frame.get('traffic_light', {})), 'metrics': copy.deepcopy(frame.get('metrics', {})), 'images': []}
    for title, raw in images:
        path = checked_child(root, raw)
        with Image.open(path) as image:
            image = image.convert('RGB')
            image.thumbnail((1000, 650))
            output = io.BytesIO()
            image.save(output, 'JPEG', quality=78)
        result['images'].append({'frame_id': record['id'], 'title': title,
            'image': 'data:image/jpeg;base64,' + base64.b64encode(output.getvalue()).decode()})
    return result
