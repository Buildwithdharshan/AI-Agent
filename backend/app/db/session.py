from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None
_pgvector_cached: bool | None = None


def has_pgvector_cached() -> bool:
    """Return cached pgvector installation state for the active PostgreSQL database."""
    global _pgvector_cached
    if _pgvector_cached is not None:
        return _pgvector_cached
    try:
        engine = get_engine()
        if engine.dialect.name != "postgresql":
            _pgvector_cached = False
            return False
        with engine.connect() as conn:
            _pgvector_cached = bool(
                conn.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).scalar()
            )
            return _pgvector_cached
    except Exception:
        return False


def _ensure_sqlite_parent(database_url: str) -> None:
    if not database_url.startswith("sqlite:///"):
        return
    raw_path = database_url[len("sqlite:///"):]
    if raw_path and raw_path != ":memory:":
        Path(raw_path).expanduser().parent.mkdir(parents=True, exist_ok=True)


def get_engine() -> Engine:
    """Create or return the singleton SQLAlchemy engine."""
    global _engine
    if _engine is None:
        settings = get_settings()
        is_sqlite = settings.database_url.startswith("sqlite")
        connect_args: dict[str, Any] = {}
        if settings.database_url.startswith("postgresql"):
            connect_args["connect_timeout"] = 5
        elif is_sqlite:
            _ensure_sqlite_parent(settings.database_url)
            connect_args["check_same_thread"] = False
        _engine = (
            create_engine(
                settings.database_url,
                connect_args=connect_args,
                future=True,
            )
            if is_sqlite
            else create_engine(
                settings.database_url,
                pool_pre_ping=True,
                pool_size=5,
                max_overflow=10,
                connect_args=connect_args,
                future=True,
            )
        )
        if is_sqlite:
            @event.listens_for(_engine, "connect")
            def _set_sqlite_pragma(dbapi_connection, _connection_record):
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Create or return the singleton sessionmaker."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """Context manager for scripts, MCP tools, and background helpers."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database_status() -> dict[str, Any]:
    """Inspect PostgreSQL connectivity and pgvector availability without crashing."""
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            dialect = engine.dialect.name
            pgvector_installed = False
            pgvector_available = False
            pg_version = None

            if dialect == "postgresql":
                pg_version = conn.execute(text("SHOW server_version")).scalar()
                pgvector_installed = bool(
                    conn.execute(
                        text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
                    ).scalar()
                )
                pgvector_available = bool(
                    conn.execute(
                        text("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")
                    ).scalar()
                )

            return {
                "connected": True,
                "dialect": dialect,
                "server_version": pg_version,
                "pgvector_installed": pgvector_installed,
                "pgvector_available": pgvector_available,
                "error": None,
            }
    except Exception as exc:
        return {
            "connected": False,
            "dialect": None,
            "server_version": None,
            "pgvector_installed": False,
            "pgvector_available": False,
            "error": str(exc),
        }
