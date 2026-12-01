from __future__ import annotations

import base64
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings
from .enums import Role
from .errors import UnauthorizedError
from .models import Student, User, Vehicle


PASSWORD_ITERATIONS = 310_000


def hash_password(password: str) -> str:
    if len(password) < 8:
        raise ValueError("Password must contain at least 8 characters")
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        PASSWORD_ITERATIONS,
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_b64, digest_b64 = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(digest_b64.encode("ascii"))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
        return hmac.compare_digest(expected, actual)
    except (ValueError, TypeError):
        return False


def create_access_token(user: User, settings: Settings) -> tuple[str, datetime]:
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.access_token_minutes)
    payload: dict[str, Any] = {
        "sub": str(user.id),
        "username": user.username,
        "role": user.role,
        "iat": now,
        "exp": expires_at,
        "type": "access",
        "ver": user.token_version,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm), expires_at


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Invalid or expired access token") from exc
    if payload.get("type") != "access" or not payload.get("sub"):
        raise UnauthorizedError("Invalid access token")
    return payload


def authenticate(db: Session, username: str, password: str) -> User:
    user = db.scalar(select(User).where(User.username == username))
    if user is None or not user.enabled or not verify_password(password, user.password_hash):
        raise UnauthorizedError("Invalid username or password")
    return user


def bootstrap_admin(db: Session, settings: Settings) -> None:
    username = settings.bootstrap_admin_username
    password = settings.bootstrap_admin_password
    if not username and not password:
        return
    if not username or not password:
        raise ValueError("Both bootstrap admin username and password are required")
    existing = db.scalar(select(User).where(User.username == username))
    if existing is not None:
        return
    db.add(
        User(
            username=username,
            password_hash=hash_password(password),
            role=Role.ADMIN.value,
            display_name="System Administrator",
            enabled=True,
        )
    )
    db.commit()


def bootstrap_demo_data(db: Session, settings: Settings) -> None:
    """Create explicitly requested development fixtures, never production data."""
    if not settings.demo_bootstrap:
        return
    if settings.environment not in {"development", "test"}:
        raise ValueError("APP_DEMO_BOOTSTRAP is forbidden outside development/test")

    definitions = (
        ("student01", "Student01!", Role.STUDENT.value, "演示学生"),
        ("teacher01", "Teacher01!", Role.TEACHER.value, "演示教师"),
        ("admin", "Admin01!", Role.ADMIN.value, "演示管理员"),
    )
    users: dict[str, User] = {}
    for username, password, role, display_name in definitions:
        user = db.scalar(select(User).where(User.username == username))
        if user is None:
            user = User(
                username=username,
                password_hash=hash_password(password),
                role=role,
                display_name=display_name,
                enabled=True,
            )
            db.add(user)
            db.flush()
        users[username] = user
    student_user = users["student01"]
    profile = db.scalar(select(Student).where(Student.user_id == student_user.id))
    if profile is None:
        db.add(Student(user_id=student_user.id, student_no="20250001", class_name="自动驾驶2501"))
    vehicle = db.scalar(select(Vehicle).where(Vehicle.code == "CAR-01"))
    if vehicle is None:
        db.add(Vehicle(code="CAR-01", name="自动驾驶教学车01", enabled=True))
    db.commit()


def validate_token_user(user: User | None, payload: dict, *, allow_password_change: bool = False) -> User:
    from .errors import AppError
    if user is None or not user.enabled or payload.get('ver', 0) != user.token_version:
        raise UnauthorizedError('登录状态已失效，请重新登录')
    if user.must_change_password and not allow_password_change:
        raise AppError(403, 'PASSWORD_CHANGE_REQUIRED', '请先在网页修改初始密码，再进入实验或桌面客户端')
    return user
