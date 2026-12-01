"""Account imports are independent from GPU queues and never rewrite student identity."""

from __future__ import annotations
import hashlib
import json
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select, func, update
from ..models import (
    AcademicTerm,
    TeachingClass,
    Enrollment,
    StudentImport,
    CredentialExport,
    Student,
    User,
    WorkbenchLaunch,
    utcnow,
)
from ..errors import DomainValidationError, ConflictError, NotFoundError
from ..roster_files import workbook_bytes
from ..security import hash_password
from .common import audit


def get(db, model, ident):
    value = db.get(model, ident)
    if value is None:
        raise NotFoundError("记录不存在")
    return value


def term_out(t):
    return dict(id=t.id, code=t.code, name=t.name, is_current=t.is_current)


def class_out(db, c):
    t = get(db, AcademicTerm, c.term_id)
    count = db.scalar(
        select(func.count())
        .select_from(Enrollment)
        .where(Enrollment.teaching_class_id == c.id, Enrollment.active.is_(True))
    )
    return dict(
        id=c.id,
        term_id=c.term_id,
        term_name=t.name,
        code=c.code,
        name=c.name,
        archived=c.archived,
        count=count,
    )


def enrollment_context(db, e):
    c = get(db, TeachingClass, e.teaching_class_id)
    t = get(db, AcademicTerm, e.term_id)
    return dict(
        enrollment_id=e.id,
        teaching_class_id=c.id,
        class_code=c.code,
        class_name=c.name,
        term_id=t.id,
        term_code=t.code,
        term_name=t.name,
    )


def enrollments_for(db, student):
    return [
        dict(
            **enrollment_context(db, e),
            active=e.active,
            archived=get(db, TeachingClass, e.teaching_class_id).archived,
            is_current=get(db, AcademicTerm, e.term_id).is_current,
        )
        for e in db.scalars(
            select(Enrollment)
            .where(Enrollment.student_id == student.id)
            .order_by(Enrollment.id.desc())
        )
    ]


def resolve_enrollment(db, student, requested=None):
    if requested is not None:
        e = get(db, Enrollment, requested)
        if e.student_id != student.id:
            raise DomainValidationError(
                "ENROLLMENT_FORBIDDEN", "不能使用其他学生的教学班归属"
            )
    else:
        e = db.scalar(
            select(Enrollment)
            .join(AcademicTerm, AcademicTerm.id == Enrollment.term_id)
            .where(
                Enrollment.student_id == student.id,
                Enrollment.active.is_(True),
                AcademicTerm.is_current.is_(True),
            )
        )
    if e is None:
        if student.roster_managed:
            raise DomainValidationError(
                "NO_CURRENT_CLASS", "尚未加入当前学期教学班，请联系管理员"
            )
        return None
    if not e.active or get(db, TeachingClass, e.teaching_class_id).archived:
        raise DomainValidationError(
            "CLASS_CLOSED", "该教学班已归档或已转班，不能创建或补做实验"
        )
    return e


