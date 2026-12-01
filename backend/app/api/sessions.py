from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse, HTMLResponse
from pathlib import Path
import time
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..config import Settings, load_yaml
from ..dependencies import get_app_settings, get_current_user, get_db, require_roles
from ..enums import EvidenceType, Role
from ..errors import DomainValidationError, NotFoundError, ServiceUnavailableError
from ..models import AuditLog, Capture, Evidence, ExperimentSession, Report, Student, StudentAnswer, Submission, User
from ..schemas import (
    AnswersUpdate,
    AuditLogOut,
    CaptureCreate,
    CaptureOut,
    CheckResult,
    EvidenceOut,
    InstallationCheckRequest,
    QuestionOut,
    ReportOut,
    ScorePreviewOut,
    SensorSnapshotOut,
    SessionCreate,
    SessionOut,
    StepOut,
    StudentAnswerOut,
    SubmissionPublicOut,
    TimeSyncOut,
    TopologyOut,
)
from ..services.capture import CaptureService
from ..services.common import assert_session_access, get_session_or_404
from ..services.device import DeviceBridge
from ..services.experiment import ExperimentService
from ..services.scoring import ScoringService
from ..services.submission import SubmissionService
from .serializers import (
    CAMERA_PREVIEW_IDS,
    evidence_out,
    report_out,
    score_out,
    sensor_snapshot_out,
    session_out,
    step_out,
    submission_out,
)


router = APIRouter(tags=["experiment-sessions"])


def _session_query():
    return (
        select(ExperimentSession)
        .options(
            selectinload(ExperimentSession.student).selectinload(Student.user),
            selectinload(ExperimentSession.vehicle),
            selectinload(ExperimentSession.steps),
            selectinload(ExperimentSession.submission),
        )
    )


def _capture_out(item: Capture) -> dict[str, Any]:
    return {
        "id": item.id,
        "session_id": item.session_id,
        "job_id": item.job_id,
        "requested_duration_sec": item.requested_duration_sec,
        "actual_duration_sec": item.actual_duration_sec,
        "dataset_name": item.dataset_name,
        "size_bytes": item.size_bytes,
        "status": item.status,
        "elapsed_sec": getattr(item, "elapsed_sec", (item.progress_json or {}).get("elapsed_sec")),
        "progress_percent": getattr(item, "progress_percent", (item.progress_json or {}).get("progress_percent")),
        "topic_progress": getattr(item, "topic_progress", {k:v.get("messages",0) for k,v in (item.progress_json or {}).get("topics",{}).items()} or None),
        "request_snapshot_json": item.request_snapshot_json,
        "progress_json": item.progress_json,
        "validation_status": item.validation_status,
        "validation_json": item.validation_json,
        "started_at": item.started_at,
        "completed_at": item.completed_at,
        "created_at": item.created_at,
    }


def _answer_out(item: StudentAnswer) -> dict[str, Any]:
    return {"question_id": item.question_id, "answer_text": item.answer_text, "updated_at": item.updated_at}


