from __future__ import annotations
from sqlalchemy import (
    String,
    Integer,
    JSON,
    Text,
    ForeignKey,
    DateTime,
    Boolean,
    event,
    inspect,
)
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base
from .models import utcnow


class PerceptionDataset(Base):
    __tablename__ = "perception_datasets"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("experiment_sessions.id"), index=True
    )
    name: Mapped[str] = mapped_column(String(128))
    source: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32))
    manifest_json: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


class PerceptionJob(Base):
    __tablename__ = "perception_jobs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("experiment_sessions.id"), index=True
    )
    dataset_id: Mapped[str] = mapped_column(ForeignKey("perception_datasets.id"))
    kind: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    result_json: Mapped[dict] = mapped_column(JSON, default=dict)
    stage: Mapped[str] = mapped_column(String(255), default="排队中")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))


class PerceptionRun(Base):
    __tablename__ = "perception_runs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("experiment_sessions.id"), index=True
    )
    dataset_id: Mapped[str] = mapped_column(ForeignKey("perception_datasets.id"))
    job_id: Mapped[str] = mapped_column(ForeignKey("perception_jobs.id"), unique=True)
    revision: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(32))
    snapshot_json: Mapped[dict] = mapped_column(JSON)
    sha256: Mapped[str] = mapped_column(String(64))
    evidence_id: Mapped[int] = mapped_column(ForeignKey("evidences.id"))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


@event.listens_for(PerceptionRun, "before_update")
def immutable_run(mapper, connection, target):
    if any(a.history.has_changes() for a in inspect(target).attrs):
        raise ValueError("Perception runs are immutable; create a new run")


@event.listens_for(PerceptionRun, "before_delete")
def no_delete(mapper, connection, target):
    raise ValueError("Perception runs are immutable")
