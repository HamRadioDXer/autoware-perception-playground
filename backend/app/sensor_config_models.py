"""EXP02 drafts, durable operations and physical-device reservations."""
from datetime import datetime
from typing import Any
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, Boolean
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base
from .models import utcnow


class SensorConfigWorkspace(Base):
    __tablename__ = "sensor_config_workspaces"
    session_id: Mapped[int] = mapped_column(ForeignKey("experiment_sessions.id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    mode: Mapped[str | None] = mapped_column(String(16))
    camera_id: Mapped[str | None] = mapped_column(String(64))
    drafts: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class SensorConfigOperation(Base):
    __tablename__ = "sensor_config_operations"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("experiment_sessions.id"), index=True, nullable=False)
    sensor: Mapped[str] = mapped_column(String(24), nullable=False)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    workspace_version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    parameters_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    result_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    stage: Mapped[str] = mapped_column(String(255), default="等待处理", nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    evidence_id: Mapped[int | None] = mapped_column(ForeignKey("evidences.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DeviceResourceLease(Base):
    __tablename__ = "device_resource_leases"
    resource_key: Mapped[str] = mapped_column(String(192), primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("experiment_sessions.id"), nullable=False, index=True)
    operation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    owner_kind: Mapped[str] = mapped_column(String(32), default="sensor_config", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="HELD", nullable=False)
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

