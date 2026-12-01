"""Synthetic business-policy fixtures only; these tests do not claim native model acceptance."""
import copy
import io
import json
import struct
import zipfile
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from PIL import Image
from app.config import Settings
from app.main import create_app
from app.models import ExperimentSession, PerceptionJob, PerceptionRun, User, Student, Submission, MeteorModelArtifact
from app.security import hash_password
from app.calibration_runtime import sha256_file, write_json
from app.meteor_course import CAMERAS, MODEL_CAMERAS, DEFAULTS, extract_model
from app.services.common import sha256_json
from app.services.meteor import MeteorService
from app.errors import DomainValidationError

ROOT = Path(__file__).resolve().parents[2]


def install_synthetic_packages(settings):
    model = settings.meteor_model_root
    model.mkdir(parents=True)
    for name in ('backbone_b4_dla_int8.engine', 'gpu_tail_int8.engine'):
        (model / name).write_bytes(b'SYNTHETIC TEST ONLY: never deserialize this file')
    write_json(model / 'calibration.json', {'fixture': 'synthetic business test'})
    manifest = {'schema_version': 1, 'semantic_contract_version': 'meteor-bevlane-v1', 'name': 'Synthetic policy fixture', 'source': 'synthetic tests only',
        'camera_order': MODEL_CAMERAS, 'files': {p.name: sha256_file(p) for p in model.iterdir()},
        'runtime': {'architecture': 'aarch64', 'tensorrt_version': '10.3.0', 'plugin_hashes': {'libmeteor_lift.so': '0' * 64, 'libdla_normalize.so': '1' * 64}},
        'tensors': {'fixture': 'synthetic tests only'}}
    write_json(model / 'model_manifest.json', manifest)
    data = settings.meteor_dataset_root
    data.mkdir(parents=True)
    write_json(data / 'manifest.json', {'frames': [{'frame': i} for i in range(147)]})
    write_json(data / 'course_manifest.json', {'schema_version': 1, 'frame_count': 147, 'frame_ids': list(range(147)),
        'source_manifest_sha256': sha256_file(data / 'manifest.json'), 'files': {'manifest.json': sha256_file(data / 'manifest.json')}})


@pytest.fixture
def meteor(tmp_path):
    settings = Settings(environment='test', database_url=f'sqlite:///{tmp_path}/test.db', data_root=tmp_path / 'data',
        config_root=ROOT / 'configs', bag_job_root=tmp_path / 'bags', report_pdf_enabled=False, demo_bootstrap=True,
        meteor_enabled=True, meteor_model_root=tmp_path / 'models/course', meteor_dataset_root=tmp_path / 'data/meteor/course',
        meteor_runtime_bin=tmp_path / 'bin/meteor_teaching', meteor_plugin_root=tmp_path / 'lib', meteor_free_disk_bytes=256 * 1024**2)
    install_synthetic_packages(settings)
    settings.meteor_runtime_bin.parent.mkdir(parents=True)
    settings.meteor_runtime_bin.write_bytes(b'SYNTHETIC TEST ONLY: not executable')
    helper = tmp_path / 'synthetic-helper'; helper.write_bytes(b'SYNTHETIC TEST ONLY')
    write_json(settings.meteor_runtime_bin.parent.parent / 'sandbox-ready.json', {
        'ready': True, 'runtime_sha256': sha256_file(settings.meteor_runtime_bin), 'helper_path': str(helper), 'helper_sha256': sha256_file(helper),
        'tests': {k: True for k in ('namespace', 'platform_files_hidden', 'network_isolated', 'output_writable')}})
    app = create_app(settings)
    with TestClient(app) as client:
        def login(username, password):
            response = client.post('/api/v1/auth/login', json={'username': username, 'password': password})
            assert response.status_code == 200, response.text
            return {'Authorization': 'Bearer ' + response.json()['access_token']}
        headers = login('student01', 'Student01!')
        teacher = login('teacher01', 'Teacher01!')
        with app.state.session_factory() as db:
            user = User(username='meteor-other', display_name='Other', password_hash=hash_password('OtherTest01!'), role='student', enabled=True)
            db.add(user); db.flush()
            db.add(Student(user_id=user.id, student_no='meteor-other', class_name='synthetic tests'))
            db.commit()
        other = login('meteor-other', 'OtherTest01!')
        yield client, app, settings, headers, teacher, other


