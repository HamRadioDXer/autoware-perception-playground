from __future__ import annotations

from ..services.calibration_dispatch import calibration_service

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import Settings
from ..dependencies import get_app_settings, get_db, require_roles
from ..enums import Role
from ..errors import NotFoundError
from ..models import ExperimentSession, Report, Student, Submission, User, Enrollment
from ..schemas import ReportOut, TeacherDetailOut, TeacherOverviewOut, TeacherReviewRequest, TeacherSessionListOut, VisionReviewRequest
from ..services.calibration import CalibrationService
from ..services.report import ReportService
from ..services.device import DeviceBridge
from ..services.teacher import TeacherService
from .serializers import evidence_out, report_out, session_out, step_out, submission_out


router = APIRouter(prefix="/teacher", tags=["teacher"])
teacher_user = require_roles(Role.TEACHER, Role.ADMIN)


@router.get("/overview", response_model=TeacherOverviewOut)
def overview(
    class_name: str | None = None,
    term_id: int | None = None,
    teaching_class_id: int | None = None,
    experiment_code: str | None = None,
    db: Session = Depends(get_db),
    _user: User = Depends(teacher_user),
) -> dict[str, Any]:
    query = select(ExperimentSession).join(Student)
    if term_id or teaching_class_id:
        membership=select(Enrollment.id)
        if term_id:membership=membership.where(Enrollment.term_id==term_id)
        if teaching_class_id:membership=membership.where(Enrollment.teaching_class_id==teaching_class_id)
        query=query.where(ExperimentSession.enrollment_id.in_(membership))
    if class_name:
        query = query.where(Student.class_name == class_name)
    if experiment_code:
        query = query.where(ExperimentSession.experiment_code == experiment_code)
    sessions = list(db.scalars(query))
    scores = [item.final_score for item in sessions if item.final_score is not None]
    submitted_states = {"SUBMITTED", "GRADED", "REPORT_READY"}
    return {
        "class_name": class_name,
        "submitted_count": sum(item.status in submitted_states for item in sessions),
        "running_count": sum(item.status in {"RUNNING", "SUBMITTABLE", "VALIDATING", "VALIDATION_FAILED"} for item in sessions),
        "not_started_count": sum(item.status in {"CREATED", "READY"} for item in sessions),
        "average_score": round(sum(scores) / len(scores), 2) if scores else None,
        "total_students": len({item.student_id for item in sessions}),
        "score_distribution": [
            {"label": "90-100", "count": sum(score >= 90 for score in scores)},
            {"label": "80-89", "count": sum(80 <= score < 90 for score in scores)},
            {"label": "60-79", "count": sum(60 <= score < 80 for score in scores)},
            {"label": "0-59", "count": sum(score < 60 for score in scores)},
        ],
    }


