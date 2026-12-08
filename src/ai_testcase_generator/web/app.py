"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ai_testcase_generator import __version__
from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.infrastructure.ai_provider import create_ai_provider
from ai_testcase_generator.infrastructure.database import init_db
from ai_testcase_generator.infrastructure.document_parser import DocumentParseError
from ai_testcase_generator.infrastructure.logging_utils import configure_logging
from ai_testcase_generator.services.codegen_service import ValidationError
from ai_testcase_generator.services.project_service import NotFoundError
from ai_testcase_generator.web.routes import (
    android,
    automation,
    platform,
    projects,
    quality,
    requirements,
    test_design,
)

STATIC_DIR = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    configure_logging()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        init_db(cfg)
        yield

    app = FastAPI(
        title="AI Testcase Generator",
        description="AI 智能自动化测试设计与质量评估平台（本地可部署版）",
        version=__version__,
        lifespan=lifespan,
    )

    @app.exception_handler(NotFoundError)
    async def _handle_not_found(_request: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(DocumentParseError)
    async def _handle_parse_error(_request: Request, exc: DocumentParseError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(ValidationError)
    async def _handle_validation_error(_request: Request, exc: ValidationError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.get("/api/health", tags=["system"])
    def health() -> dict[str, Any]:
        live_cfg = get_settings() if settings is None else settings
        provider = create_ai_provider(live_cfg)
        return {
            "status": "ok",
            "version": __version__,
            "env": live_cfg.app_env,
            "ai_provider": provider.provider_name,
            "llm_configured": live_cfg.has_api_key(),
        }

    app.include_router(projects.router)
    app.include_router(requirements.router)
    app.include_router(test_design.router)
    app.include_router(quality.router)
    app.include_router(automation.router)
    app.include_router(platform.router)
    app.include_router(android.router)

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
