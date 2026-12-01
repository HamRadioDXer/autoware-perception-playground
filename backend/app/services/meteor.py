"""EXP10 ownership, durable jobs and evidence-derived inference teaching scores."""
from __future__ import annotations
import copy
import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import select
from ..models import Evidence, ExperimentSession, PerceptionDataset, PerceptionJob, PerceptionRun, StudentAnswer
from ..meteor_models import MeteorModelArtifact, MeteorModelPublication
from ..meteor_course import DEFAULTS, MODEL_FILES, model_package, dataset_package, public_manifest, checked_child, sandbox_ready, disk_reserve, read_json
from ..meteor_schemas import Thresholds
from ..errors import ConflictError, DomainValidationError, ForbiddenError, NotFoundError, ServiceUnavailableError
from ..calibration_runtime import sha256_file
from .calibration import frozen_course, public_course, latest_evidence, lock_session
from .perception import PerceptionService, job_out as perception_job_out, ACTIVE
from .common import audit, sha256_json
from .evidence import EvidenceService


def job_out(job):
    return {**perception_job_out(job), 'cancel_requested': job.cancel_requested,
            'started_at': job.started_at, 'completed_at': job.completed_at,
            'result': public_identity(job.result_json or {}), 'mode': job.payload_json.get('mode')}


def run_out(run):
    x = run.snapshot_json
    return {'id': run.id, 'job_id': run.job_id, 'dataset_id': run.dataset_id,
            'revision': run.revision, 'kind': run.kind, 'created_at': run.created_at.isoformat(),
            'mode': x['mode'], 'model_id': x['model_id'], 'model_digest': x['model_digest'],
            'parameters': x['parameters'], 'masked_camera': x.get('masked_camera'),
            'frame_ids': x['frame_ids'], 'metrics': x.get('metrics', {}),
            'identity': public_identity(x.get('identity', {})), 'elapsed_sec': x.get('elapsed_sec'), 'evidence_id': run.evidence_id}


def public_identity(value):
    """Runtime identity is evidence, but never disclose native filesystem paths."""
    if isinstance(value, dict):
        return {k: public_identity(v) for k, v in value.items() if not any(w in k.lower() for w in ('path', 'root', 'command'))}
    if isinstance(value, list):
        return [public_identity(v) for v in value]
    if isinstance(value, str) and (value.startswith('/') or '\\' in value):
        return Path(value).name
    return value


