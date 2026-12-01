"""EXP07 submission/review contracts. Algorithm verification is tested separately."""
import copy
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select, update

from test_calibration import env
from app.models import Evidence, ExperimentSession, Report, StudentAnswer, Submission, User
from app.services.calibration import frozen_course
from app.services.common import sha256_json
from app.services.experiment import ExperimentService
from app.services.vision_review import review_state
from app.vision_course import prepare_course, validate_course
from app.vision_models import VisionReview


@pytest.fixture
def vision_teaching(env, monkeypatch):
    client, app, settings, _, student, teacher = env
    response = client.post('/api/v1/experiments/EXP07/sessions', headers=student, json={})
    assert response.status_code == 200, response.text
    sid = response.json()['id']
    score = {'total': 63.0, 'max_score': 70.0, 'items': [{'id': 'training_completed', 'name': '完成真实训练', 'score': 10, 'max_score': 10, 'reason': '可信运行夹具，仅测试教学闭环', 'evidence_ids': []}]}
    class PolicyFixture:
        def score(self, db, session):
            return copy.deepcopy(score), {'completed': True, 'passed': False, 'reasons': ['教师尚未复核']}
        def preflight(self, db, session):
            return {'course': frozen_course(db, session, settings), 'dataset': {'id': 'policy-fixture', 'name': '教学闭环测试数据'}, 'training': {'run_id': 'train-fixture'}, 'evaluation': {'map50': .4}, 'lane': {'observation': '阴影处存在车道线断点'}, 'acceptance': {'completed': True, 'passed': False}}, list(db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == session.id)))
        def overview(self, db, session):
            return {'course': {'version': 'test'}, 'acceptance': {'completed': True, 'passed': False}}
    policy = PolicyFixture()
    for module in ('app.services.submission', 'app.services.scoring', 'app.api.teacher'):
        monkeypatch.setattr(module + '.calibration_service', lambda *_: policy)
    with app.state.session_factory() as db:
        session = db.get(ExperimentSession, sid)
        for step in session.steps:
            step.status = 'COMPLETED'
        session.status = 'SUBMITTABLE'
        course = frozen_course(db, session, settings)
        for q in course['answers']:
            db.add(StudentAnswer(session_id=sid, question_id=q['id'], answer_text=q.get('correct', '记录漏检与改进方向')))
        db.commit()
    return client, app, settings, sid, student, teacher


def submit(ctx):
    client, _, _, sid, student, _ = ctx
    response = client.post(f'/api/v1/sessions/{sid}/submit', headers=student)
    assert response.status_code == 200, response.text
    return response.json()


def payload(version=0, score=8):
    return {'annotation_score': score, 'recognition_score': score, 'analysis_score': score,
            'annotation_reason': '标注抽检一致，边界需要收紧', 'recognition_reason': '独立测试中有小目标漏检',
            'analysis_reason': '分析对应真实失败案例', 'comment': '继续完善远处样本', 'expected_review_version': version}


def test_exp07_course_frozen_and_questions_do_not_expose_answers(env):
    client, app, settings, _, student, _ = env
    response = client.post('/api/v1/experiments/EXP07/sessions', headers=student, json={})
    assert response.status_code == 200, response.text
    sid = response.json()['id']
    assert len(response.json()['steps']) == 6
    questions = client.get(f'/api/v1/sessions/{sid}/questions', headers=student)
    assert questions.status_code == 200 and len(questions.json()) == 6
    assert 'correct' not in questions.text
    assert 'correct' not in client.get(f'/api/v1/sessions/{sid}/evidences', headers=student).text
    with app.state.session_factory() as db:
        course = frozen_course(db, db.get(ExperimentSession, sid), settings)
        assert sum(course['weights'].values()) == 70 and sum(course['teacher_weights'].values()) == 30
        assert course['minimum_images'] == 20 and course['training']['epochs'] == 30
        assert course['split']['train'] == .7
        assert course['version'] == 'exp07-vision-2026.10-v2'
        choices = [question for question in course['answers'] if question['kind'] == 'choice']
        assert [question['id'] for question in choices] == ['annotation', 'split', 'transfer', 'metrics', 'overfitting']
        assert '过拟合' in next(option['label'] for option in choices[-1]['options'] if option['id'] == choices[-1]['correct'])
        assert '独立测试集' in next(option['label'] for option in choices[-1]['options'] if option['id'] == choices[-1]['correct'])
    invalid = prepare_course(settings)
    invalid['weights']['data'] = 25
    with pytest.raises(ValueError):
        validate_course(invalid)


