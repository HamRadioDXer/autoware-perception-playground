from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from ..config import canonical_json
from ..errors import ConflictError
from ..models import Evidence


class EvidenceService:
    @staticmethod
    def create(
        db: Session,
        *,
        session_id: int,
        evidence_type: str,
        source: str,
        data: dict[str, Any] | None = None,
        file_path: str | None = None,
        immutable: bool = False,
    ) -> Evidence:
        digest = hashlib.sha256()
        digest.update(canonical_json(data or {}).encode("utf-8"))
        if file_path:
            path = Path(file_path)
            if path.is_file():
                with path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
        evidence = Evidence(
            session_id=session_id,
            evidence_type=evidence_type,
            source=source,
            json_data=data,
            file_path=file_path,
            sha256=digest.hexdigest(),
            immutable=immutable,
        )
        db.add(evidence)
        db.flush()
        return evidence

    @staticmethod
    def assert_mutable(evidence: Evidence) -> None:
        if evidence.immutable:
            raise ConflictError("EVIDENCE_IMMUTABLE", "Submitted evidence cannot be changed")

    @staticmethod
    def freeze_session(db: Session, session_id: int) -> int:
        count = 0
        for evidence in db.query(Evidence).filter(Evidence.session_id == session_id):
            if not evidence.immutable:
                evidence.immutable = True
                count += 1
        db.flush()
        return count

