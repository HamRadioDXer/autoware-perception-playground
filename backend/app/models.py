from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, event, inspect
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    student: Mapped[Student | None] = relationship(back_populates="user", uselist=False)


class Student(Base):
    __tablename__ = "students"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    student_no: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    class_name: Mapped[str | None] = mapped_column(String(128))
    roster_managed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    user: Mapped[User] = relationship(back_populates="student")
    sessions: Mapped[list[ExperimentSession]] = relationship(back_populates="student")


class Vehicle(Base):
    __tablename__ = "vehicles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    agent_endpoint: Mapped[str | None] = mapped_column(String(255))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    sessions: Mapped[list[ExperimentSession]] = relationship(back_populates="vehicle")


class ExperimentSession(Base):
    __tablename__ = "experiment_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    experiment_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), nullable=False, index=True)
    enrollment_id: Mapped[int | None] = mapped_column(ForeignKey("enrollments.id"), index=True)
    teaching_context: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id"), index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submit_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    score_preview: Mapped[float | None] = mapped_column(Float)
    final_score: Mapped[float | None] = mapped_column(Float)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    student: Mapped[Student] = relationship(back_populates="sessions")
    vehicle: Mapped[Vehicle | None] = relationship(back_populates="sessions")
    steps: Mapped[list[SessionStep]] = relationship(back_populates="session", cascade="all, delete-orphan")
    evidences: Mapped[list[Evidence]] = relationship(back_populates="session", cascade="all, delete-orphan")
    captures: Mapped[list[Capture]] = relationship(back_populates="session", cascade="all, delete-orphan")
    answers: Mapped[list[StudentAnswer]] = relationship(back_populates="session", cascade="all, delete-orphan")
    submission: Mapped[Submission | None] = relationship(back_populates="session", uselist=False)


