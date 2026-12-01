from __future__ import annotations

import csv
import io
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..config import Settings
from ..errors import NotFoundError, DomainValidationError
from ..models import AuditLog, Evidence, ExperimentSession, Report, Student, Submission, User, Enrollment
from .common import audit
from .report import ReportService


class TeacherService:
    def __init__(self, settings: Settings) -> None:
        self.reports = ReportService(settings)

    @staticmethod
    def list_sessions(
        db: Session,
        *,
        class_name: str | None = None,
        term_id: int | None = None,
        teaching_class_id: int | None = None,
        status: str | None = None,
        experiment_code: str | None = None,
        search: str | None = None,
        offset: int = 0,
        limit: int = 100,
    ) -> dict[str, Any]:
        query = select(ExperimentSession).join(ExperimentSession.student).options(
            selectinload(ExperimentSession.student).selectinload(Student.user),
            selectinload(ExperimentSession.vehicle),
            selectinload(ExperimentSession.steps),
            selectinload(ExperimentSession.submission).selectinload(Submission.reports),
        )
        count_query = select(func.count(ExperimentSession.id)).join(ExperimentSession.student)
        if term_id or teaching_class_id:
            membership=select(Enrollment.id)
            if term_id:membership=membership.where(Enrollment.term_id==term_id)
            if teaching_class_id:membership=membership.where(Enrollment.teaching_class_id==teaching_class_id)
            query=query.where(ExperimentSession.enrollment_id.in_(membership))
            count_query=count_query.where(ExperimentSession.enrollment_id.in_(membership))
        if class_name:
            query = query.where(Student.class_name == class_name)
            count_query = count_query.where(Student.class_name == class_name)
        if experiment_code:
            query = query.where(ExperimentSession.experiment_code == experiment_code)
            count_query = count_query.where(ExperimentSession.experiment_code == experiment_code)
        if status:
            query = query.where(ExperimentSession.status == status)
            count_query = count_query.where(ExperimentSession.status == status)
        if search:
            pattern = f"%{search.strip()}%"
            query = query.join(Student.user).where(
                or_(Student.student_no.ilike(pattern), User.display_name.ilike(pattern))
            )
            count_query = count_query.join(Student.user).where(
                or_(Student.student_no.ilike(pattern), User.display_name.ilike(pattern))
            )
        total = int(db.scalar(count_query) or 0)
        rows = list(db.scalars(query.order_by(ExperimentSession.created_at.desc()).offset(offset).limit(limit)))
        return {
            "total": total,
            "items": [TeacherService._list_item(item) for item in rows],
        }

    @staticmethod
    def _list_item(item: ExperimentSession) -> dict[str, Any]:
        completed = sum(step.status == "COMPLETED" for step in item.steps)
        progress = round(completed / len(item.steps) * 100) if item.steps else 0
        reports = item.submission.reports if item.submission else []
        latest_report = max(reports, key=lambda report: report.version) if reports else None
        return {
            "id": item.id,
            "student_id": item.student_id,
            "teaching_context": item.teaching_context,
            "experiment_code": item.experiment_code,
            "status": item.status,
            "student": {
                "student_no": item.student.student_no,
                "class_name": item.student.class_name,
                "name": item.student.user.display_name,
            },
            "vehicle": item.vehicle.code if item.vehicle else None,
            "progress_percent": progress,
            "auto_score": item.submission.auto_score if item.submission else item.score_preview,
            "final_score": item.final_score,
            "score": item.final_score,
            "review_status": ("reviewed" if item.submission and item.submission.teacher_score is not None else "pending") if item.experiment_code == "EXP07" else None,
            "report_status": latest_report.status if latest_report else None,
            "created_at": item.created_at,
            "submitted_at": item.submit_time,
        }

    @staticmethod
    def detail(db: Session, session_id: int) -> dict[str, Any]:
        session = db.scalar(
            select(ExperimentSession)
            .where(ExperimentSession.id == session_id)
            .options(
                selectinload(ExperimentSession.student).selectinload(Student.user),
                selectinload(ExperimentSession.vehicle),
                selectinload(ExperimentSession.steps),
                selectinload(ExperimentSession.captures),
                selectinload(ExperimentSession.answers),
                selectinload(ExperimentSession.evidences),
                selectinload(ExperimentSession.submission).selectinload(Submission.reports),
            )
        )
        if session is None:
            raise NotFoundError("Experiment session not found")
        logs = list(db.scalars(select(AuditLog).where(AuditLog.session_id == session.id).order_by(AuditLog.created_at)))
        return {
            "session": session,
            "student": {
                "student_no": session.student.student_no,
                "class_name": session.student.class_name,
                "name": session.student.user.display_name,
            },
            "steps": session.steps,
            "captures": session.captures,
            "answers": session.answers,
            "evidences": session.evidences,
            "submission": session.submission,
            "reports": session.submission.reports if session.submission else [],
            "audit_logs": logs,
        }

    def review(
        self,
        db: Session,
        *,
        session_id: int,
        final_score: float,
        reason: str,
        comment: str | None,
        teacher: User,
    ) -> Submission:
        submission = db.scalar(select(Submission).where(Submission.session_id == session_id).with_for_update())
        if submission is None:
            raise NotFoundError("Submission not found")
        if submission.session.experiment_code == "EXP07":
            raise DomainValidationError("VISION_RUBRIC_REQUIRED", "EXP07 请使用三项教师评分量表，不能直接覆盖总分")
        previous = submission.teacher_score if submission.teacher_score is not None else submission.auto_score
        submission.teacher_score = final_score
        submission.teacher_comment = comment
        submission.adjustment_reason = reason
        submission.session.final_score = final_score
        audit(
            db,
            action="TEACHER_SCORE_CHANGED",
            user_id=teacher.id,
            session_id=session_id,
            detail={"previous_score": previous, "final_score": final_score, "reason": reason},
        )
        self.reports.generate(db, submission)
        db.commit()
        db.refresh(submission)
        return submission

    @staticmethod
    def export_csv(db: Session, *, class_name: str | None = None, experiment_code: str | None = None, term_id: int | None = None, teaching_class_id: int | None = None) -> str:
        listing = TeacherService.list_sessions(db, class_name=class_name, experiment_code=experiment_code, term_id=term_id, teaching_class_id=teaching_class_id, limit=10_000)
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(["session_id", "student_no", "student_name", "class_name", "experiment", "status", "score", "submitted_at", "term", "teaching_class"])
        def safe_cell(value: Any) -> Any:
            if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
                return "'" + value
            return value

        for item in listing["items"]:
            writer.writerow(
                [
                    item["id"],
                    safe_cell(item["student"]["student_no"]),
                    safe_cell(item["student"]["name"]),
                    safe_cell(item["student"]["class_name"]),
                    item["experiment_code"],
                    item["status"],
                    item["score"],
                    item["submitted_at"].isoformat() if item["submitted_at"] else "",
                    safe_cell((item.get("teaching_context") or {}).get("term_name", "历史未分班")),
                    safe_cell((item.get("teaching_context") or {}).get("class_name", "历史未分班")),
                ]
            )
        return stream.getvalue()