def session(env, headers=None):
    client, app, settings, h, *_ = env
    headers = headers or h
    response = client.post('/api/v1/experiments/EXP10/sessions', json={}, headers=headers)
    assert response.status_code == 200, response.text
    sid = response.json()['id']
    base = f'/api/v1/sessions/{sid}/meteor'
    response = client.post(base + '/preset', json={}, headers=headers)
    assert response.status_code == 200, response.text
    return sid, base, response.json()


def enqueue(env, base, mode='baseline', mask=None):
    client, app, settings, h, *_ = env
    current = client.get(base, headers=h).json()
    payload = {'revision': current['revision'], 'mode': mode}
    if mask:
        payload['masked_camera'] = mask
    response = client.post(base + '/runs', json=payload, headers=h)
    assert response.status_code == 200, response.text
    return response.json()['id']


def synthetic_result(env, jid, count=147):
    client, app, settings, *_ = env
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, jid)
        p = copy.deepcopy(job.payload_json)
    directory = settings.data_root / 'perception/jobs' / jid
    native = directory / 'native'
    native.mkdir(parents=True, exist_ok=True)
    image = native / 'fixture.png'
    Image.new('RGB', (32, 20), (21, 67, 90)).save(image)
    cloud = native / 'fixture.bin'; cloud.write_bytes(b'\x00' * 16)
    files = {str(image): sha256_file(image), str(cloud): sha256_file(cloud)}
    assets = {'cameras': {camera: {key: 'fixture.png' for key in ('rgb', 'overlay', 'depth', 'segmentation', 'overlay_2d', 'overlay_3d', 'overlay_path')} for camera in CAMERAS},
        **{key: 'fixture.png' for key in ('bev', 'bev_semantic', 'bev_full_semantic', 'bev_risk', 'occupancy_preview')}, 'occupancy_binary': 'fixture.bin'}
    frames = []
    for index, fid in enumerate(p['dataset']['frame_ids'][:count]):
        path = native / f'frame-{fid}.json'
        write_json(path, {'frame_id': fid, 'index': index, 'assets': assets, 'boxes': [], 'traffic_light': {'state': 'unknown'},
            'asset_hashes': {'fixture.png': files[str(image)], 'fixture.bin': files[str(cloud)]}})
        digest = sha256_file(path)
        frames.append({'id': fid, 'index': index, 'path': str(path), 'sha256': digest})
        files[str(path)] = digest
    write_json(directory / 'live.json', {'version': 1, 'completed_frames': count, 'total_frames': 147,
        'frames': frames, 'latest': frames[-1] if frames else None, 'scorable': False})
    return {'completed': count == 147, 'frame_ids': p['dataset']['frame_ids'][:count], 'frames': frames, 'file_hashes': files,
        'model_digest': p['model_digest'], 'dataset_digest': p['dataset_digest'], 'parameters': p['parameters'], 'mode': p['mode'], 'masked_camera': p['masked_camera'],
        'metrics': {'frame_count': count}, 'identity': {'runtime_sha256': sha256_file(settings.meteor_runtime_bin), 'fixture': 'SYNTHETIC TEST ONLY', 'inference_mode': 'cached_logits' if p['mode'] == 'threshold' else 'native'}, 'masked_camera_applied': p['mode'] == 'occlusion', 'elapsed_sec': .01}


def complete(env, jid):
    result = synthetic_result(env, jid)
    with env[1].state.session_factory() as db:
        job = db.get(PerceptionJob, jid)
        job.status = 'RUNNING'
        MeteorService(env[2]).complete_job(db, job, result)
        return job.result_json['run_id']


def set_threshold(env, base, value=.5):
    client, _, _, h, *_ = env
    current = client.get(base, headers=h).json()
    response = client.put(base + '/parameters', json={'revision': current['revision'], 'model_id': 'course', 'values': {**DEFAULTS, 'det2d': value}}, headers=h)
    assert response.status_code == 200, response.text


def compare(env, base, kind, a, b):
    client, _, _, h, *_ = env
    current = client.get(base, headers=h).json()
    return client.post(base + '/comparisons', json={'revision': current['revision'], 'kind': kind, 'run_a': a, 'run_b': b, 'frame_id': '0',
        'observation': 'Synthetic policy test: comparison is bound to the same frame.'}, headers=h)


