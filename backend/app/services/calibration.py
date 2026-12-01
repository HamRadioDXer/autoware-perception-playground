from __future__ import annotations

import copy
import hashlib
import json
import math
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings, exp04_runtime_cameras, load_yaml
from ..errors import ConflictError, DomainValidationError, NotFoundError
from ..models import CalibrationDataset, CalibrationJob, Capture, Evidence, ExperimentSession, StudentAnswer, Submission, User
from .common import audit
from .evidence import EvidenceService

ACTIVE = {"QUEUED", "RUNNING"}
IMAGE_TYPES = {"sensor_msgs/msg/Image", "sensor_msgs/msg/CompressedImage"}


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def safe_path(root: Path, value: str | Path) -> Path:
    path = Path(value).resolve()
    if root.resolve() not in path.parents or Path(value).is_symlink():
        raise DomainValidationError('UNSAFE_ARTIFACT', '材料路径无效')
    return path


def latest_evidence(db: Session, session_id: int, kind: str) -> Evidence | None:
    return db.scalar(select(Evidence).where(Evidence.session_id == session_id, Evidence.evidence_type == kind).order_by(Evidence.id.desc()))


def frozen_course(db: Session, session: ExperimentSession, settings: Settings) -> dict:
    if session.experiment_code == 'EXP02':
        from .sensor_config import SensorConfigurationService
        return SensorConfigurationService(settings).course(db, session)
    evidence = latest_evidence(db, session.id, 'CALIBRATION_RULES')
    if evidence is None:
        raise DomainValidationError('COURSE_SNAPSHOT_MISSING', '实验缺少课程规则快照，请创建新实验')
    result = copy.deepcopy(evidence.json_data or {})
    # Camera transport is a deployment concern (for example the Orin native
    # Hub publishes CompressedImage). It may change without altering the
    # frozen board, scoring thresholds, answers, or model configuration.
    if session.experiment_code == 'EXP04':
        result['cameras'] = exp04_runtime_cameras(settings, result.get('cameras', []))
    elif session.experiment_code == 'EXP05':
        from .lidar_camera_single import runtime_course
        result = runtime_course(settings, result)
    return result


def public_course(course: dict) -> dict:
    result = copy.deepcopy(course)
    if result.get('experiment_code') == 'EXP05':
        # Legacy frozen EXP05 snapshots predate the mode switch. They remain
        # valid and are exposed explicitly as offline-only.
        result.setdefault('acceptance_mode', 'offline_bag')
        result.setdefault('live_capture_enabled', False)
    for item in result.get('answers', []):
        item.pop('correct', None)
    if 'rigs' in result:
        result['rigs'] = [{k: v for k, v in r.items() if k not in {'camera_topic', 'lidar_topic', 'camera_msg_type', 'lidar_msg_type'}} for r in result['rigs']]
    result['cameras'] = [{k: c[k] for k in ('id', 'name') if k in c} for c in result.get('cameras', [])]
    return result


def freeze_course(db: Session, session: ExperimentSession, settings: Settings) -> None:
    course = load_yaml(settings.rule_file(session.experiment_code))
    if session.experiment_code == 'EXP10':
        from ..meteor_course import prepare_course
        course = prepare_course(settings)
    elif session.experiment_code == 'EXP08':
        from ..fusion_course import prepare_course
        course = prepare_course(settings)
    elif session.experiment_code == 'EXP07':
        from ..vision_course import prepare_course
        course = prepare_course(settings)
    elif session.experiment_code == 'EXP03':
        from ..pointcloud_course import prepare_course
        course = prepare_course(settings)
    elif session.experiment_code == 'EXP06':
        from .perception import prepare_course
        course = prepare_course(settings)
    elif session.experiment_code == 'EXP05':
        from .lidar_camera import validate_course as validate_exp05
        validate_exp05(course)
    else:
        validate_course(course)
    EvidenceService.create(db, session_id=session.id, evidence_type='CALIBRATION_RULES', source='course_configuration', data=course, immutable=True)


def validate_course(course: dict) -> None:
    if course.get('model') != 'pinhole-radtan' or sum(course.get('weights', {}).values()) != 100:
        raise ValueError('EXP04 requires pinhole-radtan and weights totaling 100')
    if len(course.get('resolution', [])) != 2 or min(course['resolution']) <= 0:
        raise ValueError('EXP04 requires an explicit positive resolution profile')
    if not 1 <= course['min_train'] <= course['max_train'] or course['min_validation'] < 1:
        raise ValueError('Invalid EXP04 sample requirements')
    if not 0 < course['validation_fraction'] < 1 or not 0 < course['min_validation_success'] <= 1:
        raise ValueError('Invalid EXP04 validation ratio')
    if not isinstance(course.get('max_capture_sec'), int) or course['max_capture_sec'] < 1:
        raise ValueError('EXP04 max_capture_sec must be a positive integer')
    for item in course['thresholds'].values():
        if not 0 < item['excellent'] <= item['pass']:
            raise ValueError('Invalid EXP04 error thresholds')