def preview(db, rows, term_id, class_id=None):
    get(db, AcademicTerm, term_id)
    classes = {
        c.code: c
        for c in db.scalars(
            select(TeachingClass).where(TeachingClass.term_id == term_id)
        )
    }
    selected = get(db, TeachingClass, class_id) if class_id else None
    if selected and selected.term_id != term_id:
        raise DomainValidationError("CLASS_TERM_MISMATCH", "教学班不属于所选学期")
    students = {
        s.student_no: (s, u)
        for s, u in db.execute(
            select(Student, User).join(User, User.id == Student.user_id)
        )
    }
    users = {u.username: u for u in db.scalars(select(User))}
    active = {
        e.student_id: e
        for e in db.scalars(
            select(Enrollment).where(
                Enrollment.term_id == term_id, Enrollment.active.is_(True)
            )
        )
    }
    counts = dict(
        db.execute(
            select(Enrollment.teaching_class_id, func.count())
            .where(Enrollment.active.is_(True))
            .group_by(Enrollment.teaching_class_id)
        ).all()
    )
    result = []
    seen = {}
    new_classes = {}
    additions = {}
    warnings = []
    for raw in rows:
        row = dict(raw)
        row["errors"] = list(raw.get("errors", []))
        row["warnings"] = []
        if selected:
            row.update(class_code=selected.code, class_name=selected.name)
        no = row["student_no"]
        code = row.get("class_code", "")
        name = row.get("class_name", "")
        signature = (row["name"], row.get("administrative_class", ""), code, name)
        if no in seen:
            if seen[no] == signature:
                row.update(action="DUPLICATE")
                row["warnings"].append("与本文件前面的学生行相同，跳过")
            else:
                row.update(action="ERROR")
                row["errors"].append("本文件中同一学号存在不同资料或教学班")
            result.append(row)
            continue
        seen[no] = signature
        c = classes.get(code)
        if c and (c.name != name or c.archived):
            row["errors"].append("教学班名称不一致或已归档")
        if code in new_classes and new_classes[code] != name:
            row["errors"].append("同一教学班编号对应不同名称")
        if no in students:
            s, u = students[no]
            row["student_id"] = s.id
            row["username"] = u.username
            if u.display_name != row["name"]:
                row["errors"].append("学号已存在，但姓名不同，请先核实学生资料")
            if not u.enabled:
                row["errors"].append("账号已停用，请先核实并启用")
            e = active.get(s.id)
            if e and (not c or e.teaching_class_id != c.id):
                row["errors"].append("该学生已加入本学期其他教学班，请使用转班功能")
            row["action"] = "SKIP" if e else "ENROLL"
            if row.get("administrative_class") and row["administrative_class"] != (
                s.class_name or ""
            ):
                row["warnings"].append("行政班与现有资料不同，本次保留原资料")
        else:
            row["action"] = "CREATE"
            if no in users:
                row["errors"].append("学号对应的登录账号已被占用")
        if row["errors"]:
            row["action"] = "ERROR"
        elif row["action"] != "SKIP":
            additions[code] = additions.get(code, 0) + 1
            if not c:
                new_classes[code] = name
        result.append(row)
    for code, amount in additions.items():
        total = amount + (counts.get(classes[code].id, 0) if code in classes else 0)
        if total > 30:
            warnings.append(f"{code} 导入后为 {total} 人，超过建议的 30 人，请核对")
    summary = {
        k: sum(r["action"] == k for r in result)
        for k in ("CREATE", "ENROLL", "SKIP", "DUPLICATE", "ERROR")
    }
    payload = dict(
        rows=result,
        summary=summary,
        new_classes=[dict(code=k, name=v) for k, v in sorted(new_classes.items())],
        warnings=warnings,
    )
    payload["fingerprint"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    return payload


def import_out(b, details=False):
    out = dict(
        id=b.id,
        term_id=b.term_id,
        teaching_class_id=b.teaching_class_id,
        filename=b.filename,
        source_hash=b.source_hash,
        status=b.status,
        error=b.error,
        summary=b.preview_json.get("summary", {}),
        warnings=b.preview_json.get("warnings", []),
        new_classes=b.preview_json.get("new_classes", []),
        fingerprint=b.preview_json.get("fingerprint"),
        created_by=b.created_by,
        created_at=b.created_at,
        completed_at=b.completed_at,
        credential_export_id=b.credential_export_id,
    )
    if details:
        out["rows"] = b.preview_json.get("rows", [])
    return out


def queue_import(db, b, actor):
    if b.status in {"QUEUED", "RUNNING", "SUCCEEDED"}:
        return import_out(b, True)
    actual = preview(db, b.rows_json, b.term_id, b.teaching_class_id)
    if actual["summary"]["ERROR"]:
        raise DomainValidationError(
            "IMPORT_ERRORS", "名单仍有错误，请修正后重新上传", actual
        )
    if actual["fingerprint"] != b.preview_json["fingerprint"]:
        raise ConflictError("PREVIEW_STALE", "名单或班级已变化，请重新检查预览")
    result = db.execute(
        update(StudentImport)
        .where(StudentImport.id == b.id, StudentImport.status == b.status)
        .values(status="QUEUED", error=None)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise ConflictError("IMPORT_CHANGED", "导入状态已变化，请刷新")
    audit(
        db, action="STUDENT_IMPORT_QUEUED", user_id=actor.id, detail={"batch_id": b.id}
    )
    db.commit()
    db.refresh(b)
    return import_out(b, True)


def random_password():
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(12))


def cipher(settings):
    import fcntl

    root = settings.data_root / "roster-secrets"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / "key.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root / "export.key"
        if not path.exists():
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(Fernet.generate_key())
                stream.flush()
                os.fsync(stream.fileno())
        return Fernet(path.read_bytes())


def save_credentials(db, settings, actor_id, rows):
    if not rows:
        return None
    obj = CredentialExport(
        id=uuid.uuid4().hex,
        created_by=actor_id,
        expires_at=utcnow() + timedelta(hours=24),
        ciphertext=cipher(settings)
        .encrypt(json.dumps(rows, ensure_ascii=False).encode())
        .decode(),
    )
    db.add(obj)
    db.flush()
    return obj.id


def expire_credentials(db):
    db.execute(
        update(CredentialExport)
        .where(
            CredentialExport.expires_at <= utcnow(),
            CredentialExport.ciphertext.is_not(None),
        )
        .values(ciphertext=None)
    )


def download_credentials(db, settings, ident, actor, base_url):
    obj = get(db, CredentialExport, ident)
    if not obj.ciphertext or obj.expires_at.replace(tzinfo=timezone.utc) <= utcnow():
        obj.ciphertext = None
        db.commit()
        raise DomainValidationError(
            "CREDENTIALS_EXPIRED", "初始密码清单已过期，请按需重置密码"
        )
    try:
        rows = json.loads(cipher(settings).decrypt(obj.ciphertext.encode()))
    except InvalidToken:
        raise DomainValidationError(
            "EXPORT_KEY_MISSING", "凭据解密密钥不匹配，请重置密码生成新清单"
        ) from None
    audit(
        db,
        action="CREDENTIALS_DOWNLOADED",
        user_id=actor.id,
        detail={"export_id": ident},
    )
    db.commit()
    return workbook_bytes(
        ["学号", "姓名", "教学班", "登录账号", "登录地址", "初始密码"],
        [
            [
                r["student_no"],
                r["name"],
                r.get("class_name", ""),
                r["username"],
                base_url,
                r["password"],
            ]
            for r in rows
        ],
    )


def revoke_tickets(db, user):
    db.execute(
        update(WorkbenchLaunch)
        .where(WorkbenchLaunch.user_id == user.id)
        .values(expires_at=utcnow())
    )


def execute_import(factory, settings, batch_id, stopping=lambda: False):
    """Hash outside write transactions; rows and terminal state commit atomically."""
    with factory() as db:
        b = get(db, StudentImport, batch_id)
        before = preview(db, b.rows_json, b.term_id, b.teaching_class_id)
        if (
            before["fingerprint"] != b.preview_json["fingerprint"]
            or before["summary"]["ERROR"]
        ):
            raise ConflictError("PREVIEW_STALE", "名单已变化，请重新检查预览")
        actor = b.created_by
    prepared = {}
    for row in before["rows"]:
        if stopping():
            raise InterruptedError("导入中断，可重新检查后重试")
        if row["action"] == "CREATE":
            password = random_password()
            prepared[row["student_no"]] = (password, hash_password(password))
    with factory() as db:
        b = get(db, StudentImport, batch_id)
        if b.status != "RUNNING":
            raise ConflictError("IMPORT_CHANGED", "任务状态已变化")
        actual = preview(db, b.rows_json, b.term_id, b.teaching_class_id)
        if actual["fingerprint"] != before["fingerprint"]:
            raise ConflictError("PREVIEW_STALE", "执行期间名单已变化，请重新检查预览")
        classes = {
            c.code: c
            for c in db.scalars(
                select(TeachingClass).where(TeachingClass.term_id == b.term_id)
            )
        }
        for item in actual["new_classes"]:
            c = TeachingClass(term_id=b.term_id, code=item["code"], name=item["name"])
            db.add(c)
            db.flush()
            classes[c.code] = c
        credentials = []
        for row in actual["rows"]:
            if stopping():
                raise InterruptedError("导入中断，可重新检查后重试")
            if row["action"] not in {"CREATE", "ENROLL"}:
                continue
            if row["action"] == "CREATE":
                password, encoded = prepared[row["student_no"]]
                u = User(
                    username=row["student_no"],
                    display_name=row["name"],
                    password_hash=encoded,
                    role="student",
                    enabled=True,
                    must_change_password=True,
                )
                db.add(u)
                db.flush()
                s = Student(
                    user_id=u.id,
                    student_no=row["student_no"],
                    class_name=row.get("administrative_class") or None,
                    roster_managed=True,
                )
                db.add(s)
                db.flush()
                credentials.append(
                    dict(
                        student_no=s.student_no,
                        name=u.display_name,
                        username=u.username,
                        password=password,
                        class_name=row["class_name"],
                    )
                )
                audit(
                    db,
                    action="USER_CREATED",
                    user_id=actor,
                    detail={"new_user_id": u.id, "role": "student", "batch_id": b.id},
                )
            else:
                s = get(db, Student, row["student_id"])
                s.roster_managed = True
            db.add(
                Enrollment(
                    student_id=s.id,
                    term_id=b.term_id,
                    teaching_class_id=classes[row["class_code"]].id,
                )
            )
        b.credential_export_id = save_credentials(db, settings, actor, credentials)
        b.status = "SUCCEEDED"
        b.error = None
        b.completed_at = utcnow()
        audit(
            db,
            action="STUDENT_IMPORT_SUCCEEDED",
            user_id=actor,
            detail={"batch_id": b.id, "summary": actual["summary"]},
        )
        db.commit()
