"""Service layer for persistent Telegram <-> NexoraAI conversation mapping & linking.

Responsibilities:
- Persistent PostgreSQL storage of telegram_user_id -> conversation_id mappings.
- Persistent duplicate message prevention (last_message_id).
- Single-use SHA-256 hashed link tokens to bind a Telegram user to their exact
  NexoraAI account & active organization without ever sending passwords in Telegram.
- Strict fail-closed TenantContext resolution using existing OrganizationMember RBAC.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError, ValidationAppError
from app.core.permissions import effective_permissions
from app.core.security import hash_token
from app.models.conversation import Conversation
from app.models.telegram import TelegramConversation, TelegramLinkToken
from app.models.tenant import Organization, OrganizationMember, User
from app.services.auth_service import ForbiddenError, TenantContext, audit_log_service

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _generate_link_code() -> str:
    """Generate a high-entropy URL-safe single-use link code (user-friendly length)."""
    return f"NX-{secrets.token_urlsafe(12)}"


class TelegramIntegrationService:
    """Encapsulates Telegram mapping, deduplication, and secure user linking."""

    def get_or_create_mapping(
        self,
        db: Session,
        *,
        telegram_user_id: int,
        telegram_chat_id: int,
        telegram_username: str | None = None,
    ) -> TelegramConversation:
        mapping = db.scalar(
            select(TelegramConversation).where(
                TelegramConversation.telegram_user_id == telegram_user_id
            )
        )
        if mapping is None:
            mapping = TelegramConversation(
                telegram_user_id=telegram_user_id,
                telegram_chat_id=telegram_chat_id,
                telegram_username=(telegram_username or "").strip()[:100] or None,
                is_active=True,
            )
            db.add(mapping)
            db.commit()
            db.refresh(mapping)
            return mapping

        changed = False
        if mapping.telegram_chat_id != telegram_chat_id:
            mapping.telegram_chat_id = telegram_chat_id
            changed = True
        clean_uname = (telegram_username or "").strip()[:100] or None
        if clean_uname and mapping.telegram_username != clean_uname:
            mapping.telegram_username = clean_uname
            changed = True
        if changed:
            db.add(mapping)
            db.commit()
            db.refresh(mapping)
        return mapping

    def get_mapping(self, db: Session, telegram_user_id: int) -> TelegramConversation | None:
        return db.scalar(
            select(TelegramConversation).where(
                TelegramConversation.telegram_user_id == telegram_user_id
            )
        )

    def create_link_token(self, db: Session, *, ctx: TenantContext) -> tuple[str, datetime]:
        """Issue a single-use SHA-256 hashed link code for the authenticated web user."""
        settings = get_settings()
        raw_code = _generate_link_code()
        expires_at = _utcnow() + timedelta(minutes=settings.telegram_link_token_ttl_minutes)

        record = TelegramLinkToken(
            token_hash=hash_token(raw_code),
            user_id=ctx.user_id,
            organization_id=ctx.organization_id,
            expires_at=expires_at,
        )
        db.add(record)
        db.commit()
        audit_log_service.record(
            db,
            action="telegram.link_token_created",
            organization_id=ctx.organization_id,
            actor_user_id=ctx.user_id,
            resource_type="telegram",
        )
        return raw_code, expires_at

    def consume_link_token(
        self,
        db: Session,
        *,
        telegram_user_id: int,
        telegram_chat_id: int,
        telegram_username: str | None,
        code: str,
    ) -> tuple[User, Organization, TelegramConversation]:
        """Validate & consume a one-time link code and bind the Telegram user securely."""
        clean_code = (code or "").strip()
        if not clean_code:
            raise ValidationAppError("Please provide a valid link code.", code="invalid_link_code")

        rec = db.scalar(
            select(TelegramLinkToken).where(
                TelegramLinkToken.token_hash == hash_token(clean_code)
            )
        )
        now = _utcnow()
        if rec is None or rec.used_at is not None or _ensure_aware(rec.expires_at) <= now:
            raise ValidationAppError(
                "This link code is invalid or expired. Generate a new code in NexoraAI Settings.",
                code="invalid_link_code",
            )

        row = db.execute(
            select(OrganizationMember, Organization, User)
            .join(Organization, Organization.id == OrganizationMember.organization_id)
            .join(User, User.id == OrganizationMember.user_id)
            .where(
                OrganizationMember.organization_id == rec.organization_id,
                OrganizationMember.user_id == rec.user_id,
                OrganizationMember.status == "active",
                Organization.is_active.is_(True),
                User.is_active.is_(True),
            )
        ).first()
        if row is None:
            raise ForbiddenError(
                "The linked NexoraAI account or organization membership is no longer active.",
                code="link_account_inactive",
            )

        _mem, org, user = row
        rec.used_at = now
        db.add(rec)

        mapping = self.get_or_create_mapping(
            db,
            telegram_user_id=telegram_user_id,
            telegram_chat_id=telegram_chat_id,
            telegram_username=telegram_username,
        )
        # Always reset conversation pointer on re-link so prior context never crosses accounts/orgs
        mapping.nexora_user_id = user.id
        mapping.organization_id = org.id
        mapping.conversation_id = None
        mapping.is_active = True
        db.add(mapping)
        db.commit()
        db.refresh(mapping)

        audit_log_service.record(
            db,
            action="telegram.account_linked",
            organization_id=org.id,
            actor_user_id=user.id,
            resource_type="telegram",
            resource_id=str(telegram_user_id),
        )
        return user, org, mapping

    def unlink_telegram_user(self, db: Session, *, telegram_user_id: int) -> bool:
        mapping = self.get_mapping(db, telegram_user_id)
        if mapping is None:
            return False
        prev_org = mapping.organization_id
        prev_user = mapping.nexora_user_id
        mapping.nexora_user_id = None
        mapping.organization_id = None
        mapping.conversation_id = None
        db.add(mapping)
        db.commit()
        if prev_user:
            audit_log_service.record(
                db,
                action="telegram.account_unlinked",
                organization_id=prev_org,
                actor_user_id=prev_user,
                resource_type="telegram",
                resource_id=str(telegram_user_id),
            )
        return True

    def reset_conversation(
        self,
        db: Session,
        *,
        telegram_user_id: int,
        telegram_chat_id: int,
    ) -> TelegramConversation:
        """Reset ONLY this Telegram user's active conversation pointer (keeps history safely intact)."""
        mapping = self.get_or_create_mapping(
            db,
            telegram_user_id=telegram_user_id,
            telegram_chat_id=telegram_chat_id,
        )
        mapping.conversation_id = None
        db.add(mapping)
        db.commit()
        db.refresh(mapping)
        return mapping

    def resolve_tenant_context_for_mapping(
        self,
        db: Session,
        mapping: TelegramConversation,
    ) -> TenantContext | None:
        """Build a strictly validated TenantContext for a linked Telegram user.

        - When AUTH_REQUIRED=true and the Telegram user is not linked: raises ForbiddenError
          (fail-closed; never exposes another user's documents or conversations).
        - When AUTH_REQUIRED=false (local single-tenant mode) and unlinked: returns None
          while still isolating conversations per telegram_user_id.
        - Never grants admin rights beyond the user's real active OrganizationMember role.
        """
        settings = get_settings()
        if not mapping.nexora_user_id or not mapping.organization_id:
            if settings.auth_required:
                raise ForbiddenError(
                    "Your Telegram account is not linked to NexoraAI yet. "
                    "Open NexoraAI → Settings → Telegram Bot to generate a one-time link code, "
                    "then send /link YOUR_CODE here.",
                    code="telegram_not_linked",
                )
            return None

        row = db.execute(
            select(OrganizationMember, Organization, User)
            .join(Organization, Organization.id == OrganizationMember.organization_id)
            .join(User, User.id == OrganizationMember.user_id)
            .where(
                OrganizationMember.organization_id == mapping.organization_id,
                OrganizationMember.user_id == mapping.nexora_user_id,
                OrganizationMember.status == "active",
                Organization.is_active.is_(True),
                User.is_active.is_(True),
            )
        ).first()
        if row is None:
            raise ForbiddenError(
                "Your linked NexoraAI membership is inactive or removed. "
                "Please generate a new link code in NexoraAI Settings or contact your admin.",
                code="telegram_membership_inactive",
            )

        mem, org, user = row
        perms = effective_permissions(mem.role, mem.permissions_json)
        return TenantContext(
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            session_id=f"telegram:{mapping.telegram_user_id}",
            organization_id=org.id,
            organization_name=org.name,
            role=mem.role,
            permissions=perms,
        )

    def resolve_valid_conversation_id(
        self,
        db: Session,
        mapping: TelegramConversation,
        ctx: TenantContext | None,
    ) -> str | None:
        """Return mapping.conversation_id only if it still exists and belongs to the same owner."""
        if not mapping.conversation_id:
            return None
        conv = db.get(Conversation, mapping.conversation_id)
        if conv is None:
            mapping.conversation_id = None
            db.add(mapping)
            db.commit()
            return None
        if ctx is not None and (conv.organization_id != ctx.organization_id or conv.user_id != ctx.user_id):
            mapping.conversation_id = None
            db.add(mapping)
            db.commit()
            return None
        return conv.id

    def is_duplicate_message(
        self,
        mapping: TelegramConversation,
        telegram_message_id: int | None,
    ) -> bool:
        if telegram_message_id is None or mapping.last_message_id is None:
            return False
        return telegram_message_id <= mapping.last_message_id

    def record_chat_result(
        self,
        db: Session,
        *,
        mapping: TelegramConversation,
        conversation_id: str,
        telegram_message_id: int | None,
    ) -> None:
        mapping.conversation_id = conversation_id
        if telegram_message_id is not None:
            if mapping.last_message_id is None or telegram_message_id > mapping.last_message_id:
                mapping.last_message_id = telegram_message_id
        db.add(mapping)
        db.commit()

    def build_binding_info(
        self,
        db: Session,
        telegram_user_id: int,
    ) -> dict[str, object]:
        mapping = self.get_mapping(db, telegram_user_id)
        if mapping is None:
            return {
                "telegram_user_id": telegram_user_id,
                "linked": False,
                "has_conversation": False,
                "conversation_id": None,
                "organization_name": None,
                "user_display_name": None,
            }
        org_name: str | None = None
        user_name: str | None = None
        linked = False
        if mapping.nexora_user_id and mapping.organization_id:
            row = db.execute(
                select(Organization, User)
                .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
                .join(User, User.id == OrganizationMember.user_id)
                .where(
                    OrganizationMember.organization_id == mapping.organization_id,
                    OrganizationMember.user_id == mapping.nexora_user_id,
                    OrganizationMember.status == "active",
                    Organization.is_active.is_(True),
                    User.is_active.is_(True),
                )
            ).first()
            if row is not None:
                org, usr = row
                org_name = org.name
                user_name = usr.display_name or usr.full_name
                linked = True
        return {
            "telegram_user_id": telegram_user_id,
            "linked": linked,
            "has_conversation": bool(mapping.conversation_id),
            "conversation_id": mapping.conversation_id,
            "organization_name": org_name,
            "user_display_name": user_name,
        }


def verify_bridge_secret(provided: str | None) -> None:
    """Fail-closed constant-time verification for bot-to-backend bridge calls."""
    import hmac

    settings = get_settings()
    expected = (settings.telegram_bridge_secret or "").strip()
    if not expected:
        raise AppError(
            "Telegram bridge secret is not configured on the backend.",
            status_code=503,
            code="telegram_bridge_not_configured",
        )
    if not provided or not hmac.compare_digest(provided.strip(), expected):
        raise AppError(
            "Unauthorized Telegram bridge request.",
            status_code=401,
            code="invalid_bridge_secret",
        )


telegram_service = TelegramIntegrationService()