def lock_session(db: Session, session_id: int) -> None:
    """Serialize edits with submission, including SQLite's FOR UPDATE fallback."""
    connection = db.connection()
    if connection.dialect.name == 'sqlite':
        driver = connection.connection.driver_connection
        if not driver.in_transaction:
            connection.exec_driver_sql('BEGIN IMMEDIATE')
    db.scalar(select(ExperimentSession).where(ExperimentSession.id == session_id)
              .with_for_update().execution_options(populate_existing=True))


class CalibrationService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.root = (settings.data_root / 'calibration').resolve()

    def session(self, db: Session, sid: int, user: User, *, edit=False) -> ExperimentSession:
        from .experiment import ExperimentService
        if edit:
            lock_session(db, sid)
        session = ExperimentService.get(db, sid, user)
        if session.experiment_code != 'EXP04':
            raise NotFoundError('该接口仅用于 EXP04')
        if edit:
            ExperimentService._ensure_editable(session)
            from .calibration_workspace import require_editor
            require_editor(db, session)
        return session

    @staticmethod
    def idle(db: Session, session: ExperimentSession) -> None:
        if db.scalar(select(CalibrationJob.id).where(CalibrationJob.session_id == session.id, CalibrationJob.status.in_(ACTIVE)).limit(1)):
            raise ConflictError('CALIBRATION_BUSY', '当前任务尚未结束，请等待或取消')

    @staticmethod
    def evidence_data(db: Session, session: ExperimentSession, kind: str) -> dict | None:
        row = latest_evidence(db, session.id, kind)
        return {**row.json_data, 'evidence_id': row.id} if row and row.json_data else None

    @staticmethod
    def reset(session: ExperimentSession, codes: set[str]) -> None:
        session.revision += 1
        for step in session.steps:
            if step.step_code in codes:
                step.status, step.completed_at, step.evidence_id = 'PENDING', None, None
        session.status = 'RUNNING'
        session.start_time = session.start_time or datetime.now(timezone.utc)

    @staticmethod
    def finish(db: Session, session: ExperimentSession, code: str, evidence: Evidence) -> None:
        from .experiment import ExperimentService
        step = next(s for s in session.steps if s.step_code == code)
        step.status = 'COMPLETED'
        step.started_at = step.started_at or datetime.now(timezone.utc)
        step.completed_at = datetime.now(timezone.utc)
        step.evidence_id = evidence.id
        session.start_time = session.start_time or step.started_at
        if session.status == 'READY':
            session.status = 'RUNNING'
        # EXP04 does not depend on global EXP01 steps.
        if all(s.status == 'COMPLETED' for s in session.steps):
            session.status = 'SUBMITTABLE'
        db.flush()

    def configure(self, db: Session, session: ExperimentSession, value: dict, user: User) -> dict:
        self.idle(db, session)
        course = frozen_course(db, session, self.settings)
        valid = value['model'] == course['model'] and value['board'] == course['board']
        if not valid:
            raise DomainValidationError('CONFIGURATION_MISMATCH', '模型或标定板参数与本课程指定配置不一致')
        previous = self.evidence_data(db, session, 'CALIBRATION_CONFIGURATION')
        if previous and previous['model'] == value['model'] and previous['board'] == value['board']:
            db.commit()
            return previous
        self.reset(session, {'configure', 'data', 'select', 'validate', 'submit'})
        data = {**value, 'valid': True, 'revision': session.revision}
        ev = EvidenceService.create(db, session_id=session.id, evidence_type='CALIBRATION_CONFIGURATION', source='configuration_validation', data=data)
        self.finish(db, session, 'configure', ev)
        audit(db, action='CALIBRATION_CONFIGURED', user_id=user.id, session_id=session.id, detail={'evidence_id': ev.id})
        db.commit()
        return {**data, 'evidence_id': ev.id}

    def dataset(self, db: Session, session: ExperimentSession, did: str) -> CalibrationDataset:
        item = db.get(CalibrationDataset, did)
        if item is None or item.session_id != session.id:
            raise NotFoundError('数据集不存在')
        return item

    def job(self, db: Session, session: ExperimentSession, jid: str) -> CalibrationJob:
        item = db.get(CalibrationJob, jid)
        if item is None or item.session_id != session.id:
            raise NotFoundError('任务不存在')
        return item

    def create_dataset(self, db: Session, session: ExperimentSession, name: str, files: list[dict], user: User) -> CalibrationDataset:
        self.idle(db, session)
        course = frozen_course(db, session, self.settings)
        names = [f['name'] for f in files]
        if len(set(names)) != len(names) or 'metadata.yaml' not in names or len(names) < 2:
            raise DomainValidationError('BAG_MANIFEST_INVALID', '需要 metadata.yaml 和至少一个 Bag 数据文件，文件名不可重复')
        if sum(f['size_bytes'] for f in files) > course.get('max_dataset_bytes', 20 * 1024**3):
            raise DomainValidationError('DATASET_TOO_LARGE', '数据集超过课程容量限制')
        required_bytes = sum(f['size_bytes'] for f in files) + 512 * 1024**2
        if shutil.disk_usage(self.settings.data_root).free < required_bytes:
            raise DomainValidationError('DISK_SPACE_LOW', '剩余空间不足以导入这份数据并保留运行空间，请使用较小的数据集或释放磁盘空间')
        did = uuid.uuid4().hex
        path = self.root / 'datasets' / did / 'upload'
        path.mkdir(parents=True, exist_ok=False)
        ds = CalibrationDataset(id=did, session_id=session.id, name=name, source='upload', status='UPLOADING', storage_path=str(path), manifest_json={'files': files}, inspection_json={})
        db.add(ds)
        db.flush()
        from .calibration_workspace import workspace
        w = workspace(db, session, True); w.dataset_id, w.frame_ids, w.step = ds.id, [], 'data'
        self.reset(session, {'data', 'select', 'validate', 'submit'})
        audit(db, action='CALIBRATION_IMPORT_STARTED', user_id=user.id, session_id=session.id, detail={'dataset_id': did})
        db.commit()
        return ds

    def commit_dataset(self, db: Session, session: ExperimentSession, ds: CalibrationDataset, user: User) -> CalibrationDataset:
        if ds.status == 'IMPORTED':
            db.commit()
            return ds
        if ds.status != 'UPLOADING':
            raise ConflictError('DATASET_NOT_UPLOADING', '数据集已经封存')
        files = ds.manifest_json['files']
        if any(not f.get('sha256') for f in files):
            raise DomainValidationError('UPLOAD_INCOMPLETE', '数据文件尚未全部上传')
        hashes = {str(Path(ds.storage_path) / f['name']): f['sha256'] for f in files}
        self.check_hashes(hashes)
        meta_path = safe_path(self.root, Path(ds.storage_path) / 'metadata.yaml')
        if meta_path.stat().st_size > 2 * 1024**2:
            raise DomainValidationError('METADATA_TOO_LARGE', 'metadata.yaml 过大')
        try:
            meta = yaml.safe_load(meta_path.read_text())['rosbag2_bagfile_information']
            storage = meta['storage_identifier']
            paths = meta['relative_file_paths']
            if storage not in {'sqlite3', 'mcap'} or meta.get('compression_mode') or meta.get('compression_format'):
                raise ValueError('只支持未启用文件级压缩的 SQLite3/MCAP')
            actual = {f['name'] for f in files if f['name'] != 'metadata.yaml'}
            if not isinstance(paths, list) or not paths or any(not isinstance(p, str) or Path(p).name != p or '\\' in p for p in paths) or set(paths) != actual:
                raise ValueError('Bag 文件清单与 metadata 不一致')
            if any(not p.endswith('.db3' if storage == 'sqlite3' else '.mcap') for p in paths):
                raise ValueError('Bag 存储类型和扩展名不一致')
            streams = []
            for index, t in enumerate(meta.get('topics_with_message_count', [])):
                topic = t['topic_metadata']
                if topic['type'] in IMAGE_TYPES:
                    streams.append({'id': str(index), 'name': topic['name'], 'msg_type': topic['type'], 'count': int(t['message_count'])})
            if not streams or not any(s['count'] > 0 for s in streams):
                raise ValueError('没有受支持的非空图像话题')
        except (ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
            raise DomainValidationError('BAG_METADATA_INVALID', f'Bag 元数据无效：{exc}') from exc
        ds.manifest_json = {**ds.manifest_json, 'streams': streams, 'storage': storage, 'file_hashes': hashes}
        ds.status = 'IMPORTED'
        audit(db, action='CALIBRATION_IMPORT_COMMITTED', user_id=user.id, session_id=session.id, detail={'dataset_id': ds.id})
        db.commit()
        return ds

    def recorded_bags(self, db: Session, session: ExperimentSession) -> list[dict]:
        rows = db.execute(
            select(Capture, ExperimentSession)
            .join(ExperimentSession, Capture.session_id == ExperimentSession.id)
            .where(
                ExperimentSession.student_id == session.student_id,
                ExperimentSession.experiment_code == 'EXP01',
                Capture.status.in_({'COMPLETED', 'PASS', 'RECORDED'}),
            )
            .order_by(Capture.created_at.desc(), Capture.id.desc())
        ).all()
        result = []
        for capture, source_session in rows:
            sources = (capture.request_snapshot_json or {}).get('sources', [])
            topics = [str(item.get('topic')) for item in sources
                      if item.get('msg_type') in IMAGE_TYPES and item.get('topic')]
            path = Path(capture.path)
            if not topics or not path.is_dir() or not (path / 'metadata.yaml').is_file():
                continue
            result.append({
                'id': capture.id, 'name': capture.dataset_name,
                'created_at': capture.created_at,
                'duration_sec': capture.actual_duration_sec or capture.requested_duration_sec,
                'size_bytes': capture.size_bytes, 'status': capture.status,
                'image_topics': topics, 'source_session_id': source_session.id,
            })
        return result

    def import_recorded_bag(self, db: Session, session: ExperimentSession, capture_id: int, user: User) -> CalibrationDataset:
        self.idle(db, session)
        row = db.execute(
            select(Capture, ExperimentSession)
            .join(ExperimentSession, Capture.session_id == ExperimentSession.id)
            .where(Capture.id == capture_id)
        ).first()
        if row is None:
            raise NotFoundError('录制 Bag 不存在')
        capture, source_session = row
        if source_session.student_id != session.student_id or source_session.experiment_code != 'EXP01':
            raise NotFoundError('录制 Bag 不存在')
        if capture.status not in {'COMPLETED', 'PASS', 'RECORDED'}:
            raise ConflictError('CAPTURE_NOT_READY', '这份录制尚未完成，不能用于标定')
        source = Path(capture.path).resolve()
        metadata = source / 'metadata.yaml'
        if not source.is_dir() or not metadata.is_file():
            raise DomainValidationError('CAPTURE_MATERIAL_MISSING', '录制材料不完整或已被移除')
        files = [metadata, *sorted(source.glob('*.mcap')), *sorted(source.glob('*.db3'))]
        if len(files) < 2:
            raise DomainValidationError('CAPTURE_MATERIAL_MISSING', '录制目录缺少 rosbag2 数据文件')
        specs = [{'name': path.name, 'size_bytes': path.stat().st_size} for path in files]
        ds = self.create_dataset(db, session, f'实验一录制 · {capture.dataset_name}', specs, user)
        try:
            copied = []
            for source_file, spec in zip(files, specs):
                target = Path(ds.storage_path) / source_file.name
                shutil.copy2(source_file, target)
                spec['sha256'] = file_hash(target)
                copied.append(target)
            ds.manifest_json = {
                'files': specs,
                'source_capture_id': capture.id,
                'source_session_id': source_session.id,
                'source_kind': 'exp01_capture',
            }
            ds.source = 'exp01_capture'
            db.flush()
            result = self.commit_dataset(db, session, ds, user)
            audit(db, action='CALIBRATION_EXP01_BAG_IMPORTED', user_id=user.id, session_id=session.id,
                  detail={'dataset_id': ds.id, 'capture_id': capture.id, 'source_session_id': source_session.id})
            db.commit()
            return result
        except Exception:
            shutil.rmtree(Path(ds.storage_path).parent, ignore_errors=True)
            db.rollback()
            failed = db.get(CalibrationDataset, ds.id)
            if failed is not None:
                failed.status = 'FAILED'
                failed.error = '从实验一复制录制材料失败，可释放磁盘空间后重试'
                db.commit()
            raise

    def enqueue(self, db: Session, session: ExperimentSession, kind: str, ds: CalibrationDataset, payload: dict, user: User) -> CalibrationJob:
        self.idle(db, session)
        job = CalibrationJob(id=uuid.uuid4().hex, session_id=session.id, dataset_id=ds.id, kind=kind, status='QUEUED', revision=session.revision, payload_json={'course': frozen_course(db, session, self.settings), 'dataset_path': ds.storage_path, **payload}, result_json={})
        db.add(job)
        # Persist the session revision before resource acquisition locks and
        # refreshes the session row.  Without this flush, SQLite's
        # ``populate_existing`` refresh can restore the previous revision in
        # memory while the job already carries the new revision, causing every
        # capture to finish as a falsely "stale" job.
        db.flush()
        if kind == 'CAPTURE':
            from .sensor_config import acquire_capture_resources
            acquire_capture_resources(db, session, job.id, ['camera'])
        audit(db, action=f'CALIBRATION_{kind}_QUEUED', user_id=user.id, session_id=session.id, detail={'job_id': job.id, 'dataset_id': ds.id})
        db.commit()
        return job

    def inspect(self, db: Session, session: ExperimentSession, ds: CalibrationDataset, stream_id: str, user: User) -> CalibrationJob:
        self.idle(db, session)
        if ds.status not in {'IMPORTED', 'READY', 'FAILED'}:
            raise ConflictError('DATASET_NOT_IMPORTED', '请先完成数据导入')
        config = self.evidence_data(db, session, 'CALIBRATION_CONFIGURATION')
        if not config or not config.get('valid'):
            raise DomainValidationError('CONFIGURATION_REQUIRED', '请先核对标定参数')
        stream = next((s for s in ds.manifest_json.get('streams', []) if s['id'] == stream_id), None)
        if not stream:
            raise DomainValidationError('UNKNOWN_STREAM', '请选择该数据集提供的图像流')
        self.check_hashes(ds.manifest_json.get('file_hashes', {}))
        self.reset(session, {'data', 'select', 'validate', 'submit'})
        ds.status, ds.error = 'QUEUED', None
        return self.enqueue(db, session, 'INSPECT', ds, {'stream': stream, 'configuration': config}, user)

    def selection(self, db: Session, session: ExperimentSession) -> dict | None:
        data = self.evidence_data(db, session, 'CALIBRATION_SELECTION')
        return data if data and data.get('revision') == session.revision else None

    def select_frames(self, db: Session, session: ExperimentSession, ds: CalibrationDataset, ids: list[int], user: User) -> dict:
        self.idle(db, session)
        if ds.status != 'READY':
            raise DomainValidationError('INSPECTION_REQUIRED', '请先完成数据检测')
        course = frozen_course(db, session, self.settings)
        if not course['min_train'] <= len(ids) <= course['max_train'] or len(set(ids)) != len(ids):
            raise DomainValidationError('TRAIN_FRAME_COUNT', f"请选择 {course['min_train']}–{course['max_train']} 张不同的训练帧")
        frame_map = {f['id']: f for f in ds.inspection_json.get('frames', [])}
        chosen = [frame_map[i] for i in ids if i in frame_map]
        if len(chosen) != len(ids) or any(f.get('split') != 'train' or not f.get('detected') for f in chosen):
            raise DomainValidationError('INVALID_TRAIN_FRAMES', '只能选择检测成功的训练帧，不能使用保留验证帧')
        if len({f['sha256'] for f in chosen}) != len(chosen):
            raise DomainValidationError('DUPLICATE_FRAMES', '重复图像不能增加有效样本数')
        old = self.selection(db, session)
        if old and old['dataset_id'] == ds.id and sorted(old['frame_ids']) == sorted(ids):
            from .calibration_workspace import workspace
            w = workspace(db, session, True); w.dataset_id, w.frame_ids = ds.id, sorted(ids)
            db.commit()
            return old
        self.reset(session, {'select', 'validate', 'submit'})
        ev = EvidenceService.create(db, session_id=session.id, evidence_type='CALIBRATION_SELECTION', source='verified_frame_selection', data={'dataset_id': ds.id, 'frame_ids': sorted(ids), 'revision': session.revision, 'count': len(ids), 'zones': sorted({f['screen_zone'] for f in chosen if f.get('screen_zone')}), 'distances': sorted({f['distance'] for f in chosen if f.get('distance')}), 'tilts': sorted({t for f in chosen for t in f.get('tilts', [])})})
        from .calibration_workspace import workspace
        work = workspace(db, session, True)
        work.dataset_id, work.frame_ids = ds.id, sorted(ids)
        self.finish(db, session, 'select', ev)
        # Selecting a previously inspected dataset must also restore its data evidence.
        data_ev = next((e for e in db.scalars(select(Evidence).where(Evidence.session_id == session.id, Evidence.evidence_type == 'CALIBRATION_DATASET').order_by(Evidence.id.desc())) if e.json_data.get('dataset_id') == ds.id), None)
        if data_ev is None:
            raise DomainValidationError('DATASET_EVIDENCE_MISSING', '缺少该数据集的检测证据')
        self.finish(db, session, 'data', data_ev)
        audit(db, action='CALIBRATION_FRAMES_SELECTED', user_id=user.id, session_id=session.id, detail={'evidence_id': ev.id, 'count': len(ids)})
        db.commit()
        return {**ev.json_data, 'evidence_id': ev.id}

    def run(self, db: Session, session: ExperimentSession, ds: CalibrationDataset, user: User) -> CalibrationJob:
        self.idle(db, session)
        from .calibration_workspace import assert_synchronized
        assert_synchronized(db, session)
        selection = self.selection(db, session)
        config = self.evidence_data(db, session, 'CALIBRATION_CONFIGURATION')
        if not selection or selection['dataset_id'] != ds.id or not config or not config.get('valid'):
            raise DomainValidationError('SELECTION_REQUIRED', '请完成当前数据集的参数核对和样本精选')
        if ds.status != 'READY':
            raise DomainValidationError('INSPECTION_REQUIRED', '检测尚未完成')
        self.check_hashes(ds.inspection_json.get('file_hashes', {}))
        for step in session.steps:
            if step.step_code in {'validate', 'submit'}:
                step.status, step.completed_at, step.evidence_id = 'PENDING', None, None
        session.status = 'RUNNING'
        from .calibration_workspace import workspace
        workspace(db, session, True).step = 'validate'
        return self.enqueue(db, session, 'CALIBRATE', ds, {'configuration': config, 'frame_ids': selection['frame_ids'], 'inspection_path': ds.inspection_json['inspection_path'], 'inspection_sha256': ds.inspection_json['file_hashes'][ds.inspection_json['inspection_path']], 'dataset_path': ds.inspection_json['bag_path']}, user)

    def capture(self, db: Session, session: ExperimentSession, camera_id: str, duration: int, user: User) -> CalibrationJob:
        self.idle(db, session)
        from .sensor_config import assert_capture_allowed
        assert_capture_allowed(db, session, ['camera'])
        course = frozen_course(db, session, self.settings)
        camera = next((c for c in course.get('cameras', []) if c['id'] == camera_id), None)
        if camera is None or duration > course['max_capture_sec']:
            raise DomainValidationError('INVALID_CAPTURE_CONFIG', '相机或录制时长不在课程允许范围内')
        did = uuid.uuid4().hex
        path = self.root / 'datasets' / did / 'recording'
        path.parent.mkdir(parents=True, exist_ok=False)
        ds = CalibrationDataset(id=did, session_id=session.id, name=f"{camera['name']} 实采", source='capture', status='QUEUED', storage_path=str(path), manifest_json={}, inspection_json={})
        db.add(ds)
        db.flush()
        from .calibration_workspace import workspace
        w = workspace(db, session, True); w.dataset_id, w.frame_ids, w.step = ds.id, [], 'data'
        self.reset(session, {'data', 'select', 'validate', 'submit'})
        configuration = self.evidence_data(db, session, 'CALIBRATION_CONFIGURATION') or {
            'model': course.get('model', 'pinhole-radtan'), 'board': course['board'], 'valid': True,
        }
        return self.enqueue(db, session, 'CAPTURE', ds, {'topic': camera['topic'], 'msg_type': camera['msg_type'], 'duration_sec': duration, 'configuration': configuration}, user)

    def current_job(self, db: Session, session: ExperimentSession) -> CalibrationJob | None:
        return db.scalar(select(CalibrationJob).where(CalibrationJob.session_id == session.id, CalibrationJob.kind == 'CALIBRATE', CalibrationJob.revision == session.revision).order_by(CalibrationJob.created_at.desc(), CalibrationJob.id.desc()))

    def complete_job(self, db: Session, job: CalibrationJob, result: dict) -> None:
        lock_session(db, job.session_id)
        session = db.get(ExperimentSession, job.session_id)
        ds = db.get(CalibrationDataset, job.dataset_id)
        if not session or session.revision != job.revision or session.status in {'SUBMITTED', 'GRADED', 'REPORT_READY'}:
            raise ValueError('Stale job cannot update this session')
        self.check_hashes(result.get('file_hashes', {}))
        job.result_json, job.status, job.stage = result, 'SUCCEEDED', '处理完成'
        job.completed_at = datetime.now(timezone.utc)
        if job.kind == 'INSPECT':
            ds.inspection_json, ds.status, ds.error = result, 'READY', None
            ev = EvidenceService.create(db, session_id=session.id, evidence_type='CALIBRATION_DATASET', source='calibration_worker', data={'dataset_id': ds.id, 'summary': result['summary'], 'file_hashes': result['file_hashes']})
            self.finish(db, session, 'data', ev)
        elif job.kind == 'CAPTURE':
            ds.storage_path = result['bag_path']
            ds.manifest_json = {'streams': result['streams'], 'file_hashes': result['file_hashes']}
            ds.status, ds.error = 'IMPORTED', None
            EvidenceService.create(db, session_id=session.id, evidence_type='CALIBRATION_CAPTURE', source='calibration_worker', data={'dataset_id': ds.id, 'job_id': job.id, **result})
        elif job.kind == 'CALIBRATE':
            metrics = result.get('metrics', {})
            required = {'training_rms', 'validation_rms', 'validation_p95', 'training_count', 'validation_count', 'validation_total', 'validation_success_ratio', 'integrity_valid'}
            if not required.issubset(metrics) or not metrics.get('integrity_valid'):
                raise ValueError('Verification result is incomplete or integrity invalid')
            if any(isinstance(v, float) and not math.isfinite(v) for v in metrics.values()):
                raise ValueError('Non-finite verification metrics')
            for artifact in ('camchain', 'report_data', 'validation'):
                path = result.get('artifacts', {}).get(artifact)
                if not path or str(path) not in result.get('file_hashes', {}):
                    raise ValueError(f'Missing verified artifact: {artifact}')
            ev = EvidenceService.create(db, session_id=session.id, evidence_type='CALIBRATION_RESULT', source='calibration_worker', data={'job_id': job.id, 'dataset_id': ds.id, 'revision': job.revision, **result})
            self.finish(db, session, 'validate', ev)
            self.refresh_answers(db, session)
        audit(db, action='CALIBRATION_JOB_COMPLETED', user_id=None, session_id=session.id, detail={'job_id': job.id, 'kind': job.kind})
        db.commit()

    def check_hashes(self, hashes: dict) -> None:
        if not isinstance(hashes, dict) or not hashes:
            raise DomainValidationError('ARTIFACT_MANIFEST_MISSING', '缺少材料完整性清单')
        for raw, expected in hashes.items():
            path = safe_path(self.root, raw)
            if not path.is_file() or file_hash(path) != expected:
                raise DomainValidationError('ARTIFACT_CHANGED', '实验材料发生变化，需要重新导入或验收', {'file': path.name})

    def refresh_answers(self, db: Session, session: ExperimentSession) -> None:
        course = frozen_course(db, session, self.settings)
        answers = {a.question_id: a.answer_text for a in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == session.id))}
        if all(q['id'] in answers for q in course['answers'] if q.get('required')):
            ev = latest_evidence(db, session.id, 'STUDENT_ANSWER')
            if ev:
                self.finish(db, session, 'submit', ev)

    def score(self, db: Session, session: ExperimentSession) -> tuple[dict, dict]:
        if session.submission:
            snap = session.submission.snapshot_json
            return snap['score'], snap['calibration']['acceptance']
        course = frozen_course(db, session, self.settings)
        weights = course['weights']
        config = self.evidence_data(db, session, 'CALIBRATION_CONFIGURATION')
        chosen = self.selection(db, session)
        job = self.current_job(db, session)
        result = job.result_json if job and job.status == 'SUCCEEDED' else {}
        metrics = result.get('metrics', {})
        result_ev = latest_evidence(db, session.id, 'CALIBRATION_RESULT')
        evid = [result_ev.id] if result_ev and job and result_ev.json_data.get('job_id') == job.id else []
        items = []
        def add(key, name, fraction, reason, ids):
            maximum = weights[key]
            items.append({'id': key, 'name': name, 'score': round(maximum * max(0, min(1, fraction)), 2), 'max_score': maximum, 'reason': reason, 'evidence_ids': ids})
        cfg_ids = [config['evidence_id']] if config else []
        add('model', '相机模型', int(bool(config and config.get('valid'))), '已核对指定模型' if config else '尚未核对模型', cfg_ids)
        add('board', '标定板参数', int(bool(config and config.get('valid'))), '已核对教师指定板参数' if config else '尚未核对标定板', cfg_ids)
        count = len(chosen['frame_ids']) if chosen else 0
        sel_ids = [chosen['evidence_id']] if chosen else []
        add('count', '有效精选帧', count / course['full_count'], f"{count} 帧，{course['full_count']} 帧满分", sel_ids)
        for key, name, maximum in [('zones', '画面区域覆盖', 9), ('distances', '远近覆盖', 3), ('tilts', '倾斜覆盖', 4)]:
            n = len(chosen.get(key, [])) if chosen else 0
            add(key, name, n / maximum, f'{n}/{maximum} 类采集提示覆盖', sel_ids)
        add('artifacts', '参数与产物完整性', int(bool(metrics.get('integrity_valid'))), '原图与产物已独立核验' if metrics else '尚无完整验收产物', evid)
        for key, name in [('training_rms', '训练重投影 RMS'), ('validation_rms', '独立验证 RMS'), ('validation_p95', '独立验证 P95')]:
            value = metrics.get(key)
            limits = course['thresholds'][key]
            fraction = 1 if isinstance(value, (int, float)) and math.isfinite(value) and value <= limits['excellent'] else .8 if isinstance(value, (int, float)) and math.isfinite(value) and value <= limits['pass'] else 0
            add(key, name, fraction, f"实测 {value:.4f} px；满分 ≤{limits['excellent']}，达标 ≤{limits['pass']}" if isinstance(value, (int, float)) else '未获取有效误差', evid)
        answers = {a.question_id: a.answer_text for a in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == session.id))}
        questions = [q for q in course['answers'] if q.get('kind') == 'choice']
        correct = sum(answers.get(q['id']) == q['correct'] for q in questions)
        ans_ev = latest_evidence(db, session.id, 'STUDENT_ANSWER')
        add('questions', '实验理解', correct / len(questions), f'{correct}/{len(questions)} 题正确', [ans_ev.id] if ans_ev else [])
        score = {'total': round(sum(i['score'] for i in items), 2), 'max_score': 100, 'items': items}
        completed = bool(metrics.get('integrity_valid') and evid)
        reasons = []
        if not completed:
            reasons.append('尚未完成本次独立验收')
        if score['total'] < course['pass_score']:
            reasons.append(f"总分 {score['total']} < {course['pass_score']}")
        for key, minimum, label in [('training_count', course['min_train'], '有效训练帧'), ('validation_count', course['min_validation'], '有效验证帧'), ('validation_success_ratio', course['min_validation_success'], '验证成功率')]:
            if metrics.get(key, 0) < minimum:
                reasons.append(f"{label} {metrics.get(key, 0)} < {minimum}")
        zones = len(chosen.get('zones', [])) if chosen else 0
        if zones < course['min_zones']:
            reasons.append(f"画面覆盖 {zones}/9，至少需要 {course['min_zones']} 个区域")
        for key in ('training_rms', 'validation_rms', 'validation_p95'):
            value = metrics.get(key)
            if not isinstance(value, (int, float)) or not math.isfinite(value) or value > course['thresholds'][key]['pass']:
                label = {'training_rms': '训练 RMS', 'validation_rms': '独立验证 RMS', 'validation_p95': '独立验证 P95'}[key]
                reasons.append(f"{label} 未达到 ≤{course['thresholds'][key]['pass']} px")
        return score, {'completed': completed, 'passed': completed and not reasons, 'reasons': reasons}

    def preflight(self, db: Session, session: ExperimentSession) -> tuple[dict, list[StudentAnswer]]:
        from .calibration_workspace import require_editor, assert_synchronized
        require_editor(db, session)
        assert_synchronized(db, session)
        self.idle(db, session)
        score, acceptance = self.score(db, session)
        if not acceptance['completed']:
            raise DomainValidationError('CALIBRATION_INCOMPLETE', '独立验收尚未完成，不能提交')
        job = self.current_job(db, session)
        ds = self.dataset(db, session, job.dataset_id)
        self.check_hashes(ds.manifest_json.get('file_hashes', {}))
        self.check_hashes(ds.inspection_json.get('file_hashes', {}))
        self.check_hashes(job.result_json.get('file_hashes', {}))
        course = frozen_course(db, session, self.settings)
        answers = list(db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == session.id)))
        missing = {q['id'] for q in course['answers'] if q.get('required')} - {a.question_id for a in answers if a.answer_text.strip()}
        if missing:
            raise DomainValidationError('ANSWERS_REQUIRED', '请完成实验理解题', sorted(missing))
        self.refresh_answers(db, session)
        if any(step.status != 'COMPLETED' for step in session.steps):
            raise DomainValidationError('REQUIRED_STEPS_INCOMPLETE', '请完成所有实验步骤')
        selection = self.selection(db, session)
        if not selection or selection['dataset_id'] != job.dataset_id or sorted(selection['frame_ids']) != sorted(job.payload_json.get('frame_ids', [])):
            raise DomainValidationError('RESULT_INPUT_MISMATCH', '结果与当前精选帧不一致')
        snapshot = {'course': public_course(course), 'configuration': self.evidence_data(db, session, 'CALIBRATION_CONFIGURATION'), 'dataset': dataset_out(ds), 'selection': self.selection(db, session), 'latest_result': job_out(job), 'acceptance': acceptance, 'score': score}
        from fastapi.encoders import jsonable_encoder
        return jsonable_encoder(snapshot), answers

    def overview(self, db: Session, session: ExperimentSession) -> dict:
        score, acceptance = self.score(db, session)
        datasets = list(db.scalars(select(CalibrationDataset).where(CalibrationDataset.session_id == session.id).order_by(CalibrationDataset.created_at.desc())))
        jobs = list(db.scalars(select(CalibrationJob).where(CalibrationJob.session_id == session.id).order_by(CalibrationJob.created_at.desc())))
        job = self.current_job(db, session)
        result = {'session_id': session.id, 'session_status': session.status, 'course': public_course(frozen_course(db, session, self.settings)), 'configuration': self.evidence_data(db, session, 'CALIBRATION_CONFIGURATION'), 'datasets': [dataset_out(d) for d in datasets], 'jobs': [job_out(j) for j in jobs], 'selection': self.selection(db, session), 'latest_result': job_out(job) if job and job.status == 'SUCCEEDED' else None, 'score': score, 'acceptance': acceptance}
        from .calibration_workspace import public_workspace
        result['workspace'] = public_workspace(db, session)
        if session.submission:
            frozen = session.submission.snapshot_json['calibration']
            result.update({k: frozen[k] for k in ('course', 'configuration', 'selection', 'latest_result', 'score', 'acceptance')})
        return result


