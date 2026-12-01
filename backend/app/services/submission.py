from __future__ import annotations

from .calibration_dispatch import calibration_service

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..config import Settings, canonical_json, load_yaml
from ..enums import CaptureStatus, EvidenceType, STEP_CODES, SessionStatus, StepStatus
from ..errors import ConflictError, DomainValidationError
from ..models import Capture, Evidence, ExperimentSession, Student, StudentAnswer, Submission, User
from .common import assert_session_access, audit, get_session_or_404, sha256_json
from .device import DeviceBridge
from .evidence import EvidenceService
from .report import ReportService
from .scoring import ScoringService
from .capture import _safe_resolve_child, hash_bag_files


class SubmissionService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.scoring = ScoringService(settings)
        self.reports = ReportService(settings)
        self.device = DeviceBridge(settings)

    def _preflight(self, db: Session, session: ExperimentSession) -> tuple[Capture, list[StudentAnswer]]:
        failures: list[dict[str, Any]] = []
        if session.status not in {SessionStatus.SUBMITTABLE.value, SessionStatus.RUNNING.value}:
            failures.append({"code": "INVALID_SESSION_STATUS", "status": session.status})
        step_map = {step.step_code: step.status for step in session.steps}
        missing_steps = [code for code in STEP_CODES if step_map.get(code) != StepStatus.COMPLETED.value]
        if missing_steps:
            failures.append({"code": "REQUIRED_STEPS_INCOMPLETE", "steps": missing_steps})
        download_evidences = list(db.scalars(
            select(Evidence)
            .where(Evidence.session_id == session.id, Evidence.evidence_type == EvidenceType.CAPTURE_RESULT.value)
            .order_by(Evidence.created_at.desc())
        ))
        download = next((item for item in download_evidences if (item.json_data or {}).get("event") == "BAG_DOWNLOADED"), None)
        capture_id = (download.json_data or {}).get("capture_id") if download else None
        capture = db.get(Capture, capture_id) if isinstance(capture_id, int) else None
        if capture is not None and capture.session_id != session.id:
            capture = None
        if capture is None:
            failures.append({"code": "DOWNLOADED_CAPTURE_REQUIRED"})
        else:
            expected_hashes = (capture.validation_json or {}).get("file_hashes")
            try:
                capture_path = _safe_resolve_child(self.settings.data_root / "experiments", Path(capture.path))
                if capture.request_snapshot_json:
                    from .selected_capture import hashes
                    current_hashes = hashes(capture_path)
                else:
                    current_hashes = hash_bag_files(capture_path)
            except DomainValidationError:
                current_hashes = {}
            if not isinstance(expected_hashes, dict) or not expected_hashes or current_hashes != expected_hashes:
                failures.append(
                    {
                        "code": "CAPTURE_FILES_CHANGED",
                        "expected_files": sorted(expected_hashes) if isinstance(expected_hashes, dict) else [],
                        "current_files": sorted(current_hashes),
                    }
                )
        definition = load_yaml(self.settings.rule_file(session.experiment_code))
        required_questions = {str(item["id"]) for item in definition.get("answers", []) if item.get("required")}
        answers = list(db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == session.id)))
        answer_ids = {item.question_id for item in answers if item.answer_text.strip()}
        missing_answers = sorted(required_questions - answer_ids)
        if missing_answers:
            failures.append({"code": "REQUIRED_ANSWERS_MISSING", "question_ids": missing_answers})
        if definition.get("attachments_required"):
            installation = db.scalar(
                select(Evidence)
                .where(Evidence.session_id == session.id, Evidence.evidence_type == EvidenceType.INSTALLATION_CHECK.value)
                .order_by(Evidence.created_at.desc())
            )
            attachments = (installation.json_data or {}).get("attachment_ids", []) if installation else []
            if not attachments:
                failures.append({"code": "ATTACHMENT_REQUIRED"})
        if failures:
            raise DomainValidationError("SUBMISSION_PREFLIGHT_FAILED", "Submission preflight failed", failures)
        assert capture is not None
        return capture, answers

    @staticmethod
    def _iso(value: datetime | None) -> str | None:
        return value.isoformat() if value else None

    @staticmethod
    def _snapshot_evidence(item: Evidence) -> dict | None:
        if item.evidence_type.startswith("SENSOR_CONFIG_"):
            from .sensor_config import public_evidence
            return public_evidence(item.evidence_type, item.json_data or {})
        if item.evidence_type.startswith(("CALIBRATION_", "LIDAR_CAMERA_")):
            from .calibration import public_evidence
            return public_evidence(item.evidence_type, item.json_data or {})
        return item.json_data

    def submit(self, db: Session, *, session_id: int, user: User) -> Submission:
        existing = db.scalar(select(Submission).where(Submission.session_id == session_id))
        if existing is not None:
            session = get_session_or_404(db, session_id)
            assert_session_access(db, session, user)
            return existing
        session = db.scalar(
            select(ExperimentSession)
            .where(ExperimentSession.id == session_id)
            .options(
                selectinload(ExperimentSession.steps),
                selectinload(ExperimentSession.evidences),
                selectinload(ExperimentSession.student).selectinload(Student.user),
                selectinload(ExperimentSession.vehicle),
            )
            .with_for_update()
        )
        if session is None:
            session = get_session_or_404(db, session_id)
        assert_session_access(db, session, user)
        if session.experiment_code in {"EXP02", "EXP03", "EXP04", "EXP05", "EXP06", "EXP07", "EXP08", "EXP10"}:
            from .calibration import lock_session
            lock_session(db, session_id)
        # The first lookup is the fast idempotent path.  A concurrent submit
        # can commit while this transaction is waiting for the session row
        # lock, so check again after acquiring it.  Under PostgreSQL READ
        # COMMITTED this statement observes the winning transaction and
        # returns the same Submission instead of failing preflight on the now
        # immutable session.
        concurrent = db.scalar(select(Submission).where(Submission.session_id == session_id))
        if concurrent is not None:
            return concurrent
        calibration_snapshot = None
        if session.experiment_code in {"EXP02", "EXP03", "EXP04", "EXP05", "EXP06", "EXP07", "EXP08", "EXP10"}:
            from .calibration import CalibrationService
            calibration_snapshot, answers = calibration_service(self.settings, session.experiment_code).preflight(db, session)
            capture = None
        else:
            capture, answers = self._preflight(db, session)
        session.status = SessionStatus.VALIDATING.value

        if session.experiment_code == "EXP01":
            final_devices = self.device.connectivity_result()
            lidar = next(
                (
                    item for item in final_devices.get("sensors", [])
                    if item.get("sensor_type") == "lidar"
                    and item.get("online") is True
                    and float(item.get("hz") or 0) > 0
                ),
                None,
            )
            final_devices["system_passed"] = final_devices.get("passed")
            final_devices["passed"] = lidar is not None
            final_devices["status"] = "PASS" if lidar is not None else "FAIL"
            final_devices["course_pass_reason"] = "lidar_pointcloud_available" if lidar is not None else "lidar_pointcloud_unavailable"
            final_evidence = EvidenceService.create(
                db,
                session_id=session.id,
                evidence_type=EvidenceType.SENSOR_STATUS_SNAPSHOT.value,
                source=final_devices.get("source", "sensor_agent_pre_submit"),
                data=final_devices,
            )
            if not final_devices.get("passed"):
                session.status = SessionStatus.VALIDATION_FAILED.value
                audit(db, action="SUBMISSION_PREFLIGHT_SENSOR_FAILED", user_id=user.id, session_id=session.id, detail={"evidence_id": final_evidence.id})
                db.commit()
                raise DomainValidationError(
                    "FINAL_SENSOR_CHECK_FAILED",
                    "提交时未检测到持续到达的激光雷达点云",
                    {"evidence_id": final_evidence.id, "status": final_devices.get("status")},
                )

        score = self.scoring.calculate(db, session)
        evidence_rows = list(
            db.scalars(select(Evidence).where(Evidence.session_id == session.id).order_by(Evidence.id))
        )
        snapshot: dict[str, Any] = {
            "schema_version": 1,
            "session": {
                "id": session.id,
                "experiment_code": session.experiment_code,
                "enrollment_id": session.enrollment_id,
                "teaching_context": session.teaching_context,
                "start_time": self._iso(session.start_time),
                "submit_time": datetime.now(timezone.utc).isoformat(),
                "revision": session.revision,
            },
            "student": {
                "id": session.student.id,
                "student_no": session.student.student_no,
                "class_name": session.student.class_name,
                "name": session.student.user.display_name,
            },
            "vehicle": {
                "id": session.vehicle.id if session.vehicle else None,
                "code": session.vehicle.code if session.vehicle else None,
                "name": session.vehicle.name if session.vehicle else None,
            },
            "steps": [
                {
                    "code": item.step_code,
                    "status": item.status,
                    "started_at": self._iso(item.started_at),
                    "completed_at": self._iso(item.completed_at),
                    "evidence_id": item.evidence_id,
                }
                for item in session.steps
            ],
            "capture": {
                "id": capture.id,
                "dataset_name": capture.dataset_name,
                "requested_duration_sec": capture.requested_duration_sec,
                "actual_duration_sec": capture.actual_duration_sec,
                "size_bytes": capture.size_bytes,
                "validation": capture.validation_json,
            } if capture else None,
            ("meteor" if session.experiment_code == "EXP10" else "fusion" if session.experiment_code == "EXP08" else "sensor_config" if session.experiment_code == "EXP02" else "vision" if session.experiment_code == "EXP07" else "pointcloud" if session.experiment_code == "EXP03" else "perception" if session.experiment_code == "EXP06" else "calibration"): calibration_snapshot,
            "answers": [{"question_id": item.question_id, "answer_text": item.answer_text} for item in answers],
            "score": score,
            "evidence_index": [
                {
                    "id": item.id,
                    "type": item.evidence_type,
                    "source": item.source,
                    "sha256": item.sha256,
                    "created_at": self._iso(item.created_at),
                    "data": self._snapshot_evidence(item),
                }
                for item in evidence_rows
            ],
        }
        if session.experiment_code == "EXP01":
            from ..exp01_report import freeze_definition
            # Freeze descriptors/prompts with evidence so a later configuration
            # change cannot change the meaning of an already submitted report.
            snapshot["exp01_definition"] = freeze_definition(self.settings)
        digest = sha256_json(snapshot)
        submission_evidence = EvidenceService.create(
            db,
            session_id=session.id,
            evidence_type=EvidenceType.SUBMISSION_SNAPSHOT.value,
            source="submission_service",
            data=snapshot,
            immutable=True,
        )
        EvidenceService.freeze_session(db, session.id)
        experiments_root = (self.settings.data_root / "experiments").resolve()
        snapshot_dir = _safe_resolve_child(
            experiments_root,
            experiments_root / str(datetime.now(timezone.utc).year) / session.experiment_code / session.student.student_no / f"session_{session.id:06d}",
        )
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        snapshot_path = snapshot_dir / "submission.json"
        temp_path = snapshot_dir / ".submission.tmp"
        temp_path.write_text(canonical_json(snapshot), encoding="utf-8")
        os.replace(temp_path, snapshot_path)
        submission = Submission(
            session_id=session.id,
            snapshot_json=snapshot,
            snapshot_sha256=digest,
            auto_score=score["total"],
            status="SUBMITTED",
        )
        db.add(submission)
        session.submit_time = datetime.now(timezone.utc)
        session.final_score = None if session.experiment_code == "EXP07" else score["total"]
        session.status = SessionStatus.SUBMITTED.value
        audit(
            db,
            action="SESSION_SUBMITTED",
            user_id=user.id,
            session_id=session.id,
            detail={"snapshot_sha256": digest, "evidence_id": submission_evidence.id},
        )
        try:
            db.flush()
            if session.experiment_code != "EXP07":
                submission.status = "GRADED"
                session.status = SessionStatus.GRADED.value
            report = self.reports.generate(db, submission)
            if report.status == "READY":
                session.status = SessionStatus.REPORT_READY.value
                submission.status = "REPORT_READY"
            db.commit()
        except IntegrityError:
            db.rollback()
            concurrent = db.scalar(select(Submission).where(Submission.session_id == session_id))
            if concurrent is not None:
                return concurrent
            raise
        db.refresh(submission)
        return submission