@router.get("/sessions", response_model=TeacherSessionListOut)
def list_sessions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    class_name: str | None = None,
    term_id: int | None = None,
    teaching_class_id: int | None = None,
    experiment_code: str | None = None,
    status: str | None = None,
    search: str | None = None,
    db: Session = Depends(get_db),
    _user: User = Depends(teacher_user),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    raw = TeacherService(settings).list_sessions(
        db,
        class_name=class_name, term_id=term_id, teaching_class_id=teaching_class_id,
        experiment_code=experiment_code,
        status=status,
        search=search,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    items = raw["items"]
    return {
        "items": [
            {
                "session_id": item["id"],
                "experiment_code": item["experiment_code"],
                "student_id": item["student_id"],
                "student_name": item["student"]["name"],
                "student_no": item["student"]["student_no"],
                "class_name": item["student"]["class_name"],
            "teaching_context": item.get("teaching_context"),
                "vehicle_code": item["vehicle"],
                "status": item["status"],
                "progress_percent": item["progress_percent"],
                "auto_score": item["auto_score"],
                "final_score": item["final_score"],
                "review_status": item.get("review_status"),
                "submitted_at": item["submitted_at"],
                "report_status": item["report_status"],
            }
            for item in items
        ],
        "total": raw["total"],
        "page": page,
        "page_size": page_size,
    }


def _detail_payload(db: Session, settings: Settings, session_id: int) -> dict[str, Any]:
    detail = TeacherService(settings).detail(db, session_id)
    session = detail["session"]
    reports = detail["reports"]
    evidences_by_newest = sorted(detail["evidences"], key=lambda item: item.created_at, reverse=True)
    time_evidence = next((item for item in evidences_by_newest if item.evidence_type == "TIME_SYNC_SNAPSHOT"), None)
    sensor_evidence = next((item for item in evidences_by_newest if item.evidence_type == "SENSOR_STATUS_SNAPSHOT"), None)
    submission = detail["submission"]
    frozen = submission.snapshot_json if submission else {}
    frozen_score = frozen.get("score") if isinstance(frozen, dict) else None
    if isinstance(frozen_score, dict):
        frozen_score = dict(frozen_score)
        frozen_score["total_score"] = frozen_score.pop("total", 0)
        frozen_score["can_submit"] = True
        frozen_score["blocking_reasons"] = []
        frozen_score["generated_at"] = submission.submitted_at
        for item in frozen_score.get("items", []):
            item.setdefault("code", item.get("id", "unknown"))
            item.setdefault("passed", item.get("score", 0) >= item.get("max_score", 0) * 0.6)
    raw_topology = DeviceBridge(settings).topology()
    topology = {
        "vehicle_id": raw_topology.get("vehicle"),
        "vehicle_name": session.vehicle.name if session.vehicle else None,
        "nodes": [],
        "links": [
            {"source": edge.get("from"), "target": edge.get("to"), "protocol": edge.get("link")}
            for edge in raw_topology.get("edges", [])
        ],
    }
    vehicle_config = __import__("app.config", fromlist=["load_yaml"]).load_yaml(settings.config_file("vehicle.yaml"))
    configured_sensors = {str(item.get("id")): item for item in vehicle_config.get("sensors", [])}
    for node in raw_topology.get("nodes", []):
        sensor = configured_sensors.get(str(node.get("id"))) or (node if node.get("unplaced") else None)
        topology["nodes"].append(
            {
                "id": str(node.get("id")),
                "label": sensor.get("name") if sensor else ("车载计算机" if node.get("id") == "computer" else str(node.get("id"))),
                "type": "sensor" if sensor else "compute",
                "sensor_id": str(node.get("id")) if sensor else None,
                "required": bool(sensor.get("required")) if sensor else False,
                "meta": {"sensor_type": sensor.get("type")} if sensor else {},
            }
        )
    frozen_sensor_data = sensor_evidence.json_data if sensor_evidence else None
    submitted_snapshot = {
        "sensors": frozen_sensor_data.get("sensors", []) if isinstance(frozen_sensor_data, dict) else [],
        "network": frozen_sensor_data.get("network", []) if isinstance(frozen_sensor_data, dict) else [],
        "serial": frozen_sensor_data.get("serial", []) if isinstance(frozen_sensor_data, dict) else [],
        "generated_at": frozen_sensor_data.get("generated_at") if isinstance(frozen_sensor_data, dict) else None,
        "stale": False if frozen_sensor_data else True,
        "source": "frozen_submission_snapshot" if frozen_sensor_data else "unavailable",
        "reason": None if frozen_sensor_data else "NO_SUBMITTED_SENSOR_SNAPSHOT",
    }
    captures = [
        {
            "id": item.id, "session_id": item.session_id, "job_id": item.job_id,
            "requested_duration_sec": item.requested_duration_sec, "actual_duration_sec": item.actual_duration_sec,
            "dataset_name": item.dataset_name, "size_bytes": item.size_bytes, "status": item.status,
            "elapsed_sec": getattr(item, "elapsed_sec", None), "progress_percent": getattr(item, "progress_percent", None),
            "topic_progress": getattr(item, "topic_progress", None),
            "validation_status": item.validation_status, "validation_json": item.validation_json,
            "started_at": item.started_at, "completed_at": item.completed_at, "created_at": item.created_at,
        }
        for item in detail["captures"]
    ]
    return {
        "sensor_config": calibration_service(settings, "EXP02").overview(db, session) if session.experiment_code == "EXP02" else None,
        "vision": calibration_service(settings, "EXP07").overview(db, session) if session.experiment_code == "EXP07" else None,
        "meteor": calibration_service(settings, "EXP10").overview(db, session) if session.experiment_code == "EXP10" else None,
        "fusion": calibration_service(settings, "EXP08").overview(db, session) if session.experiment_code == "EXP08" else None,
        "vision_review": __import__("app.services.vision_review", fromlist=["review_state"]).review_state(db, submission) if session.experiment_code == "EXP07" else None,
        "pointcloud": calibration_service(settings, "EXP03").overview(db, session) if session.experiment_code == "EXP03" else None,
        "perception": calibration_service(settings, "EXP06").overview(db, session) if session.experiment_code == "EXP06" else None,
        "calibration": calibration_service(settings, session.experiment_code).overview(db, session) if session.experiment_code in {"EXP04", "EXP05"} else None,
        "session": session_out(session),
        "steps": [step_out(item) for item in detail["steps"]],
        "sensors": submitted_snapshot,
        "topology": topology,
        "score": frozen_score,
        "evidences": [evidence_out(item) for item in detail["evidences"]],
        "logs": [
            {"id": item.id, "action": item.action, "detail_json": item.detail_json, "created_at": item.created_at}
            for item in detail["audit_logs"]
        ],
        "answers": [
            {"question_id": item.question_id, "answer_text": item.answer_text, "updated_at": item.updated_at}
            for item in detail["answers"]
        ],
        "captures": captures,
        "report": report_out(max(reports, key=lambda item: item.version)) if reports else None,
        "report_history": [report_out(item) for item in sorted(reports, key=lambda item: item.version, reverse=True)],
        "time_sync": time_evidence.json_data if time_evidence else None,
        "submission": submission_out(submission) if submission else None,
        "submitted_sensor_snapshot": submitted_snapshot if frozen_sensor_data else None,
    }


@router.get("/sessions/{session_id}", response_model=TeacherDetailOut)
def session_detail(
    session_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(teacher_user),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _detail_payload(db, settings, session_id)


@router.post("/submissions/{submission_id}/review", response_model=TeacherDetailOut)
def review(
    submission_id: int,
    payload: TeacherReviewRequest,
    db: Session = Depends(get_db),
    user: User = Depends(teacher_user),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    submission = db.get(Submission, submission_id)
    if submission is None:
        raise NotFoundError("Submission not found")
    TeacherService(settings).review(
        db,
        session_id=submission.session_id,
        final_score=payload.final_score,
        reason=payload.adjustment_reason,
        comment=payload.teacher_comment,
        teacher=user,
    )
    return _detail_payload(db, settings, submission.session_id)


@router.post("/submissions/{submission_id}/vision-review", response_model=TeacherDetailOut)
def vision_review(
    submission_id: int,
    payload: VisionReviewRequest,
    db: Session = Depends(get_db),
    user: User = Depends(teacher_user),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    from ..services.vision_review import review_submission
    submission = review_submission(db, settings, submission_id, payload, user)
    return _detail_payload(db, settings, submission.session_id)


@router.post("/submissions/{submission_id}/reports", response_model=ReportOut)
def regenerate_report(
    submission_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(teacher_user),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    submission = db.get(Submission, submission_id)
    if submission is None:
        raise NotFoundError("Submission not found")
    report = ReportService(settings).generate(db, submission)
    from ..services.common import audit
    audit(
        db,
        action="REPORT_REGENERATED",
        user_id=_user.id,
        session_id=submission.session_id,
        detail={"report_id": report.id, "version": report.version},
    )
    db.commit()
    return report_out(report)


@router.get("/exports/scores.csv")
def export_scores(
    class_name: str | None = None,
    term_id: int | None = None,
    teaching_class_id: int | None = None,
    experiment_code: str | None = None,
    db: Session = Depends(get_db),
    _user: User = Depends(teacher_user),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    content = TeacherService(settings).export_csv(db, class_name=class_name, experiment_code=experiment_code)
    return Response(
        content="\ufeff" + content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="experiment-scores.csv"'},
    )
