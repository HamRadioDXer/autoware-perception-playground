from __future__ import annotations
import hashlib
import uuid
from fastapi import APIRouter, Depends, UploadFile, File, Form, Query, Request
from fastapi.responses import Response
from sqlalchemy import select, func, or_, update
from sqlalchemy.orm import Session
from ..dependencies import get_db, require_roles, get_current_user, get_app_settings
from ..enums import Role
from ..models import (
    AcademicTerm,
    TeachingClass,
    Enrollment,
    StudentImport,
    Student,
    User,
    utcnow,
)
from ..errors import DomainValidationError, ConflictError
from ..roster_schemas import (
    TermInput,
    ClassInput,
    ClassPatch,
    StudentInput,
    StudentPatch,
    StateInput,
    ReasonInput,
    TransferInput,
    ConfirmInput,
)
from ..roster_schemas import (
    TermOut,
    ClassOut,
    StudentListOut,
    ImportOut,
    ImportListOut,
    EnrollmentListOut,
    SuccessOut,
    CredentialOut,
)
from ..roster_files import parse_roster, workbook_bytes, MAX_BYTES
from ..services import roster as svc
from ..services.common import audit
from ..security import hash_password

router = APIRouter(tags=["students-and-classes"])
admin = require_roles(Role.ADMIN)
teacher = require_roles(Role.ADMIN, Role.TEACHER)


def spreadsheet(data, name):
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/admin/terms", response_model=list[TermOut])
@router.get("/teacher/terms", response_model=list[TermOut])
def terms(db: Session = Depends(get_db), user: User = Depends(teacher)):
    return [
        svc.term_out(t)
        for t in db.scalars(select(AcademicTerm).order_by(AcademicTerm.id.desc()))
    ]


@router.post("/admin/terms", status_code=201, response_model=TermOut)
def new_term(p: TermInput, db: Session = Depends(get_db), user: User = Depends(admin)):
    if p.is_current:
        db.execute(update(AcademicTerm).values(is_current=False))
        db.flush()
    t = AcademicTerm(**p.model_dump())
    db.add(t)
    db.flush()
    audit(db, action="TERM_CREATED", user_id=user.id, detail={"term_id": t.id})
    db.commit()
    return svc.term_out(t)


@router.post("/admin/terms/{ident}/activate", response_model=TermOut)
def activate(ident: int, db: Session = Depends(get_db), user: User = Depends(admin)):
    t = svc.get(db, AcademicTerm, ident)
    db.execute(update(AcademicTerm).values(is_current=False))
    db.flush()
    t.is_current = True
    audit(db, action="TERM_ACTIVATED", user_id=user.id, detail={"term_id": t.id})
    db.commit()
    return svc.term_out(t)


@router.get("/admin/teaching-classes", response_model=list[ClassOut])
@router.get("/teacher/teaching-classes", response_model=list[ClassOut])
def classes(
    term_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(teacher),
):
    q = select(TeachingClass).order_by(TeachingClass.term_id.desc(), TeachingClass.code)
    if term_id:
        q = q.where(TeachingClass.term_id == term_id)
    return [svc.class_out(db, c) for c in db.scalars(q)]


@router.post("/admin/teaching-classes", status_code=201, response_model=ClassOut)
def new_class(
    p: ClassInput, db: Session = Depends(get_db), user: User = Depends(admin)
):
    svc.get(db, AcademicTerm, p.term_id)
    c = TeachingClass(**p.model_dump())
    db.add(c)
    db.flush()
    audit(
        db, action="TEACHING_CLASS_CREATED", user_id=user.id, detail={"class_id": c.id}
    )
    db.commit()
    return svc.class_out(db, c)


@router.patch("/admin/teaching-classes/{ident}", response_model=ClassOut)
def class_state(
    ident: int,
    p: ClassPatch,
    db: Session = Depends(get_db),
    user: User = Depends(admin),
):
    c = svc.get(db, TeachingClass, ident)
    c.archived = p.archived
    audit(
        db,
        action="TEACHING_CLASS_STATE",
        user_id=user.id,
        detail={"class_id": ident, "archived": p.archived},
    )
    db.commit()
    return svc.class_out(db, c)


@router.get("/admin/students", response_model=StudentListOut)
@router.get("/teacher/students", response_model=StudentListOut)
def students(
    term_id: int | None = None,
    teaching_class_id: int | None = None,
    search: str = Query("", max_length=128),
    enabled: bool | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(teacher),
):
    q = select(Student, User).join(User, User.id == Student.user_id)
    if term_id or teaching_class_id:
        e = select(Enrollment.student_id).where(Enrollment.active.is_(True))
        if term_id:
            e = e.where(Enrollment.term_id == term_id)
        if teaching_class_id:
            e = e.where(Enrollment.teaching_class_id == teaching_class_id)
        q = q.where(Student.id.in_(e))
    if search:
        q = q.where(
            or_(
                Student.student_no.contains(search, autoescape=True),
                User.display_name.contains(search, autoescape=True),
            )
        )
    if enabled is not None:
        q = q.where(User.enabled == enabled)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.execute(
        q.order_by(Student.student_no).offset((page - 1) * page_size).limit(page_size)
    )
    return dict(
        total=total,
        items=[
            dict(
                id=s.id,
                user_id=u.id,
                student_no=s.student_no,
                username=u.username,
                name=u.display_name,
                administrative_class=s.class_name,
                enabled=u.enabled,
                must_change_password=u.must_change_password,
                enrollments=svc.enrollments_for(db, s),
            )
            for s, u in rows
        ],
    )


