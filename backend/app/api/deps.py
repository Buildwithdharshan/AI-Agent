"""FastAPI dependencies for DB sessions, authentication, tenant context & RBAC checks."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.models.tenant import AuthSession, User
from app.services.auth_service import (
    ForbiddenError,
    TenantContext,
    UnauthorizedError,
    authentication_service,
    tenant_isolation_service,
)


def _extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


def get_current_session(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> tuple[User, AuthSession]:
    """Always requires a valid Bearer access token (used by /auth and /organizations)."""
    token = _extract_bearer_token(authorization)
    if not token:
        raise UnauthorizedError("Missing Authorization Bearer token.", code="missing_token")
    return authentication_service.resolve_session(db, token)


def get_optional_tenant_context(
    authorization: str | None = Header(default=None),
    x_organization_id: str | None = Header(default=None, alias="X-Organization-Id"),
    db: Session = Depends(get_db),
) -> TenantContext | None:
    """Resolve TenantContext if Bearer token is sent; enforce auth when AUTH_REQUIRED=true."""
    token = _extract_bearer_token(authorization)
    settings = get_settings()
    if not token:
        if settings.auth_required:
            raise UnauthorizedError("Authentication required.", code="missing_token")
        return None
    user, session = authentication_service.resolve_session(db, token)
    return tenant_isolation_service.resolve_tenant_context(
        db,
        user=user,
        session=session,
        requested_org_id=x_organization_id,
    )


def require_tenant_context(
    authorization: str | None = Header(default=None),
    x_organization_id: str | None = Header(default=None, alias="X-Organization-Id"),
    db: Session = Depends(get_db),
) -> TenantContext:
    """Strictly requires a valid Bearer token AND validated membership in active organization."""
    token = _extract_bearer_token(authorization)
    if not token:
        raise UnauthorizedError("Authentication required.", code="missing_token")
    user, session = authentication_service.resolve_session(db, token)
    return tenant_isolation_service.resolve_tenant_context(
        db,
        user=user,
        session=session,
        requested_org_id=x_organization_id,
    )


def check_permission(ctx: TenantContext | None, permission: str) -> None:
    """Raise 403 Forbidden if an authenticated tenant context lacks a required permission."""
    if ctx is None:
        return
    if not ctx.has_permission(permission):
        raise ForbiddenError(
            f"Permission '{permission}' is required for this action.",
            code="permission_denied",
        )


def require_permission(permission: str) -> Callable[..., TenantContext]:
    def _dep(ctx: TenantContext = Depends(require_tenant_context)) -> TenantContext:
        if not ctx.has_permission(permission):
            raise ForbiddenError(
                f"Permission '{permission}' is required for this action.",
                code="permission_denied",
            )
        return ctx

    return _dep


__all__ = [
    "TenantContext",
    "check_permission",
    "get_current_session",
    "get_db",
    "get_optional_tenant_context",
    "require_permission",
    "require_tenant_context",
]