def test_full_evidence_submission_is_idempotent_and_readonly(meteor):
    client, app, settings, h, teacher, _ = meteor
    sid, base, overview = session(meteor)
    baseline = complete(meteor, enqueue(meteor, base))
    assert client.get(base, headers=h).json()['score']['total'] == 30
    set_threshold(meteor, base)
    variant = complete(meteor, enqueue(meteor, base, 'threshold'))
    assert compare(meteor, base, 'threshold', baseline, variant).status_code == 200
    occlusion = complete(meteor, enqueue(meteor, base, 'occlusion', 'CAM_FRONT_WIDE'))
    assert compare(meteor, base, 'occlusion', baseline, occlusion).status_code == 200
    assert client.get(base, headers=h).json()['score']['total'] == 80
    assert not client.get(base, headers=h).json()['acceptance']['can_submit']
    wrong = client.put(f'/api/v1/sessions/{sid}/answers', headers=h, json={'answers': [
        {'question_id': q, 'answer_text': a} for q, a in [('inference', 'a'), ('bev', 'a'), ('threshold', 'b'), ('occlusion', 'a'), ('evidence', 'a')]]})
    assert wrong.status_code == 200
    assert client.get(base, headers=h).json()['score']['total'] == 80
    assert client.get(base, headers=h).json()['acceptance']['passed']
    response = client.put(f'/api/v1/sessions/{sid}/answers', headers=h, json={'answers': [
        {'question_id': q, 'answer_text': a} for q, a in [('inference', 'b'), ('bev', 'c'), ('threshold', 'a'), ('occlusion', 'b'), ('evidence', 'c')]]})
    assert response.status_code == 200, response.text
    current = client.get(base, headers=h).json()
    assert current['score']['total'] == 100 and current['acceptance']['can_submit']
    response = client.post(f'/api/v1/sessions/{sid}/submit', headers=h)
    assert response.status_code == 200, response.text
    repeated = client.post(f'/api/v1/sessions/{sid}/submit', headers=h)
    assert repeated.status_code == 200 and repeated.json()['id'] == response.json()['id']
    assert client.post(base + '/runs', headers=h, json={'revision': current['revision'], 'mode': 'baseline'}).status_code == 409
    with app.state.session_factory() as db:
        submission = db.get(Submission, response.json()['id'])
        snapshot = copy.deepcopy(submission.snapshot_json)
        assert snapshot['meteor']['model']['id'] == 'course'
        assert len(snapshot['meteor']['representatives']) == 8
        assert len(snapshot['meteor']['comparisons']) == 2
        assert all(len(c['views']) == 2 and all(len(v['images']) == 3 for v in c['views']) for c in snapshot['meteor']['comparisons'])
        # Frozen reports survive later changes to the source display material.
        job_id = db.get(PerceptionRun, baseline).job_id
        (settings.data_root / 'perception/jobs' / job_id / 'native/fixture.png').write_bytes(b'changed after immutable submission')
        from app.services.report import ReportService
        generated = ReportService(settings).generate(db, submission)
        assert generated.status == 'READY'
        assert '完整默认推理' in Path(generated.html_path).read_text()
        assert Path(generated.html_path).read_text().count('data:image/jpeg;base64,') == 20
        assert submission.snapshot_json == snapshot
    teacher_view = client.get(f'/api/v1/teacher/sessions/{sid}', headers=teacher)
    assert teacher_view.status_code == 200, teacher_view.text
    assert teacher_view.json()['meteor']['score']['total'] == 100
    assert client.post(base + '/retry', headers=h, json={}).status_code == 200


def test_strict_parameters_ownership_and_partial_outputs(meteor):
    client, app, settings, h, _, other = meteor
    sid, base, overview = session(meteor)
    assert client.get(base, headers=other).status_code == 403
    assert client.post(base + '/runs', headers=h, json={'revision': overview['revision'], 'mode': 'baseline', 'command': 'anything'}).status_code == 422
    assert client.put(base + '/parameters', headers=h, json={'revision': overview['revision'], 'model_id': 'course', 'values': {**DEFAULTS, 'det2d': .333}}).status_code == 422
    assert client.put(base + '/parameters', headers=h, json={'revision': overview['revision'] - 1, 'model_id': 'course', 'values': DEFAULTS}).status_code == 409
    jid = enqueue(meteor, base)
    partial = synthetic_result(meteor, jid, 1)
    assert client.get(base + f'/jobs/{jid}/frames/0', headers=h).status_code == 200
    with app.state.session_factory() as db:
        with pytest.raises(DomainValidationError, match='147'):
            MeteorService(settings).complete_job(db, db.get(PerceptionJob, jid), partial)
    assert client.get(base, headers=h).json()['score']['total'] == 0
    assert client.post(f'/api/v1/sessions/{sid}/submit', headers=h).status_code in (409, 422)
    assert client.post(base + f'/jobs/{jid}/cancel', json={}, headers=h).json()['status'] == 'CANCELLED'
    with app.state.session_factory() as db:
        assert db.scalar(select(PerceptionRun).where(PerceptionRun.job_id == jid)) is None


