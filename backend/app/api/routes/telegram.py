"""FastAPI integration routes connecting the standalone Telegram bot to NexoraAI.

Reuses the existing chat endpoint handler (`chat_once`) directly so all security
guardrails, tenant isolation, document assignments, RAG retrieval, and Ollama
inference stay strictly in one place with zero duplicated AI logic.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, get_db, require_tenant_context
from app.api.routes.chat import chat_once
from app.core.config import get_settings
from app.core.exceptions import NotFoundError
from app.schemas.chat import ChatRequest
from app.schemas.telegram import (
    TelegramBindingInfo,
    TelegramLinkRequest,
    TelegramLinkTokenResponse,
    TelegramMessageRequest,
    TelegramMessageResponse,
    TelegramResetRequest,
    TelegramStatusResponse,
    TelegramUnlinkRequest,
)
from app.services.telegram_service import telegram_service, verify_bridge_secret

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/integrations/telegram", tags=["Telegram Integration"])


def _require_bridge(
    x_telegram_bridge_secret: str | None = Header(default=None, alias="X-Telegram-Bridge-Secret"),
) -> None:
    verify_bridge_secret(x_telegram_bridge_secret)


@router.get("/status", response_model=TelegramStatusResponse)
def get_telegram_status() -> TelegramStatusResponse:
    """Public non-secret status summary for UI indicators and bot startup checks."""
    settings = get_settings()
    username = (settings.telegram_bot_username or "NexoraOneaibot").lstrip("@")
    return TelegramStatusResponse(
        enabled=bool(settings.telegram_enabled),
        configured=bool(settings.telegram_bot_token.strip()),
        bridge_configured=bool(settings.telegram_bridge_secret.strip()),
        bot_username=username,
        bot_url=f"https://t.me/{username}",
        auth_required=bool(settings.auth_required),
        frontend_url=settings.nexoraai_frontend_url.strip() or None,
    )


@router.post("/link-token", response_model=TelegramLinkTokenResponse)
def create_telegram_link_token(
    ctx: TenantContext = Depends(require_tenant_context),
    db: Session = Depends(get_db),
) -> TelegramLinkTokenResponse:
    """Authenticated web endpoint: generates a one-time code to link Telegram safely."""
    settings = get_settings()
    code, expires_at = telegram_service.create_link_token(db, ctx=ctx)
    username = (settings.telegram_bot_username or "NexoraOneaibot").lstrip("@")
    return TelegramLinkTokenResponse(
        code=code,
        command=f"/link {code}",
        expires_at=expires_at,
        bot_username=username,
        bot_url=f"https://t.me/{username}",
    )


@router.get("/me", response_model=TelegramBindingInfo, dependencies=[Depends(_require_bridge)])
def get_telegram_binding(
    telegram_user_id: int = Query(..., gt=0),
    db: Session = Depends(get_db),
) -> TelegramBindingInfo:
    return TelegramBindingInfo(**telegram_service.build_binding_info(db, telegram_user_id))


@router.post("/link", response_model=TelegramBindingInfo, dependencies=[Depends(_require_bridge)])
def link_telegram_account(
    payload: TelegramLinkRequest,
    db: Session = Depends(get_db),
) -> TelegramBindingInfo:
    telegram_service.consume_link_token(
        db,
        telegram_user_id=payload.telegram_user_id,
        telegram_chat_id=payload.telegram_chat_id,
        telegram_username=payload.telegram_username,
        code=payload.code,
    )
    return TelegramBindingInfo(**telegram_service.build_binding_info(db, payload.telegram_user_id))


@router.post("/unlink", dependencies=[Depends(_require_bridge)])
def unlink_telegram_account(
    payload: TelegramUnlinkRequest,
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    unlinked = telegram_service.unlink_telegram_user(db, telegram_user_id=payload.telegram_user_id)
    return {"unlinked": unlinked}


@router.post("/reset", response_model=TelegramBindingInfo, dependencies=[Depends(_require_bridge)])
def reset_telegram_conversation(
    payload: TelegramResetRequest,
    db: Session = Depends(get_db),
) -> TelegramBindingInfo:
    telegram_service.reset_conversation(
        db,
        telegram_user_id=payload.telegram_user_id,
        telegram_chat_id=payload.telegram_chat_id,
    )
    return TelegramBindingInfo(**telegram_service.build_binding_info(db, payload.telegram_user_id))


@router.post("/message", response_model=TelegramMessageResponse, dependencies=[Depends(_require_bridge)])
async def handle_telegram_message(
    payload: TelegramMessageRequest,
    db: Session = Depends(get_db),
) -> TelegramMessageResponse:
    """Forward a Telegram user's message into the existing NexoraAI `chat_once` handler."""
    mapping = telegram_service.get_or_create_mapping(
        db,
        telegram_user_id=payload.telegram_user_id,
        telegram_chat_id=payload.telegram_chat_id,
        telegram_username=payload.telegram_username,
    )

    if telegram_service.is_duplicate_message(mapping, payload.telegram_message_id):
        logger.info("Ignoring duplicate Telegram message_id=%s for user_id=%s", payload.telegram_message_id, payload.telegram_user_id)
        return TelegramMessageResponse(
            duplicate=True,
            conversation_id=mapping.conversation_id,
            response="",
            linked=bool(mapping.nexora_user_id and mapping.organization_id),
        )

    # Strictly validates account linkage & active membership when AUTH_REQUIRED=true
    ctx = telegram_service.resolve_tenant_context_for_mapping(db, mapping)

    conv_id = telegram_service.resolve_valid_conversation_id(db, mapping, ctx)
    reset_occurred = False

    settings = get_settings()
    text = payload.message.strip()
    if len(text) > settings.telegram_max_message_length:
        text = text[: settings.telegram_max_message_length]

    chat_req = ChatRequest(
        message=text,
        conversation_id=conv_id,
        chat_type="general",
        use_rag=bool(payload.use_rag),
    )

    try:
        chat_resp = await chat_once(payload=chat_req, ctx=ctx, db=db)
    except NotFoundError as exc:
        if exc.code == "conversation_not_found" and conv_id is not None:
            # Handle deleted/expired conversation gracefully by starting a fresh one
            mapping.conversation_id = None
            db.add(mapping)
            db.commit()
            reset_occurred = True
            fresh_req = ChatRequest(
                message=text,
                conversation_id=None,
                chat_type="general",
                use_rag=bool(payload.use_rag),
            )
            chat_resp = await chat_once(payload=fresh_req, ctx=ctx, db=db)
        else:
            raise

    telegram_service.record_chat_result(
        db,
        mapping=mapping,
        conversation_id=chat_resp.conversation_id,
        telegram_message_id=payload.telegram_message_id,
    )

    return TelegramMessageResponse(
        duplicate=False,
        conversation_id=chat_resp.conversation_id,
        message_id=chat_resp.message_id,
        response=chat_resp.response,
        intent=chat_resp.intent,
        model=chat_resp.model,
        sources=[s.model_dump() for s in chat_resp.sources],
        linked=ctx is not None,
        reset_occurred=reset_occurred,
    )
