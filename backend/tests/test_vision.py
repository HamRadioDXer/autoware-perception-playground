"""EXP07 public policy tests; lightweight trusted job fixtures replace GPU execution only."""
import copy
import hashlib
import json
import uuid
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from test_calibration import env
from app.errors import DomainValidationError
from app.models import ExperimentSession, PerceptionDataset, PerceptionJob, PerceptionRun, Student, User, VisionImage, VisionDatasetVersion
from app.security import hash_password
from app.services.calibration import file_hash
from app.services.vision import VisionService, split_images
from app.vision_course import prepare_course


@pytest.fixture
def vision(env, monkeypatch):
    client, app, settings, _, student, teacher = env
    response = client.post('/api/v1/experiments/EXP07/sessions', headers=student, json={})
    assert response.status_code == 200, response.text
    sid = response.json()['id']
    base = f'/api/v1/sessions/{sid}/vision'
    response = client.post(base + '/datasets', headers=student, json={'name': '标注与数据划分测试'})
    assert response.status_code == 200, response.text
    did = response.json()['id']
    # Imported original images are trusted fixture inputs. All annotation, version,
    # training requests, assessment and submission still go through public APIs.
    root = settings.data_root / 'perception' / 'fixture' / did
    root.mkdir(parents=True)
    with app.state.session_factory() as db:
        ds = db.get(PerceptionDataset, did)
        ds.status = 'READY'
        ds.manifest_json = {**ds.manifest_json, 'classes': [{'id': 0, 'name': '路锥'}]}
        for index in range(20):
            from PIL import Image
            path = root / f'{index}.png'
            Image.new('RGB', (40, 30), (index * 11, 40, 80)).save(path)
            db.add(VisionImage(id=f'{did}-{index:02d}', dataset_id=did, name=path.name, path=str(path), sha256=file_hash(path),
                pixel_sha256=hashlib.sha256(f'pixels-{index}'.encode()).hexdigest(), width=40, height=30,
                revision=1, status='labelled', boxes_json=[{'id': 'box1', 'class_id': 0, 'x1': .1, 'y1': .1, 'x2': .7, 'y2': .8}],
                source_json={}, excluded=False))
        db.commit()
    official = root / 'official-fixture.pt'
    official.write_bytes(b'trusted runtime fixture, never used for actual inference')
    original_resolver = VisionService.resolve_model
    def resolver(self, db, session, model_id):
        if model_id == 'official-yolo26n':
            return str(official), file_hash(official), None
        return original_resolver(self, db, session, model_id)
    monkeypatch.setattr(VisionService, 'resolve_model', resolver)
    return client, app, settings, sid, student, teacher, base, did


def current(ctx):
    client, _, _, _, headers, _, base, did = ctx
    response = client.get(base, headers=headers)
    assert response.status_code == 200, response.text
    return next(d for d in response.json()['datasets'] if d['id'] == did)


def freeze(ctx):
    client, _, _, _, headers, _, base, did = ctx
    response = client.post(base + f'/datasets/{did}/versions', headers=headers, json={'revision': current(ctx)['revision']})
    assert response.status_code == 200, response.text
    return response.json()


