from __future__ import annotations

import os
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

# Point app settings at an isolated in-memory SQLite DB before importing app modules
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["MCP_TRANSPORT"] = "inprocess"
os.environ["ROUTER_USE_LLM_FALLBACK"] = "false"
# Legacy single-tenant test suites run without Bearer headers;
# test_saas_multitenant.py explicitly enables AUTH_REQUIRED=true.
os.environ["AUTH_REQUIRED"] = "false"
os.environ["EXPOSE_DEV_TOKENS"] = "true"

from app.api.deps import get_db
from app.core.config import get_settings
from app.db import session as db_session
from app.db.base import Base
from app import models  # noqa: F401
from app.main import create_app

get_settings.cache_clear()


@pytest.fixture()
def test_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    # Also redirect session_scope() used by MCP handlers to this test engine
    db_session._engine = engine
    db_session._session_factory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    yield engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture()
def db(test_engine) -> Generator[Session, None, None]:
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db: Session) -> Generator[TestClient, None, None]:
    from app.services.rate_limit_service import rate_limit_service

    rate_limit_service.reset()
    app = create_app()

    def _override_get_db():
        yield db

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    rate_limit_service.reset()
