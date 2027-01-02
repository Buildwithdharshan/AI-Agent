"""Nexora AI Multi-Tenant SaaS Services.

Includes:
- AuditLogService           : Tenant-scoped audit logging
- AuthenticationService     : Registration, login, logout, session refresh/rotation, password reset
- TenantIsolationService    : Validates active organization membership & builds TenantContext
- DocumentAssignmentService : Strict 1-active-document-per-member-per-org enforcement
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError, NotFoundError, ValidationAppError
from app.core.permissions import (
    ROLE_ADMIN,
    ROLE_MEMBER,
    default_permissions_for_role,
    effective_permissions,
    sanitize_permissions,
)
from app.core.security import (
    generate_secure_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.models.document import Document
from app.models.tenant import (
    AuditLog,
    AuthSession,
    MemberDocumentAssignment,
    Organization,
    OrganizationInvitation,
    OrganizationMember,
    PasswordResetToken,
    User,
)

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (name or "org").lower()).strip("-")[:60]
    return base or "org"


def _unique_slug(db: Session, name: str) -> str:
    base = _slugify(name)
    slug = base
    counter = 1
    while db.scalar(select(Organization.id).where(Organization.slug == slug)) is not None:
        counter += 1
        slug = f"{base}-{counter}"
    return slug


class UnauthorizedError(AppError):
    def __init__(self, message: str = "Authentication required.", code: str = "unauthorized") -> None:
        super().__init__(message, status_code=401, code=code)


class ForbiddenError(AppError):
    def __init__(self, message: str = "You do not have permission to perform this action.", code: str = "forbidden") -> None:
        super().__init__(message, status_code=403, code=code)


@dataclass(frozen=True)
class TenantContext:
    """Validated per-request tenant & RBAC context (never trusted from raw client headers alone)."""

    user_id: str
    email: str
    full_name: str
    session_id: str
    organization_id: str
    organization_name: str
    role: str  # "admin" | "member"
    permissions: frozenset[str]

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    def has_permission(self, permission: str) -> bool:
        return self.is_admin or permission in self.permissions


# ---- Audit Logging ----

class AuditLogService:
    @staticmethod
    def record(
        db: Session,
        *,
        action: str,
        organization_id: str | None = None,
        actor_user_id: str | None = None,
        resource_type: str | None = None,
        resource_id: str | None = None,
        status: str = "success",
        details: dict[str, Any] | None = None,
        ip_address: str | None = None,
    ) -> None:
        try:
            entry = AuditLog(
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                action=action[:80],
                resource_type=resource_type[:50] if resource_type else None,
                resource_id=str(resource_id)[:64] if resource_id else None,
                status=status[:20],
                details_json=details,
                ip_address=ip_address[:64] if ip_address else None,
            )
            db.add(entry)
            db.commit()
        except Exception as exc:
            try:
                db.rollback()
            except Exception:
                pass
            logger.warning("Failed to record audit log (%s): %s", action, exc)


# ---- Authentication & Sessions ----

class AuthenticationService:
    def create_session(
        self,
        db: Session,
        user: User,
        *,
        active_org_id: str | None = None,
        user_agent: str | None = None,
    ) -> tuple[AuthSession, str, str]:
        settings = get_settings()
        now = _utcnow()
        raw_access = generate_secure_token(48)
        raw_refresh = generate_secure_token(48)
        sess = AuthSession(
            user_id=user.id,
            access_token_hash=hash_token(raw_access),
            refresh_token_hash=hash_token(raw_refresh),
            active_organization_id=active_org_id,
            expires_at=now + timedelta(minutes=settings.access_token_ttl_minutes),
            refresh_expires_at=now + timedelta(days=settings.refresh_token_ttl_days),
            user_agent=(user_agent or "")[:255] or None,
        )
        db.add(sess)
        db.commit()
        db.refresh(sess)
        return sess, raw_access, raw_refresh

    def list_user_organizations(self, db: Session, user_id: str) -> list[dict[str, Any]]:
        rows = db.execute(
            select(OrganizationMember, Organization)
            .join(Organization, Organization.id == OrganizationMember.organization_id)
            .where(
                OrganizationMember.user_id == user_id,
                OrganizationMember.status == "active",
                Organization.is_active.is_(True),
            )
            .order_by(Organization.created_at.asc())
        ).all()
        result: list[dict[str, Any]] = []
        for mem, org in rows:
            perms = sorted(effective_permissions(mem.role, mem.permissions_json))
            result.append(
                {
                    "id": org.id,
                    "name": org.name,
                    "display_name": org.display_name,
                    "slug": org.slug,
                    "description": org.description,
                    "website": org.website,
                    "contact_number": org.contact_number,
                    "address": org.address,
                    "logo_url": org.logo_url,
                    "role": mem.role,
                    "permissions": perms,
                    "is_active": org.is_active,
                    "created_at": org.created_at,
                }
            )
        return result

    def register(
        self,
        db: Session,
        *,
        email: str,
        full_name: str,
        password: str,
        organization_name: str | None = None,
        user_agent: str | None = None,
    ) -> dict[str, Any]:
        existing = db.scalar(select(User).where(User.email == email.lower()))
        if existing is not None:
            raise AppError("An account with this email already exists.", status_code=409, code="email_exists")

        try:
            pw_hash = hash_password(password)
        except ValueError as exc:
            raise ValidationAppError(str(exc), code="weak_password") from exc

        user = User(
            email=email.lower(),
            full_name=full_name.strip(),
            password_hash=pw_hash,
            is_active=True,
            is_verified=False,
            last_login_at=_utcnow(),
        )
        db.add(user)
        db.flush()

        active_org_id: str | None = None
        if organization_name and organization_name.strip():
            org = Organization(
                name=organization_name.strip(),
                slug=_unique_slug(db, organization_name.strip()),
                created_by_user_id=user.id,
                settings_json={},
            )
            db.add(org)
            db.flush()
            mem = OrganizationMember(
                organization_id=org.id,
                user_id=user.id,
                role=ROLE_ADMIN,
                permissions_json=default_permissions_for_role(ROLE_ADMIN),
                status="active",
                invited_by_user_id=user.id,
            )
            db.add(mem)
            active_org_id = org.id

        db.commit()
        db.refresh(user)
        sess, raw_access, raw_refresh = self.create_session(
            db, user, active_org_id=active_org_id, user_agent=user_agent
        )
        audit_log_service.record(
            db,
            action="auth.register",
            organization_id=active_org_id,
            actor_user_id=user.id,
            resource_type="user",
            resource_id=user.id,
        )
        return {
            "access_token": raw_access,
            "refresh_token": raw_refresh,
            "token_type": "bearer",
            "expires_at": sess.expires_at,
            "user": user,
            "active_organization_id": active_org_id,
            "organizations": self.list_user_organizations(db, user.id),
        }

    def login(
        self,
        db: Session,
        *,
        email: str,
        password: str,
        user_agent: str | None = None,
    ) -> dict[str, Any]:
        user = db.scalar(select(User).where(User.email == email.lower()))
        if user is None or not user.is_active or not verify_password(password, user.password_hash):
            audit_log_service.record(
                db,
                action="auth.login_failed",
                status="denied",
                resource_type="user",
                details={"email_domain": email.split("@")[-1] if "@" in email else ""},
            )
            raise UnauthorizedError("Invalid email or password.", code="invalid_credentials")

        # Enforce expiration on temporary credentials issued by an admin
        if (
            user.must_change_password
            and user.temp_password_expires_at is not None
            and _ensure_aware(user.temp_password_expires_at) <= _utcnow()
        ):
            raise UnauthorizedError(
                "Your temporary password has expired. Please contact your organization admin or reset your password.",
                code="temp_password_expired",
            )

        user.last_login_at = _utcnow()
        db.add(user)
        db.commit()
        db.refresh(user)

        orgs = self.list_user_organizations(db, user.id)
        default_org_id = orgs[0]["id"] if orgs else None
        sess, raw_access, raw_refresh = self.create_session(
            db, user, active_org_id=default_org_id, user_agent=user_agent
        )
        audit_log_service.record(
            db,
            action="auth.login",
            organization_id=default_org_id,
            actor_user_id=user.id,
            resource_type="user",
            resource_id=user.id,
        )
        return {
            "access_token": raw_access,
            "refresh_token": raw_refresh,
            "token_type": "bearer",
            "expires_at": sess.expires_at,
            "user": user,
            "active_organization_id": default_org_id,
            "organizations": orgs,
        }

    def refresh_session(self, db: Session, refresh_token: str) -> dict[str, Any]:
        t_hash = hash_token(refresh_token)
        sess = db.scalar(select(AuthSession).where(AuthSession.refresh_token_hash == t_hash))
        now = _utcnow()
        if (
            sess is None
            or sess.revoked_at is not None
            or _ensure_aware(sess.refresh_expires_at) <= now
        ):
            raise UnauthorizedError("Refresh token is invalid or expired.", code="invalid_refresh_token")

        user = db.get(User, sess.user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("Account is inactive or not found.", code="invalid_user")

        # Rotate both access and refresh tokens atomically
        settings = get_settings()
        new_access = generate_secure_token(48)
        new_refresh = generate_secure_token(48)
        sess.access_token_hash = hash_token(new_access)
        sess.refresh_token_hash = hash_token(new_refresh)
        sess.expires_at = now + timedelta(minutes=settings.access_token_ttl_minutes)
        sess.refresh_expires_at = now + timedelta(days=settings.refresh_token_ttl_days)
        db.add(sess)
        db.commit()
        db.refresh(sess)

        orgs = self.list_user_organizations(db, user.id)
        valid_org_ids = {o["id"] for o in orgs}
        active_org = sess.active_organization_id if sess.active_organization_id in valid_org_ids else (orgs[0]["id"] if orgs else None)
        return {
            "access_token": new_access,
            "refresh_token": new_refresh,
            "token_type": "bearer",
            "expires_at": sess.expires_at,
            "user": user,
            "active_organization_id": active_org,
            "organizations": orgs,
        }

    def logout(self, db: Session, access_token: str) -> None:
        t_hash = hash_token(access_token)
        sess = db.scalar(select(AuthSession).where(AuthSession.access_token_hash == t_hash))
        if sess is not None and sess.revoked_at is None:
            sess.revoked_at = _utcnow()
            db.add(sess)
            db.commit()
            audit_log_service.record(
                db,
                action="auth.logout",
                organization_id=sess.active_organization_id,
                actor_user_id=sess.user_id,
                resource_type="session",
                resource_id=sess.id,
            )

    def resolve_session(self, db: Session, access_token: str) -> tuple[User, AuthSession]:
        t_hash = hash_token(access_token)
        sess = db.scalar(select(AuthSession).where(AuthSession.access_token_hash == t_hash))
        now = _utcnow()
        if (
            sess is None
            or sess.revoked_at is not None
            or _ensure_aware(sess.expires_at) <= now
        ):
            raise UnauthorizedError("Session token is invalid or expired.", code="invalid_token")
        user = db.get(User, sess.user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("Account is inactive or not found.", code="invalid_user")
        return user, sess

    def request_password_reset(self, db: Session, email: str) -> dict[str, Any]:
        """Always returns a generic confirmation so emails cannot be enumerated."""
        settings = get_settings()
        user = db.scalar(select(User).where(User.email == email.lower()))
        raw_token = None
        if user is not None and user.is_active:
            raw_token = generate_secure_token(32)
            rec = PasswordResetToken(
                user_id=user.id,
                token_hash=hash_token(raw_token),
                expires_at=_utcnow() + timedelta(minutes=settings.password_reset_ttl_minutes),
            )
            db.add(rec)
            db.commit()
            audit_log_service.record(
                db,
                action="auth.password_reset_requested",
                actor_user_id=user.id,
                resource_type="user",
                resource_id=user.id,
            )
        payload: dict[str, Any] = {
            "message": "If an account exists for that email, password reset instructions have been issued."
        }
        if raw_token and settings.expose_dev_tokens:
            payload["dev_reset_token"] = raw_token
        return payload

    def update_profile(
        self,
        db: Session,
        user: User,
        *,
        full_name: str | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
        display_name: str | None = None,
        phone_number: str | None = None,
        avatar_url: str | None = None,
    ) -> User:
        """Update non-security profile fields only. Email is strictly read-only."""
        if first_name is not None:
            user.first_name = first_name.strip() or None
        if last_name is not None:
            user.last_name = last_name.strip() or None
        if full_name is not None:
            user.full_name = full_name.strip()
        elif first_name is not None or last_name is not None:
            combined = " ".join(p for p in [user.first_name, user.last_name] if p).strip()
            if len(combined) >= 2:
                user.full_name = combined
        if display_name is not None:
            user.display_name = display_name.strip() or None
        if phone_number is not None:
            user.phone_number = phone_number.strip() or None
        if avatar_url is not None:
            user.avatar_url = avatar_url.strip() or None
        db.add(user)
        db.commit()
        db.refresh(user)
        audit_log_service.record(
            db,
            action="user.profile_updated",
            actor_user_id=user.id,
            resource_type="user",
            resource_id=user.id,
        )
        return user

    def change_password(
        self,
        db: Session,
        user: User,
        *,
        current_password: str,
        new_password: str,
        keep_session_id: str | None = None,
    ) -> None:
        if not verify_password(current_password, user.password_hash):
            raise UnauthorizedError("Current password is incorrect.", code="invalid_current_password")
        if current_password == new_password:
            raise ValidationAppError("New password must be different from your current password.", code="same_password")
        try:
            user.password_hash = hash_password(new_password)
        except ValueError as exc:
            raise ValidationAppError(str(exc), code="weak_password") from exc

        user.must_change_password = False
        user.temp_password_expires_at = None
        db.add(user)
        # Revoke all OTHER active sessions for security
        now = _utcnow()
        other_sessions = list(
            db.scalars(
                select(AuthSession).where(
                    AuthSession.user_id == user.id,
                    AuthSession.revoked_at.is_(None),
                )
            ).all()
        )
        for s in other_sessions:
            if keep_session_id and s.id == keep_session_id:
                continue
            s.revoked_at = now
            db.add(s)
        db.commit()
        db.refresh(user)
        audit_log_service.record(
            db,
            action="auth.password_changed",
            actor_user_id=user.id,
            resource_type="user",
            resource_id=user.id,
        )

    def confirm_password_reset(self, db: Session, token: str, new_password: str) -> None:
        t_hash = hash_token(token)
        rec = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == t_hash))
        now = _utcnow()
        if rec is None or rec.used_at is not None or _ensure_aware(rec.expires_at) <= now:
            raise ValidationAppError("Password reset token is invalid or expired.", code="invalid_reset_token")
        user = db.get(User, rec.user_id)
        if user is None:
            raise ValidationAppError("Invalid reset request.", code="invalid_reset_token")
        try:
            user.password_hash = hash_password(new_password)
        except ValueError as exc:
            raise ValidationAppError(str(exc), code="weak_password") from exc
        rec.used_at = now
        # Revoke ALL active sessions upon password reset
        sessions = list(
            db.scalars(
                select(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
            ).all()
        )
        for s in sessions:
            s.revoked_at = now
            db.add(s)
        db.add(user)
        db.add(rec)
        db.commit()
        audit_log_service.record(
            db,
            action="auth.password_reset_completed",
            actor_user_id=user.id,
            resource_type="user",
            resource_id=user.id,
        )


# ---- Tenant Isolation & Organization Management ----

class TenantIsolationService:
    def create_organization(
        self,
        db: Session,
        *,
        owner_user: User,
        name: str,
        description: str | None = None,
        session: AuthSession | None = None,
    ) -> Organization:
        org = Organization(
            name=name.strip(),
            slug=_unique_slug(db, name.strip()),
            description=(description or "").strip() or None,
            created_by_user_id=owner_user.id,
            settings_json={},
            is_active=True,
        )
        db.add(org)
        db.flush()
        mem = OrganizationMember(
            organization_id=org.id,
            user_id=owner_user.id,
            role=ROLE_ADMIN,
            permissions_json=default_permissions_for_role(ROLE_ADMIN),
            status="active",
            invited_by_user_id=owner_user.id,
        )
        db.add(mem)
        if session is not None:
            session.active_organization_id = org.id
            db.add(session)
        db.commit()
        db.refresh(org)
        audit_log_service.record(
            db,
            action="organization.created",
            organization_id=org.id,
            actor_user_id=owner_user.id,
            resource_type="organization",
            resource_id=org.id,
            details={"name": org.name},
        )
        return org

    def resolve_tenant_context(
        self,
        db: Session,
        *,
        user: User,
        session: AuthSession,
        requested_org_id: str | None = None,
    ) -> TenantContext:
        org_id = (requested_org_id or session.active_organization_id or "").strip()
        if not org_id:
            raise ForbiddenError(
                "No active organization selected. Please create or select an organization.",
                code="organization_required",
            )
        row = db.execute(
            select(OrganizationMember, Organization)
            .join(Organization, Organization.id == OrganizationMember.organization_id)
            .where(
                OrganizationMember.organization_id == org_id,
                OrganizationMember.user_id == user.id,
                OrganizationMember.status == "active",
                Organization.is_active.is_(True),
            )
        ).first()
        if row is None:
            audit_log_service.record(
                db,
                action="tenant.cross_org_denied",
                organization_id=None,  # Do not leak target org id to unauthorized actor's org log
                actor_user_id=user.id,
                resource_type="organization",
                status="denied",
            )
            raise ForbiddenError(
                "You do not have access to this organization.",
                code="organization_access_denied",
            )
        mem, org = row
        perms = effective_permissions(mem.role, mem.permissions_json)
        return TenantContext(
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            session_id=session.id,
            organization_id=org.id,
            organization_name=org.name,
            role=mem.role,
            permissions=perms,
        )

    def switch_organization(
        self,
        db: Session,
        *,
        user: User,
        session: AuthSession,
        target_org_id: str,
    ) -> TenantContext:
        ctx = self.resolve_tenant_context(
            db, user=user, session=session, requested_org_id=target_org_id
        )
        session.active_organization_id = ctx.organization_id
        db.add(session)
        db.commit()
        audit_log_service.record(
            db,
            action="organization.switched",
            organization_id=ctx.organization_id,
            actor_user_id=user.id,
            resource_type="organization",
            resource_id=ctx.organization_id,
        )
        return ctx

    def create_member_account(
        self,
        db: Session,
        *,
        ctx: TenantContext,
        full_name: str,
        email: str,
        role: str,
        permissions: list[str] | None = None,
        temporary_password: str | None = None,
        phone_number: str | None = None,
        display_name: str | None = None,
    ) -> dict[str, Any]:
        """Admin directly creates a member account (or safely attaches an existing global user).

        - Never duplicates global User accounts for the same email.
        - Never overwrites an existing user's password when adding them to another org.
        - For new users, hashes temporary password with scrypt, forces first-login change,
          and returns the temporary password ONLY once in this response.
        """
        clean_email = email.lower().strip()
        clean_perms = sanitize_permissions(role, permissions)

        existing_user = db.scalar(select(User).where(User.email == clean_email))
        created_new_user = False
        temp_password_once: str | None = None
        temp_expires_at: datetime | None = None

        if existing_user is not None:
            user = existing_user
            existing_mem = db.scalar(
                select(OrganizationMember).where(
                    OrganizationMember.organization_id == ctx.organization_id,
                    OrganizationMember.user_id == user.id,
                )
            )
            if existing_mem is not None and existing_mem.status == "active":
                raise AppError(
                    "This user is already an active member of this organization.",
                    status_code=409,
                    code="already_member",
                )
            if existing_mem is None:
                mem = OrganizationMember(
                    organization_id=ctx.organization_id,
                    user_id=user.id,
                    role=role,
                    permissions_json=clean_perms,
                    status="active",
                    invited_by_user_id=ctx.user_id,
                )
            else:
                mem = existing_mem
                mem.role = role
                mem.permissions_json = clean_perms
                mem.status = "active"
                mem.removed_at = None
                mem.invited_by_user_id = ctx.user_id
            db.add(mem)
            db.commit()
            db.refresh(mem)
        else:
            created_new_user = True
            raw_temp = temporary_password.strip() if temporary_password and temporary_password.strip() else generate_secure_token(12)
            try:
                pw_hash = hash_password(raw_temp)
            except ValueError as exc:
                raise ValidationAppError(str(exc), code="weak_password") from exc

            temp_expires_at = _utcnow() + timedelta(hours=72)
            user = User(
                email=clean_email,
                full_name=full_name.strip(),
                display_name=(display_name or "").strip() or None,
                phone_number=(phone_number or "").strip() or None,
                password_hash=pw_hash,
                must_change_password=True,
                temp_password_expires_at=temp_expires_at,
                is_active=True,
                is_verified=False,
            )
            db.add(user)
            db.flush()
            mem = OrganizationMember(
                organization_id=ctx.organization_id,
                user_id=user.id,
                role=role,
                permissions_json=clean_perms,
                status="active",
                invited_by_user_id=ctx.user_id,
            )
            db.add(mem)
            db.commit()
            db.refresh(user)
            db.refresh(mem)
            temp_password_once = raw_temp

        audit_log_service.record(
            db,
            action="member.created" if created_new_user else "member.added_existing",
            organization_id=ctx.organization_id,
            actor_user_id=ctx.user_id,
            resource_type="member",
            resource_id=user.id,
            details={"email": clean_email, "role": role, "created_new_user": created_new_user},
        )
        return {
            "user_id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "display_name": user.display_name,
            "phone_number": user.phone_number,
            "role": mem.role,
            "permissions": sorted(effective_permissions(mem.role, mem.permissions_json)),
            "status": mem.status,
            "created_new_user": created_new_user,
            "must_change_password": user.must_change_password,
            "temporary_password": temp_password_once,
            "temporary_password_expires_at": temp_expires_at.isoformat() if temp_expires_at else None,
            "email_sent": False,
        }

    def reset_member_access(
        self,
        db: Session,
        *,
        ctx: TenantContext,
        target_user_id: str,
    ) -> dict[str, Any]:
        """Issue a fresh one-time temporary password safely for single-org members only."""
        mem = db.scalar(
            select(OrganizationMember).where(
                OrganizationMember.organization_id == ctx.organization_id,
                OrganizationMember.user_id == target_user_id,
                OrganizationMember.status.in_(["active", "disabled"]),
            )
        )
        if mem is None:
            raise NotFoundError("Member not found in this organization.", code="member_not_found")
        user = db.get(User, target_user_id)
        if user is None:
            raise NotFoundError("Member account not found.", code="member_not_found")

        # Security boundary: an org admin MUST NOT reset the global password of a user who also belongs to other orgs
        other_org_count = int(
            db.scalar(
                select(func.count(OrganizationMember.id)).where(
                    OrganizationMember.user_id == target_user_id,
                    OrganizationMember.organization_id != ctx.organization_id,
                    OrganizationMember.status == "active",
                )
            )
            or 0
        )
        if other_org_count > 0:
            raise ForbiddenError(
                "This user belongs to multiple organizations. They must reset their password via Forgot Password to protect their other workspaces.",
                code="multi_org_password_protected",
            )

        raw_temp = generate_secure_token(12)
        expires_at = _utcnow() + timedelta(hours=72)
        user.password_hash = hash_password(raw_temp)
        user.must_change_password = True
        user.temp_password_expires_at = expires_at
        db.add(user)
        # Revoke all existing sessions
        now = _utcnow()
        for s in db.scalars(
            select(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
        ).all():
            s.revoked_at = now
            db.add(s)
        db.commit()

        audit_log_service.record(
            db,
            action="member.access_reset",
            organization_id=ctx.organization_id,
            actor_user_id=ctx.user_id,
            resource_type="member",
            resource_id=user.id,
        )
        return {
            "user_id": user.id,
            "email": user.email,
            "temporary_password": raw_temp,
            "temporary_password_expires_at": expires_at.isoformat(),
            "must_change_password": True,
            "email_sent": False,
        }

    def invite_member(
        self,
        db: Session,
        *,
        ctx: TenantContext,
        email: str,
        role: str,
        permissions: list[str] | None = None,
    ) -> dict[str, Any]:
        settings = get_settings()
        clean_email = email.lower().strip()
        clean_perms = sanitize_permissions(role, permissions)

        # If user already exists, check active membership
        existing_user = db.scalar(select(User).where(User.email == clean_email))
        if existing_user is not None:
            existing_mem = db.scalar(
                select(OrganizationMember).where(
                    OrganizationMember.organization_id == ctx.organization_id,
                    OrganizationMember.user_id == existing_user.id,
                )
            )
            if existing_mem is not None and existing_mem.status == "active":
                raise AppError("This user is already an active member of the organization.", status_code=409, code="already_member")

        raw_token = generate_secure_token(32)
        invite = OrganizationInvitation(
            organization_id=ctx.organization_id,
            email=clean_email,
            role=role,
            permissions_json=clean_perms,
            token_hash=hash_token(raw_token),
            invited_by_user_id=ctx.user_id,
            status="pending",
            expires_at=_utcnow() + timedelta(days=settings.invitation_ttl_days),
        )
        db.add(invite)
        db.commit()
        db.refresh(invite)
        audit_log_service.record(
            db,
            action="member.invited",
            organization_id=ctx.organization_id,
            actor_user_id=ctx.user_id,
            resource_type="invitation",
            resource_id=invite.id,
            details={"email": clean_email, "role": role},
        )
        resp: dict[str, Any] = {
            "id": invite.id,
            "organization_id": invite.organization_id,
            "email": invite.email,
            "role": invite.role,
            "permissions": clean_perms,
            "status": invite.status,
            "expires_at": invite.expires_at,
        }
        # Returned so an admin can share the invite link when SMTP email infrastructure is not configured
        resp["invitation_token"] = raw_token
        return resp

    def accept_invitation(self, db: Session, *, user: User, token: str) -> dict[str, Any]:
        t_hash = hash_token(token)
        inv = db.scalar(select(OrganizationInvitation).where(OrganizationInvitation.token_hash == t_hash))
        now = _utcnow()
        if (
            inv is None
            or inv.status != "pending"
            or _ensure_aware(inv.expires_at) <= now
        ):
            raise ValidationAppError("Invitation token is invalid or expired.", code="invalid_invitation")

        if inv.email.lower() != user.email.lower():
            raise ForbiddenError("This invitation was issued for a different email address.", code="invitation_email_mismatch")

        mem = db.scalar(
            select(OrganizationMember).where(
                OrganizationMember.organization_id == inv.organization_id,
                OrganizationMember.user_id == user.id,
            )
        )
        if mem is None:
            mem = OrganizationMember(
                organization_id=inv.organization_id,
                user_id=user.id,
                role=inv.role,
                permissions_json=sanitize_permissions(inv.role, inv.permissions_json),
                status="active",
                invited_by_user_id=inv.invited_by_user_id,
            )
        else:
            mem.role = inv.role
            mem.permissions_json = sanitize_permissions(inv.role, inv.permissions_json)
            mem.status = "active"
            mem.removed_at = None
        inv.status = "accepted"
        inv.accepted_at = now
        db.add(mem)
        db.add(inv)
        db.commit()

        org = db.get(Organization, inv.organization_id)
        audit_log_service.record(
            db,
            action="member.joined",
            organization_id=inv.organization_id,
            actor_user_id=user.id,
            resource_type="member",
            resource_id=user.id,
            details={"role": mem.role},
        )
        return {
            "organization_id": inv.organization_id,
            "organization_name": org.name if org else "",
            "role": mem.role,
            "permissions": sorted(effective_permissions(mem.role, mem.permissions_json)),
        }


# ---- Document Assignment Service (Many-to-Many: multiple docs per member per org) ----

class DocumentAssignmentService:
    """Strictly enforces explicit many-to-many document access per member per organization.

    Members can access ONLY documents with an active assignment row in THIS organization.
    """

    def get_assigned_document_ids(self, db: Session, organization_id: str, user_id: str) -> list[str]:
        rows = db.execute(
            select(Document.id)
            .join(MemberDocumentAssignment, MemberDocumentAssignment.document_id == Document.id)
            .where(
                MemberDocumentAssignment.organization_id == organization_id,
                MemberDocumentAssignment.user_id == user_id,
                MemberDocumentAssignment.is_active.is_(True),
                Document.organization_id == organization_id,
                Document.status.notin_(["deleted", "failed", "archived", "inaccessible"]),
            )
            .order_by(MemberDocumentAssignment.updated_at.desc())
        ).all()
        return list(dict.fromkeys(r[0] for r in rows))

    def get_assigned_documents(self, db: Session, organization_id: str, user_id: str) -> list[Document]:
        doc_ids = self.get_assigned_document_ids(db, organization_id, user_id)
        if not doc_ids:
            return []
        rows = list(
            db.scalars(
                select(Document)
                .where(Document.organization_id == organization_id, Document.id.in_(doc_ids))
                .order_by(Document.updated_at.desc())
            ).all()
        )
        return rows

    def get_assigned_document_id(self, db: Session, organization_id: str, user_id: str) -> str | None:
        ids = self.get_assigned_document_ids(db, organization_id, user_id)
        return ids[0] if ids else None

    def get_assigned_document(self, db: Session, organization_id: str, user_id: str) -> Document | None:
        doc_id = self.get_assigned_document_id(db, organization_id, user_id)
        if not doc_id:
            return None
        return db.get(Document, doc_id)

    def _assert_active_member(self, db: Session, organization_id: str, target_user_id: str) -> OrganizationMember:
        member = db.scalar(
            select(OrganizationMember).where(
                OrganizationMember.organization_id == organization_id,
                OrganizationMember.user_id == target_user_id,
                OrganizationMember.status == "active",
            )
        )
        if member is None:
            raise NotFoundError("Member not found in this organization.", code="member_not_found")
        return member

    def assign_document(
        self,
        db: Session,
        *,
        ctx: TenantContext,
        target_user_id: str,
        document_id: str,
    ) -> MemberDocumentAssignment:
        """Grant access to one document (preserving all other active assignments for this member)."""
        self._assert_active_member(db, ctx.organization_id, target_user_id)

        doc = db.get(Document, document_id)
        if doc is None or doc.organization_id != ctx.organization_id or (doc.status or "").lower() == "deleted":
            raise NotFoundError("Document not found in this organization.", code="document_not_found")

        existing = db.scalar(
            select(MemberDocumentAssignment).where(
                MemberDocumentAssignment.organization_id == ctx.organization_id,
                MemberDocumentAssignment.user_id == target_user_id,
                MemberDocumentAssignment.document_id == doc.id,
            )
        )
        if existing is None:
            existing = MemberDocumentAssignment(
                organization_id=ctx.organization_id,
                user_id=target_user_id,
                document_id=doc.id,
                assigned_by_user_id=ctx.user_id,
                is_active=True,
            )
        else:
            existing.assigned_by_user_id = ctx.user_id
            existing.is_active = True
        db.add(existing)
        db.commit()
        db.refresh(existing)

        audit_log_service.record(
            db,
            action="document.assigned",
            organization_id=ctx.organization_id,
            actor_user_id=ctx.user_id,
            resource_type="document_assignment",
            resource_id=existing.id,
            details={
                "target_user_id": target_user_id,
                "document_id": doc.id,
                "document_name": doc.document_name or doc.filename,
            },
        )
        return existing

    def set_member_assignments(
        self,
        db: Session,
        *,
        ctx: TenantContext,
        target_user_id: str,
        document_ids: list[str],
    ) -> list[dict[str, Any]]:
        """Atomically replace a member's active assigned documents in this organization."""
        self._assert_active_member(db, ctx.organization_id, target_user_id)

        # Deduplicate while preserving order
        desired_ids = list(dict.fromkeys(str(d).strip() for d in (document_ids or []) if str(d).strip()))

        # Validate EVERY requested document strictly belongs to THIS organization
        if desired_ids:
            valid_docs = list(
                db.scalars(
                    select(Document).where(
                        Document.organization_id == ctx.organization_id,
                        Document.id.in_(desired_ids),
                        Document.status != "deleted",
                    )
                ).all()
            )
            valid_id_set = {d.id for d in valid_docs}
            missing = [d_id for d_id in desired_ids if d_id not in valid_id_set]
            if missing:
                raise NotFoundError(
                    "One or more selected documents were not found in this organization.",
                    code="document_not_found",
                )

        desired_set = set(desired_ids)
        existing_rows = list(
            db.scalars(
                select(MemberDocumentAssignment).where(
                    MemberDocumentAssignment.organization_id == ctx.organization_id,
                    MemberDocumentAssignment.user_id == target_user_id,
                )
            ).all()
        )
        existing_by_doc = {row.document_id: row for row in existing_rows}

        # Soft-deactivate deselected assignments immediately (revoking access while preserving audit history)
        for doc_id, row in existing_by_doc.items():
            if doc_id not in desired_set and row.is_active:
                row.is_active = False
                db.add(row)

        # Activate or insert desired assignments
        for doc_id in desired_ids:
            row = existing_by_doc.get(doc_id)
            if row is None:
                db.add(
                    MemberDocumentAssignment(
                        organization_id=ctx.organization_id,
                        user_id=target_user_id,
                        document_id=doc_id,
                        assigned_by_user_id=ctx.user_id,
                        is_active=True,
                    )
                )
            elif not row.is_active:
                row.is_active = True
                row.assigned_by_user_id = ctx.user_id
                db.add(row)

        db.commit()
        audit_log_service.record(
            db,
            action="document.assignments_updated",
            organization_id=ctx.organization_id,
            actor_user_id=ctx.user_id,
            resource_type="document_assignment",
            resource_id=target_user_id,
            details={"target_user_id": target_user_id, "document_ids": desired_ids, "count": len(desired_ids)},
        )
        return [
            a
            for a in self.list_org_assignments(db, ctx.organization_id)
            if a["user_id"] == target_user_id
        ]

    def remove_assignment(
        self,
        db: Session,
        *,
        ctx: TenantContext,
        target_user_id: str,
        document_id: str | None = None,
    ) -> None:
        """Revoke one specific assignment (if document_id provided) or all assignments for this member."""
        stmt = select(MemberDocumentAssignment).where(
            MemberDocumentAssignment.organization_id == ctx.organization_id,
            MemberDocumentAssignment.user_id == target_user_id,
            MemberDocumentAssignment.is_active.is_(True),
        )
        if document_id:
            stmt = stmt.where(MemberDocumentAssignment.document_id == document_id)
        rows = list(db.scalars(stmt).all())
        if not rows:
            raise NotFoundError("No active document assignment found for this member.", code="assignment_not_found")
        revoked_ids = []
        for row in rows:
            row.is_active = False
            revoked_ids.append(row.document_id)
            db.add(row)
        db.commit()
        audit_log_service.record(
            db,
            action="document.assignment_removed",
            organization_id=ctx.organization_id,
            actor_user_id=ctx.user_id,
            resource_type="document_assignment",
            resource_id=target_user_id,
            details={"target_user_id": target_user_id, "revoked_document_ids": revoked_ids},
        )

    def list_org_assignments(self, db: Session, organization_id: str) -> list[dict[str, Any]]:
        rows = db.execute(
            select(MemberDocumentAssignment, User, Document)
            .join(User, User.id == MemberDocumentAssignment.user_id)
            .join(Document, Document.id == MemberDocumentAssignment.document_id)
            .where(
                MemberDocumentAssignment.organization_id == organization_id,
                MemberDocumentAssignment.is_active.is_(True),
            )
            .order_by(MemberDocumentAssignment.updated_at.desc())
        ).all()
        return [
            {
                "id": a.id,
                "organization_id": a.organization_id,
                "user_id": a.user_id,
                "user_email": u.email,
                "user_name": u.full_name,
                "document_id": d.id,
                "document_name": d.document_name or d.filename,
                "file_type": d.file_type,
                "latest_version_number": d.latest_version_number or 1,
                "assigned_by_user_id": a.assigned_by_user_id,
                "is_active": a.is_active,
                "updated_at": a.updated_at,
            }
            for a, u, d in rows
        ]


audit_log_service = AuditLogService()
authentication_service = AuthenticationService()
tenant_isolation_service = TenantIsolationService()
document_assignment_service = DocumentAssignmentService()