def complete_job(ctx, kind, *, version_id=None, model_id=None, result_change=None):
    client, app, settings, sid, headers, _, base, did = ctx
    request = {'kind': kind, 'dataset_id': did, 'revision': current(ctx)['revision'], 'parameters': {'epochs': 1}}
    if version_id:
        request['version_id'] = version_id
    if model_id:
        request['model_id'] = model_id
    response = client.post(base + '/jobs', headers=headers, json=request)
    assert response.status_code == 200, response.text
    jid = response.json()['id']
    with app.state.session_factory() as db:
        job = db.get(PerceptionJob, jid)
        payload = job.payload_json
        directory = settings.data_root / 'perception' / 'jobs' / jid
        directory.mkdir(parents=True)
        proof = directory / 'proof.json'
        proof.write_text('{}')
        hashes = {str(proof): file_hash(proof)}
        result = {'kind': job.kind, 'request_digest': payload['request_digest'], 'file_hashes': hashes,
                  'artifacts': {'proof.json': str(proof)}, 'runtime': {'source': 'TRUSTED_POLICY_TEST_FIXTURE'}}
        for key in ('dataset_digest', 'annotation_digest', 'parameter_digest', 'model_sha256'):
            if key in payload:
                result[key] = payload[key]
        if kind in ('train', 'evaluate'):
            split = 'val' if kind == 'train' else 'test'
            result.update(evaluation_split=split, class_names=payload['classes'],
                          frames=[{'id': f['id'], 'width': f['width'], 'height': f['height'], 'detections': []} for f in payload['frames'] if f['split'] == split],
                          metrics={'precision': .2, 'recall': .1, 'map50': .1, 'map50_95': .05})
            if kind == 'train':
                weights = directory / 'best.pt'
                weights.write_bytes(b'trusted weights fixture')
                hashes[str(weights)] = file_hash(weights)
                result.update(model_path=str(weights), history=[{'epoch': 1, 'train/box_loss': 2}])
        else:
            result.update(frames=[{'id': f['id'], 'width': f['width'], 'height': f['height'], 'lanes': []} for f in payload['frames']], metrics={'processed_frames': len(payload['frames'])})
        if result_change:
            result_change(result)
        VisionService(settings).complete_job(db, job, result)
        db.commit()
        return {'id': jid, **job.result_json}


def other_student(ctx):
    client, app, _, _, _, _, _, _ = ctx
    with app.state.session_factory() as db:
        user = User(username='vision_other', display_name='另一学生', role='student', password_hash=hash_password('Other123!'))
        db.add(user); db.flush()
        db.add(Student(user_id=user.id, student_no='VISION-OTHER', class_name='测试班'))
        db.commit()
    response = client.post('/api/v1/auth/login', json={'username': 'vision_other', 'password': 'Other123!'})
    return {'Authorization': 'Bearer ' + response.json()['access_token']}