class SessionStep(Base):
    __tablename__ = "session_steps"
    __table_args__ = (UniqueConstraint("session_id", "step_code", name="uq_session_step"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("experiment_sessions.id"), nullable=False, index=True)
    step_code: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    evidence_id: Mapped[int | None] = mapped_column(ForeignKey("evidences.id", use_alter=True))

    session: Mapped[ExperimentSession] = relationship(back_populates="steps", foreign_keys=[session_id])
    evidence: Mapped[Evidence | None] = relationship(foreign_keys=[evidence_id], post_update=True)


class Evidence(Base):
    __tablename__ = "evidences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("experiment_sessions.id"), nullable=False, index=True)
    evidence_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    json_data: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    file_path: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    immutable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    session: Mapped[ExperimentSession] = relationship(back_populates="evidences", foreign_keys=[session_id])


class Capture(Base):
    __tablename__ = "captures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("experiment_sessions.id"), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    requested_duration_sec: Mapped[float] = mapped_column(Float, nullable=False)
    actual_duration_sec: Mapped[float | None] = mapped_column(Float)
    dataset_name: Mapped[str] = mapped_column(String(255), nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    validation_status: Mapped[str | None] = mapped_column(String(32))
    validation_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    request_snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    progress_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    session: Mapped[ExperimentSession] = relationship(back_populates="captures")


class Submission(Base):
    __tablename__ = "submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("experiment_sessions.id"), unique=True, nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    auto_score: Mapped[float] = mapped_column(Float, nullable=False)
    teacher_score: Mapped[float | None] = mapped_column(Float)
    teacher_comment: Mapped[str | None] = mapped_column(Text)
    adjustment_reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), nullable=False)

    session: Mapped[ExperimentSession] = relationship(back_populates="submission")
    reports: Mapped[list[Report]] = relationship(back_populates="submission", cascade="all, delete-orphan")


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (UniqueConstraint("submission_id", "version", name="uq_submission_report_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    html_path: Mapped[str | None] = mapped_column(Text)
    pdf_path: Mapped[str | None] = mapped_column(Text)
    docx_path: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    submission: Mapped[Submission] = relationship(back_populates="reports")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    session_id: Mapped[int | None] = mapped_column(ForeignKey("experiment_sessions.id"), index=True)
    action: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    detail_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class CalibrationDataset(Base):
    __tablename__ = "calibration_datasets"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("experiment_sessions.id"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    manifest_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    inspection_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class CalibrationJob(Base):
    __tablename__ = "calibration_jobs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("experiment_sessions.id"), index=True, nullable=False)
    dataset_id: Mapped[str | None] = mapped_column(ForeignKey("calibration_datasets.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    result_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    stage: Mapped[str] = mapped_column(String(255), nullable=False, default="等待处理")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    stop_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WorkbenchLaunch(Base):
    __tablename__ = "workbench_launches"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("experiment_sessions.id"), nullable=False, index=True)
    ticket_sha256: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    process_id: Mapped[int | None] = mapped_column(Integer)
    process_identity: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)


class StudentAnswer(Base):
    __tablename__ = "student_answers"
    __table_args__ = (UniqueConstraint("session_id", "question_id", name="uq_session_question"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("experiment_sessions.id"), nullable=False, index=True)
    question_id: Mapped[str] = mapped_column(String(64), nullable=False)
    answer_text: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    session: Mapped[ExperimentSession] = relationship(back_populates="answers")


@event.listens_for(Evidence, "before_update")
def _prevent_immutable_evidence_update(_mapper, _connection, target: Evidence) -> None:  # type: ignore[no-untyped-def]
    state = inspect(target)
    immutable_history = state.attrs.immutable.history
    was_immutable = (
        immutable_history.has_changes() and True in immutable_history.deleted
    ) or (
        target.immutable
        and not (immutable_history.has_changes() and False in immutable_history.deleted)
    )
    if was_immutable:
        raise ValueError("Immutable evidence cannot be updated or unfrozen")


@event.listens_for(Evidence, "before_delete")
def _prevent_immutable_evidence_delete(_mapper, _connection, target: Evidence) -> None:  # type: ignore[no-untyped-def]
    if target.immutable:
        raise ValueError("Immutable evidence cannot be deleted")


class LidarCameraScene(Base):
    __tablename__ = 'lidar_camera_scenes'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey('experiment_sessions.id'), index=True, nullable=False)
    dataset_id: Mapped[str] = mapped_column(ForeignKey('calibration_datasets.id'), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

# Register EXP06 tables with the same declarative metadata used by Alembic.
from .perception_models import PerceptionDataset, PerceptionJob, PerceptionRun
from .calibration_workspace_models import CalibrationWorkspace
from .sensor_config_models import SensorConfigWorkspace, SensorConfigOperation, DeviceResourceLease
from .vision_models import VisionImage, VisionDatasetVersion, VisionModel, VisionReview


class AcademicTerm(Base):
    __tablename__ = 'academic_terms'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class TeachingClass(Base):
    __tablename__ = 'teaching_classes'
    __table_args__ = (UniqueConstraint('term_id', 'code', name='uq_teaching_class_code'),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    term_id: Mapped[int] = mapped_column(ForeignKey('academic_terms.id'), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Enrollment(Base):
    __tablename__ = 'enrollments'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey('students.id'), nullable=False, index=True)
    term_id: Mapped[int] = mapped_column(ForeignKey('academic_terms.id'), nullable=False, index=True)
    teaching_class_id: Mapped[int] = mapped_column(ForeignKey('teaching_classes.id'), nullable=False, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CredentialExport(Base):
    __tablename__ = 'credential_exports'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ciphertext: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey('users.id'), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class StudentImport(Base):
    __tablename__ = 'student_imports'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    term_id: Mapped[int] = mapped_column(ForeignKey('academic_terms.id'), nullable=False)
    teaching_class_id: Mapped[int | None] = mapped_column(ForeignKey('teaching_classes.id'))
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    rows_json: Mapped[list] = mapped_column(JSON, nullable=False)
    preview_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    error: Mapped[str | None] = mapped_column(Text)
    credential_export_id: Mapped[str | None] = mapped_column(ForeignKey('credential_exports.id'))
    created_by: Mapped[int] = mapped_column(ForeignKey('users.id'), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# Partial uniqueness also protects two concurrent administrators on SQLite/PostgreSQL.
from sqlalchemy import Index, text as sql_text
Index('uq_current_term', AcademicTerm.is_current, unique=True,
      sqlite_where=sql_text('is_current = 1'), postgresql_where=sql_text('is_current'))
Index('uq_active_enrollment', Enrollment.student_id, Enrollment.term_id, unique=True,
      sqlite_where=sql_text('active = 1'), postgresql_where=sql_text('active'))

from .meteor_models import MeteorModelArtifact, MeteorModelPublication