def test_stream_first_message_auth_assets_and_password_revocation(meteor):
    from starlette.websockets import WebSocketDisconnect
    client, app, settings, h, _, other = meteor
    sid, base, _ = session(meteor)
    jid = enqueue(meteor, base)
    synthetic_result(meteor, jid, 1)
    url = f'/ws/sessions/{sid}/meteor/{jid}'
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(url) as ws:
            ws.send_json({'type': 'auth', 'token': other['Authorization'].split()[1]})
            ws.receive_json()
    with client.websocket_connect(url) as ws:
        ws.send_json({'type': 'auth', 'token': h['Authorization'].split()[1]})
        assert ws.receive_json()['type'] == 'ready'
        assert ws.receive_json()['type'] == 'status'
        message = ws.receive_json()
        assert message['type'] == 'frame' and message['frame']['frame_id'] == '0'
        assert not message['frame']['scorable']
        asset = message['frame']['assets']['bev']
        assert client.get(asset, headers=h).status_code == 200
        assert client.get(asset, headers=other).status_code == 403
        assert client.get(asset).status_code == 401
        ws.send_json({'type': 'ack', 'frame_id': '0'})
    (settings.data_root / 'perception/jobs' / jid / 'native/fixture.png').write_bytes(b'tampered')
    assert client.get(asset, headers=h).status_code == 422
    with app.state.session_factory() as db:
        u = db.scalar(select(User).where(User.username == 'student01'))
        u.must_change_password = True
        db.commit()
    assert client.get(base, headers=h).status_code == 403
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(url) as ws:
            ws.send_json({'type': 'auth', 'token': h['Authorization'].split()[1]})
            ws.receive_json()


def zip_model(root, extra=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for path in root.iterdir():
            archive.write(path, path.name)
        if extra:
            archive.writestr(extra, 'not permitted')
    return buffer.getvalue()


def test_model_import_personal_and_requires_isolated_check(meteor):
    client, app, settings, h, _, other = meteor
    sid, base, _ = session(meteor)
    body = zip_model(settings.meteor_model_root)
    response = client.post(base + '/models?name=Personal', content=body, headers={**h, 'Content-Type': 'application/zip'})
    assert response.status_code == 200, response.text
    jid = response.json()['id']
    own = client.get(base + '/models', headers=h).json()
    personal = next(m for m in own if m['source'] == 'upload')
    assert personal['status'] == 'CHECKING'
    checked_output = synthetic_result(meteor, jid, 1)
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, jid)
        assert job.kind == 'METEOR_MODEL_CHECK'
        assert job.status == 'QUEUED'
        with pytest.raises(DomainValidationError, match='实际引擎'):
            MeteorService(settings).complete_job(db, job, {'compatible': True, 'model_digest': job.payload_json['model_digest']})
        MeteorService(settings).complete_job(db, job, {'compatible': True, 'model_digest': job.payload_json['model_digest'], 'smoke_frame_count': 1, 'identity': {'runtime_sha256': sha256_file(settings.meteor_runtime_bin), 'fixture': 'SYNTHETIC CHECK ONLY'}, 'file_hashes': checked_output['file_hashes']})
    own = client.get(base + '/models', headers=h).json()
    assert next(m for m in own if m['id'] == personal['id'])['status'] == 'READY'
    _, other_base, other_state = session(meteor, other)
    assert all(m['id'] != personal['id'] for m in client.get(other_base + '/models', headers=other).json())
    response = client.put(other_base + '/parameters', headers=other, json={'revision': other_state['revision'], 'model_id': personal['id'], 'values': DEFAULTS})
    assert response.status_code == 404
    with app.state.session_factory() as db:
        model = db.get(MeteorModelArtifact, personal['id'])
        model.name = 'mutated'
        with pytest.raises(ValueError, match='immutable'):
            db.flush()


@pytest.mark.parametrize('extra', ['libevil.so', '../escape', 'script.py'])
def test_archive_rejects_extra_executable_and_traversal(meteor, extra):
    client, _, settings, h, *_ = meteor
    _, base, _ = session(meteor)
    response = client.post(base + '/models', content=zip_model(settings.meteor_model_root, extra), headers={**h, 'Content-Type': 'application/zip'})
    assert response.status_code == 422
    assert client.get(base + '/models', headers=h).json() == client.get(base, headers=h).json()['models']


