"""Personal imported model identity. Successful checks freeze the artifact."""
from sqlalchemy import String, Integer, JSON, Text, ForeignKey, DateTime, event, inspect
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base
from .models import utcnow


class MeteorModelArtifact(Base):
    __tablename__ = 'meteor_model_artifacts'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey('students.id'), index=True)
    session_id: Mapped[int] = mapped_column(ForeignKey('experiment_sessions.id'), index=True)
    name: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), index=True)
    storage_path: Mapped[str] = mapped_column(Text)
    manifest_json: Mapped[dict] = mapped_column(JSON)
    sha256: Mapped[str] = mapped_column(String(64))
    check_job_id: Mapped[str | None] = mapped_column(ForeignKey('perception_jobs.id'))
    check_json: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


class MeteorModelPublication(Base):
    __tablename__ = 'meteor_model_publications'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    model_id: Mapped[str] = mapped_column(ForeignKey('meteor_model_artifacts.id'), unique=True)
    published_by: Mapped[int] = mapped_column(ForeignKey('users.id'))
    name: Mapped[str] = mapped_column(String(128))
    storage_path: Mapped[str] = mapped_column(Text)
    manifest_json: Mapped[dict] = mapped_column(JSON)
    sha256: Mapped[str] = mapped_column(String(64))
    check_json: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


@event.listens_for(MeteorModelPublication, 'before_update')
def immutable_publication(_mapper, _connection, target):
    if any(a.history.has_changes() for a in inspect(target).attrs):
        raise ValueError('Published METEOR models are immutable')


@event.listens_for(MeteorModelPublication, 'before_delete')
def no_delete_publication(_mapper, _connection, _target):
    raise ValueError('Published METEOR models are immutable')


@event.listens_for(MeteorModelArtifact, 'before_update')
def immutable_ready(_mapper, _connection, target):
    state = inspect(target)
    history = state.attrs.status.history
    was_ready = 'READY' in history.deleted or (target.status == 'READY' and not history.has_changes())
    if was_ready and any(a.history.has_changes() for a in state.attrs):
        raise ValueError('Validated METEOR models are immutable')


@event.listens_for(MeteorModelArtifact, 'before_delete')
def immutable_delete(_mapper, _connection, target):
    if target.status == 'READY':
        raise ValueError('Validated METEOR models are immutable')
