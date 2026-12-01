"""Single-scene EXP05 policy and provenance for imported EXP04 intrinsics.

Only server-produced calibration jobs are selectable. Their exact camera model,
source artifacts and camera binding are frozen; the browser cannot supply K/D.
"""
from __future__ import annotations

import copy
import math
import re
from pathlib import Path

import yaml
from sqlalchemy import select

from ..config import exp04_runtime_cameras, load_yaml
from ..errors import DomainValidationError, NotFoundError
from ..models import CalibrationJob, ExperimentSession, StudentAnswer
from ..lidar_camera_math import tier
from .calibration import frozen_course, latest_evidence, safe_path
from .common import audit
from .evidence import EvidenceService


def single(course):
    return course.get('workflow') == 'single_snapshot'


def runtime_course(settings, course):
    result = copy.deepcopy(course)
    if not single(result):
        return result
    fallback = [dict(id=r['camera_id'], name=r['name'], topic=r['camera_topic'], msg_type=r['camera_msg_type']) for r in result['rigs']]
    cameras = exp04_runtime_cameras(settings, fallback)
    lidar = load_yaml(settings.config_file('topics.yaml'))
    lidar = lidar.get('sensors', lidar).get('lidar_main', {})
    base = result['rigs'][0]
    rigs = []
    for camera in cameras:
        match = re.search(r'/camera([0-5])/', camera['topic'])
        identity = 'camera' + match[1] if match else camera['id']
        name = camera['name'] if '主激光雷达' in camera['name'] else camera['name'] + ' + 主激光雷达'
        rigs.append({**base, 'id': camera['id'], 'camera_id': identity, 'name': name,
                     'camera_topic': camera['topic'], 'camera_msg_type': camera['msg_type'],
                     'camera_frame': identity + '_optical_frame',
                     'lidar_topic': lidar.get('topic', base['lidar_topic']),
                     'lidar_msg_type': lidar.get('msg_type', base['lidar_msg_type'])})
    result['rigs'] = rigs
    return result


def source_parameters(service, job):
    """Read the hashed solver camchain, not a client-supplied parameter object."""
    result = job.result_json or {}
    hashes = result.get('file_hashes', {})
    path = result.get('artifacts', {}).get('camchain')
    if not result.get('metrics', {}).get('integrity_valid') or not path or path not in hashes:
        raise ValueError('结果缺少完整的标定参数与材料')
    safe_path(service.root, path)
    service.check_hashes(hashes)
    chain = yaml.safe_load(Path(path).read_text())
    if set(chain) != {'cam0'}:
        raise ValueError('只支持单目相机标定结果')
    p = chain['cam0']
    if p != result.get('parameters'):
        raise ValueError('内参文件与已保存结果不一致')
    if p.get('camera_model') != 'pinhole' or p.get('distortion_model') != 'radtan':
        raise ValueError('当前 FAST-Calib2 需要 pinhole-radtan 内参')
    values = list(p.get('intrinsics', [])) + list(p.get('distortion_coeffs', []))
    if len(values) != 8 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values) or min(values[:2]) <= 0:
        raise ValueError('标定内参数值无效')
    k = dict(zip(('fx', 'fy', 'cx', 'cy', 'k1', 'k2', 'p1', 'p2'), values))
    return p, k, hashes


def intrinsic_sources(service, db, session):
    rigs = frozen_course(db, session, service.settings)['rigs']
    jobs = db.scalars(select(CalibrationJob).join(ExperimentSession, CalibrationJob.session_id == ExperimentSession.id)
        .where(ExperimentSession.student_id == session.student_id, ExperimentSession.experiment_code == 'EXP04',
               CalibrationJob.kind == 'CALIBRATE', CalibrationJob.status == 'SUCCEEDED')
        .order_by(CalibrationJob.created_at.desc())).all()
    rows = []
    for job in jobs:
        p = job.result_json.get('parameters', {})
        reason, k = None, {}
        try:
            p, k, _ = source_parameters(service, job)
        except (OSError, ValueError, TypeError, KeyError, DomainValidationError) as exc:
            reason = '内参材料不可用，请重新完成实验四标定' if not isinstance(exc, ValueError) else str(exc)
        topic = str(p.get('rostopic', ''))
        match = re.search(r'/camera([0-5])/', topic)
        camera_id = 'camera' + match[1] if match else next((r['camera_id'] for r in rigs if r['camera_topic'] == topic), None)
        rows.append(dict(job_id=job.id, session_id=job.session_id, created_at=job.created_at.isoformat(), camera_id=camera_id,
            source_topic=topic, resolution=p.get('resolution', []), intrinsics=k,
            validation_rms=job.result_json.get('metrics', {}).get('validation_rms'), usable=reason is None, reason=reason))
    return rows