def test_cancel_restart_failure_never_creates_run(meteor):
    client, app, settings, h, *_ = meteor
    _, base, _ = session(meteor)
    jid = enqueue(meteor, base)
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, jid)
        job.status = 'RUNNING'
        db.commit()
    from app.perception_worker import PerceptionWorker
    worker = PerceptionWorker(settings)
    worker.recover()
    with app.state.session_factory() as db:
        assert db.get(PerceptionJob, jid).status == 'INTERRUPTED'
        assert db.scalar(select(PerceptionRun).where(PerceptionRun.job_id == jid)) is None
    worker.engine.dispose()
    assert client.get(base, headers=h).json()['score']['total'] == 0


def test_feature_gate_and_course_data_hash(meteor):
    client, app, settings, h, *_ = meteor
    app.state.settings = settings.model_copy(update={'meteor_enabled': False})
    assert not client.get('/api/v1/experiments/EXP10/availability', headers=h).json()['enabled']
    assert client.post('/api/v1/experiments/EXP10/sessions', json={}, headers=h).status_code == 503
    app.state.settings = settings
    _, base, _ = session(meteor)
    (settings.meteor_dataset_root / 'manifest.json').write_text('{}')
    assert client.post(base + '/runs', headers=h, json={'revision': client.get(base, headers=h).json()['revision'], 'mode': 'baseline'}).status_code == 422


def test_comparison_rejects_identical_or_wrong_mode_and_tampered_assets(meteor):
    client, app, settings, h, *_ = meteor
    _, base, _ = session(meteor)
    baseline = complete(meteor, enqueue(meteor, base))
    assert compare(meteor, base, 'threshold', baseline, baseline).status_code == 422
    set_threshold(meteor, base)
    threshold_job = enqueue(meteor, base, 'threshold')
    threshold = complete(meteor, threshold_job)
    assert compare(meteor, base, 'occlusion', baseline, threshold).status_code == 422
    (settings.data_root / 'perception/jobs' / threshold_job / 'native/fixture.png').write_bytes(b'tamper')
    assert compare(meteor, base, 'threshold', baseline, threshold).status_code == 422


def test_admin_publication_is_idempotent_independent_and_selectable(meteor):
    from app.models import MeteorModelPublication
    client, app, settings, h, teacher, other = meteor
    sid, base, _ = session(meteor)
    admin_token = client.post('/api/v1/auth/login', json={'username': 'admin', 'password': 'Admin01!'}).json()['access_token']
    admin = {'Authorization': 'Bearer ' + admin_token}
    original = sha256_file(settings.meteor_model_root / 'model_manifest.json')
    uploaded = client.post(base + '/models?name=SharedModel', content=zip_model(settings.meteor_model_root), headers={**h, 'Content-Type': 'application/zip'}).json()
    model = next(m for m in client.get(base + '/models', headers=h).json() if m['source'] == 'upload')
    endpoint = base + '/models/' + model['id'] + '/publish'
    assert client.post(endpoint, json={}, headers=h).status_code == 403
    assert client.post(endpoint, json={}, headers=teacher).status_code == 403
    assert client.post(endpoint, json={}, headers=admin).status_code == 422
    checked = synthetic_result(meteor, uploaded['id'], 1)
    with app.state.session_factory() as db:
        j = db.get(PerceptionJob, uploaded['id'])
        MeteorService(settings).complete_job(db, j, {'compatible': True, 'model_digest': j.payload_json['model_digest'], 'smoke_frame_count': 1,
            'identity': {'runtime_sha256': sha256_file(settings.meteor_runtime_bin)}, 'file_hashes': checked['file_hashes']})
        private_path = Path(db.get(MeteorModelArtifact, model['id']).storage_path)
    (private_path / 'extra-unlisted.txt').write_text('must not be published')
    response = client.post(endpoint, json={}, headers=admin)
    assert response.status_code == 200, response.text
    published = response.json()
    assert client.post(endpoint, json={}, headers=admin).json() == published
    assert sha256_file(settings.meteor_model_root / 'model_manifest.json') == original
    _, other_base, state = session(meteor, other)
    models = client.get(other_base + '/models', headers=other).json()
    assert any(m['id'] == published['id'] and m['source'] == 'course' for m in models)
    assert all(m['id'] != model['id'] for m in models)
    chosen = client.put(other_base + '/parameters', headers=other, json={'revision': state['revision'], 'model_id': published['id'], 'values': DEFAULTS})
    assert chosen.status_code == 200, chosen.text
    with app.state.session_factory() as db:
        publication = db.get(MeteorModelPublication, published['id'].split(':')[1])
        assert not (Path(publication.storage_path) / 'extra-unlisted.txt').exists()
        publication.name = 'changed'
        with pytest.raises(ValueError, match='immutable'):
            db.flush()


