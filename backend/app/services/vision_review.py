"""Append-only EXP07 teacher rubric, separate from the immutable automatic grade."""
from __future__ import annotations

import math
from sqlalchemy import select

from ..errors import ConflictError, DomainValidationError, ForbiddenError, NotFoundError
from ..models import Submission, User
from .calibration import lock_session
from .common import audit, sha256_json

CRITERIA = (('annotation', '标注质量'), ('recognition', '识别效果'), ('analysis', '实验分析'))


def review_state(db, submission):
    from ..vision_models import VisionReview
    rows = list(db.scalars(select(VisionReview).where(VisionReview.submission_id == submission.id).order_by(VisionReview.version.desc()))) if submission else []
    def describe(row):
        teacher = db.get(User, row.teacher_id)
        return {
            'version': row.version, 'auto_score': row.auto_score,
            'teacher_score': row.teacher_score, 'final_score': row.final_score,
            'items': row.rubric_json.get('items', []), 'comment': row.comment,
            'teacher_name': teacher.display_name if teacher else None,
            'reviewed_at': row.created_at, 'snapshot_sha256': row.snapshot_sha256,
        }
    if rows:
        return {'review_status': 'reviewed', **describe(rows[0]), 'history': [describe(r) for r in rows]}
    return {
        'review_status': 'pending', 'version': 0,
        'auto_score': submission.auto_score if submission else None,
        'teacher_score': None, 'final_score': None,
        'items': [{'id': code, 'name': name, 'score': None, 'max_score': 10, 'reason': ''} for code, name in CRITERIA],
        'comment': None, 'teacher_name': None, 'reviewed_at': None, 'history': [],
    }


def review_submission(db, settings, submission_id, payload, teacher):
    from ..vision_models import VisionReview
    from .report import ReportService
    if teacher.role not in {'teacher', 'admin'}:
        raise ForbiddenError('仅教师可复核实验')
    submission = db.get(Submission, submission_id)
    if submission is None:
        raise NotFoundError('Submission not found')
    if submission.session.experiment_code != 'EXP07':
        raise DomainValidationError('VISION_REVIEW_REQUIRED_EXP07', '该复核量表仅用于 EXP07')
    lock_session(db, submission.session_id)
    db.refresh(submission)
    if sha256_json(submission.snapshot_json) != submission.snapshot_sha256:
        raise ConflictError('SUBMISSION_SNAPSHOT_CHANGED', '提交快照校验失败，不能复核')
    latest = db.scalar(select(VisionReview).where(VisionReview.submission_id == submission.id).order_by(VisionReview.version.desc()).limit(1))
    current_version = latest.version if latest else 0
    if payload.expected_review_version != current_version:
        raise ConflictError('VISION_REVIEW_VERSION_CONFLICT', '其他教师已更新复核，请重新载入', {'version': current_version})
    auto = float(submission.auto_score)
    if not math.isfinite(auto) or not 0 <= auto <= 70 or auto != float(submission.snapshot_json.get('score', {}).get('total', -1)):
        raise ConflictError('VISION_AUTO_SCORE_INVALID', '自动成绩与冻结提交不一致')
    items = []
    for code, name in CRITERIA:
        score, reason = float(getattr(payload, code + '_score')), getattr(payload, code + '_reason').strip()
        if not math.isfinite(score) or not 0 <= score <= 10 or not reason:
            raise DomainValidationError('VISION_REVIEW_INVALID', '三项教师评分均需填写 0–10 分及具体理由')
        items.append({'id': code, 'name': name, 'score': score, 'max_score': 10, 'reason': reason})
    manual = round(sum(item['score'] for item in items), 2)
    final = round(auto + manual, 2)
    row = VisionReview(submission_id=submission.id, teacher_id=teacher.id, version=current_version + 1,
                       rubric_json={'items': items}, auto_score=auto, teacher_score=manual, final_score=final,
                       comment=payload.comment, snapshot_sha256=submission.snapshot_sha256)
    db.add(row)
    # Existing cross-experiment teacher_score stores the final reviewed grade.
    # The manual-only 30 points live explicitly in VisionReview.teacher_score.
    submission.teacher_score = final
    submission.teacher_comment = payload.comment
    submission.adjustment_reason = '；'.join(item['name'] + '：' + item['reason'] for item in items)
    submission.session.final_score = final
    submission.status = 'GRADED'
    submission.session.status = 'GRADED'
    audit(db, action='VISION_TEACHER_REVIEW', user_id=teacher.id, session_id=submission.session_id,
          detail={'version': row.version, 'auto_score': auto, 'teacher_score': manual, 'final_score': final,
                  'items': items, 'snapshot_sha256': submission.snapshot_sha256})
    db.flush()
    report = ReportService(settings).generate(db, submission)
    if report.status == 'READY':
        submission.status = submission.session.status = 'REPORT_READY'
    db.commit()
    return submission
