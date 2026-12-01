from __future__ import annotations

from collections.abc import Callable, Generator

from fastapi import Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import Settings
from .enums import Role
from .errors import ForbiddenError, UnauthorizedError
from .models import User
from .security import decode_access_token, validate_token_user


bearer = HTTPBearer(auto_error=False)


def get_db(request: Request, response: Response) -> Generator[Session, None, None]:
    session_factory = request.app.state.session_factory
    with session_factory() as db:
        db.info.update(http_request=request, http_response=response)
        yield db


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError()
    payload = decode_access_token(credentials.credentials, settings)
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise UnauthorizedError("Invalid access token subject") from exc
    user = db.get(User, user_id)
    return validate_token_user(user, payload, allow_password_change=request.url.path in {"/api/v1/auth/me", "/api/v1/auth/change-password"})


def require_roles(*roles: Role) -> Callable[[User], User]:
    allowed = {role.value for role in roles}

    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise ForbiddenError("This role cannot perform the requested operation")
        return user

    return dependency

