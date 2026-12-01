from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import canonical_json
from ..errors import ForbiddenError, NotFoundError
from ..models import AuditLog, ExperimentSession, Student, User


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def audit(
    db: Session,
    *,
    action: str,
    user_id: int | None,
    session_id: int | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditLog:
    log = AuditLog(
        action=action,
        user_id=user_id,
        session_id=session_id,
        detail_json=detail,
    )
    db.add(log)
    return log


def get_session_or_404(db: Session, session_id: int) -> ExperimentSession:
    session = db.get(ExperimentSession, session_id)
    if session is None:
        raise NotFoundError("Experiment session not found")
    return session


def assert_session_access(db: Session, session: ExperimentSession, user: User) -> None:
    if user.role in {"teacher", "admin"}:
        return
    student_id = db.scalar(select(Student.id).where(Student.user_id == user.id))
    if student_id != session.student_id:
        raise ForbiddenError("This experiment session belongs to another student")

