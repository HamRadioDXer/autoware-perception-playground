from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..models import Evidence, ExperimentSession, Report, Submission


CAMERA_PREVIEW_IDS = frozenset(
    {"cam_front", "cam_front_left", "cam_front_right", "cam_rear_left", "cam_rear_right", "cam_rear"}
)


def sensor_snapshot_out(snapshot: dict[str, Any], session_id: int) -> dict[str, Any]:
    """Serialize a device snapshot consistently for REST and WebSocket."""
    sensors: list[dict[str, Any]] = []
    for raw in snapshot.get("sensors", []):
        sensor = dict(raw)
        if sensor.get("sensor_id") in CAMERA_PREVIEW_IDS:
            sensor["preview_url"] = (
                f"/api/v1/sessions/{session_id}/previews/{sensor['sensor_id']}.jpg"
            )
        sensors.append(sensor)
    return {
        "sensors": sensors,
        "network": snapshot.get("network", []),
        "serial": snapshot.get("serial", []),
        "generated_at": snapshot.get("generated_at"),
        "stale": not snapshot.get("available", False),
        "source": snapshot.get("source", "sensor_agent") if snapshot.get("available") else "unavailable",
        "reason": snapshot.get("reason"),
    }


def session_out(session: ExperimentSession) -> dict[str, Any]:
    return {
        "id": session.id,
        "experiment_code": session.experiment_code,
        "enrollment_id": session.enrollment_id,
        "teaching_context": session.teaching_context,
        "status": session.status,
        "student_id": session.student_id,
        "student_name": session.student.user.display_name if session.student and session.student.user else None,
        "student_no": session.student.student_no if session.student else None,
        "class_name": session.student.class_name if session.student else None,
        "vehicle_id": session.vehicle_id,
        "vehicle_code": session.vehicle.code if session.vehicle else None,
        "vehicle_name": session.vehicle.name if session.vehicle else None,
        "start_time": session.start_time,
        "submit_time": session.submit_time,
        "score_preview": session.score_preview,
        "final_score": session.final_score,
        "revision": session.revision,
        "steps": [step_out(item) for item in session.steps],
        "submission_id": session.submission.id if session.submission else None,
        "created_at": session.created_at,
        "updated_at": session.updated_at,
    }


def step_out(step: Any) -> dict[str, Any]:
    return {
        "id": step.id,
        "step_code": step.step_code,
        "status": step.status,
        "started_at": step.started_at,
        "completed_at": step.completed_at,
        "evidence_id": step.evidence_id,
    }


def evidence_out(item: Evidence) -> dict[str, Any]:
    data = item.json_data or {}
    if item.evidence_type.startswith("SENSOR_CONFIG_"):
        from ..services.sensor_config import public_evidence
        data = public_evidence(item.evidence_type, data)
    if item.evidence_type.startswith(("CALIBRATION_", "LIDAR_CAMERA_")):
        from ..services.calibration import public_evidence
        data = public_evidence(item.evidence_type, data)
    quality = data.get("quality") or data.get("status")
    if not isinstance(quality, str) or quality not in {"PASS", "WARNING", "FAIL", "UNKNOWN"}:
        quality = "PASS" if data.get("passed") is True else "FAIL" if data.get("passed") is False else "UNKNOWN"
    return {
        "id": item.id,
        "evidence_type": item.evidence_type,
        "source": item.source,
        "summary": data.get("reason") or data.get("status"),
        "quality": quality,
        "json_data": data,
        "file_path": None,  # never expose server filesystem paths
        "sha256": item.sha256,
        "immutable": item.immutable,
        "created_at": item.created_at,
    }


def submission_out(item: Submission) -> dict[str, Any]:
    return {
        "id": item.id,
        "session_id": item.session_id,
        "submitted_at": item.submitted_at,
        "snapshot_sha256": item.snapshot_sha256,
        "auto_score": item.auto_score,
        "teacher_score": item.teacher_score,
        "final_score": item.teacher_score if item.teacher_score is not None else None if item.session.experiment_code == "EXP07" else item.auto_score,
        "review_status": ("reviewed" if item.teacher_score is not None else "pending") if item.session.experiment_code == "EXP07" else None,
        "teacher_comment": item.teacher_comment,
        "adjustment_reason": item.adjustment_reason,
        "status": item.status,
    }


def report_out(item: Report) -> dict[str, Any]:
    return {
        "id": item.id,
        "submission_id": item.submission_id,
        "version": item.version,
        "status": item.status,
        "html_url": f"/api/v1/reports/{item.id}/html" if item.html_path else None,
        "pdf_url": f"/api/v1/reports/{item.id}/pdf" if item.pdf_path else None,
        "docx_url": f"/api/v1/reports/{item.id}/docx" if item.docx_path else None,
        "generated_at": item.generated_at,
        "error": item.error,
    }


def score_out(score: dict[str, Any], session: ExperimentSession) -> dict[str, Any]:
    blockers = [step.step_code for step in session.steps if step.status != "COMPLETED"]
    return {
        "total_score": score["total"],
        "max_score": score["max_score"],
        "can_submit": session.status == "SUBMITTABLE" and not blockers,
        "blocking_reasons": [f"STEP_INCOMPLETE:{code}" for code in blockers],
        "items": [
            {
                "id": item["id"],
                "code": item["id"],
                "name": item["name"],
                "score": item["score"],
                "max_score": item["max_score"],
                "passed": item["score"] >= item["max_score"] * 0.6 if item["max_score"] else True,
                "quality": "UNKNOWN" if session.experiment_code == 'EXP05' and not item['evidence_ids'] else "PASS" if item["score"] >= item["max_score"] * 0.8 else "WARNING" if item["score"] > 0 else "FAIL",
                "reason": item["reason"],
                "evidence_ids": item["evidence_ids"],
            }
            for item in score["items"]
        ],
        "generated_at": datetime.now(timezone.utc),
    }
