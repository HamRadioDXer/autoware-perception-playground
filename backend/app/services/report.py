from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import Settings
from ..models import Capture, Evidence, ExperimentSession, Report, StudentAnswer, Submission
from ..exp01_report import build_results, freeze_definition, timestamp
from ..sensor_config_report import build_results as build_sensor_config_results


class ReportService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.templates = Environment(
            loader=FileSystemLoader(Path(__file__).resolve().parents[1] / "templates"),
            autoescape=select_autoescape(["html", "xml"], default=True),
        )
        self.templates.filters["report_time"] = timestamp

    @staticmethod
    def _context(submission: Submission, db: Session | None = None) -> dict[str, Any]:
        snapshot = dict(submission.snapshot_json)
        score = dict(snapshot.get("score", {}))
        evidence_index = snapshot.get("evidence_index", [])
        sensor_snapshot: dict[str, Any] = {}
        time_sync: dict[str, Any] = {}
        for item in evidence_index:
            if not isinstance(item, dict) or not isinstance(item.get("data"), dict):
                continue
            if item.get("type") in {"CONNECTIVITY_SNAPSHOT", "SENSOR_STATUS_SNAPSHOT"}:
                sensor_snapshot = item["data"]
            elif item.get("type") == "TIME_SYNC_SNAPSHOT":
                time_sync = item["data"]
        if submission.teacher_score is not None:
            score["final"] = submission.teacher_score
        else:
            score["final"] = submission.auto_score
        extra = {}
        if snapshot.get("session", {}).get("experiment_code") == "EXP10":
            from ..meteor_report import report_context
            snapshot["meteor"] = report_context(snapshot["meteor"])
        if snapshot.get("session", {}).get("experiment_code") == "EXP07":
            from ..vision_report import report_context
            from .vision_review import review_state
            state = review_state(db, submission) if db is not None else None
            extra = report_context(snapshot, state)
            score["final"] = submission.teacher_score
        return {
            **extra,
            **snapshot,
            "submission_id": submission.id,
            "submitted_at": submission.submitted_at,
            "snapshot_sha256": submission.snapshot_sha256,
            "score": score,
            "sensor_snapshot": sensor_snapshot,
            "time_sync": time_sync,
            "teacher_comment": submission.teacher_comment,
            "adjustment_reason": submission.adjustment_reason,
            "draft": False,
            "exp01": build_results(snapshot) if snapshot.get("session", {}).get("experiment_code", "EXP01") == "EXP01" else None,
            "exp02": build_sensor_config_results(snapshot) if snapshot.get("session", {}).get("experiment_code") == "EXP02" else None,
        }

    def render_preview(self, db: Session, session: ExperimentSession) -> str:
        """Read-only projection: no new checks, submissions, scores or report rows."""
        if session.submission is not None:
            context = self._context(session.submission, db)
        else:
            from .scoring import ScoringService
            evidence = list(db.scalars(select(Evidence).where(Evidence.session_id == session.id).order_by(Evidence.id)))
            capture = db.scalar(select(Capture).where(Capture.session_id == session.id).order_by(Capture.id.desc()))
            answers = list(db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == session.id)))
            score = ScoringService(self.settings).calculate(db, session, persist_preview=False)
            score["final"] = score["total"]
            context = {
                "draft": True, "previewed_at": datetime.now(timezone.utc),
                "session": {"id": session.id, "experiment_code": session.experiment_code, "teaching_context": session.teaching_context},
                "student": {"name": session.student.user.display_name, "student_no": session.student.student_no, "class_name": session.student.class_name},
                "vehicle": {"name": session.vehicle.name if session.vehicle else None, "code": session.vehicle.code if session.vehicle else None},
                "steps": [{"code": s.step_code, "status": s.status, "completed_at": s.completed_at, "evidence_id": s.evidence_id} for s in session.steps],
                "exp01_definition": freeze_definition(self.settings),
                "capture": {"id": capture.id, "dataset_name": capture.dataset_name, "status": capture.status,
                            "requested_duration_sec": capture.requested_duration_sec, "actual_duration_sec": capture.actual_duration_sec,
                            "size_bytes": capture.size_bytes, "validation": capture.validation_json} if capture else None,
                "answers": [{"question_id": a.question_id, "answer_text": a.answer_text} for a in answers],
                "score": score, "teacher_comment": None, "adjustment_reason": None,
                "evidence_index": [{"id": e.id, "type": e.evidence_type, "source": e.source,
                                    "sha256": e.sha256, "created_at": e.created_at, "data": e.json_data} for e in evidence],
            }
            context["exp01"] = build_results(context)
        return self.templates.get_template("exp01_report.html.j2").render(**context)

    def generate(self, db: Session, submission: Submission) -> Report:
        current = db.scalar(select(func.max(Report.version)).where(Report.submission_id == submission.id)) or 0
        report = Report(submission_id=submission.id, version=int(current) + 1, status="GENERATING")
        db.add(report)
        db.flush()
        output = self.settings.data_root / "reports" / f"submission_{submission.id}" / f"v{report.version}"
        output.mkdir(parents=True, exist_ok=False)
        html_path = output / "report.html"
        experiment = submission.snapshot_json.get("session", {}).get("experiment_code", "EXP01")
        template = self.templates.get_template({"EXP02": "exp02_report.html.j2", "EXP03": "exp03_report.html.j2", "EXP01": "exp01_report.html.j2", "EXP04": "exp04_report.html.j2", "EXP05": "exp05_report.html.j2", "EXP06": "exp06_report.html.j2", "EXP07": "exp07_report.html.j2", "EXP08": "exp08_report.html.j2", "EXP10": "exp10_report.html.j2"}[experiment])
        html = template.render(**self._context(submission, db))
        html_path.write_text(html, encoding="utf-8")
        report.html_path = str(html_path)
        report.pdf_path = None
        report.error = None
        if self.settings.report_pdf_enabled:
            try:
                from weasyprint import HTML

                pdf_path = output / "report.pdf"
                HTML(string=html, base_url=str(output)).write_pdf(str(pdf_path))
                report.pdf_path = str(pdf_path)
            except Exception as exc:
                report.pdf_path = None
                report.error = f"PDF_GENERATION_FAILED: {type(exc).__name__}: {exc}"
        required_artifacts_ready = bool(report.html_path) and (
            bool(report.pdf_path) if self.settings.report_pdf_enabled else True
        )
        report.status = "READY" if required_artifacts_ready else "FAILED"
        report.generated_at = datetime.now(timezone.utc)
        db.flush()
        return report
