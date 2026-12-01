from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from typing import AsyncIterator

import uvicorn
from alembic.config import Config as AlembicConfig
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from .api import api_router
from .config import Settings, get_settings, validate_configuration
from .db import build_engine, build_session_factory, init_db
from .errors import install_error_handlers
from .security import bootstrap_admin, bootstrap_demo_data
from .services.device import DeviceBridge
from .websocket import install_websocket
from .schemas import HealthOut


def assert_database_at_head(engine) -> None:  # type: ignore[no-untyped-def]
    config = AlembicConfig(str(__import__("pathlib").Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(__import__("pathlib").Path(__file__).resolve().parents[1] / "alembic"))
    expected = set(ScriptDirectory.from_config(config).get_heads())
    with engine.connect() as connection:
        actual = set(MigrationContext.configure(connection).get_current_heads())
    if actual != expected:
        raise RuntimeError(
            f"Production database revision mismatch: current={sorted(actual)}, expected={sorted(expected)}; "
            "run `python -m alembic upgrade head`"
        )


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or get_settings()
    engine = build_engine(resolved)
    session_factory = build_session_factory(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        validate_configuration(resolved)
        resolved.data_root.mkdir(parents=True, exist_ok=True)
        resolved.bag_job_root.mkdir(parents=True, exist_ok=True)
        if resolved.environment in {"development", "test"}:
            init_db(engine)
        else:
            assert_database_at_head(engine)
        with session_factory() as db:
            bootstrap_admin(db, resolved)
            bootstrap_demo_data(db, resolved)
        yield
        engine.dispose()

    app = FastAPI(
        title=resolved.app_name,
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs" if resolved.environment != "production" else None,
        redoc_url=None,
    )
    app.state.settings = resolved
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    install_error_handlers(app)
    app.include_router(api_router)
    install_websocket(app)

    @app.get("/health", tags=["health"], response_model=HealthOut)
    def health() -> dict[str, object]:
        with session_factory() as db:
            db.execute(text("SELECT 1"))
        snapshot = DeviceBridge(resolved).read_snapshot()
        return {
            "status": "ok",
            "database": "ok",
            "sensor_agent": "available" if snapshot.get("available") else "unknown",
            "sensor_agent_reason": snapshot.get("reason"),
            "version": "0.1.0",
        }

    return app


app = create_app()


def run() -> None:
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)


if __name__ == "__main__":
    run()
