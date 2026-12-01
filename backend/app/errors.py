from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError


logger = logging.getLogger(__name__)


class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


class NotFoundError(AppError):
    def __init__(self, message: str = "Resource not found", details: Any | None = None) -> None:
        super().__init__(404, "NOT_FOUND", message, details)


class ForbiddenError(AppError):
    def __init__(self, message: str = "Operation is not permitted") -> None:
        super().__init__(403, "FORBIDDEN", message)


class UnauthorizedError(AppError):
    def __init__(self, message: str = "Authentication required") -> None:
        super().__init__(401, "UNAUTHORIZED", message)


class ConflictError(AppError):
    def __init__(self, code: str, message: str, details: Any | None = None) -> None:
        super().__init__(409, code, message, details)


class DomainValidationError(AppError):
    def __init__(self, code: str, message: str, details: Any | None = None) -> None:
        super().__init__(422, code, message, details)


class ServiceUnavailableError(AppError):
    def __init__(self, code: str, message: str, details: Any | None = None) -> None:
        super().__init__(503, code, message, details)


def _payload(request: Request, code: str, message: str, details: Any | None = None) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "detail": message,
        "details": details,
        "request_id": getattr(request.state, "request_id", None),
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "request_id": getattr(request.state, "request_id", None),
        }
    }


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        return JSONResponse(
            status_code=exc.status_code,
            content=_payload(request, exc.code, exc.message, exc.details),
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            # Pydantic custom validators may place the originating ValueError
            # object in ``ctx.error``.  Encode it before handing the payload to
            # JSONResponse so malformed input always produces a structured 422
            # instead of failing again inside the exception handler.
            content=jsonable_encoder(
                _payload(
                    request,
                    "REQUEST_VALIDATION_FAILED",
                    "Request validation failed",
                    [{k: v for k, v in item.items() if k not in {"input", "ctx"}} for item in exc.errors()],
                )
            ),
        )

    @app.exception_handler(IntegrityError)
    async def integrity_error_handler(request: Request, _exc: IntegrityError) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content=_payload(request, "DATABASE_CONFLICT", "The operation conflicts with existing data"),
        )

    @app.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "Unhandled request error request_id=%s method=%s path=%s",
            getattr(request.state, "request_id", None),
            request.method,
            request.url.path,
            exc_info=exc,
        )
        return JSONResponse(
            status_code=500,
            content=_payload(
                request,
                "INTERNAL_SERVER_ERROR",
                "An unexpected server error occurred",
            ),
        )