def test_annotations_conflict_validation_and_owned_images(vision):
    client, _, _, _, headers, teacher, base, did = vision
    images = client.get(base + f'/datasets/{did}/images', headers=headers).json()
    image = images[0]
    endpoint = base + f'/images/{image["id"]}/annotations'
    payload = {'revision': 1, 'status': 'empty', 'boxes': []}
    response = client.put(endpoint, headers=headers, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()['revision'] == 2 and response.json()['status'] == 'empty'
    assert client.put(endpoint, headers=headers, json=payload).status_code == 409
    box = {'id': 'box', 'class_id': 0, 'x1': .2, 'y1': .2, 'x2': .8, 'y2': .9}
    assert client.put(endpoint, headers=headers, json={'revision': 2, 'status': 'empty', 'boxes': [box]}).status_code == 422
    assert client.put(endpoint, headers=headers, json={'revision': 2, 'status': 'labelled', 'boxes': [{**box, 'x2': .1}]}).status_code == 422
    assert client.put(endpoint, headers=headers, json={'revision': 2, 'status': 'labelled', 'boxes': [{**box, 'class_id': 1}]}).status_code == 422
    assert client.put(endpoint, headers=headers, json={**payload, 'revision': 2, 'score': 70}).status_code == 422
    outsider = other_student(vision)
    assert client.get(base + f'/images/{image["id"]}/content', headers=outsider).status_code == 403
    assert client.put(endpoint, headers=outsider, json={**payload, 'revision': 2}).status_code == 403
    assert client.put(endpoint, headers=teacher, json={**payload, 'revision': 2}).status_code == 403


def test_freeze_determinism_revisions_and_no_test_migration(vision):
    client, app, settings, sid, headers, _, base, did = vision
    version = freeze(vision)
    repeated = freeze(vision)
    assert version['id'] == repeated['id']
    assert sum(version['counts'].values()) == 20
    with app.state.session_factory() as db:
        first = db.get(VisionDatasetVersion, version['id'])
        original = {f['id']: f['split'] for f in first.snapshot_json['frames']}
        assert all(version['counts'][key] >= count for key,count in [('train',5),('val',2),('test',2)])
    images = client.get(base + f'/datasets/{did}/images', headers=headers).json()
    image = images[0]
    changed = client.put(base + f'/images/{image["id"]}/annotations', headers=headers, json={'revision': image['revision'], 'status': 'labelled', 'boxes': [{**image['boxes'][0], 'x1': .15}]})
    assert changed.status_code == 200, changed.text
    response = client.post(base + '/jobs', headers=headers, json={'kind': 'train', 'dataset_id': did, 'revision': current(vision)['revision'], 'version_id': version['id']})
    assert response.status_code == 409 and 'VISION_VERSION_STALE' in response.text
    second = freeze(vision)
    with app.state.session_factory() as db:
        snapshot = db.get(VisionDatasetVersion, second['id']).snapshot_json
        assert original == {f['id']: f['split'] for f in snapshot['frames']}
        assert db.get(VisionDatasetVersion, version['id']).sha256 == version['sha256']


def test_insufficient_duplicate_and_empty_labels_never_train(vision):
    client, app, _, _, headers, _, base, did = vision
    with app.state.session_factory() as db:
        images = list(db.scalars(select(VisionImage).where(VisionImage.dataset_id == did)))
        images[1].pixel_sha256 = images[0].pixel_sha256
        db.commit()
    response = client.post(base + f'/datasets/{did}/versions', headers=headers, json={'revision': 1})
    assert response.status_code == 422 and 'INSUFFICIENT_IMAGES' in response.text
    with app.state.session_factory() as db:
        images = list(db.scalars(select(VisionImage).where(VisionImage.dataset_id == did)))
        images[1].pixel_sha256 = 'unique-again'
        for image in images:
            image.status, image.boxes_json = 'empty', []
        db.commit()
    response = client.post(base + f'/datasets/{did}/versions', headers=headers, json={'revision': 1})
    assert response.status_code == 422 and 'EMPTY_CLASS' in response.text
    assert client.post(base + '/jobs', headers=headers, json={'kind': 'train', 'dataset_id': did, 'revision': 1, 'path': '/tmp/fake.pt'}).status_code == 422


def test_grouped_split_duplicate_and_near_content_are_not_shared(env):
    settings = env[2]
    course = prepare_course(settings)
    images = [SimpleNamespace(id=str(i), pixel_sha256=str(i), source_json={}, split=None, boxes_json=[{'class_id': 0}]) for i in range(30)]
    images[1].pixel_sha256 = images[0].pixel_sha256
    images[2].source_json = {'dhash': '0123456789abcdef'}
    images[3].source_json = {'dhash': '0123456789abcdee'}
    first = split_images(images, course)
    assert first == split_images(images, course)
    assert first['0'] == first['1'] and first['2'] == first['3']
    images[0].split, images[1].split = 'train', 'test'
    with pytest.raises(DomainValidationError) as failure:
        split_images(images, course)
    assert failure.value.code == 'SPLIT_LEAKAGE'


def test_independent_test_wrong_split_or_metrics_cannot_complete(vision):
    version = freeze(vision)
    trained = complete_job(vision, 'train', version_id=version['id'])
    with pytest.raises(DomainValidationError) as failure:
        complete_job(vision, 'evaluate', version_id=version['id'], model_id=trained['model_id'], result_change=lambda r: r.update(evaluation_split='train'))
    assert failure.value.code == 'RESULT_INCOMPLETE'
    client, app, _, sid, headers, _, base, _ = vision
    with app.state.session_factory() as db:
        for job in db.scalars(select(PerceptionJob).where(PerceptionJob.session_id == sid, PerceptionJob.status == 'QUEUED')):
            job.status = 'FAILED'
        db.commit()
    with pytest.raises(DomainValidationError) as failure:
        complete_job(vision, 'evaluate', version_id=version['id'], model_id=trained['model_id'], result_change=lambda r: r['metrics'].update(map50=float('nan')))
    assert failure.value.code == 'INVALID_METRICS'
    assert client.post(f'/api/v1/sessions/{sid}/submit', headers=headers).status_code == 422


def ready_assessment(ctx):
    version = freeze(ctx)
    trained = complete_job(ctx, 'train', version_id=version['id'])
    evaluated = complete_job(ctx, 'evaluate', version_id=version['id'], model_id=trained['model_id'])
    lane = complete_job(ctx, 'lane')
    client, _, _, sid, headers, _, base, did = ctx
    frame = client.get(base + f'/runs/{lane["run_id"]}', headers=headers).json()['snapshot']['frames'][0]['id']
    request = {'model_id': trained['model_id'], 'evaluation_run_id': evaluated['run_id'], 'lane_run_id': lane['run_id'], 'lane_frame_id': frame, 'observation': '测试样例无可见车道线，本次输出为空，需更换道路场景'}
    response = client.post(base + '/assess', headers=headers, json=request)
    assert response.status_code == 200, response.text
    from app.config import load_yaml
    course = load_yaml(ctx[2].rule_file('EXP07'))
    response = client.put(f'/api/v1/sessions/{sid}/answers', headers=headers, json={'answers': [{'question_id': q['id'], 'answer_text': q.get('correct', '独立测试召回率偏低，应补充小目标和逆光样本')} for q in course['answers']]})
    assert response.status_code == 200, response.text
    return version, trained, request


def test_own_data_poor_metrics_can_submit_but_final_grade_is_pending(vision):
    client, app, _, sid, headers, teacher, base, _ = vision
    ready_assessment(vision)
    overview = client.get(base, headers=headers).json()
    assert overview['score']['total'] == 70 and overview['acceptance']['completed']
    assert overview['acceptance']['passed'] is None
    response = client.post(f'/api/v1/sessions/{sid}/submit', headers=headers)
    assert response.status_code == 200, response.text
    submission = response.json()
    assert submission['auto_score'] == 70 and submission['final_score'] is None
    detail = client.get(f'/api/v1/teacher/sessions/{sid}', headers=teacher)
    assert detail.status_code == 200, detail.text
    assert detail.json()['vision_review']['review_status'] == 'pending'
    with app.state.session_factory() as db:
        from app.models import Submission
        snapshot = db.get(Submission, submission['id']).snapshot_json
        assert snapshot['vision']['evaluation']['snapshot']['metrics']['recall'] == .1
    assert client.post(f'/api/v1/sessions/{sid}/submit', headers=headers).json()['id'] == submission['id']
    assert client.post(base + '/datasets', headers=headers, json={'name': '提交后追加'}).status_code == 409


def test_changed_labels_stale_model_and_changed_original_block_submission(vision):
    client, app, _, sid, headers, _, base, did = vision
    version, trained, request = ready_assessment(vision)
    images = client.get(base + f'/datasets/{did}/images', headers=headers).json()
    image = images[0]
    response = client.put(base + f'/images/{image["id"]}/annotations', headers=headers, json={'revision': image['revision'], 'status': 'labelled', 'boxes': [{**image['boxes'][0], 'x2': .75}]})
    assert response.status_code == 200, response.text
    assert client.post(base + '/assess', headers=headers, json=request).status_code == 409
    assert not client.get(base, headers=headers).json()['acceptance']['completed']
    assert client.post(f'/api/v1/sessions/{sid}/submit', headers=headers).status_code == 422
    # Restore only for a deliberate material-tamper test. This direct fixture edit is
    # not a student capability; public revision checks already rejected stale use.
    with app.state.session_factory() as db:
        ds = db.get(PerceptionDataset, did)
        ds.manifest_json = {**ds.manifest_json, 'revision': version['revision']}
        original = db.get(VisionImage, image['id'])
        Path(original.path).write_bytes(b'changed image bytes')
        db.commit()
    response = client.post(f'/api/v1/sessions/{sid}/submit', headers=headers)
    assert response.status_code == 422 and 'MATERIAL_CHANGED' in response.text


def test_run_input_identity_keeps_complete_image_batch_without_paths(vision):
    client, app, settings, sid, headers, _, base, did = vision
    completed = complete_job(vision, 'predict')
    response = client.get(base + f'/runs/{completed["run_id"]}', headers=headers)
    assert response.status_code == 200, response.text
    full = response.json()['snapshot']
    overview = client.get(base, headers=headers).json()
    short = next(r['snapshot'] for r in overview['runs'] if r['id'] == completed['run_id'])
    expected = {'kind': 'image', 'image_ids': [f'{did}-{index:02d}' for index in range(20)]}
    assert full['input'] == short['input'] == expected
    assert len(short['frames']) == 1 and len(full['frames']) == 20
    assert str(settings.data_root) not in json.dumps(full)
    # UFLD can encode an image batch as a result video. Output format does not
    # change input identity, including for old runs with result-only frame IDs.
    run = PerceptionRun(id='legacy-image-batch', session_id=sid, dataset_id=did, job_id='old-job',
        kind='VISION_LANE', revision=1, evidence_id=1, snapshot_json={
            'frames': [{'id': 'frame-a', 'image_id': 'image-a', 'width': 40, 'height': 30}],
            'video_path': '/internal-server/result.mp4', 'artifacts': {'lanes.mp4': '/internal-server/result.mp4'}})
    out = VisionService(settings).run_out(run)
    assert out['snapshot']['input'] == {'kind': 'image', 'image_ids': ['image-a']}
    assert '/internal-server/' not in json.dumps(out, default=str)


@pytest.mark.parametrize('source_id, expected_source', [('video-source-01', 'video-source-01'), ('/internal-server/source.mp4', None)])
def test_legacy_video_input_identity_recovers_owned_job_without_mutating_evidence(vision, source_id, expected_source):
    client, app, settings, sid, headers, _, base, did = vision
    from app.services.common import sha256_json
    from app.services.evidence import EvidenceService
    snapshot = {'frames': [{'id': 'video-frame-000000', 'frame_index': 0, 'timestamp_ms': 0, 'width': 40, 'height': 30}],
                'input_frames': [], 'source_video_path': '/internal-server/source.mp4',
                'input_hashes': {'/internal-server/source.mp4': 'old-hash'}, 'artifacts': {}}
    digest = sha256_json(snapshot)
    with app.state.session_factory() as db:
        job = PerceptionJob(id=uuid.uuid4().hex, session_id=sid, dataset_id=did, kind='VISION_PREDICT',
                            status='SUCCEEDED', revision=1, payload_json={'source_id': source_id, 'video_path': '/internal-server/source.mp4'})
        db.add(job)
        db.flush()
        ev = EvidenceService.create(db, session_id=sid, evidence_type='VISION_RUN', source='vision_worker',
                                    data={'job_id': job.id, 'result_sha256': digest}, immutable=True)
        run = PerceptionRun(id=uuid.uuid4().hex, session_id=sid, dataset_id=did, job_id=job.id, kind=job.kind,
                            revision=1, evidence_id=ev.id, snapshot_json=snapshot, sha256=digest)
        db.add(run)
        db.commit()
        run_id = run.id
    response = client.get(base + f'/runs/{run_id}', headers=headers)
    assert response.status_code == 200, response.text
    identity = response.json()['snapshot']['input']
    assert identity == {'kind': 'video', 'image_ids': [], **({'source_id': expected_source} if expected_source else {})}
    assert '/internal-server/' not in response.text and 'input_hashes' not in response.text
    with app.state.session_factory() as db:
        run = db.get(PerceptionRun, run_id)
        assert run.snapshot_json == snapshot and run.sha256 == digest