def dataset_out(ds: CalibrationDataset) -> dict:
    return {k: getattr(ds, k) for k in ('id', 'session_id', 'name', 'source', 'status', 'error', 'created_at')} | {'streams': ds.manifest_json.get('streams', []), 'summary': ds.inspection_json.get('summary', {})}


def public_manifest(files: dict, *, hierarchical: bool = False) -> dict:
    result = {}
    for path, digest in files.items():
        parts = Path(path).parts
        # EXP05 has multiple detection.json / parameters.yaml files. Preserve
        # their managed IDs and relative paths instead of silently merging them.
        name = str(Path(*parts[parts.index('calibration') + 1:])) if hierarchical and 'calibration' in parts else Path(path).name
        result[name] = digest
    return result


def job_out(job: CalibrationJob) -> dict:
    result = job.result_json or {}
    safe_result = {k: result[k] for k in ('evaluation_scope', 'intrinsic_source', 'snapshot', 'metrics', 'parameters', 'frame_count', 'duration_sec', 'elapsed_sec', 'processed', 'lidar_count', 'pose_difference', 'geometry', 'residuals', 'scene_ids', 'detection', 'stability', 'board_detected', 'corner_count', 'marker_count', 'recognition_available') if k in result}
    artifacts = result.get('artifacts', {})
    safe_result['artifacts'] = [{'id': key, 'name': Path(path).name} for key, path in artifacts.items()]
    safe_result['file_hashes'] = public_manifest(result.get('file_hashes', {}), hierarchical=job.kind.startswith('LC_'))
    return {k: getattr(job, k) for k in ('id', 'session_id', 'dataset_id', 'kind', 'status', 'revision', 'stage', 'error', 'created_at', 'started_at', 'completed_at')} | {'result': safe_result}


def public_evidence(kind: str, data: dict) -> dict:
    if kind == 'CALIBRATION_RULES':
        return public_course(data)
    def clean(value):
        if isinstance(value, list):
            return [clean(v) for v in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            if key in {'bag_path', 'inspection_path', 'storage_path', 'image_path', 'bag_uri', 'normalized_bag', 'points_path', 'camera_topic', 'lidar_topic', 'detector_path'}:
                continue
            if key == 'file_hashes' and isinstance(item, dict):
                result[key] = public_manifest(item, hierarchical=kind.startswith('LIDAR_CAMERA_'))
            elif key == 'artifacts' and isinstance(item, dict):
                result[key] = {name: Path(path).name for name, path in item.items()}
            else:
                result[key] = clean(item)
        return result
    return clean(data)