@router.post("/admin/students", status_code=201, response_model=ImportOut)
def new_student(
    p: StudentInput,
    db: Session = Depends(get_db),
    user: User = Depends(admin),
    settings=Depends(get_app_settings),
):
    c = svc.get(db, TeachingClass, p.teaching_class_id)
    row = dict(
        line=2,
        student_no=p.student_no,
        name=p.name,
        administrative_class=p.administrative_class,
        errors=[],
    )
    preview = svc.preview(db, [row], c.term_id, c.id)
    if preview["summary"]["ERROR"]:
        raise DomainValidationError("STUDENT_CONFLICT", "学生信息存在冲突", preview)
    if preview["summary"]["SKIP"]:
        raise ConflictError("STUDENT_EXISTS", "该学生已在此教学班，无需重复添加")
    # Single creation follows the same durable path, avoiding two account policies.
    b = StudentImport(
        id=uuid.uuid4().hex,
        term_id=c.term_id,
        teaching_class_id=c.id,
        filename="单个添加",
        source_hash=hashlib.sha256(str(row).encode()).hexdigest(),
        rows_json=[row],
        preview_json=preview,
        status="PREVIEW",
        created_by=user.id,
    )
    db.add(b)
    db.flush()
    return svc.queue_import(db, b, user)


@router.patch("/admin/students/{ident}", response_model=SuccessOut)
def edit_student(
    ident: int,
    p: StudentPatch,
    db: Session = Depends(get_db),
    user: User = Depends(admin),
):
    s = svc.get(db, Student, ident)
    u = svc.get(db, User, s.user_id)
    before = dict(name=u.display_name, administrative_class=s.class_name)
    u.display_name = p.name
    s.class_name = p.administrative_class or None
    audit(
        db,
        action="STUDENT_PROFILE_CHANGED",
        user_id=user.id,
        detail={"student_id": ident, "before": before, "after": p.model_dump()},
    )
    db.commit()
    return {"ok": True}


@router.post("/admin/students/{ident}/state", response_model=SuccessOut)
def student_state(
    ident: int,
    p: StateInput,
    db: Session = Depends(get_db),
    user: User = Depends(admin),
):
    s = svc.get(db, Student, ident)
    u = svc.get(db, User, s.user_id)
    db.execute(
        update(User)
        .where(User.id == u.id)
        .values(enabled=p.enabled, token_version=User.token_version + 1)
    )
    svc.revoke_tickets(db, u)
    audit(
        db,
        action="STUDENT_STATE_CHANGED",
        user_id=user.id,
        detail={"student_id": ident, **p.model_dump()},
    )
    db.commit()
    return {"ok": True}


@router.post("/admin/students/{ident}/reset-password", response_model=CredentialOut)
def reset_password(
    ident: int,
    p: ReasonInput,
    db: Session = Depends(get_db),
    user: User = Depends(admin),
    settings=Depends(get_app_settings),
):
    s = svc.get(db, Student, ident)
    u = svc.get(db, User, s.user_id)
    password = svc.random_password()
    db.execute(
        update(User)
        .where(User.id == u.id)
        .values(
            password_hash=hash_password(password),
            must_change_password=True,
            token_version=User.token_version + 1,
        )
    )
    svc.revoke_tickets(db, u)
    export_id = svc.save_credentials(
        db,
        settings,
        user.id,
        [
            dict(
                student_no=s.student_no,
                name=u.display_name,
                username=u.username,
                password=password,
            )
        ],
    )
    audit(
        db,
        action="STUDENT_PASSWORD_RESET",
        user_id=user.id,
        detail={"student_id": ident, "reason": p.reason},
    )
    db.commit()
    return {"credential_export_id": export_id}


@router.post("/admin/students/{ident}/transfer", response_model=SuccessOut)
def transfer(
    ident: int,
    p: TransferInput,
    db: Session = Depends(get_db),
    user: User = Depends(admin),
):
    s = svc.get(db, Student, ident)
    c = svc.get(db, TeachingClass, p.teaching_class_id)
    if c.archived:
        raise DomainValidationError("CLASS_ARCHIVED", "目标教学班已归档")
    old = db.scalar(
        select(Enrollment).where(
            Enrollment.student_id == ident,
            Enrollment.term_id == c.term_id,
            Enrollment.active.is_(True),
        )
    )
    if old and old.teaching_class_id == c.id:
        return {"ok": True}
    if not old:
        raise DomainValidationError(
            "NO_ENROLLMENT", "此学期还未入班，请通过名单导入建立入班记录"
        )
    old.active = False
    old.ended_at = utcnow()
    db.flush()
    db.add(Enrollment(student_id=ident, term_id=c.term_id, teaching_class_id=c.id))
    s.roster_managed = True
    audit(
        db,
        action="STUDENT_TRANSFERRED",
        user_id=user.id,
        detail={
            "student_id": ident,
            "from_class_id": old.teaching_class_id,
            "to_class_id": c.id,
            "reason": p.reason,
        },
    )
    db.commit()
    return {"ok": True}