def test_sandbox_and_runtime_identity_fail_closed(meteor):
    client, app, settings, h, *_ = meteor
    _, base, state = session(meteor)
    marker = settings.meteor_runtime_bin.parent.parent / 'sandbox-ready.json'
    original = marker.read_bytes()
    marker.write_text('{"ready":true,"helper_path":null}')
    assert not client.get('/api/v1/experiments/EXP10/availability', headers=h).json()['enabled']
    assert client.post(base + '/runs', json={'revision': state['revision'], 'mode': 'baseline'}, headers=h).status_code == 503
    assert client.post(base + '/models', content=zip_model(settings.meteor_model_root), headers={**h, 'Content-Type': 'application/zip'}).status_code == 503
    marker.write_bytes(original)
    settings.meteor_runtime_bin.write_bytes(b'CHANGED SYNTHETIC EXECUTABLE')
    assert not client.get('/api/v1/experiments/EXP10/availability', headers=h).json()['enabled']
    value = json.loads(original); value['runtime_sha256'] = sha256_file(settings.meteor_runtime_bin); write_json(marker, value)
    assert client.post(base + '/runs', json={'revision': state['revision'], 'mode': 'baseline'}, headers=h).status_code == 422


def test_cancelled_completion_and_occlusion_proof_cannot_score(meteor):
    client, app, settings, h, *_ = meteor
    _, base, _ = session(meteor)
    jid = enqueue(meteor, base)
    result = synthetic_result(meteor, jid)
    with app.state.session_factory() as stale_db:
        stale_job = stale_db.get(PerceptionJob, jid)
        assert client.post(base + f'/jobs/{jid}/cancel', json={}, headers=h).status_code == 200
        with pytest.raises(DomainValidationError):
            MeteorService(settings).complete_job(stale_db, stale_job, result)
    complete(meteor, enqueue(meteor, base))
    oid = enqueue(meteor, base, 'occlusion', 'CAM_FRONT_WIDE')
    result = synthetic_result(meteor, oid); result['masked_camera_applied'] = False
    with app.state.session_factory() as db:
        with pytest.raises(DomainValidationError):
            MeteorService(settings).complete_job(db, db.get(PerceptionJob, oid), result)
        assert db.scalar(select(PerceptionRun).where(PerceptionRun.job_id == oid)) is None


@pytest.mark.parametrize('change', ['semantics', 'hash', 'files_type', 'symlink', 'size'])
def test_archive_strict_manifest_and_resource_bounds(meteor, tmp_path, monkeypatch, change):
    from app import meteor_course
    client, app, settings, h, *_ = meteor
    _, base, _ = session(meteor)
    manifest = json.loads((settings.meteor_model_root / 'model_manifest.json').read_text())
    if change == 'semantics':
        manifest['semantic_contract_version'] = 'arbitrary-other-labels'
    elif change == 'hash':
        manifest['files']['gpu_tail_int8.engine'] = 'f' * 64
    elif change == 'files_type':
        manifest['files'] = 17
    elif change == 'size':
        monkeypatch.setattr(meteor_course, 'EXPANDED_LIMIT', 20)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr('model_manifest.json', json.dumps(manifest))
        for name in meteor_course.MODEL_FILES:
            if change == 'symlink' and name == 'calibration.json':
                info = zipfile.ZipInfo(name); info.create_system = 3; info.external_attr = (0o120777 << 16)
                z.writestr(info, '/etc/passwd')
            else:
                z.write(settings.meteor_model_root / name, name)
    response = client.post(base + '/models', content=buffer.getvalue(), headers={**h, 'Content-Type': 'application/zip'})
    assert response.status_code == 422, response.text
    assert len(client.get(base + '/models', headers=h).json()) == 1


