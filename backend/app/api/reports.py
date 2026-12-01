from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..dependencies import get_current_user, get_db
from ..errors import NotFoundError
from ..models import Report, User
from ..services.common import assert_session_access


router = APIRouter(prefix="/reports", tags=["reports"])


def _file(db: Session, report_id: int, kind: str, user: User) -> FileResponse:
    report = db.get(Report, report_id)
    if report is None:
        raise NotFoundError("Report not found")
    assert_session_access(db, report.submission.session, user)
    raw_path = getattr(report, f"{kind}_path", None)
    if not raw_path or not Path(raw_path).is_file():
        raise NotFoundError(f"{kind.upper()} report artifact not found")
    media_types = {"html": "text/html; charset=utf-8", "pdf": "application/pdf", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
    return FileResponse(raw_path, media_type=media_types[kind], filename=f"{report.submission.session.experiment_code}-report-v{report.version}.{kind}")


@router.get("/{report_id}/html")
def html(report_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> FileResponse:
    return _file(db, report_id, "html", user)


@router.get("/{report_id}/pdf")
def pdf(report_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> FileResponse:
    return _file(db, report_id, "pdf", user)


@router.get("/{report_id}/docx")
def docx(report_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> FileResponse:
    return _file(db, report_id, "docx", user)