def configure(service, db, session, value, user):
    course = frozen_course(db, session, service.settings)
    rig = next((r for r in course['rigs'] if r['id'] == (value.get('camera_id') or value.get('rig_id'))), None)
    if not rig:
        raise DomainValidationError('CAMERA_REQUIRED', '请选择本机相机')
    source = next((r for r in intrinsic_sources(service, db, session) if r['job_id'] == value.get('intrinsic_job_id')), None)
    if source is None:
        raise NotFoundError('请选择本人实验四已成功生成的内参结果')
    if not source['usable']:
        raise DomainValidationError('INTRINSICS_UNAVAILABLE', source['reason'])
    if source['camera_id'] and source['camera_id'] != rig['camera_id']:
        raise DomainValidationError('INTRINSICS_CAMERA_MISMATCH', '此内参属于另一台相机，请选择相同相机的标定结果')
    if not source['camera_id'] and not value.get('confirm_camera_binding'):
        raise DomainValidationError('CAMERA_BINDING_REQUIRED', '导入数据未登记相机身份，请确认该内参来自当前相机与镜头')
    if source['resolution'] != course['resolution']:
        raise DomainValidationError('INTRINSICS_RESOLUTION_MISMATCH', '内参图像分辨率与本机原图分辨率不一致')
    job = db.get(CalibrationJob, source['job_id'])
    _, k, hashes = source_parameters(service, job)
    provenance = {**source, 'bound_camera_id': rig['camera_id'], 'binding_confirmed': bool(value.get('confirm_camera_binding')),
                  'file_hashes': hashes}
    previous = service.configuration(db, session)
    if previous and previous.get('rig_id') == rig['id'] and previous.get('intrinsic_source', {}).get('job_id') == job.id:
        return previous
    service.reset(session, {'configure', 'data', 'validate', 'submit'})
    for scene in service.scenes(db, session):
        scene.active = False
    data = dict(rig_id=rig['id'], rig={**rig, 'intrinsics': k}, intrinsic_source=provenance, model=course['model'],
                board=course['board'], resolution=course['resolution'], valid=True, revision=session.revision)
    ev = EvidenceService.create(db, session_id=session.id, evidence_type='LIDAR_CAMERA_CONFIGURATION', source='exp04_calibration_result', data=data)
    service.finish(db, session, 'configure', ev)
    audit(db, action='EXP05_INTRINSICS_LINKED', user_id=user.id, session_id=session.id,
          detail={'camera_id': rig['camera_id'], 'source_session_id': job.session_id, 'source_job_id': job.id})
    db.commit()
    return {**data, 'evidence_id': ev.id}


def score(service, db, session, course):
    config = service.configuration(db, session)
    job = service.current_job(db, session)
    result = job.result_json if job and job.status == 'SUCCEEDED' else {}
    ev = latest_evidence(db, session.id, 'LIDAR_CAMERA_RUN')
    ids = [ev.id] if result and ev and ev.json_data['job_id'] == job.id else []
    completed = bool(ids and result.get('integrity_valid') and result.get('evaluation_scope') == 'single_scene_fit')
    items, reasons = [], []
    def add(key, label, fraction, value, threshold, reason, evidence=None):
        items.append(dict(id=key, name=label, score=round(course['weights'][key]*fraction, 2), max_score=course['weights'][key],
                          measured=value, threshold=threshold, reason=reason, evidence_ids=ids if evidence is None else evidence))
    cfg_ids = [config['evidence_id']] if config else []
    for key, label in [('camera', '实验四内参与相机绑定'), ('board', '标定板与坐标系')]:
        add(key, label, int(bool(config)), bool(config), True, '配置已核对并冻结' if config else '请选择相机及实验四内参', cfg_ids)
    add('scenes', '单张原图与点云场景', int(completed), int(completed), 1, '本次输入材料完整' if completed else '等待采集、检测和标定')
    g = result.get('geometry', {}).get('train', {})
    fraction = min(tier(g.get('rms_mm'), course['thresholds']['geometry_rms_mm']), tier(g.get('max_mm'), course['thresholds']['geometry_max_mm']))
    add('train_geometry', '雷达圆心几何', fraction, g, course['thresholds']['geometry_rms_mm'], '按实际检测的圆心和板尺寸计算')
    if completed and not fraction:
        reasons.append('雷达圆心几何未达标，请检查 ROI 与板尺寸')
    add('artifacts', '外参与投影产物', int(completed), completed, True, '已保存外参、原图及投影' if completed else '等待本次标定产物')
    value = result.get('metrics', {}).get('training_rms_mm')
    fraction = tier(value, course['thresholds']['training_rms_mm'])
    add('training_rms_mm', '本场景拟合 RMSE', fraction, value, course['thresholds']['training_rms_mm'],
        f"本场景拟合误差 {value if value is not None else '—'} mm；不代表独立验证精度")
    if completed and not fraction:
        reasons.append('本场景拟合误差未达标')
    answers = {a.question_id: a.answer_text for a in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == session.id))}
    questions = [q for q in course['answers'] if q['kind'] == 'choice']
    correct = sum(answers.get(q['id']) == q['correct'] for q in questions)
    answer_ev = latest_evidence(db, session.id, 'STUDENT_ANSWER')
    add('questions', '实验理解', correct/len(questions), correct, len(questions), f'{correct}/{len(questions)} 题正确', [answer_ev.id] if answer_ev else [])
    total = round(sum(i['score'] for i in items), 2)
    if not completed:
        reasons.append('尚未完成本场景标定')
    elif total < course['pass_score']:
        reasons.append(f"总分 {total} < {course['pass_score']}")
    return {'total': total, 'max_score': 100, 'items': items}, {'completed': completed, 'passed': completed and not reasons, 'reasons': reasons}
