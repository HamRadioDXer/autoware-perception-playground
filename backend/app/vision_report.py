"""Present EXP07 frozen evidence without consulting mutable image annotations."""
from __future__ import annotations
import math
from typing import Any
from markupsafe import Markup


def _run(value):
    if not isinstance(value, dict):
        return {}
    return value.get('snapshot', value.get('result', value))


def _number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None


def _curve(history, key):
    values = [(index, _number(item.get(key))) for index, item in enumerate(history) if isinstance(item, dict)]
    values = [(index, value) for index, value in values if value is not None]
    if len(values) < 2:
        return None
    low, high = min(v for _, v in values), max(v for _, v in values)
    span = max(high - low, .001)
    points = ' '.join(f'{45+index*480/max(1,len(history)-1):.1f},{150-(value-low)*115/span:.1f}' for index,value in values)
    return Markup(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 560 190" width="100%" role="img">'
                  f'<path d="M45 22V150H530" fill="none" stroke="#a5b7c8"/>'
                  f'<text x="2" y="37" fill="#50677d" font-size="12">{high:.3g}</text>'
                  f'<text x="2" y="153" fill="#50677d" font-size="12">{low:.3g}</text>'
                  f'<polyline points="{points}" fill="none" stroke="#1676bd" stroke-width="2.5"/>'
                  f'<text x="45" y="177" fill="#50677d" font-size="12">1</text>'
                  f'<text x="500" y="177" fill="#50677d" font-size="12">{len(history)}</text></svg>')


def report_context(snapshot: dict, review: dict | None = None) -> dict[str, Any]:
    vision = snapshot.get('vision') or {}
    course = vision.get('course') or {}
    questions = {q['id']: q for q in course.get('answers', []) if isinstance(q, dict) and q.get('id')}
    answers = []
    for item in snapshot.get('answers', []):
        question = questions.get(item.get('question_id'), {})
        chosen = next((option.get('label') for option in question.get('options', []) if option.get('id') == item.get('answer_text')), item.get('answer_text'))
        answers.append({'prompt': question.get('prompt', item.get('question_id')), 'text': chosen})
    lineage = next((entry.get('data', {}) for entry in snapshot.get('evidence_index', []) if entry.get('type') == 'EXP07_RETAKE_OF'), None)
    dataset = vision.get('dataset', {})
    version = vision.get('version', vision.get('dataset_version', dataset.get('version', {}))) or {}
    version_data = _run(version)
    training = _run(vision.get('training', vision.get('train', {})))
    evaluation = _run(vision.get('evaluation', vision.get('test', {})))
    lane = _run(vision.get('lane', {}))
    classes = version_data.get('classes', dataset.get('classes', training.get('class_names', [])))
    class_names = [str(item.get('name', item.get('id', '—'))) if isinstance(item, dict) else str(item) for item in classes]
    counts = version_data.get('counts', dataset.get('counts', {}))
    params = training.get('parameters', course.get('training', {}))
    history = training.get('history', [])
    metric_source = evaluation.get('metrics', {})
    metrics = [{'name': label, 'value': metric_source[key]} for key,label in (
        ('precision','查准率 Precision'), ('recall','召回率 Recall'), ('map50','mAP@0.50'), ('map50_95','mAP@0.50:0.95'),
        ('map','mAP@0.50:0.95'), ('test_image_count','测试图片数')) if key in metric_source]
    curves = []
    for key,label in (('train/box_loss','训练定位损失'), ('train/cls_loss','训练分类损失'), ('metrics/mAP50(B)','验证 mAP@0.50'), ('metrics/mAP50-95(B)','验证 mAP@0.50:0.95')):
        chart = _curve(history, key)
        if chart:
            curves.append({'name': label, 'chart': chart})
    return {
        'vision': vision, 'vision_answers': answers, 'vision_lineage': lineage,
        'vision_summary': {'class_names': class_names, 'counts': counts, 'parameters': params, 'metrics': metrics,
            'per_class': metric_source.get('per_class', []), 'curves': curves, 'training': training, 'evaluation': evaluation,
            'parameter_pairs': [list(params.items())[i:i+2] for i in range(0, len(params), 2)],
            'lane_metrics': lane.get('metrics', {}), 'lane_runtime': lane.get('runtime', {}),
            'lane_observation': vision.get('lane', {}).get('observation', lane.get('observation', vision.get('lane_observation', ''))),
            'model': vision.get('model', {}), 'version': version},
        'vision_review': review or {'review_status': 'pending', 'version': 0, 'items': [], 'history': [], 'final_score': None, 'teacher_score': None},
    }


