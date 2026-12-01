"""EXP07 editable annotations and immutable training/review snapshots."""
from __future__ import annotations
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, event, inspect
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base
from .models import utcnow


class VisionImage(Base):
    __tablename__ = "vision_images"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("perception_datasets.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    pixel_sha256: Mapped[str] = mapped_column(String(64))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(24), default="unlabelled")
    boxes_json: Mapped[list] = mapped_column(JSON, default=list)
    source_json: Mapped[dict] = mapped_column(JSON, default=dict)
    excluded: Mapped[bool] = mapped_column(Boolean, default=False)
    split: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


class VisionDatasetVersion(Base):
    __tablename__ = "vision_dataset_versions"
    __table_args__ = (UniqueConstraint("dataset_id", "revision", name="uq_vision_dataset_revision"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("perception_datasets.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    snapshot_json: Mapped[dict] = mapped_column(JSON)
    sha256: Mapped[str] = mapped_column(String(64))
    evidence_id: Mapped[int] = mapped_column(ForeignKey("evidences.id"))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


class VisionModel(Base):
    __tablename__ = "vision_models"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("experiment_sessions.id"), index=True)
    version_id: Mapped[str] = mapped_column(ForeignKey("vision_dataset_versions.id"))
    training_run_id: Mapped[str] = mapped_column(ForeignKey("perception_runs.id"), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    classes_json: Mapped[list] = mapped_column(JSON)
    metadata_json: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


class VisionReview(Base):
    __tablename__ = "vision_reviews"
    __table_args__ = (UniqueConstraint("submission_id", "version", name="uq_vision_review_version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"), index=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    version: Mapped[int] = mapped_column(Integer)
    rubric_json: Mapped[dict] = mapped_column(JSON)
    auto_score: Mapped[float] = mapped_column(Float)
    teacher_score: Mapped[float] = mapped_column(Float)
    final_score: Mapped[float] = mapped_column(Float)
    comment: Mapped[str | None] = mapped_column(Text)
    snapshot_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


def _immutable(_mapper, _connection, target):
    if any(a.history.has_changes() for a in inspect(target).attrs):
        raise ValueError("Vision snapshots are immutable; create a new version")


def _no_delete(_mapper, _connection, _target):
    raise ValueError("Vision snapshots cannot be deleted")


for _type in (VisionDatasetVersion, VisionModel, VisionReview):
    event.listen(_type, "before_update", _immutable)
    event.listen(_type, "before_delete", _no_delete)