def test_exp10_enrollment_isolation_and_closed_class(meteor):
    from app.models import AcademicTerm, TeachingClass, Enrollment
    client, app, settings, h, teacher, other = meteor
    with app.state.session_factory() as db:
        owner = db.scalar(select(Student).join(User).where(User.username == 'student01'))
        outsider = db.scalar(select(Student).join(User).where(User.username == 'meteor-other'))
        term = AcademicTerm(code='QA-TERM', name='QA term', is_current=True)
        second_term = AcademicTerm(code='QA-TERM-2', name='QA term 2', is_current=False)
        db.add_all([term, second_term]); db.flush()
        a = TeachingClass(term_id=term.id, code='A', name='QA A'); b = TeachingClass(term_id=second_term.id, code='B', name='QA B')
        db.add_all([a, b]); db.flush()
        ea = Enrollment(student_id=owner.id, term_id=term.id, teaching_class_id=a.id)
        eb = Enrollment(student_id=owner.id, term_id=second_term.id, teaching_class_id=b.id)
        foreign = Enrollment(student_id=outsider.id, term_id=term.id, teaching_class_id=a.id)
        db.add_all([ea, eb, foreign]); db.commit()
        aid, bid, foreign_id = ea.id, eb.id, foreign.id
        class_id = a.id
    first = client.post('/api/v1/experiments/EXP10/sessions', headers=h, json={'enrollment_id': aid})
    second = client.post('/api/v1/experiments/EXP10/sessions', headers=h, json={'enrollment_id': bid})
    assert first.status_code == second.status_code == 200
    assert first.json()['id'] != second.json()['id']
    assert first.json()['teaching_context']['class_name'] == 'QA A'
    assert second.json()['teaching_context']['class_name'] == 'QA B'
    assert client.post('/api/v1/experiments/EXP10/sessions', headers=h, json={'enrollment_id': foreign_id}).status_code == 422
    with app.state.session_factory() as db:
        db.get(TeachingClass, class_id).archived = True; db.commit()
    assert client.post('/api/v1/experiments/EXP10/sessions', headers=h, json={'enrollment_id': aid}).status_code == 422
    assert client.get(f'/api/v1/teacher/sessions/{first.json()["id"]}', headers=teacher).status_code == 200
    assert client.post('/api/v1/experiments/EXP09/sessions', json={}, headers=h).status_code == 404


@pytest.mark.parametrize('stage', ['upload', 'extract'])
def test_import_cleans_up_when_concurrent_work_uses_disk_reserve(meteor, monkeypatch, stage):
    from app import meteor_course
    from collections import namedtuple
    client, app, settings, h, *_ = meteor
    _, base, _ = session(meteor)
    calls = {}
    Usage = namedtuple('Usage', 'total used free')
    def shrinking_disk(path):
        kind = 'upload' if Path(path).name == 'uploads' else 'extract'
        calls[kind] = calls.get(kind, 0) + 1
        free = 0 if kind == stage and calls[kind] >= 2 else 8 * 1024**3
        return Usage(16 * 1024**3, 16 * 1024**3 - free, free)
    monkeypatch.setattr(meteor_course.shutil, 'disk_usage', shrinking_disk)
    response = client.post(base + '/models', content=zip_model(settings.meteor_model_root), headers={**h, 'Content-Type': 'application/zip'})
    assert response.status_code == 422, response.text
    assert response.json()['code'] == 'MODEL_DISK_SPACE'
    assert not list((settings.data_root / 'meteor/uploads').glob('*.part'))
    assert not list((settings.data_root / 'meteor/models').glob('*'))
    assert len(client.get(base + '/models', headers=h).json()) == 1


def test_disabled_gate_still_allows_cancel_and_worker_fails_closed(meteor):
    from app.perception_worker import PerceptionWorker
    client, app, settings, h, *_ = meteor
    _, base, _ = session(meteor)
    jid = enqueue(meteor, base)
    disabled = settings.model_copy(update={'meteor_enabled': False})
    app.state.settings = disabled
    assert client.post(base + f'/jobs/{jid}/cancel', json={}, headers=h).json()['status'] == 'CANCELLED'
    app.state.settings = settings
    jid = enqueue(meteor, base)
    worker = PerceptionWorker(disabled)
    assert worker.run_once()
    with app.state.session_factory() as db:
        assert db.get(PerceptionJob, jid).status == 'FAILED'
        assert db.scalar(select(PerceptionRun).where(PerceptionRun.job_id == jid)) is None
    worker.engine.dispose()


def test_completed_frame_json_remains_bounded(meteor):
    client, app, settings, h, *_ = meteor
    _, base, _ = session(meteor)
    jid = enqueue(meteor, base)
    result = synthetic_result(meteor, jid)
    record = result['frames'][0]
    path = Path(record['path']); frame = json.loads(path.read_text())
    frame['oversized'] = 'x' * (2 * 1024**2)
    write_json(path, frame)
    record['sha256'] = result['file_hashes'][str(path)] = sha256_file(path)
    with app.state.session_factory() as db:
        with pytest.raises(DomainValidationError, match='过大'):
            MeteorService(settings).complete_job(db, db.get(PerceptionJob, jid), result)
        assert db.scalar(select(PerceptionRun).where(PerceptionRun.job_id == jid)) is None


