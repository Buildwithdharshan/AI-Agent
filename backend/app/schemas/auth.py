"""Pydantic v2 schemas for Nexora AI multi-tenant authentication, organizations, RBAC & assignments."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _normalize_email(value: str) -> str:
    clean = (value or "").strip().lower()
    if "@" not in clean or "." not in clean.split("@")[-1] or len(clean) < 5:
        raise ValueError("Please provide a valid email address.")
    return clean


def _validate_safe_url(value: str | None) -> str | None:
    if value is None:
        return None
    clean = value.strip()
    if not clean:
        return None
    low = clean.lower()
    if low.startswith(("https://", "http://", "/")):
        return clean
    if low.startswith(("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/webp;base64,")):
        return clean
    raise ValueError("URL must start with https://, http://, or /.")


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    full_name: str
    first_name: str | None = None
    last_name: str | None = None
    display_name: str | None = None
    phone_number: str | None = None
    avatar_url: str | None = None
    must_change_password: bool = False
    is_active: bool
    is_verified: bool
    last_login_at: datetime | None = None
    created_at: datetime


class ProfileUpdateRequest(BaseModel):
    """Non-security profile fields editable by the member. Email is strictly read-only."""

    model_config = ConfigDict(extra="ignore")

    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    display_name: str | None = Field(default=None, max_length=100)
    phone_number: str | None = Field(default=None, max_length=40)
    avatar_url: str | None = Field(default=None, max_length=500)

    _validate_avatar = field_validator("avatar_url")(_validate_safe_url)

    @model_validator(mode="before")
    @classmethod
    def reject_email_modification(cls, data: Any) -> Any:
        if isinstance(data, dict) and "email" in data and data["email"] is not None:
            raise ValueError(
                "Registered email address is read-only and cannot be modified through profile settings."
            )
        return data


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_confirmation(self) -> "ChangePasswordRequest":
        if self.confirm_password is not None and self.confirm_password != self.new_password:
            raise ValueError("New password and confirmation do not match.")
        return self


class OrganizationSummary(BaseModel):
    id: str
    name: str
    display_name: str | None = None
    slug: str
    description: str | None = None
    website: str | None = None
    contact_number: str | None = None
    address: str | None = None
    logo_url: str | None = None
    role: Literal["admin", "member"]
    permissions: list[str]
    is_active: bool = True
    lifecycle_status: str = "active"
    owner_user_id: str | None = None
    archived_at: datetime | None = None
    purge_after_at: datetime | None = None
    created_at: datetime


class AuthTokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserOut
    active_organization_id: str | None = None
    organizations: list[OrganizationSummary] = Field(default_factory=list)


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    full_name: str = Field(..., min_length=2, max_length=150)
    password: str = Field(..., min_length=8, max_length=128)
    organization_name: str | None = Field(default=None, max_length=160)

    _validate_email = field_validator("email")(_normalize_email)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)

    _validate_email = field_validator("email")(_normalize_email)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=20, max_length=512)


class PasswordResetRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)

    _validate_email = field_validator("email")(_normalize_email)


class PasswordResetConfirmRequest(BaseModel):
    token: str = Field(..., min_length=20, max_length=512)
    new_password: str = Field(..., min_length=8, max_length=128)


class OrganizationCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    parent_organization_id: str | None = Field(default=None, max_length=64)


class TransferOwnershipRequest(BaseModel):
    new_owner_user_id: str = Field(..., min_length=1, max_length=64)


class ManagedOrganizationOut(BaseModel):
    id: str
    name: str
    display_name: str | None = None
    slug: str
    description: str | None = None
    lifecycle_status: str = "active"
    is_active: bool = True
    owner_user_id: str | None = None
    owner_name: str | None = None
    owner_email: str | None = None
    archived_at: datetime | None = None
    purge_after_at: datetime | None = None
    member_count: int = 0
    document_count: int = 0
    managed_count: int = 0
    can_switch: bool = False
    can_archive: bool = False
    can_restore: bool = False
    can_delete: bool = False
    can_transfer_ownership: bool = False
    created_at: datetime


class OrganizationDependenciesOut(BaseModel):
    organization_id: str
    organization_name: str
    lifecycle_status: str
    can_archive: bool
    can_restore: bool
    can_delete: bool
    archive_blockers: list[str] = Field(default_factory=list)
    restore_blockers: list[str] = Field(default_factory=list)
    delete_blockers: list[str] = Field(default_factory=list)
    in_recovery_period: bool = False
    purge_after_at: datetime | None = None
    counts: dict[str, int] = Field(default_factory=dict)


class OrganizationUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    display_name: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    website: str | None = Field(default=None, max_length=300)
    contact_number: str | None = Field(default=None, max_length=40)
    address: str | None = Field(default=None, max_length=400)
    logo_url: str | None = Field(default=None, max_length=500)
    settings_json: dict[str, Any] | None = None

    _validate_website = field_validator("website")(_validate_safe_url)
    _validate_logo = field_validator("logo_url")(_validate_safe_url)


class OrganizationMemberOut(BaseModel):
    user_id: str
    email: str
    full_name: str
    first_name: str | None = None
    last_name: str | None = None
    display_name: str | None = None
    phone_number: str | None = None
    avatar_url: str | None = None
    role: Literal["admin", "member"]
    permissions: list[str]
    status: str  # active | suspended | disabled | removed | invited
    must_change_password: bool = False
    assigned_document_id: str | None = None
    assigned_document_name: str | None = None
    assigned_document_ids: list[str] = Field(default_factory=list)
    assigned_documents: list[dict[str, Any]] = Field(default_factory=list)
    joined_at: datetime
    removed_at: datetime | None = None


class CreateMemberRequest(BaseModel):
    """Admin-created organization member account request."""

    full_name: str = Field(..., min_length=2, max_length=150)
    email: str = Field(..., min_length=5, max_length=255)
    temporary_password: str | None = Field(default=None, min_length=8, max_length=128)
    role: Literal["admin", "member"] = "member"
    permissions: list[str] | None = None
    phone_number: str | None = Field(default=None, max_length=40)
    display_name: str | None = Field(default=None, max_length=100)

    _validate_email = field_validator("email")(_normalize_email)


class InviteMemberRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    role: Literal["admin", "member"] = "member"
    permissions: list[str] | None = None

    _validate_email = field_validator("email")(_normalize_email)


class UpdateMemberRequest(BaseModel):
    role: Literal["admin", "member"] | None = None
    permissions: list[str] | None = None
    status: Literal["active", "suspended", "disabled", "invited"] | None = None
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    display_name: str | None = Field(default=None, max_length=100)
    phone_number: str | None = Field(default=None, max_length=40)

    @model_validator(mode="before")
    @classmethod
    def reject_email_modification(cls, data: Any) -> Any:
        if isinstance(data, dict) and "email" in data and data["email"] is not None:
            raise ValueError("Registered email address cannot be modified.")
        return data


class AcceptInvitationRequest(BaseModel):
    token: str = Field(..., min_length=20, max_length=512)


class AssignDocumentRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=64)
    document_id: str | None = Field(default=None, min_length=1, max_length=64)
    document_ids: list[str] | None = None


class SetMemberAssignmentsRequest(BaseModel):
    document_ids: list[str] = Field(default_factory=list)


class MemberAssignmentOut(BaseModel):
    id: str
    organization_id: str
    user_id: str
    user_email: str | None = None
    user_name: str | None = None
    document_id: str
    document_name: str
    file_type: str | None = None
    latest_version_number: int = 1
    assigned_by_user_id: str | None = None
    is_active: bool = True
    updated_at: datetime


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    organization_id: str | None = None
    actor_user_id: str | None = None
    action: str
    resource_type: str | None = None
    resource_id: str | None = None
    status: str
    details_json: dict[str, Any] | None = None
    created_at: datetime
