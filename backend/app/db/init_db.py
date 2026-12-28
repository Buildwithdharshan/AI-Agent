from __future__ import annotations

import logging

from sqlalchemy import text

from app.db.base import Base
from app.db.session import get_engine

logger = logging.getLogger(__name__)


def ensure_pgvector_extension() -> bool:
    """Attempt to enable pgvector extension on PostgreSQL."""
    engine = get_engine()
    if engine.dialect.name != "postgresql":
        return False
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        return True
    except Exception as exc:
        logger.warning("Could not enable pgvector extension automatically: %s", exc)
        return False


def create_all_tables() -> None:
    """Create tables from SQLAlchemy metadata (primarily for tests / local bootstrap)."""
    from app import models  # noqa: F401

    engine = get_engine()
    if engine.dialect.name == "postgresql":
        ensure_pgvector_extension()
    Base.metadata.create_all(bind=engine)