def test_pending_grade_idempotent_submission_and_frozen_report(vision_teaching):
    client, app, _, sid, student, teacher = vision_teaching
    first = submit(vision_teaching)
    assert first['auto_score'] == 63 and first['final_score'] is None and first['review_status'] == 'pending'
    assert submit(vision_teaching)['id'] == first['id']
    session = client.get(f'/api/v1/sessions/{sid}', headers=student).json()
    assert session['final_score'] is None
    detail = client.get(f'/api/v1/teacher/sessions/{sid}', headers=teacher)
    assert detail.status_code == 200, detail.text
    assert detail.json()['vision_review']['review_status'] == 'pending'
    with app.state.session_factory() as db:
        submission = db.get(Submission, first['id'])
        assert sha256_json(submission.snapshot_json) == first['snapshot_sha256']
        assert submission.snapshot_json['vision']['dataset']['name'] == '教学闭环测试数据'
        reports = list(db.scalars(select(Report).where(Report.submission_id == first['id'])))
        assert len(reports) == 1
        html = Path(reports[0].html_path).read_text()
        assert '最终成绩待定' in html and '教师评分待复核' in html and '教学闭环测试数据' in html
    response = client.put(f'/api/v1/sessions/{sid}/answers', headers=student, json={'answers': [{'question_id': 'analysis', 'answer_text': '修改'}]})
    assert response.status_code == 409


def test_rubric_review_versions_preserve_auto_score_and_history(vision_teaching):
    client, app, _, sid, student, teacher = vision_teaching
    initial = submit(vision_teaching)
    endpoint = f'/api/v1/teacher/submissions/{initial["id"]}/vision-review'
    assert client.post(endpoint, headers=student, json=payload()).status_code == 403
    assert client.post(endpoint, headers=teacher, json={**payload(), 'annotation_reason': '   '}).status_code == 422
    assert client.post(endpoint, headers=teacher, json={**payload(), 'annotation_score': 11}).status_code == 422
    assert client.post(endpoint, headers=teacher, json={**payload(), 'final_score': 100}).status_code == 422
    reviewed = client.post(endpoint, headers=teacher, json=payload())
    assert reviewed.status_code == 200, reviewed.text
    result = reviewed.json()
    assert result['vision_review']['auto_score'] == 63
    assert result['vision_review']['teacher_score'] == 24
    assert result['vision_review']['final_score'] == 87
    assert result['submission']['final_score'] == 87 and result['session']['final_score'] == 87
    assert len(result['report_history']) == 2
    assert client.post(endpoint, headers=teacher, json=payload()).status_code == 409
    changed = client.post(endpoint, headers=teacher, json=payload(1, 7))
    assert changed.status_code == 200, changed.text
    assert changed.json()['vision_review']['final_score'] == 84
    assert len(changed.json()['vision_review']['history']) == 2 and len(changed.json()['report_history']) == 3
    assert client.post(f'/api/v1/teacher/submissions/{initial["id"]}/review', headers=teacher, json={'final_score': 100, 'adjustment_reason': '试图覆盖'}).status_code == 422
    with app.state.session_factory() as db:
        submission = db.get(Submission, initial['id'])
        assert submission.auto_score == 63 and submission.snapshot_sha256 == initial['snapshot_sha256']
        rows = list(db.scalars(select(VisionReview).where(VisionReview.submission_id == submission.id).order_by(VisionReview.version)))
        assert [r.final_score for r in rows] == [87, 84]
        reports = list(db.scalars(select(Report).where(Report.submission_id == submission.id).order_by(Report.version)))
        assert '最终成绩待定' in Path(reports[0].html_path).read_text()
        assert '87' in Path(reports[1].html_path).read_text() and '84' in Path(reports[2].html_path).read_text()


def test_review_snapshot_tamper_and_retake_lineage(vision_teaching):
    client, app, settings, sid, student, teacher = vision_teaching
    initial = submit(vision_teaching)
    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.username == 'student01'))
        retry = ExperimentService(settings).create_or_continue(db, experiment_code='EXP07', vehicle_code=None, user=user, new_attempt=True)
        linkage = db.scalar(select(Evidence).where(Evidence.session_id == retry.id, Evidence.evidence_type == 'EXP07_RETAKE_OF'))
        assert linkage.immutable and linkage.json_data == {'parent_session_id': sid, 'parent_submission_id': initial['id']}
        submission = db.get(Submission, initial['id'])
        changed = copy.deepcopy(submission.snapshot_json)
        changed['score']['total'] = 70
        db.execute(update(Submission).where(Submission.id == initial['id']).values(snapshot_json=changed))
        db.commit()
    response = client.post(f'/api/v1/teacher/submissions/{initial["id"]}/vision-review', headers=teacher, json=payload())
    assert response.status_code == 409 and 'SUBMISSION_SNAPSHOT_CHANGED' in response.text