@router.get("/students/me/enrollments", response_model=EnrollmentListOut)
def mine(
    db: Session = Depends(get_db), user: User = Depends(require_roles(Role.STUDENT))
):
    return {
        "managed": user.student.roster_managed,
        "items": svc.enrollments_for(db, user.student),
    }


@router.get("/admin/student-imports/template")
def template(multiple: bool = False, user: User = Depends(admin)):
    headers = (
        ["学号", "姓名"]
        + (["教学班编号", "教学班名称"] if multiple else [])
        + ["行政班"]
    )
    return spreadsheet(workbook_bytes(headers, []), "student-template.xlsx")


@router.post("/admin/student-imports", status_code=201, response_model=ImportOut)
async def upload(
    term_id: int = Form(...),
    teaching_class_id: int | None = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(admin),
):
    data = await file.read(MAX_BYTES + 1)
    rows = parse_roster(file.filename or "", data, teaching_class_id is not None)
    actual = svc.preview(db, rows, term_id, teaching_class_id)
    from pathlib import PurePath

    b = StudentImport(
        id=uuid.uuid4().hex,
        term_id=term_id,
        teaching_class_id=teaching_class_id,
        filename=PurePath(file.filename or "名单").name[:255],
        source_hash=hashlib.sha256(data).hexdigest(),
        rows_json=rows,
        preview_json=actual,
        status="PREVIEW",
        created_by=user.id,
    )
    db.add(b)
    audit(
        db,
        action="STUDENT_IMPORT_PREVIEW",
        user_id=user.id,
        detail={"batch_id": b.id, "summary": actual["summary"]},
    )
    db.commit()
    return svc.import_out(b, True)


@router.get("/admin/student-imports", response_model=ImportListOut)
def imports(
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(admin),
):
    return {
        "total": db.scalar(select(func.count()).select_from(StudentImport)),
        "items": [
            svc.import_out(b)
            for b in db.scalars(
                select(StudentImport)
                .order_by(StudentImport.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ],
    }


@router.get("/admin/student-imports/{ident}", response_model=ImportOut)
def import_detail(
    ident: str, db: Session = Depends(get_db), user: User = Depends(admin)
):
    return svc.import_out(svc.get(db, StudentImport, ident), True)


@router.post("/admin/student-imports/{ident}/recheck", response_model=ImportOut)
def recheck(ident: str, db: Session = Depends(get_db), user: User = Depends(admin)):
    b = svc.get(db, StudentImport, ident)
    if b.status in {"QUEUED", "RUNNING", "SUCCEEDED"}:
        raise ConflictError("IMPORT_LOCKED", "已确认的导入不能修改")
    b.preview_json = svc.preview(db, b.rows_json, b.term_id, b.teaching_class_id)
    b.status = "PREVIEW"
    b.error = None
    db.commit()
    return svc.import_out(b, True)


@router.post("/admin/student-imports/{ident}/confirm", response_model=ImportOut)
def confirm(
    ident: str,
    p: ConfirmInput,
    db: Session = Depends(get_db),
    user: User = Depends(admin),
):
    b = svc.get(db, StudentImport, ident)
    if p.fingerprint != b.preview_json["fingerprint"]:
        raise ConflictError("PREVIEW_STALE", "预览已更新，请刷新后确认")
    return svc.queue_import(db, b, user)


@router.get("/admin/student-imports/{ident}/errors")
def errors(ident: str, db: Session = Depends(get_db), user: User = Depends(admin)):
    b = svc.get(db, StudentImport, ident)
    rows = [
        [
            r["line"],
            r["student_no"],
            r["name"],
            "；".join(r["errors"] + r.get("warnings", [])),
        ]
        for r in b.preview_json["rows"]
        if r["errors"] or r.get("warnings")
    ]
    return spreadsheet(
        workbook_bytes(["文件行号", "学号", "姓名", "问题"], rows), "import-errors.xlsx"
    )


@router.get("/admin/credential-exports/{ident}")
def credentials(
    ident: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(admin),
    settings=Depends(get_app_settings),
):
    # Use the reverse proxy's same-origin URL rather than a fixed loopback address.
    return spreadsheet(
        svc.download_credentials(
            db, settings, ident, user, str(request.base_url).rstrip("/") + "/login"
        ),
        "initial-accounts.xlsx",
    )
