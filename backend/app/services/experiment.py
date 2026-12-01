from __future__ import annotations

from .calibration_dispatch import calibration_service

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..config import Settings, load_yaml
from ..enums import EvidenceType, STEP_CODES, SessionStatus, StepStatus
from ..errors import ConflictError, DomainValidationError, ForbiddenError, NotFoundError
from ..models import ExperimentSession, SessionStep, Student, StudentAnswer, Submission, User, Vehicle
from .common import assert_session_access, audit, get_session_or_404
from .device import DeviceBridge
from .evidence import EvidenceService


EDITABLE_STATUSES = {
    SessionStatus.CREATED.value,
    SessionStatus.READY.value,
    SessionStatus.RUNNING.value,
    SessionStatus.SUBMITTABLE.value,
    SessionStatus.VALIDATION_FAILED.value,
}


class ExperimentService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.device = DeviceBridge(settings)

    def _definition(self, code: str) -> dict[str, Any]:
        if code not in {"EXP01", "EXP02", "EXP03", "EXP04", "EXP05", "EXP06", "EXP07", "EXP08", "EXP10"}:
            raise NotFoundError(f"Experiment definition not found: {code}")
        definition = load_yaml(self.settings.rule_file(code))
        if not definition:
            raise NotFoundError(f"Experiment definition not found: {code}")
        return definition

    @staticmethod
    def _student(db: Session, user: User) -> Student:
        student = db.scalar(select(Student).where(Student.user_id == user.id))
        if student is None:
            raise ForbiddenError("The current account has no student profile")
        return student

    def create_or_continue(
        self,
        db: Session,
        *,
        experiment_code: str,
        vehicle_code: str | None,
        user: User,
        new_attempt: bool = False,
        defer_commit: bool = False,
        retry_of_session_id: int | None = None,
        enrollment_id: int | None = None,
    ) -> ExperimentSession:
        code = experiment_code.upper()
        if code == "EXP10":
            from .meteor import MeteorService
            MeteorService(self.settings).enabled()
        definition = self._definition(code)
        student = self._student(db, user)
        from .roster import resolve_enrollment, enrollment_context
        enrollment = resolve_enrollment(db, student, enrollment_id)
        selected_enrollment = enrollment.id if enrollment else None
        if retry_of_session_id is not None:
            source = get_session_or_404(db, retry_of_session_id)
            if source.student_id != student.id or source.enrollment_id != selected_enrollment:
                raise DomainValidationError('RETAKE_CLASS_MISMATCH', '补做必须属于同一学生和教学班，请从对应教学班进入')
        unfinished = db.scalar(
            select(ExperimentSession)
            .where(
                ExperimentSession.student_id == student.id,
                ExperimentSession.experiment_code == code,
                ExperimentSession.enrollment_id == selected_enrollment,
                ExperimentSession.status.in_(EDITABLE_STATUSES),
            )
            .order_by(ExperimentSession.created_at.desc())
            .options(selectinload(ExperimentSession.steps))
        )
        if unfinished is not None and not new_attempt:
            return unfinished

        vehicle: Vehicle | None = None
        if vehicle_code:
            vehicle = db.scalar(select(Vehicle).where(Vehicle.code == vehicle_code, Vehicle.enabled.is_(True)))
            if vehicle is None:
                raise NotFoundError("Enabled vehicle not found")
        else:
            vehicle = db.scalar(select(Vehicle).where(Vehicle.enabled.is_(True)).order_by(Vehicle.id))
        session = ExperimentSession(
            experiment_code=code,
            student_id=student.id,
            enrollment_id=selected_enrollment,
            teaching_context=enrollment_context(db, enrollment) if enrollment else None,
            vehicle_id=vehicle.id if vehicle else None,
            status=SessionStatus.READY.value,
        )
        db.add(session)
        db.flush()
        steps = definition.get("steps", [])
        step_codes = [str(item.get("code")) for item in steps if isinstance(item, dict) and item.get("code")]
        for code_item in step_codes or STEP_CODES:
            session.steps.append(SessionStep(step_code=code_item, status=StepStatus.PENDING.value))
        if code == "EXP02":
            from .sensor_config import SensorConfigurationService
            SensorConfigurationService(self.settings).freeze_course(db, session)
        elif code in {"EXP03", "EXP04", "EXP05", "EXP06", "EXP07", "EXP08", "EXP10"}:
            from .calibration import freeze_course
            freeze_course(db, session, self.settings)
        if code in {"EXP07", "EXP08", "EXP10"}:
            parent_query = select(ExperimentSession).join(Submission, Submission.session_id == ExperimentSession.id).where(
                ExperimentSession.student_id == student.id, ExperimentSession.experiment_code == code,
                ExperimentSession.id != session.id, ExperimentSession.enrollment_id == selected_enrollment)
            if retry_of_session_id is not None:
                parent_query = parent_query.where(ExperimentSession.id == retry_of_session_id)
            parent = db.scalar(parent_query.order_by(ExperimentSession.id.desc()).limit(1))
            if retry_of_session_id is not None and parent is None:
                raise DomainValidationError("INVALID_RETAKE_SOURCE", "补做必须关联本人同一实验的已提交记录")
            if parent is not None:
                EvidenceService.create(db, session_id=session.id, evidence_type=f"{code}_RETAKE_OF",
                    source="experiment_service", immutable=True,
                    data={"parent_session_id": parent.id, "parent_submission_id": parent.submission.id})
        audit(db, action="SESSION_CREATED", user_id=user.id, session_id=session.id, detail={"experiment": code})
        if defer_commit:
            db.flush()
        else:
            db.commit()
            db.refresh(session)
        return db.scalar(
            select(ExperimentSession)
            .where(ExperimentSession.id == session.id)
            .options(selectinload(ExperimentSession.steps))
        ) or session

    @staticmethod
    def get(db: Session, session_id: int, user: User) -> ExperimentSession:
        session = db.scalar(
            select(ExperimentSession)
            .where(ExperimentSession.id == session_id)
            .options(selectinload(ExperimentSession.steps))
        )
        if session is None:
            raise NotFoundError("Experiment session not found")
        assert_session_access(db, session, user)
        return session

    @staticmethod
    def _ensure_editable(session: ExperimentSession) -> None:
        if session.status not in EDITABLE_STATUSES:
            raise ConflictError("SESSION_IMMUTABLE", "Submitted experiment sessions are read-only")

    @staticmethod
    def _step(session: ExperimentSession, code: str) -> SessionStep:
        for step in session.steps:
            if step.step_code == code:
                return step
        raise NotFoundError(f"Session step not found: {code}")

    def _finish_step(
        self,
        db: Session,
        *,
        session: ExperimentSession,
        step_code: str,
        passed: bool,
        evidence_id: int,
    ) -> None:
        now = datetime.now(timezone.utc)
        step = self._step(session, step_code)
        step.started_at = step.started_at or now
        step.status = StepStatus.COMPLETED.value if passed else StepStatus.FAILED.value
        step.completed_at = now if passed else None
        step.evidence_id = evidence_id
        if session.start_time is None:
            session.start_time = now
        if session.status in {SessionStatus.READY.value, SessionStatus.CREATED.value}:
            session.status = SessionStatus.RUNNING.value
        self.recompute_submittable(session)
        db.flush()

    def recompute_submittable(self, session: ExperimentSession) -> None:
        complete = {step.step_code for step in session.steps if step.status == StepStatus.COMPLETED.value}
        required = {step.step_code for step in session.steps} if session.experiment_code in {"EXP03", "EXP04", "EXP05", "EXP06", "EXP07", "EXP08", "EXP10"} else set(STEP_CODES)
        if required and required.issubset(complete):
            session.status = SessionStatus.SUBMITTABLE.value
        elif session.status == SessionStatus.SUBMITTABLE.value:
            session.status = SessionStatus.RUNNING.value

    def installation_check(
        self,
        db: Session,
        *,
        session_id: int,
        manual_items: dict[str, bool],
        attachment_ids: list[str],
        user: User,
    ) -> tuple[bool, Any, dict[str, Any]]:
        session = self.get(db, session_id, user)
        self._ensure_editable(session)
        definition = self._definition(session.experiment_code)
        required_items = [str(item) for item in definition.get("manual_installation_items", [])]
        missing = [item for item in required_items if manual_items.get(item) is not True]
        attachment_pass = bool(attachment_ids) or not bool(definition.get("attachments_required", False))
        snapshot = self.device.connectivity_result()
        required_sensors = [sensor for sensor in snapshot["sensors"] if sensor["required"]]
        sensors_pass = bool(required_sensors) and all(sensor["online"] is True for sensor in required_sensors)
        infrastructure_pass = bool(snapshot.get("infrastructure_pass"))
        # Installation is the physical-observation and basic-interface step.
        # Topic availability and message quality belong to the following
        # connectivity step; otherwise one absent CAN publisher makes a fully
        # completed installation checklist fail for an unrelated reason.
        passed = not missing and attachment_pass
        details = {
            "manual_items": manual_items,
            "missing_manual_items": missing,
            "attachment_ids": attachment_ids,
            "attachments_pass": attachment_pass,
            "required_sensor_count": len(required_sensors),
            "required_sensor_online_count": sum(sensor["online"] is True for sensor in required_sensors),
            "sensor_online_required_for_pass": False,
            "sensors_pass": sensors_pass,
            "network_checks": snapshot.get("network", []),
            "serial_checks": snapshot.get("serial", []),
            "infrastructure_pass": infrastructure_pass,
            "sensor_snapshot": snapshot,
            "passed": passed,
        }
        evidence = EvidenceService.create(
            db,
            session_id=session.id,
            evidence_type=EvidenceType.INSTALLATION_CHECK.value,
            source="student_and_device_checks",
            data=details,
        )
        self._finish_step(db, session=session, step_code="installation", passed=passed, evidence_id=evidence.id)
        audit(
            db,
            action="INSTALLATION_CHECK",
            user_id=user.id,
            session_id=session.id,
            detail={"passed": passed, "infrastructure_pass": infrastructure_pass, "sensors_pass": sensors_pass},
        )
        db.commit()
        return passed, evidence, details

    def connectivity_check(
        self, db: Session, *, session_id: int, user: User
    ) -> tuple[bool, Any, dict[str, Any]]:
        session = self.get(db, session_id, user)
        self._ensure_editable(session)
        details = self.device.connectivity_result()
        lidar = next(
            (
                item for item in details.get("sensors", [])
                if item.get("sensor_type") == "lidar"
                and item.get("online") is True
                and float(item.get("hz") or 0) > 0
            ),
            None,
        )
        passed = lidar is not None
        details["system_passed"] = details.get("passed")
        details["passed"] = passed
        details["status"] = "PASS" if passed else "FAIL"
        details["course_passed"] = passed
        details["course_pass_reason"] = "lidar_pointcloud_available" if passed else "lidar_pointcloud_unavailable"
        evidence = EvidenceService.create(
            db,
            session_id=session.id,
            evidence_type=EvidenceType.CONNECTIVITY_SNAPSHOT.value,
            source=details.get("source", "sensor_agent"),
            data=details,
        )
        self._finish_step(db, session=session, step_code="connectivity", passed=passed, evidence_id=evidence.id)
        audit(db, action="CONNECTIVITY_CHECK", user_id=user.id, session_id=session.id, detail={"passed": passed})
        db.commit()
        return passed, evidence, details

    def time_sync_check(
        self, db: Session, *, session_id: int, user: User
    ) -> tuple[bool, Any, dict[str, Any]]:
        session = self.get(db, session_id, user)
        self._ensure_editable(session)
        details = self.device.time_sync_result()
        passed = bool(details["passed"])
        evidence = EvidenceService.create(
            db,
            session_id=session.id,
            evidence_type=EvidenceType.TIME_SYNC_SNAPSHOT.value,
            source=details.get("source", "sensor_agent"),
            data=details,
        )
        self._finish_step(db, session=session, step_code="time_sync", passed=passed, evidence_id=evidence.id)
        audit(db, action="TIME_SYNC_CHECK", user_id=user.id, session_id=session.id, detail={"passed": passed})
        db.commit()
        return passed, evidence, details

    def save_answers(
        self,
        db: Session,
        *,
        session_id: int,
        answers: list[dict[str, str]],
        user: User,
    ) -> list[StudentAnswer]:
        session = self.get(db, session_id, user)
        self._ensure_editable(session)
        definition = self._definition(session.experiment_code)
        if session.experiment_code in {"EXP02", "EXP03", "EXP04", "EXP05", "EXP06", "EXP07", "EXP08", "EXP10"}:
            from .calibration import CalibrationService, frozen_course
            session = calibration_service(self.settings, session.experiment_code).session(db, session_id, user, edit=True)
            definition = frozen_course(db, session, self.settings)
            question_map = {q["id"]: q for q in definition["answers"]}
            for item in answers:
                q = question_map.get(item["question_id"], {})
                if q.get("kind") == "choice" and item["answer_text"] not in {o["id"] for o in q["options"]}:
                    raise DomainValidationError("INVALID_CHOICE", "请选择题目提供的选项")
        allowed = {str(item["id"]) for item in definition.get("answers", []) if isinstance(item, dict) and item.get("id")}
        unknown = [item["question_id"] for item in answers if item["question_id"] not in allowed]
        if unknown:
            raise DomainValidationError("UNKNOWN_QUESTION", "Answer contains unknown question IDs", unknown)
        saved: list[StudentAnswer] = []
        for item in answers:
            answer = db.scalar(
                select(StudentAnswer).where(
                    StudentAnswer.session_id == session.id,
                    StudentAnswer.question_id == item["question_id"],
                )
            )
            if answer is None:
                answer = StudentAnswer(session_id=session.id, question_id=item["question_id"], answer_text=item["answer_text"])
                db.add(answer)
            else:
                answer.answer_text = item["answer_text"]
            saved.append(answer)
        EvidenceService.create(
            db,
            session_id=session.id,
            evidence_type=EvidenceType.STUDENT_ANSWER.value,
            source="student",
            data={"answers": answers},
        )
        if session.experiment_code in {"EXP02", "EXP03", "EXP04", "EXP05", "EXP06", "EXP07", "EXP08", "EXP10"}:
            from .calibration import CalibrationService
            db.flush()
            calibration_service(self.settings, session.experiment_code).refresh_answers(db, session)
        audit(db, action="ANSWERS_SAVED", user_id=user.id, session_id=session.id, detail={"count": len(saved)})
        db.commit()
        return saved
