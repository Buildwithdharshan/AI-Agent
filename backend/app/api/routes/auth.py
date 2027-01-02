"""Authentication API routes for Nexora AI SaaS platform."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_session, get_db
from app.models.tenant import AuthSession, User
from app.schemas.auth import (
    AuthTokenResponse,
    ChangePasswordRequest,
    LoginRequest,
    OrganizationSummary,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    ProfileUpdateRequest,
    RefreshRequest,
    RegisterRequest,
    UserOut,
)
from app.services.auth_service import authentication_service

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AuthTokenResponse:
    res = authentication_service.register(
        db,
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
        organization_name=payload.organization_name,
        user_agent=request.headers.get("user-agent"),
    )
    return AuthTokenResponse(
        access_token=res["access_token"],
        refresh_token=res["refresh_token"],
        expires_at=res["expires_at"],
        user=UserOut.model_validate(res["user"]),
        active_organization_id=res["active_organization_id"],
        organizations=[OrganizationSummary(**o) for o in res["organizations"]],
    )


@router.post("/login", response_model=AuthTokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AuthTokenResponse:
    res = authentication_service.login(
        db,
        email=payload.email,
        password=payload.password,
        user_agent=request.headers.get("user-agent"),
    )
    return AuthTokenResponse(
        access_token=res["access_token"],
        refresh_token=res["refresh_token"],
        expires_at=res["expires_at"],
        user=UserOut.model_validate(res["user"]),
        active_organization_id=res["active_organization_id"],
        organizations=[OrganizationSummary(**o) for o in res["organizations"]],
    )


@router.post("/refresh", response_model=AuthTokenResponse)
def refresh_token(
    payload: RefreshRequest,
    db: Session = Depends(get_db),
) -> AuthTokenResponse:
    res = authentication_service.refresh_session(db, payload.refresh_token)
    return AuthTokenResponse(
        access_token=res["access_token"],
        refresh_token=res["refresh_token"],
        expires_at=res["expires_at"],
        user=UserOut.model_validate(res["user"]),
        active_organization_id=res["active_organization_id"],
        organizations=[OrganizationSummary(**o) for o in res["organizations"]],
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Response:
    if authorization and authorization.lower().startswith("bearer "):
        authentication_service.logout(db, authorization.split(" ", 1)[1].strip())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me")
def get_me(
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user, session = auth
    orgs = authentication_service.list_user_organizations(db, user.id)
    valid_ids = {o["id"] for o in orgs}
    active_org_id = session.active_organization_id if session.active_organization_id in valid_ids else (orgs[0]["id"] if orgs else None)
    return {
        "user": UserOut.model_validate(user).model_dump(mode="json"),
        "active_organization_id": active_org_id,
        "organizations": [OrganizationSummary(**o).model_dump(mode="json") for o in orgs],
    }


@router.patch("/me", response_model=UserOut)
def update_my_profile(
    payload: ProfileUpdateRequest,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> UserOut:
    """Update non-security profile fields only. Email is strictly read-only."""
    user, _session = auth
    updated = authentication_service.update_profile(
        db,
        user,
        full_name=payload.full_name,
        first_name=payload.first_name,
        last_name=payload.last_name,
        display_name=payload.display_name,
        phone_number=payload.phone_number,
        avatar_url=payload.avatar_url,
    )
    return UserOut.model_validate(updated)


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Change current user's password after verifying current password; clears temp-password flag."""
    user, session = auth
    authentication_service.change_password(
        db,
        user,
        current_password=payload.current_password,
        new_password=payload.new_password,
        keep_session_id=session.id,
    )
    return {"message": "Password changed successfully. All other sessions have been signed out."}


@router.post("/password-reset/request")
def request_password_reset(
    payload: PasswordResetRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return authentication_service.request_password_reset(db, payload.email)


@router.post("/password-reset/confirm")
def confirm_password_reset(
    payload: PasswordResetConfirmRequest,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    authentication_service.confirm_password_reset(db, payload.token, payload.new_password)
    return {"message": "Your password has been updated and all previous sessions were signed out."}