def test_report_uses_chinese_fields_and_distinguishes_absent_traffic():
    from app.meteor_report import traffic_display, report_context
    assert traffic_display({}) == '暂无结果'
    assert traffic_display({'available': True, 'probabilities': [.9, .03, .03, .04]}).startswith('无相关信号')
    assert traffic_display({'available': True, 'probabilities': [.01, .02, .02, .95]}).startswith('红灯')
    assert traffic_display({'available': True, 'probabilities': [.9, .9, .9, .9]}) == '暂无结果'
    raw = {'runs': [{'mode': 'threshold', 'parameters': DEFAULTS, 'metrics': {'raw_inferred_frames': 147, 'raw_reused_frames': 0}}]}
    shown = report_context(raw)
    assert all('复用完整' not in value for _, value in shown['runs'][0]['metric_rows'])
    assert 'threshold_text' not in raw['runs'][0]
    assert '|tojson' not in (ROOT / 'backend/app/templates/exp10_report.html.j2').read_text()


@pytest.mark.parametrize('change', ['entries', 'directory_size', 'directory_offset', 'multi_disk', 'comment', 'zip64', 'zip64_max_comment'])
def test_archive_rejects_unbounded_directory_before_zipfile_parsing(tmp_path, monkeypatch, change):
    from app import meteor_course
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name in meteor_course.MODEL_FILES | {'model_manifest.json'}:
            archive.writestr(name, b'synthetic archive metadata test')
    payload = bytearray(buffer.getvalue())
    end = payload.rfind(b'PK\x05\x06')
    if change == 'entries':
        struct.pack_into('<HH', payload, end + 8, 65535, 65535)
    elif change == 'directory_size':
        struct.pack_into('<L', payload, end + 12, 64 * 1024 + 1)
    elif change == 'directory_offset':
        struct.pack_into('<L', payload, end + 16, 0xffffffff)
    elif change == 'multi_disk':
        struct.pack_into('<H', payload, end + 4, 1)
    elif change == 'comment':
        struct.pack_into('<H', payload, end + 20, 65535)
    else:
        # Python considers this locator even when the normal EOCD has no ZIP64 sentinels.
        payload[end - 20:end - 16] = b'PK\x06\x07'
        if change == 'zip64_max_comment':
            struct.pack_into('<H', payload, end + 20, 65535)
            payload.extend(b'x' * 65535)
    path = tmp_path / 'model.zip'
    path.write_bytes(payload)
    def never_parse(*args, **kwargs):
        pytest.fail('Untrusted central directory was parsed before its bounds were checked')
    monkeypatch.setattr(meteor_course.zipfile, 'ZipFile', never_parse)
    with pytest.raises(DomainValidationError, match='中央目录'):
        extract_model(path, tmp_path / 'expanded')
    assert not (tmp_path / 'expanded').exists()


def test_interrupted_index_api_and_socket_keep_session_viewable(meteor):
    client, app, settings, h, *_ = meteor
    sid, base, _ = session(meteor)
    jid = enqueue(meteor, base)
    synthetic_result(meteor, jid, 1)
    path = settings.data_root / 'perception/jobs' / jid / 'live.json'
    live = json.loads(path.read_text()); live['completed_frames'] = 9
    write_json(path, live)
    with app.state.session_factory() as db:
        db.get(PerceptionJob, jid).status = 'INTERRUPTED'
        db.commit()
    response = client.get(base + f'/jobs/{jid}/frames', headers=h)
    assert response.status_code == 200, response.text
    value = response.json()
    assert value['completed_frames'] == 1 and value['partial_unavailable'] is True
    assert value['scorable'] is False and '不能计分' in value['partial_message']
    assert client.get(base, headers=h).status_code == 200
    assert client.get(base, headers=h).json()['score']['total'] == 0
    with client.websocket_connect(f'/ws/sessions/{sid}/meteor/{jid}') as ws:
        ws.send_json({'type': 'auth', 'token': h['Authorization'].split()[1]})
        assert ws.receive_json()['type'] == 'ready'
        status = ws.receive_json()
        assert status['type'] == 'status' and status['partial_unavailable'] is True and status['scorable'] is False
        assert ws.receive_json()['frame_id'] == '0'
        ws.send_json({'type': 'ack', 'frame_id': '0'})
        assert ws.receive_json()['type'] == 'finished'