def test_report_freezes_actual_annotations_predictions_and_lane_images(tmp_path):
    import base64
    import io
    from PIL import Image
    from app.services.calibration import file_hash
    from app.vision_report import freeze_visuals, report_context
    path = tmp_path / 'frame.png'
    Image.new('RGB', (100, 80), (40, 60, 80)).save(path)
    hashes = {str(path): file_hash(path)}
    version = {'frames': [{'id': 'test-frame', 'path': str(path), 'width': 100, 'height': 80, 'split': 'test',
                          'annotations': [{'class_id': 0, 'bbox_xyxy': [10,10,40,60]}]}], 'file_hashes': hashes}
    evaluation = {'frames': [{'id': 'test-frame', 'detections': [{'class_id': 0, 'bbox_xyxy': [11,11,41,61], 'confidence': .8}]}]}
    lane = {'frames': [{'id': 'lane-frame', 'width': 100, 'height': 80, 'lanes': [{'id': 1, 'points': [[20,70],[40,20]]}]}],
            'input_frames': [{'id': 'lane-frame', 'path': str(path), 'width': 100, 'height': 80}], 'input_hashes': hashes}
    views = freeze_visuals(version, evaluation, lane)
    assert len(views) == 2 and '漏检 0，误检 0' in views[0]['caption']
    frozen_uri = views[0]['image_data']
    assert frozen_uri.startswith('data:image/jpeg;base64,')
    decoded = Image.open(io.BytesIO(base64.b64decode(frozen_uri.partition(',')[2])))
    assert decoded.size == (100,80)
    assert decoded.getpixel((10,40)) != (40,60,80)
    path.write_bytes(b'modified original after report freeze')
    assert views[0]['image_data'] == frozen_uri
    from app.errors import DomainValidationError
    with pytest.raises(DomainValidationError) as error:
        freeze_visuals(version, evaluation, lane)
    assert error.value.code == 'MATERIAL_CHANGED'
    result = report_context({'vision': {'dataset': {'version': {'counts': {'train':14, 'val':3, 'test':3}}}, 'lane': {'snapshot': {'metrics':{}}, 'observation':'真实观察'}}, 'answers': []})
    assert result['vision_summary']['lane_observation'] == '真实观察'
    assert result['vision_summary']['counts']['test'] == 3


def test_report_extracts_same_frame_from_owned_video(tmp_path):
    import shutil, subprocess
    if not shutil.which('ffmpeg'):
        pytest.skip('ffmpeg required for frozen video representative image')
    from PIL import Image
    from app.services.calibration import file_hash
    from app.vision_report import freeze_visuals
    source = tmp_path / 'input.png'
    Image.new('RGB', (100,80), (20,70,120)).save(source)
    video = tmp_path / 'clip.mp4'
    subprocess.run(['ffmpeg','-v','error','-loop','1','-i',str(source),'-frames:v','2','-r','5','-c:v','libx264','-pix_fmt','yuv420p',str(video)], check=True, capture_output=True, timeout=20)
    lane = {'source_video_path':str(video),'input_hashes':{str(video):file_hash(video)},
            'frames':[{'id':'video-frame-000001','frame_index':1,'width':100,'height':80,'lanes':[]}]}
    views = freeze_visuals({}, {}, lane)
    assert len(views) == 1 and views[0]['name'].endswith('video-frame-000001')
    assert views[0]['image_data'].startswith('data:image/jpeg;base64,')


def test_retry_explicit_source_keeps_older_submission_link(vision_teaching):
    _, app, settings, sid, _, _ = vision_teaching
    first = submit(vision_teaching)
    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.username == 'student01'))
        recent = ExperimentService(settings).create_or_continue(db, experiment_code='EXP07', vehicle_code=None, user=user, new_attempt=True)
        snapshot = {'session': {'id':recent.id,'experiment_code':'EXP07'}, 'score': {'total':0,'max_score':70,'items':[]}}
        db.add(Submission(session_id=recent.id, snapshot_json=snapshot, snapshot_sha256=sha256_json(snapshot), auto_score=0, status='SUBMITTED'))
        recent.status = 'SUBMITTED'
        db.commit()
        chosen = ExperimentService(settings).create_or_continue(db, experiment_code='EXP07', vehicle_code=None, user=user, new_attempt=True, retry_of_session_id=sid)
        evidence = db.scalar(select(Evidence).where(Evidence.session_id == chosen.id, Evidence.evidence_type == 'EXP07_RETAKE_OF'))
        assert evidence.json_data == {'parent_session_id':sid,'parent_submission_id':first['id']}