@router.post("/experiments/{experiment_code}/sessions", response_model=SessionOut)
def create_or_continue(
    experiment_code: str,
    payload: SessionCreate | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.STUDENT)),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    session = ExperimentService(settings).create_or_continue(
        db,
        experiment_code=experiment_code,
        vehicle_code=payload.vehicle_code if payload else None,
        enrollment_id=payload.enrollment_id if payload else None,
        user=user,
    )
    session = db.scalar(_session_query().where(ExperimentSession.id == session.id)) or session
    return session_out(session)


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(
    mine: bool = Query(default=True),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    query = _session_query().order_by(ExperimentSession.created_at.desc())
    if user.role == Role.STUDENT.value or mine:
        if user.student is None:
            return []
        query = query.where(ExperimentSession.student_id == user.student.id)
    rows = list(db.scalars(query))
    return [session_out(item) for item in rows]


@router.get("/sessions/{session_id}", response_model=SessionOut)
def get_session(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    session = db.scalar(_session_query().where(ExperimentSession.id == session_id))
    if session is None:
        raise NotFoundError("Experiment session not found")
    assert_session_access(db, session, user)
    return session_out(session)


@router.get("/sessions/{session_id}/steps", response_model=list[StepOut])
def get_steps(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[dict[str, Any]]:
    session = get_session_or_404(db, session_id)
    assert_session_access(db, session, user)
    return [step_out(item) for item in session.steps]


@router.get("/sessions/{session_id}/devices", response_model=SensorSnapshotOut)
def get_devices(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    session = get_session_or_404(db, session_id)
    assert_session_access(db, session, user)
    return sensor_snapshot_out(DeviceBridge(settings).read_snapshot(), session_id)


@router.get("/sessions/{session_id}/previews/{sensor_id}.jpg")
def camera_preview(
    session_id: int,
    sensor_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> FileResponse:
    session = get_session_or_404(db, session_id)
    assert_session_access(db, session, user)
    if sensor_id not in CAMERA_PREVIEW_IDS:
        raise NotFoundError("Camera preview sensor is not configured")
    root = settings.preview_root.resolve()
    path = (root / f"{sensor_id}.jpg").resolve()
    if root not in path.parents:
        raise NotFoundError("Camera preview sensor is not configured")
    if not path.is_file():
        raise NotFoundError("Camera preview frame is not available", {"sensor_id": sensor_id})
    age_sec = time.time() - path.stat().st_mtime
    if age_sec < -2 or age_sec > settings.preview_stale_after_sec:
        raise ServiceUnavailableError(
            "PREVIEW_FRAME_STALE",
            "Camera preview frame is stale",
            {"sensor_id": sensor_id, "age_sec": round(age_sec, 3)},
        )
    # The gateway atomically renames complete JPEGs into this directory. This
    # endpoint is strictly read-only and never decodes or fabricates a frame.
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"},
    )


@router.get("/sessions/{session_id}/topology", response_model=TopologyOut)
def get_topology(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    session = get_session_or_404(db, session_id)
    assert_session_access(db, session, user)
    raw = DeviceBridge(settings).topology()
    vehicle_cfg = load_yaml(settings.config_file("vehicle.yaml"))
    sensors = {str(item["id"]): item for item in vehicle_cfg.get("sensors", []) if isinstance(item, dict) and item.get("id")}
    nodes: list[dict[str, Any]] = []
    for node in raw["nodes"]:
        node_id = str(node.get("id"))
        sensor = sensors.get(node_id) or (node if node.get("unplaced") else None)
        nodes.append(
            {
                "id": node_id,
                "label": sensor.get("name", node_id) if sensor else ("车载计算机" if node_id == "computer" else node_id),
                "type": "sensor" if sensor else "compute" if node.get("type") == "computer" else str(node.get("type", "network")),
                "sensor_id": node_id if sensor else None,
                "required": bool(sensor.get("required")) if sensor else False,
                "meta": {"sensor_type": sensor.get("type"), "x": node.get("x"), "y": node.get("y"), "unplaced": node.get("unplaced", False)} if sensor else {"x": node.get("x"), "y": node.get("y")},
            }
        )
    return {
        "vehicle_id": raw["vehicle"],
        "vehicle_name": vehicle_cfg.get("vehicle", {}).get("name"),
        "nodes": nodes,
        "links": [
            {"source": item.get("from"), "target": item.get("to"), "protocol": item.get("link")}
            for item in raw["edges"]
        ],
    }


@router.post("/sessions/{session_id}/checks/installation", response_model=CheckResult)
def installation_check(
    session_id: int,
    payload: InstallationCheckRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.STUDENT)),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    manual_items = payload.normalized_items()
    if not manual_items:
        raise DomainValidationError("MANUAL_CHECKLIST_REQUIRED", "Installation checklist cannot be empty")
    passed, evidence, details = ExperimentService(settings).installation_check(
        db, session_id=session_id, manual_items=manual_items, attachment_ids=payload.attachment_ids, user=user
    )
    return {
        "check_type": "installation",
        "status": "COMPLETED" if passed else "FAILED",
        "quality": "PASS" if passed else "FAIL",
        "evidence_id": evidence.id,
        "reason": None if passed else "Manual installation, attachment, or infrastructure checks failed",
        "details": details,
    }


@router.post("/sessions/{session_id}/checks/connectivity", response_model=CheckResult)
def connectivity_check(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.STUDENT)),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    passed, evidence, details = ExperimentService(settings).connectivity_check(db, session_id=session_id, user=user)
    quality = details.get("status", "UNKNOWN")
    if quality not in {"PASS", "FAIL", "UNKNOWN"}:
        quality = "WARNING"
    return {
        "check_type": "connectivity",
        "status": "COMPLETED" if passed else "FAILED",
        "quality": quality,
        "evidence_id": evidence.id,
        "reason": details.get("reason"),
        "details": details,
    }


def _time_sync_payload(data: dict[str, Any], evidence_id: int | None = None) -> dict[str, Any]:
    status = data.get("status", "UNKNOWN")
    quality = "PASS" if status in {"PASS", "EXCELLENT"} else "FAIL" if status == "FAIL" else "UNKNOWN"
    offsets = data.get("offsets_ms", {})
    return {
        "check_type": "time_sync",
        "status": "COMPLETED" if data.get("passed") else "FAILED",
        "quality": quality,
        "evidence_id": evidence_id,
        "max_offset_ms": data.get("max_offset_ms"),
        "ptp_status": status if data.get("mode") == "ptp" else None,
        "checked_at": datetime.now(timezone.utc),
        "sensor_offsets": [
            {"sensor_id": key, "name": key, "offset_ms": value, "quality": "PASS" if isinstance(value, (int, float)) and value <= data.get("pass_ms", 20) else "FAIL"}
            for key, value in offsets.items()
        ],
        "reason": data.get("reason"),
        "details": data,
    }


@router.post("/sessions/{session_id}/checks/time-sync", response_model=TimeSyncOut)
def time_sync_check(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.STUDENT)),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    _passed, evidence, details = ExperimentService(settings).time_sync_check(db, session_id=session_id, user=user)
    return _time_sync_payload(details, evidence.id)


@router.get("/sessions/{session_id}/time-sync", response_model=TimeSyncOut)
def get_time_sync(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    session = get_session_or_404(db, session_id)
    assert_session_access(db, session, user)
    evidence = db.scalar(
        select(Evidence)
        .where(Evidence.session_id == session_id, Evidence.evidence_type == EvidenceType.TIME_SYNC_SNAPSHOT.value)
        .order_by(Evidence.created_at.desc())
    )
    return _time_sync_payload(evidence.json_data if evidence and evidence.json_data else {"status": "UNKNOWN", "reason": "NO_TIME_SYNC_EVIDENCE"}, evidence.id if evidence else None)


@router.get("/sessions/{session_id}/capture-options")
def capture_options(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    session = get_session_or_404(db, session_id)
    assert_session_access(db, session, user)
    if session.experiment_code != "EXP01":
        raise DomainValidationError("WRONG_EXPERIMENT", "仅供实验一使用")
    from ..services.capture_selection import options
    return options(settings)


@router.post("/captures/{capture_id}/cancel", response_model=CaptureOut)
def cancel_capture(capture_id: int, db: Session = Depends(get_db), user: User = Depends(require_roles(Role.STUDENT)), settings: Settings = Depends(get_app_settings)):
    return _capture_out(CaptureService(settings).cancel(db,capture_id,user))


@router.get("/captures/{capture_id}/files")
def capture_files(capture_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    return CaptureService(settings).files(db,capture_id,user)


@router.get("/captures/{capture_id}/files/{file_id}")
def capture_file(capture_id: int, file_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    path = CaptureService(settings).download(db,capture_id,user,file_id)
    return FileResponse(path,filename=path.name)


@router.post("/sessions/{session_id}/captures", response_model=CaptureOut)
def create_capture(
    session_id: int,
    payload: CaptureCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.STUDENT)),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _capture_out(CaptureService(settings).create(
        db, session_id=session_id, duration_sec=payload.duration_sec, dataset_name=payload.dataset_name, user=user, selected_topic_ids=payload.selected_topic_ids, options_version=payload.options_version, validate_after_recording=payload.validate_after_recording
    ))


@router.get("/sessions/{session_id}/captures", response_model=list[CaptureOut])
def list_captures(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> list[dict[str, Any]]:
    session = get_session_or_404(db, session_id)
    assert_session_access(db, session, user)
    service = CaptureService(settings)
    captures = list(db.scalars(select(Capture).where(Capture.session_id == session_id).order_by(Capture.created_at.desc())))
    return [_capture_out(service.refresh(db, item, user.id)) for item in captures]


@router.get("/captures/{capture_id}", response_model=CaptureOut)
def get_capture(
    capture_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _capture_out(CaptureService(settings).get(db, capture_id=capture_id, user=user))


@router.get("/sessions/{session_id}/answers", response_model=list[StudentAnswerOut])
def get_answers(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[dict[str, Any]]:
    session = get_session_or_404(db, session_id)
    assert_session_access(db, session, user)
    return [_answer_out(item) for item in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == session_id).order_by(StudentAnswer.question_id))]


@router.get("/sessions/{session_id}/questions", response_model=list[QuestionOut])
def get_questions(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> list[dict[str, Any]]:
    session = get_session_or_404(db, session_id)
    assert_session_access(db, session, user)
    definition = load_yaml(settings.rule_file(session.experiment_code))
    if session.experiment_code in {"EXP02", "EXP03", "EXP04", "EXP05", "EXP06", "EXP07", "EXP08", "EXP10"}:
        from ..services.calibration import frozen_course
        definition = frozen_course(db, session, settings)
    return [
        {
            "id": item.get("id"),
            "title": f"问题 {index}",
            "prompt": item.get("prompt"),
            "required": bool(item.get("required", False)),
            "kind": item.get("kind", "text"),
            "options": item.get("options", []),
        }
        for index, item in enumerate(definition.get("answers", []), 1)
    ]


@router.put("/sessions/{session_id}/answers", response_model=list[StudentAnswerOut])
def save_answers(
    session_id: int,
    payload: AnswersUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.STUDENT)),
    settings: Settings = Depends(get_app_settings),
) -> list[dict[str, Any]]:
    return [_answer_out(item) for item in ExperimentService(settings).save_answers(
        db, session_id=session_id, answers=[item.model_dump() for item in payload.answers], user=user
    )]


@router.get("/sessions/{session_id}/score-preview", response_model=ScorePreviewOut)
def get_score(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    session = get_session_or_404(db, session_id)
    assert_session_access(db, session, user)
    score = ScoringService(settings).calculate(db, session)
    db.commit()
    response = score_out(score, session)
    definition = load_yaml(settings.rule_file(session.experiment_code))
    if session.experiment_code in {"EXP02", "EXP03", "EXP04", "EXP05", "EXP06", "EXP07", "EXP08", "EXP10"}:
        from ..services.calibration import frozen_course
        definition = frozen_course(db, session, settings)
    required = {str(item["id"]) for item in definition.get("answers", []) if item.get("required")}
    answered = {
        item.question_id
        for item in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == session.id))
        if item.answer_text.strip()
    }
    missing_answers = sorted(required - answered)
    if missing_answers:
        response["blocking_reasons"].append("REQUIRED_ANSWERS_MISSING:" + ",".join(missing_answers))
    if definition.get("attachments_required"):
        installation = db.scalar(
            select(Evidence)
            .where(Evidence.session_id == session.id, Evidence.evidence_type == EvidenceType.INSTALLATION_CHECK.value)
            .order_by(Evidence.created_at.desc())
        )
        if not installation or not (installation.json_data or {}).get("attachment_ids"):
            response["blocking_reasons"].append("ATTACHMENT_REQUIRED")
    response["can_submit"] = bool(response["can_submit"] and not response["blocking_reasons"])
    return response


@router.get("/sessions/{session_id}/evidences", response_model=list[EvidenceOut])
def get_evidences(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[dict[str, Any]]:
    session = get_session_or_404(db, session_id)
    assert_session_access(db, session, user)
    rows = list(db.scalars(select(Evidence).where(Evidence.session_id == session_id).order_by(Evidence.created_at.desc())))
    return [evidence_out(item) for item in rows]


@router.get("/sessions/{session_id}/logs", response_model=list[AuditLogOut])
def get_logs(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[dict[str, Any]]:
    session = get_session_or_404(db, session_id)
    assert_session_access(db, session, user)
    rows = list(db.scalars(select(AuditLog).where(AuditLog.session_id == session_id).order_by(AuditLog.created_at.desc())))
    return [
        {
            "id": item.id,
            "action": item.action,
            "message": item.action.replace("_", " ").title(),
            "level": "ERROR" if "FAILED" in item.action else "INFO",
            "detail_json": item.detail_json,
            "created_at": item.created_at,
        }
        for item in rows
    ]


@router.post("/sessions/{session_id}/submit", response_model=SubmissionPublicOut)
def submit(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.STUDENT)),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return submission_out(SubmissionService(settings).submit(db, session_id=session_id, user=user))


@router.get("/submissions/{submission_id}/report", response_model=ReportOut)
def get_report(submission_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict[str, Any]:
    submission = db.get(Submission, submission_id)
    if submission is None:
        raise NotFoundError("Submission not found")
    assert_session_access(db, submission.session, user)
    report = db.scalar(select(Report).where(Report.submission_id == submission_id).order_by(Report.version.desc()))
    if report is None:
        raise NotFoundError("Report not found")
    return report_out(report)


@router.get("/sessions/{session_id}/report-preview", response_class=HTMLResponse)
def preview_report(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> HTMLResponse:
    from ..services.report import ReportService
    session = get_session_or_404(db, session_id)
    assert_session_access(db, session, user)
    if session.experiment_code != "EXP01":
        raise NotFoundError("Result preview is available for EXP01 only")
    return HTMLResponse(ReportService(settings).render_preview(db, session), headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'self'",
    })
