from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import chat, diagnostics, documents, health, tasks, tools, weather
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.db.init_db import create_all_tables
from app.db.session import check_database_status

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    setup_logging(settings.log_level)
    logger.info("Starting %s (%s)", settings.app_name, settings.app_env)
    db_status = check_database_status()
    if db_status["connected"]:
        if db_status["dialect"] == "sqlite":
            create_all_tables()
        logger.info(
            "Database connected (%s %s) | pgvector=%s",
            db_status["dialect"],
            db_status["server_version"],
            db_status["pgvector_installed"],
        )
    else:
        logger.warning("Database not yet reachable at startup: %s", db_status["error"])
    # Ensure upload directory exists
    _ = settings.upload_path
    yield
    logger.info("Shutting down %s", settings.app_name)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description=(
            "Local-first Agentic AI Personal Assistant powered by Qwen3 0.6B (Ollama), "
            "all-MiniLM-L6-v2 embeddings, PostgreSQL + pgvector RAG, and modular MCP tools."
        ),
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    api_prefix = "/api"
    app.include_router(health.router, prefix=api_prefix)
    app.include_router(chat.router, prefix=api_prefix)
    app.include_router(documents.router, prefix=api_prefix)
    app.include_router(tasks.router, prefix=api_prefix)
    app.include_router(weather.router, prefix=api_prefix)
    app.include_router(tools.router, prefix=api_prefix)
    app.include_router(diagnostics.router, prefix=api_prefix)

    @app.get("/", tags=["Root"])
    def root() -> dict[str, str]:
        return {
            "name": settings.app_name,
            "status": "running",
            "docs": "/docs",
            "health": "/api/health",
        }

    return app


app = create_app()
