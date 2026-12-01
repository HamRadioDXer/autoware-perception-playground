from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from ..config import Settings
from ..dependencies import get_app_settings, get_current_user, get_db
from ..models import User
from ..schemas import LoginRequest, TokenResponse, UserOut
from ..security import authenticate, create_access_token, verify_password, hash_password
from ..services.common import audit
from ..services.workbench import WorkbenchService
from ..workbench_schemas import WorkbenchExchangeRequest, WorkbenchTokenResponse


router = APIRouter(prefix="/auth", tags=["auth"])


def _user_out(user: User) -> dict[str, object]:
    return {
        "must_change_password": user.must_change_password,
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "display_name": user.display_name,
        "student_no": user.student.student_no if user.student else None,
        "class_name": user.student.class_name if user.student else None,
    }


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, object]:
    user = authenticate(db, payload.username, payload.password)
    token, expires_at = create_access_token(user, settings)
    audit(db, action="USER_LOGIN", user_id=user.id, detail={"username": user.username})
    db.commit()
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_at": expires_at,
        "expires_in": settings.access_token_minutes * 60,
        "user": _user_out(user),
    }


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> dict[str, object]:
    return _user_out(user)


@router.post('/workbench/exchange', response_model=WorkbenchTokenResponse)
def workbench_exchange(payload: WorkbenchExchangeRequest, response: Response,
                       db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)):
    user, session_id = WorkbenchService(settings).exchange(db, payload.ticket)
    token, expires_at = create_access_token(user, settings)
    response.headers['Cache-Control'] = 'no-store'
    return {'access_token': token, 'token_type': 'bearer', 'expires_at': expires_at,
            'user': _user_out(user), 'session_id': session_id}


from pydantic import Field
from ..schemas import StrictModel
from ..errors import DomainValidationError
from sqlalchemy import update

class PasswordChange(StrictModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=8, max_length=128)

@router.post('/change-password', response_model=TokenResponse)
def change_password(payload: PasswordChange, response: Response, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    if not verify_password(payload.current_password, user.password_hash):
        raise DomainValidationError('PASSWORD_INCORRECT', '当前密码不正确')
    if payload.current_password == payload.new_password:
        raise DomainValidationError('PASSWORD_UNCHANGED', '新密码不能与当前密码相同')
    from ..models import WorkbenchLaunch
    from ..errors import ConflictError
    changed = db.execute(update(User).where(User.id == user.id, User.token_version == user.token_version)
        .values(password_hash=hash_password(payload.new_password), must_change_password=False,
                token_version=User.token_version + 1).execution_options(synchronize_session=False))
    if changed.rowcount != 1:
        db.rollback()
        raise ConflictError('ACCOUNT_CHANGED', '账号状态已变化，请重新登录')
    db.query(WorkbenchLaunch).filter(WorkbenchLaunch.user_id == user.id).update({'expires_at': __import__('datetime').datetime.now(__import__('datetime').timezone.utc)})
    audit(db, action='PASSWORD_CHANGED', user_id=user.id, detail={})
    db.commit(); db.refresh(user)
    token, expires_at = create_access_token(user, settings)
    response.headers['Cache-Control'] = 'no-store'
    return {'access_token': token, 'token_type': 'bearer', 'expires_at': expires_at, 'user': _user_out(user)}