class MeteorService(PerceptionService):
    def validate_runtime(self, db, s):
        course = frozen_course(db, s, self.settings)
        if not self.settings.meteor_runtime_bin.is_file() or sha256_file(self.settings.meteor_runtime_bin) != course.get('runtime_sha256'):
            raise DomainValidationError('METEOR_RUNTIME_CHANGED', '推理程序与领取时不一致，请领取新实验')
        return course['runtime_sha256']

    def execution_ready(self):
        ready, reason = sandbox_ready(self.settings)
        if not ready:
            raise ServiceUnavailableError('METEOR_SANDBOX_NOT_READY', reason)

    def enabled(self):
        if not self.settings.meteor_enabled:
            raise ServiceUnavailableError('EXP10_NOT_ENABLED', 'EXP10 尚未完成设备验收，暂未开放')

    def session(self, db, sid, user, edit=False):
        from .experiment import ExperimentService
        if edit:
            self.enabled()
            lock_session(db, sid)
        s = ExperimentService.get(db, sid, user)
        if s.experiment_code != 'EXP10':
            raise NotFoundError('该接口仅用于 EXP10')
        if edit:
            ExperimentService._ensure_editable(s)
        return s

    def revision(self, s, expected):
        if s.revision != expected:
            raise ConflictError('VERSION_CONFLICT', '页面已过期，请重新载入；未保存草稿仍保留')

    def parameters(self, db, s):
        return self.evidence_data(db, s, 'METEOR_PARAMETERS')

    def owned_model(self, db, s, mid):
        m = db.get(MeteorModelArtifact, mid)
        if not m or m.student_id != s.student_id:
            raise NotFoundError('模型不存在')
        return m

    def resolve_model(self, db, s, mid, *, ready=True):
        c = frozen_course(db, s, self.settings)
        if mid == 'course':
            value = model_package(self.settings.meteor_model_root)
            if value['digest'] != c['model_digest'] or value['manifest_sha256'] != c['model_manifest_sha256']:
                raise DomainValidationError('COURSE_MODEL_CHANGED', '课程模型与领取时不一致，请领取新实验')
            return {**value, 'id': mid}
        if mid.startswith('published:'):
            m = db.get(MeteorModelPublication, mid.removeprefix('published:'))
            if not m:
                raise NotFoundError('课程模型不存在')
            value = model_package(Path(m.storage_path))
            if value['digest'] != m.sha256 or value['manifest'] != m.manifest_json:
                raise DomainValidationError('MODEL_CHANGED', '已发布模型内容发生变化')
            return {**value, 'id': mid}
        m = self.owned_model(db, s, mid)
        if ready and m.status != 'READY':
            raise DomainValidationError('MODEL_NOT_READY', '模型必须通过隔离兼容性检查后才能使用')
        value = model_package(Path(m.storage_path))
        if value['digest'] != m.sha256 or value['manifest'] != m.manifest_json:
            raise DomainValidationError('MODEL_CHANGED', '个人模型内容发生变化，请重新导入')
        return {**value, 'id': m.id}

    def course_dataset(self, db, s):
        c = frozen_course(db, s, self.settings)
        value = dataset_package(self.settings.meteor_dataset_root)
        if value['digest'] != c['dataset_digest'] or value['manifest_sha256'] != c['dataset_manifest_sha256'] or value['frame_ids'] != c['frame_ids']:
            raise DomainValidationError('COURSE_DATA_CHANGED', '课程数据与领取时不一致，请领取新实验')
        return value

    def model_out(self, m):
        return {'id': m.id, 'name': m.name, 'source': 'upload', 'status': m.status,
                'sha256': m.sha256, 'manifest': public_manifest(m.manifest_json),
                'check_job_id': m.check_job_id, 'error': m.error, 'created_at': m.created_at}

    def models(self, db, s):
        c = frozen_course(db, s, self.settings)
        models = [{'id': 'course', 'name': 'METEOR · 课程模型', 'source': 'course', 'status': 'READY',
                   'sha256': c['model_digest'], 'manifest': c.get('model_manifest', {}), 'error': None, 'check_job_id': None}]
        # Teacher access follows the selected student's session, never a global personal-model list.
        models.extend(self.model_out(m) for m in db.scalars(select(MeteorModelArtifact).where(MeteorModelArtifact.student_id == s.student_id).order_by(MeteorModelArtifact.created_at.desc())))
        models.extend({'id': 'published:' + m.id, 'name': m.name, 'source': 'course', 'status': 'READY',
            'sha256': m.sha256, 'manifest': public_manifest(m.manifest_json), 'error': None, 'check_job_id': None}
            for m in db.scalars(select(MeteorModelPublication).order_by(MeteorModelPublication.created_at.desc())))
        return models

    def publish_model(self, db, s, mid, user):
        if user.role != 'admin':
            raise ForbiddenError('只有管理员可以发布课程模型')
        self.enabled()
        self.execution_ready()
        lock_session(db, s.id)
        m = self.owned_model(db, s, mid)
        existing = db.scalar(select(MeteorModelPublication).where(MeteorModelPublication.model_id == m.id))
        if existing:
            return {'id': 'published:' + existing.id, 'name': existing.name, 'sha256': existing.sha256, 'published': True}
        if m.status != 'READY' or (m.check_json or {}).get('identity', {}).get('runtime_sha256') != sha256_file(self.settings.meteor_runtime_bin):
            raise DomainValidationError('MODEL_CHECK_REQUIRED', '发布前必须完成当前推理程序的隔离兼容性检查')
        package = model_package(Path(m.storage_path))
        if package['digest'] != m.sha256:
            raise DomainValidationError('MODEL_CHANGED', '个人模型发生变化，不能发布')
        pid = uuid.uuid4().hex
        target = self.settings.data_root / 'meteor/published' / pid
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            target.mkdir()
            for name in MODEL_FILES | {'model_manifest.json'}:
                with checked_child(Path(m.storage_path), name).open('rb') as source, (target / name).open('xb') as output:
                    while chunk := source.read(1024 * 1024):
                        disk_reserve(target, self.settings.meteor_free_disk_bytes, len(chunk))
                        output.write(chunk)
            copied = model_package(target)
            if copied['digest'] != m.sha256:
                raise DomainValidationError('MODEL_CHANGED', '发布复制校验失败')
            published = MeteorModelPublication(id=pid, model_id=m.id, published_by=user.id, name=m.name,
                storage_path=str(target), manifest_json=copy.deepcopy(m.manifest_json), sha256=m.sha256, check_json=copy.deepcopy(m.check_json))
            db.add(published)
            audit(db, action='EXP10_MODEL_PUBLISHED', user_id=user.id, session_id=s.id, detail={'model_id': mid, 'publication_id': pid, 'sha256': m.sha256})
            db.commit()
        except Exception:
            db.rollback()
            shutil.rmtree(target, ignore_errors=True)
            raise
        return {'id': 'published:' + pid, 'name': m.name, 'sha256': m.sha256, 'published': True}

    def bind_preset(self, db, s, user):
        self.idle(db, s)
        if self.parameters(db, s):
            return self.overview(db, s)
        data = self.course_dataset(db, s)
        self.resolve_model(db, s, 'course')
        ds = PerceptionDataset(id=uuid.uuid4().hex, session_id=s.id, name='METEOR 完整课程片段 · 147 帧', source='meteor_course', status='READY',
                               manifest_json={'digest': data['digest'], 'manifest_sha256': data['manifest_sha256'], 'frame_ids': data['frame_ids']})
        db.add(ds)
        db.flush()
        s.revision += 1
        EvidenceService.create(db, session_id=s.id, evidence_type='METEOR_PARAMETERS', source='meteor_service', immutable=True,
            data={'dataset_id': ds.id, 'model_id': 'course', 'values': DEFAULTS.copy(), 'revision': s.revision})
        audit(db, action='EXP10_DATA_BOUND', session_id=s.id, user_id=user.id, detail={'dataset_id': ds.id})
        db.commit()
        return self.overview(db, s)

    def configure(self, db, s, request, user):
        self.revision(s, request['revision'])
        self.idle(db, s)
        p = self.parameters(db, s)
        if not p:
            raise DomainValidationError('DATASET_REQUIRED', '请先选择课程数据')
        values = Thresholds.model_validate(request['values']).model_dump()
        self.resolve_model(db, s, request['model_id'])
        if p['values'] == values and p['model_id'] == request['model_id']:
            return self.overview(db, s)
        self.reset(s, {'baseline', 'threshold', 'occlusion', 'questions'})
        EvidenceService.create(db, session_id=s.id, evidence_type='METEOR_PARAMETERS', source='student', immutable=True,
            data={'dataset_id': p['dataset_id'], 'model_id': request['model_id'], 'values': values, 'revision': s.revision})
        db.flush()
        self.refresh_answers(db, s)
        audit(db, action='EXP10_PARAMETERS', session_id=s.id, user_id=user.id, detail={'revision': s.revision, 'model_id': request['model_id']})
        db.commit()
        return self.overview(db, s)

    def import_model(self, db, s, user, mid, name, package):
        self.execution_ready()
        self.idle(db, s)
        p = self.parameters(db, s)
        if not p:
            raise DomainValidationError('DATASET_REQUIRED', '请先选择课程数据')
        # Engine compatibility is checked only by the isolated queue subprocess.
        m = MeteorModelArtifact(id=mid, student_id=s.student_id, session_id=s.id, name=name,
            status='CHECKING', storage_path=package['root'], manifest_json=package['manifest'], sha256=package['digest'])
        db.add(m)
        db.flush()
        payload = self.payload(db, s, {**package, 'id': mid}, 'baseline', DEFAULTS, None)
        payload['kind'] = 'METEOR_MODEL_CHECK'
        j = self.enqueue(db, s, p['dataset_id'], payload, user)
        m.check_job_id = j.id
        db.commit()
        return job_out(j)

    def payload(self, db, s, model, mode, values, mask):
        data = self.course_dataset(db, s)
        runtime_digest = self.validate_runtime(db, s)
        return {'kind': 'METEOR_RUN', 'experiment_code': 'EXP10', 'mode': mode, 'parameters': values,
                'masked_camera': mask, 'model': {k: model[k] for k in ('id', 'root', 'manifest_sha256', 'file_hashes', 'digest')},
                'dataset': {k: data[k] for k in ('root', 'manifest_sha256', 'file_hashes', 'frame_ids', 'digest')},
                'model_digest': model['digest'], 'dataset_digest': data['digest'], 'runtime_sha256': runtime_digest}

    def enqueue(self, db, s, dataset_id, payload, user):
        j = PerceptionJob(id=uuid.uuid4().hex, session_id=s.id, dataset_id=dataset_id, kind=payload['kind'], status='QUEUED',
                          revision=s.revision, payload_json=payload, result_json={}, progress=0, stage='等待共享计算队列')
        db.add(j)
        db.flush()
        audit(db, action='EXP10_JOB_QUEUED', user_id=user.id, session_id=s.id, detail={'job_id': j.id, 'kind': j.kind, 'mode': payload['mode']})
        return j

    def run(self, db, s, request, user):
        self.execution_ready()
        self.revision(s, request['revision'])
        self.idle(db, s)
        p = self.parameters(db, s)
        if not p:
            raise DomainValidationError('DATASET_REQUIRED', '请先选择课程数据')
        mode, mask = request['mode'], request.get('masked_camera')
        if (mode == 'occlusion') != bool(mask):
            raise DomainValidationError('INVALID_MASK', '遮挡实验必须选择一个相机，其他运行不能选择遮挡')
        model = self.resolve_model(db, s, p['model_id'])
        values = p['values'] if mode == 'threshold' else DEFAULTS.copy()
        if mode == 'threshold' and values == DEFAULTS:
            raise DomainValidationError('THRESHOLD_CHANGE_REQUIRED', '请先调整至少一个阈值')
        if mode != 'baseline' and not self.baselines(db, s):
            raise DomainValidationError('BASELINE_REQUIRED', '请先完成当前模型的完整默认推理运行')
        payload = self.payload(db, s, model, mode, values, mask)
        j = self.enqueue(db, s, p['dataset_id'], payload, user)
        db.commit()
        return job_out(j)

    def fail_job(self, db, j, status, error):
        j.status, j.error, j.stage, j.completed_at = status, str(error)[:2000], str(error)[:255], datetime.now(timezone.utc)
        if j.kind == 'METEOR_MODEL_CHECK':
            m = db.get(MeteorModelArtifact, j.payload_json.get('model', {}).get('id'))
            if m and m.status == 'CHECKING':
                m.status, m.error = 'FAILED', j.error
        audit(db, action='EXP10_JOB_TERMINATED', user_id=None, session_id=j.session_id, detail={'job_id': j.id, 'status': status, 'reason': j.error})

    def validate_output_hashes(self, j, hashes):
        if not isinstance(hashes, dict) or not hashes:
            raise DomainValidationError('OUTPUT_MISSING', '运行缺少输出材料哈希')
        root = self.root / 'jobs' / j.id
        for raw, digest in hashes.items():
            try:
                relative = str(Path(raw).relative_to(root))
            except (TypeError, ValueError) as exc:
                raise DomainValidationError('OUTPUT_PATH_INVALID', '运行输出超出任务目录') from exc
            path = checked_child(root, relative)
            if not path.is_file() or sha256_file(path) != digest:
                raise DomainValidationError('OUTPUT_CHANGED', '运行输出缺失或发生变化')

    def complete_job(self, db, j, result):
        try:
            json.dumps(result, allow_nan=False)
        except (ValueError, TypeError) as exc:
            raise DomainValidationError('INVALID_RESULT', '运行输出包含无效数值') from exc
        lock_session(db, j.session_id)
        db.refresh(j)  # Observe cancellation committed while waiting for the session lock.
        s = db.get(ExperimentSession, j.session_id)
        if s.submission or s.revision != j.revision or j.cancel_requested or j.status not in ACTIVE:
            raise DomainValidationError('STALE_JOB', '任务已取消、输入版本已变化或实验已经提交')
        model = self.resolve_model(db, s, j.payload_json['model']['id'], ready=j.kind != 'METEOR_MODEL_CHECK')
        data = self.course_dataset(db, s)
        if self.validate_runtime(db, s) != j.payload_json.get('runtime_sha256'):
            raise DomainValidationError('METEOR_RUNTIME_CHANGED', '推理程序与排队时不一致')
        if model['digest'] != j.payload_json['model_digest'] or data['digest'] != j.payload_json['dataset_digest'] or result.get('model_digest') != model['digest']:
            raise DomainValidationError('INPUT_CHANGED', '模型或数据与排队时不一致')
        identity = result.get('identity')
        if not isinstance(identity, dict) or identity.get('runtime_sha256') != j.payload_json['runtime_sha256']:
            raise DomainValidationError('RUNTIME_IDENTITY_MISSING', '运行缺少匹配的实际引擎推理程序身份')
        if j.kind == 'METEOR_MODEL_CHECK':
            if result.get('compatible') is not True or not isinstance(result.get('smoke_frame_count'), int) or result['smoke_frame_count'] < 1 or not result.get('identity'):
                raise DomainValidationError('MODEL_INCOMPATIBLE', '模型未通过实际引擎兼容性与样本推理检查')
            self.validate_output_hashes(j, result.get('file_hashes'))
            m = self.owned_model(db, s, model['id'])
            m.status, m.check_json = 'READY', public_identity(result)
            ev = EvidenceService.create(db, session_id=s.id, evidence_type='METEOR_MODEL_CHECK', source='meteor_worker', immutable=True,
                data={'model_id': m.id, 'model_digest': m.sha256, 'job_id': j.id, 'identity': public_identity(result['identity'])})
            j.result_json = {'model_id': m.id, 'evidence_id': ev.id}
        else:
            expected = data['frame_ids']
            for key in ('dataset_digest', 'parameters', 'mode', 'masked_camera'):
                if result.get(key) != j.payload_json.get(key):
                    raise DomainValidationError('RESULT_INPUT_MISMATCH', '输出与本次任务输入不一致')
            if result.get('completed') is not True or result.get('frame_ids') != expected or [f.get('id') for f in result.get('frames', [])] != expected:
                raise DomainValidationError('INCOMPLETE_RESULT', '必须完整处理并保存全部 147 帧')
            inference_mode = identity.get('inference_mode')
            if result['mode'] in ('baseline', 'occlusion') and inference_mode != 'native':
                raise DomainValidationError('ACTUAL_INFERENCE_REQUIRED', '默认运行与遮挡实验必须执行真实模型推理')
            if result['mode'] == 'occlusion' and result.get('masked_camera_applied') is not True:
                raise DomainValidationError('ACTUAL_MASK_REQUIRED', '遮挡实验缺少实际输入遮挡证据')
            self.validate_output_hashes(j, result.get('file_hashes'))
            for index, record in enumerate(result['frames']):
                if result['file_hashes'].get(record.get('path')) != record.get('sha256'):
                    raise DomainValidationError('UNBOUND_FRAME', '帧未绑定输出哈希')
                from ..meteor_stream import asset_entries, MAX_FRAME_JSON
                frame = read_json(Path(record['path']), MAX_FRAME_JSON)
                try:
                    json.dumps(frame, allow_nan=False)
                except (ValueError, TypeError) as exc:
                    raise DomainValidationError('INVALID_FRAME', '帧结果包含无效数值') from exc
                if str(frame.get('frame_id')) != expected[index] or frame.get('index') != index or not isinstance(frame.get('assets'), dict):
                    raise DomainValidationError('FRAME_MISMATCH', '帧内容、顺序或显示材料不完整')
                _, assets = asset_entries(self.settings, j, frame)
                native = self.root / 'jobs' / j.id / 'native'
                for path in assets.values():
                    digest = frame.get('asset_hashes', {}).get(str(path.relative_to(native)))
                    if not digest or result['file_hashes'].get(str(path)) != digest:
                        raise DomainValidationError('UNBOUND_ASSET', '显示材料未绑定运行输出哈希')
            # Never trust caller scores. Grading below uses only validated completion/comparison evidence.
            snap = {**copy.deepcopy(result), 'model_id': model['id'], 'model_manifest': public_manifest(model['manifest']), 'runtime_sha256': j.payload_json['runtime_sha256']}
            digest = sha256_json(snap)
            ev = EvidenceService.create(db, session_id=s.id, evidence_type='METEOR_RUN', source='meteor_worker', immutable=True,
                data={'job_id': j.id, 'model_id': model['id'], 'model_digest': model['digest'], 'mode': result['mode'], 'result_sha256': digest})
            r = PerceptionRun(id=uuid.uuid4().hex, session_id=s.id, dataset_id=j.dataset_id, job_id=j.id, revision=j.revision,
                             kind='METEOR_RUN', snapshot_json=snap, sha256=digest, evidence_id=ev.id)
            db.add(r)
            db.flush()
            j.result_json = {'run_id': r.id, 'frame_count': len(expected)}
        j.status, j.progress, j.stage, j.completed_at = 'SUCCEEDED', 100, '完整材料已核验', datetime.now(timezone.utc)
        db.flush()
        self.refresh_answers(db, s)
        audit(db, action='EXP10_JOB_COMPLETED', session_id=s.id, user_id=None, detail={'job_id': j.id, **j.result_json})
        db.commit()

    def current_runs(self, db, s):
        p = self.parameters(db, s)
        if not p:
            return []
        c = frozen_course(db, s, self.settings)
        # Lookups do not rehash 1 GiB of model data; enqueue and preflight do.
        if p['model_id'] == 'course':
            digest = c['model_digest']
        elif p['model_id'].startswith('published:'):
            publication = db.get(MeteorModelPublication, p['model_id'].removeprefix('published:'))
            if not publication:
                return []
            digest = publication.sha256
        else:
            digest = self.owned_model(db, s, p['model_id']).sha256
        return [r for r in self.runs(db, s) if r.kind == 'METEOR_RUN' and r.snapshot_json.get('model_id') == p['model_id']
                and r.snapshot_json.get('model_digest') == digest and r.snapshot_json.get('dataset_digest') == c['dataset_digest']]

    def baselines(self, db, s):
        return [r for r in self.current_runs(db, s) if r.snapshot_json['mode'] == 'baseline' and r.snapshot_json['parameters'] == DEFAULTS and not r.snapshot_json.get('masked_camera')]

    def comparisons(self, db, s):
        return [{**e.json_data, 'evidence_id': e.id} for e in db.scalars(select(Evidence).where(Evidence.session_id == s.id, Evidence.evidence_type == 'METEOR_COMPARISON').order_by(Evidence.id))]

    def comparison_valid(self, db, s, value):
        a, b = [self.run_record(db, s, value[key]) for key in ('run_a', 'run_b')]
        x, y = a.snapshot_json, b.snapshot_json
        ids = {r.id for r in self.current_runs(db, s)}
        if a.id == b.id or a.id not in ids or b.id not in ids or x['mode'] != 'baseline' or x['parameters'] != DEFAULTS or x.get('masked_camera') or x['frame_ids'] != y['frame_ids'] or value['frame_id'] not in x['frame_ids']:
            raise DomainValidationError('COMPARISON_INPUT_MISMATCH', '对比必须来自当前同一模型、同一完整片段和同一帧的默认推理与变更运行')
        p = self.parameters(db, s)
        if value['kind'] == 'threshold':
            if y['mode'] != 'threshold' or y.get('masked_camera') or y['parameters'] == DEFAULTS or y['parameters'] != p['values']:
                raise DomainValidationError('THRESHOLD_COMPARISON_INVALID', '阈值对比需要当前调整后的完整阈值运行')
        elif y['mode'] != 'occlusion' or y['parameters'] != DEFAULTS or not y.get('masked_camera'):
            raise DomainValidationError('OCCLUSION_COMPARISON_INVALID', '遮挡对比需要默认阈值下实际遮挡单个相机的完整推理')
        return a, b

    def compare(self, db, s, value, user):
        self.revision(s, value['revision'])
        self.idle(db, s)
        a, b = self.comparison_valid(db, s, value)
        if not value['observation'].strip():
            raise DomainValidationError('OBSERVATION_REQUIRED', '请填写对比观察')
        for r in (a, b):
            self.verify_run(db, s, r)
        EvidenceService.create(db, session_id=s.id, evidence_type='METEOR_COMPARISON', source='student', immutable=True,
            data={**value, 'model_id': b.snapshot_json['model_id'], 'model_digest': b.snapshot_json['model_digest'], 'masked_camera': b.snapshot_json.get('masked_camera')})
        self.refresh_answers(db, s)
        audit(db, action='EXP10_COMPARISON', user_id=user.id, session_id=s.id, detail={'kind': value['kind'], 'run_a': a.id, 'run_b': b.id})
        db.commit()
        return self.overview(db, s)

    def score(self, db, s):
        if s.submission:
            return s.submission.snapshot_json['score'], s.submission.snapshot_json['meteor']['acceptance']
        c = frozen_course(db, s, self.settings)
        baseline = self.baselines(db, s)
        valid = {}
        for comparison in self.comparisons(db, s):
            try:
                self.comparison_valid(db, s, comparison)
                valid[comparison['kind']] = comparison
            except (DomainValidationError, NotFoundError):
                continue
        answers = {a.question_id: a.answer_text for a in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == s.id))}
        questions = c['answers']
        answered = all(answers.get(q['id'], '').strip() for q in questions)
        correct = sum(answers.get(q['id']) == q['correct'] for q in questions)
        ev = latest_evidence(db, s.id, 'STUDENT_ANSWER')
        definitions = [
            ('baseline', '完整默认推理', bool(baseline), '当前模型完整 147 帧默认推理已核验' if baseline else '尚未完成当前模型完整默认推理', [baseline[-1].evidence_id] if baseline else []),
            ('threshold', '阈值对比与观察', 'threshold' in valid, '同模型、同帧的阈值对比已保存' if 'threshold' in valid else '请完成当前阈值运行并保存同帧观察', [valid['threshold']['evidence_id']] if 'threshold' in valid else []),
            ('occlusion', '实际遮挡对比与观察', 'occlusion' in valid, '默认阈值下实际遮挡推理与观察已保存' if 'occlusion' in valid else '请完成实际遮挡推理并保存同帧观察', [valid['occlusion']['evidence_id']] if 'occlusion' in valid else []),
            ('questions', '实验理解', correct / 5, f'{correct}/5 题正确', [ev.id] if ev else []),
        ]
        items = [{'id': key, 'name': name, 'max_score': c['weights'][key], 'score': round(c['weights'][key] * float(fraction), 2), 'reason': reason, 'evidence_ids': ids} for key, name, fraction, reason, ids in definitions]
        blockers = [reason for key, name, fraction, reason, ids in definitions[:3] if not fraction]
        if not answered:
            blockers.append('请完成五道实验理解题')
        if db.scalar(select(PerceptionJob.id).where(PerceptionJob.session_id == s.id, PerceptionJob.status.in_(ACTIVE)).limit(1)):
            blockers.append('请等待后台任务完成或取消')
        total = round(sum(i['score'] for i in items), 2)
        reasons = list(blockers)
        if total < c['pass_score']:
            reasons.append(f"总分 {total} < {c['pass_score']}")
        return {'total': total, 'max_score': 100, 'items': items}, {'completed': not blockers, 'can_submit': not blockers, 'passed': not blockers and total >= c['pass_score'], 'reasons': reasons, 'blocking_reasons': blockers}

    def refresh_answers(self, db, s):
        score, acceptance = self.score(db, s)
        for step in s.steps:
            item = next(i for i in score['items'] if i['id'] == step.step_code)
            complete = bool(item['evidence_ids'])
            if step.step_code == 'questions':
                saved = {a.question_id for a in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == s.id)) if a.answer_text.strip()}
                complete = {q['id'] for q in frozen_course(db, s, self.settings)['answers']}.issubset(saved)
            if complete and item['evidence_ids']:
                self.finish(db, s, step.step_code, db.get(Evidence, item['evidence_ids'][-1]))
            else:
                step.status, step.evidence_id, step.completed_at = 'PENDING', None, None
        s.score_preview = score['total']
        s.status = 'SUBMITTABLE' if acceptance['can_submit'] else 'RUNNING'
        db.flush()

    def verify_run(self, db, s, r):
        if sha256_json(r.snapshot_json) != r.sha256:
            raise DomainValidationError('RUN_CHANGED', '运行记录发生变化')
        j = self.job(db, s, r.job_id)
        if j.status != 'SUCCEEDED':
            raise DomainValidationError('RUN_NOT_COMPLETE', '运行未成功完成')
        self.validate_output_hashes(j, r.snapshot_json.get('file_hashes'))

    def preflight(self, db, s):
        self.idle(db, s)
        self.refresh_answers(db, s)
        score, acceptance = self.score(db, s)
        if not acceptance['can_submit']:
            raise DomainValidationError('METEOR_INCOMPLETE', '请完成完整默认推理、阈值与实际遮挡对比及答题', acceptance['blocking_reasons'])
        p = self.parameters(db, s)
        model = self.resolve_model(db, s, p['model_id'])
        data = self.course_dataset(db, s)
        self.validate_runtime(db, s)
        runs = self.current_runs(db, s)
        for r in runs:
            self.verify_run(db, s, r)
        comparisons = {}
        for value in self.comparisons(db, s):
            try:
                self.comparison_valid(db, s, value)
                comparisons[value['kind']] = value
            except (DomainValidationError, NotFoundError):
                continue
        from ..meteor_report import frame_evidence
        baseline = self.baselines(db, s)[-1]
        representative = frame_evidence(self.settings, baseline)
        frozen_comparisons = []
        for value in comparisons.values():
            a, b = self.comparison_valid(db, s, value)
            camera = b.snapshot_json.get('masked_camera') or 'CAM_FRONT_WIDE'
            frozen_comparisons.append({**value, 'views': [frame_evidence(self.settings, r, value['frame_id'], full=False, camera=camera) for r in (a, b)]})
        return {'course': public_course(frozen_course(db, s, self.settings)), 'parameters': p,
                'model': {'id': model['id'], 'sha256': model['digest'], 'manifest': public_manifest(model['manifest'])},
                'dataset': {'name': 'METEOR 完整课程片段', 'frame_count': len(data['frame_ids']), 'sha256': data['digest']},
                'runs': [run_out(r) for r in runs], 'comparisons': frozen_comparisons, 'score': score, 'acceptance': acceptance,
                'representative_frame': {k: v for k, v in representative.items() if k != 'images'},
                'representatives': representative['images']}, list(db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == s.id)))

    def overview(self, db, s):
        score, acceptance = self.score(db, s)
        p = self.parameters(db, s)
        c = frozen_course(db, s, self.settings)
        online = self.capabilities().get('worker_online', False)
        available, reason = sandbox_ready(self.settings)
        return {'session_id': s.id, 'session_status': s.status, 'revision': s.revision, 'course': public_course(c),
                'models': self.models(db, s), 'dataset': {'id': p['dataset_id'], 'name': 'METEOR 完整课程片段', 'frame_count': 147, 'frame_ids': c['frame_ids']} if p else None,
                'parameters': p, 'jobs': [job_out(j) for j in db.scalars(select(PerceptionJob).where(PerceptionJob.session_id == s.id).order_by(PerceptionJob.created_at.desc()))],
                'runs': [run_out(r) for r in self.runs(db, s) if r.kind == 'METEOR_RUN'], 'comparisons': self.comparisons(db, s),
                'score': score, 'acceptance': acceptance,
                'capabilities': {'available': available, 'reason': reason, 'model_upload_available': available,
                                 'worker_online': online, 'preview_scorable': False}}
