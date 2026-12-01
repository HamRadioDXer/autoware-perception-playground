"""Shared UI state and a single expiring editor, independent of grading evidence."""
from datetime import datetime
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base

class CalibrationWorkspace(Base):
    __tablename__ = 'calibration_workspaces'
    session_id: Mapped[int] = mapped_column(ForeignKey('experiment_sessions.id'), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    dataset_id: Mapped[str | None] = mapped_column(ForeignKey('calibration_datasets.id'))
    step: Mapped[str] = mapped_column(String(24), nullable=False, default='configure')
    frame_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    editor_kind: Mapped[str | None] = mapped_column(String(16))
    editor_token_hash: Mapped[str | None] = mapped_column(String(64))
    editor_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