def freeze_visuals(version_snapshot: dict, evaluation_snapshot: dict, lane_snapshot: dict) -> list[dict]:
    """Freeze up to four labelled images into the submission after material checks.

    The function accepts only server-owned snapshots and rechecks every file it
    reads against their hashes. Teacher report regeneration uses the resulting
    data URIs and never reloads mutable files or an authenticated HTTP URL.
    """
    import base64
    import hashlib
    import io
    import subprocess
    from pathlib import Path
    from PIL import Image, ImageDraw, ImageFont
    from .errors import DomainValidationError

    def checked(path, hashes):
        target = Path(path)
        digest = hashes.get(str(target))
        if not digest or target.is_symlink() or not target.is_file():
            raise DomainValidationError('REPORT_IMAGE_UNAVAILABLE', '报告原图缺失或未关联已核验材料')
        hasher = hashlib.sha256()
        with target.open('rb') as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b''):
                hasher.update(chunk)
        if hasher.hexdigest() != digest:
            raise DomainValidationError('MATERIAL_CHANGED', '生成报告时图像材料哈希发生变化')
        return target

    def open_image(path, hashes):
        try:
            with Image.open(checked(path, hashes)) as image:
                result = image.convert('RGB')
                result.thumbnail((640, 480))
                return result.copy()
        except DomainValidationError:
            raise
        except (OSError, ValueError) as exc:
            raise DomainValidationError('REPORT_IMAGE_UNAVAILABLE', '报告原图无法解码') from exc

    def encoded(image):
        output = io.BytesIO()
        image.save(output, 'JPEG', quality=84, optimize=True)
        return 'data:image/jpeg;base64,' + base64.b64encode(output.getvalue()).decode('ascii')

    def overlap(a, b):
        x1, y1, x2, y2 = a
        u1, v1, u2, v2 = b
        intersection = max(0, min(x2, u2)-max(x1,u1)) * max(0, min(y2,v2)-max(y1,v1))
        union = (x2-x1)*(y2-y1)+(u2-u1)*(v2-v1)-intersection
        return intersection/union if union > 0 else 0

    def errors(frame, predictions):
        labels = frame.get('annotations', [])
        pairs = [(overlap(a['bbox_xyxy'], b['bbox_xyxy']), i, j) for i,a in enumerate(labels) for j,b in enumerate(predictions)
                 if a['class_id'] == b['class_id']]
        left, right = set(), set()
        for value,i,j in sorted(pairs, reverse=True):
            if value >= .5 and i not in left and j not in right:
                left.add(i); right.add(j)
        return len(labels)-len(left), len(predictions)-len(right)

    try:
        font = ImageFont.truetype('DejaVuSans.ttf', 12)
    except OSError:
        font = ImageFont.load_default()
    views = []
    originals = {frame['id']: frame for frame in version_snapshot.get('frames', []) if frame.get('split') == 'test'}
    predictions = {frame['id']: frame for frame in evaluation_snapshot.get('frames', [])}
    candidates = []
    for key in originals.keys() & predictions.keys():
        missed, extra = errors(originals[key], predictions[key].get('detections', []))
        candidates.append((missed + extra, key, missed, extra))
    for _, key, missed, extra in sorted(candidates, key=lambda item: (-item[0], str(item[1])))[:2]:
        frame, prediction = originals[key], predictions[key]
        image = open_image(frame['path'], version_snapshot.get('file_hashes', {}))
        draw = ImageDraw.Draw(image)
        sx, sy = image.width/frame['width'], image.height/frame['height']
        for is_truth, boxes, color in ((True, frame.get('annotations', []), '#18c87e'), (False, prediction.get('detections', []), '#ff9a39')):
            for box in boxes:
                a,b,c,d = box['bbox_xyxy']
                area = (a*sx, b*sy, c*sx, d*sy)
                draw.rectangle(area, outline=color, width=3 if is_truth else 2)
                label = f"{'GT' if is_truth else 'P'} #{box['class_id']}"
                if not is_truth:
                    label += f" {float(box.get('confidence', 0)):.2f}"
                x, y = max(0, area[0]), max(0, area[1]-16)
                draw.rectangle((x,y,min(image.width,x+len(label)*8),y+16), fill='#112334')
                draw.text((x+2,y), label, fill=color, font=font)
        views.append({'name': f'独立测试帧 {key}', 'image_data': encoded(image),
                      'caption': f'绿框 GT 为学生确认标注，橙框 P 为模型预测。以同类 IoU≥0.5 一对一匹配作示例观察：漏检 {missed}，误检 {extra}；此匹配不替代正式 mAP 评估。'})
    lane_frames = lane_snapshot.get('frames', [])
    lane_inputs = {frame['id']: frame for frame in lane_snapshot.get('input_frames', [])}
    if lane_frames:
        selected = [lane_frames[0]]
        if len(lane_frames) > 1:
            selected.append(lane_frames[len(lane_frames)//2])
        source_video = lane_snapshot.get('source_video_path')
        verified_video = checked(source_video, lane_snapshot.get('input_hashes', {})) if source_video else None
        for frame in selected:
            original = lane_inputs.get(frame['id'])
            overlay = False
            if original:
                image = open_image(original['path'], lane_snapshot.get('input_hashes', {}))
            elif frame.get('overlay_path'):
                image = open_image(frame['overlay_path'], lane_snapshot.get('file_hashes', {}))
                overlay = True
            elif verified_video:
                index = int(frame.get('frame_index', 0))
                if not 0 <= index <= 100000:
                    raise DomainValidationError('REPORT_IMAGE_UNAVAILABLE', '报告视频帧编号无效')
                try:
                    output = subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(verified_video),'-vf',
                        f'select=eq(n\\,{index}),scale=640:480:force_original_aspect_ratio=decrease',
                        '-frames:v','1','-f','image2pipe','-vcodec','png','pipe:1'], capture_output=True, timeout=30, check=True)
                    with Image.open(io.BytesIO(output.stdout)) as extracted:
                        image = extracted.convert('RGB')
                except (OSError, subprocess.SubprocessError, ValueError) as exc:
                    raise DomainValidationError('REPORT_IMAGE_UNAVAILABLE', '无法从已核验视频提取报告代表帧') from exc
            else:
                continue
            if not overlay:
                draw = ImageDraw.Draw(image)
                sx, sy = image.width/frame['width'], image.height/frame['height']
                palette = ('#ff5353','#24dba5','#4cc9ff','#ffcc45')
                for lane in frame.get('lanes', []):
                    points = [(float(p[0])*sx,float(p[1])*sy) if isinstance(p,(list,tuple)) else (float(p['x'])*sx,float(p['y'])*sy) for p in lane.get('points', [])]
                    if len(points) > 1:
                        draw.line(points, fill=palette[int(lane.get('id',0))%4], width=3)
            views.append({'name': f"车道线代表帧 {frame['id']}", 'image_data': encoded(image),
                          'caption': f"实际输出 {len(frame.get('lanes', []))} 条车道线；像素坐标叠加到同一原图。该样例没有车道线真值，不报告准确率。"})
    return views
