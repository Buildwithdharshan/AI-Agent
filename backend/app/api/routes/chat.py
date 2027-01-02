from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Header, Query, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, get_db, get_optional_tenant_context
from app.core.config import get_settings
from app.core.exceptions import AppError, NotFoundError, ValidationAppError
from app.models.conversation import Conversation, Message
from app.models.document import Document
from app.models.tenant import Organization, User
from app.orchestrator.orchestrator import orchestrator
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationCreate,
    ConversationDetailOut,
    ConversationOut,
    ConversationUpdate,
    MessageOut,
    SourceReference,
    ToolExecutionSummary,
)
from pydantic import BaseModel, Field
from app.services import chat_history_service
from app.services.auth_service import ForbiddenError, document_assignment_service
from app.services.llm_providers import groq_llm_service, llm_provider_registry

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Chat & Conversations"])

_ALLOWED_AUDIO_EXTENSIONS = {
    ".webm": "audio/webm",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".mp4": "audio/mp4",
    ".mpeg": "audio/mpeg",
    ".mpga": "audio/mpeg",
}
_ALLOWED_AUDIO_MIME_TYPES = {
    "audio/webm",
    "video/webm",
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/mpeg",
    "audio/mp3",
    "audio/mp4",
    "audio/x-m4a",
    "audio/m4a",
    "audio/ogg",
    "audio/opus",
    "audio/flac",
    "audio/x-flac",
    "application/octet-stream",
}


class ConversationMessageCreate(BaseModel):
    message: str = Field(..., min_length=1, max_length=8000)
    use_rag: bool = True
    document_ids: list[str] | None = None
    selected_document_id: str | None = None
    selected_version_id: str | None = None
    confirm_action: bool = False
    provider: str | None = Field(default=None, max_length=32)
    model: str | None = Field(default=None, max_length=120)


def _derive_title(text: str) -> str:
    clean = " ".join(text.strip().split())
    if len(clean) <= 60:
        return clean or "New Chat"
    return clean[:57].rstrip() + "..."


def _assert_conversation_access(conv: Conversation, ctx: TenantContext | None) -> None:
    """Strictly enforce private chat history: users see ONLY their own conversations (no admin override)."""
    if ctx is None:
        return
    if conv.organization_id != ctx.organization_id or conv.user_id != ctx.user_id:
        raise NotFoundError(f"Conversation '{conv.id}' not found.", code="conversation_not_found")


def _validate_doc_ids_for_tenant(
    db: Session,
    doc_ids: list[str] | None,
    ctx: TenantContext | None,
) -> list[str] | None:
    """Reject cross-tenant document IDs and prevent members from overriding their assignment."""
    if ctx is None or not doc_ids:
        return doc_ids
    if not ctx.is_admin:
        assigned_ids = document_assignment_service.get_assigned_document_ids(db, ctx.organization_id, ctx.user_id)
        if not assigned_ids:
            raise ForbiddenError(
                "No document is assigned to you in this organization.",
                code="no_assigned_document",
            )
        if any(str(d) not in assigned_ids for d in doc_ids):
            raise ForbiddenError(
                "I don't have access to that document. Please contact your organization administrator.",
                code="document_access_denied",
            )
        return [str(d) for d in doc_ids]

    for d_id in doc_ids:
        doc = db.get(Document, d_id)
        if doc is None or doc.organization_id != ctx.organization_id:
            raise NotFoundError(f"Document '{d_id}' not found.", code="document_not_found")
    return doc_ids


def _get_or_create_conversation(
    db: Session,
    conversation_id: str | None,
    first_message: str,
    chat_type: str = "general",
    document_ids: list[str] | None = None,
    selected_document_id: str | None = None,
    selected_version_id: str | None = None,
    ctx: TenantContext | None = None,
) -> Conversation:
    if conversation_id:
        conv = db.get(Conversation, conversation_id)
        if conv is not None:
            _assert_conversation_access(conv, ctx)
            if document_ids is not None:
                conv.document_ids_json = document_ids
            if selected_document_id is not None:
                conv.selected_document_id = selected_document_id or None
            if selected_version_id is not None:
                conv.selected_version_id = selected_version_id or None
            return conv
        raise NotFoundError(f"Conversation '{conversation_id}' not found.", code="conversation_not_found")
    conv = Conversation(
        organization_id=ctx.organization_id if ctx else None,
        user_id=ctx.user_id if ctx else None,
        title=_derive_title(first_message),
        chat_type=chat_type,
        document_ids_json=document_ids,
        selected_document_id=selected_document_id,
        selected_version_id=selected_version_id,
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def _load_history(db: Session, conversation_id: str) -> list[dict]:
    limit = get_settings().router_history_limit
    if limit <= 0:
        return []
    rows = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
        ).all()
    )
    rows.reverse()
    return [
        {
            "role": m.role,
            "content": m.content,
            "intent": m.intent,
            "sources_json": bool(m.sources_json),
        }
        for m in rows
    ]


def _greeting_for_hour(hour: int) -> str:
    if 5 <= hour < 12:
        return "Good morning"
    if 12 <= hour < 17:
        return "Good afternoon"
    if 17 <= hour < 22:
        return "Good evening"
    return "Hello"


@router.get("/chat/models")
async def list_chat_models(
    _ctx: TenantContext | None = Depends(get_optional_tenant_context),
) -> list[dict]:
    """List allowlisted LLM models with live API availability status (never exposes secrets)."""
    return await llm_provider_registry.list_models_with_status()


@router.post("/chat/transcribe")
async def transcribe_voice_input(
    file: UploadFile = File(...),
    _ctx: TenantContext | None = Depends(get_optional_tenant_context),
) -> dict:
    """Transcribe spoken audio with automatic language detection (English, Tamil, Hindi, etc.).

    Processes audio strictly in memory (never written to disk). Requires authentication
    when AUTH_REQUIRED is enabled.
    """
    raw_name = Path(file.filename or "recording.webm").name
    ext = Path(raw_name).suffix.lower()
    if ext not in _ALLOWED_AUDIO_EXTENSIONS:
        raise AppError(
            "Unsupported audio format. Please record or upload a WebM, WAV, MP3, M4A, OGG, or FLAC clip.",
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code="unsupported_audio_type",
        )

    normalized_mime = (file.content_type or "").split(";", 1)[0].strip().lower()
    if normalized_mime and normalized_mime not in _ALLOWED_AUDIO_MIME_TYPES:
        raise AppError(
            "Unsupported audio content type.",
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code="unsupported_audio_mime",
        )

    max_bytes = get_settings().groq_transcription_max_bytes
    audio_bytes = await file.read(max_bytes + 1)
    if not audio_bytes:
        raise AppError(
            "No audio was captured. Please speak clearly and try again.",
            status_code=status.HTTP_400_BAD_REQUEST,
            code="empty_audio",
        )
    if len(audio_bytes) > max_bytes:
        raise AppError(
            f"Audio clip exceeds the maximum allowed size ({max_bytes // (1024 * 1024)} MB).",
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            code="audio_too_large",
        )

    safe_filename = f"recording{ext}"
    upload_mime = (
        _ALLOWED_AUDIO_EXTENSIONS[ext]
        if not normalized_mime or normalized_mime in ("application/octet-stream", "video/webm")
        else normalized_mime
    )
    return await groq_llm_service.transcribe_audio(
        audio_bytes,
        filename=safe_filename,
        content_type=upload_mime,
    )


@router.get("/chat/greeting")
def get_personalized_greeting(
    local_hour: int | None = Query(default=None, ge=0, le=23),
    authorization: str | None = Header(default=None),
    x_organization_id: str | None = Header(default=None, alias="X-Organization-Id"),
    db: Session = Depends(get_db),
) -> dict:
    """Lightweight DB-backed personalized greeting (zero LLM call).

    Uses ONLY verified authenticated user & organization records — never personal memory.
    Unauthenticated calls return a generic greeting with no personal information.
    """
    ctx: TenantContext | None = None
    if authorization and authorization.lower().startswith("bearer "):
        try:
            from app.services.auth_service import authentication_service, tenant_isolation_service

            token = authorization.split(" ", 1)[1].strip()
            if token:
                auth_user, auth_sess = authentication_service.resolve_session(db, token)
                ctx = tenant_isolation_service.resolve_tenant_context(
                    db,
                    user=auth_user,
                    session=auth_sess,
                    requested_org_id=x_organization_id,
                )
        except Exception:
            ctx = None

    if local_hour is not None:
        hour = local_hour
    else:
        try:
            tz = ZoneInfo(get_settings().default_timezone)
            hour = datetime.now(tz).hour
        except Exception:
            hour = datetime.now(timezone.utc).hour

    salutation = _greeting_for_hour(hour)
    if ctx is None:
        return {
            "greeting": f"{salutation}! Welcome to Nexora AI. How can I help you today?",
            "user_display_name": None,
            "organization_display_name": None,
            "returning_user": False,
        }

    user = db.get(User, ctx.user_id)
    org = db.get(Organization, ctx.organization_id)
    user_name = None
    if user is not None:
        candidate = (user.display_name or user.first_name or user.full_name or "").strip()
        user_name = candidate or None
    org_name = None
    if org is not None:
        candidate = (org.display_name or org.name or "").strip()
        org_name = candidate or None

    conv_count = int(
        db.scalar(
            select(func.count(Conversation.id)).where(
                Conversation.organization_id == ctx.organization_id,
                Conversation.user_id == ctx.user_id,
            )
        )
        or 0
    )
    returning = conv_count > 0
    welcome = "Welcome back" if returning else "Welcome"

    if user_name and org_name:
        greeting = f"{salutation}, {user_name}! {welcome} to {org_name}. How can I help you today?"
    elif org_name:
        greeting = f"{salutation}! {welcome} to {org_name}. How can I help you today?"
    elif user_name:
        greeting = f"{salutation}, {user_name}! How can I help you today?"
    else:
        greeting = f"{salutation}! How can I help you today?"

    return {
        "greeting": greeting,
        "user_display_name": user_name,
        "organization_display_name": org_name,
        "returning_user": returning,
    }


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(
    chat_type: str | None = Query(default=None, pattern="^(general|rag)$"),
    q: str | None = Query(default=None, max_length=200),
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> list[ConversationOut]:
    if ctx is None:
        return chat_history_service.list_conversations_with_meta(db, chat_type=chat_type, search=q)

    # Strict personal privacy: ALWAYS scope conversations to the authenticated user & active org (no admin override).
    stmt = select(Conversation).where(
        Conversation.organization_id == ctx.organization_id,
        Conversation.user_id == ctx.user_id,
    )
    if chat_type:
        stmt = stmt.where(Conversation.chat_type == chat_type)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        # Search only within this authenticated user's own conversations and messages in the active org
        own_msg_match = (
            select(Message.conversation_id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Conversation.organization_id == ctx.organization_id,
                Conversation.user_id == ctx.user_id,
                Message.content.ilike(pattern),
            )
        )
        stmt = stmt.where(or_(Conversation.title.ilike(pattern), Conversation.id.in_(own_msg_match)))
    stmt = stmt.order_by(Conversation.updated_at.desc())
    convs = list(db.scalars(stmt).all())
    out: list[ConversationOut] = []
    for c in convs:
        cnt = int(db.scalar(select(func.count(Message.id)).where(Message.conversation_id == c.id)) or 0)
        out.append(
            ConversationOut(
                id=c.id,
                title=c.title,
                chat_type=c.chat_type,
                document_ids_json=c.document_ids_json,
                selected_document_id=c.selected_document_id,
                selected_version_id=c.selected_version_id,
                created_at=c.created_at,
                updated_at=c.updated_at,
                message_count=cnt,
            )
        )
    return out


@router.post("/conversations", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate | None = None,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> ConversationOut:
    doc_ids = _validate_doc_ids_for_tenant(db, payload.document_ids if payload else None, ctx)
    title = (payload.title.strip() if payload and payload.title else None) or (
        "New Document Chat" if payload and payload.chat_type == "rag" else "New Chat"
    )
    conv = Conversation(
        organization_id=ctx.organization_id if ctx else None,
        user_id=ctx.user_id if ctx else None,
        title=title,
        chat_type=payload.chat_type if payload else "general",
        document_ids_json=doc_ids,
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return ConversationOut(
        id=conv.id,
        title=conv.title,
        chat_type=conv.chat_type,
        document_ids_json=conv.document_ids_json,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        message_count=0,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailOut)
def get_conversation(
    conversation_id: str,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> ConversationDetailOut:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.", code="conversation_not_found")
    _assert_conversation_access(conv, ctx)
    return chat_history_service.get_conversation_detail(db, conversation_id)


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)
def update_conversation(
    conversation_id: str,
    payload: ConversationUpdate,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> ConversationOut:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.", code="conversation_not_found")
    _assert_conversation_access(conv, ctx)
    safe_docs = _validate_doc_ids_for_tenant(db, payload.document_ids, ctx)
    safe_selected_doc_id = payload.selected_document_id
    if payload.selected_document_id:
        _validate_doc_ids_for_tenant(db, [payload.selected_document_id], ctx)
        safe_selected_doc_id = payload.selected_document_id
    return chat_history_service.rename_conversation(
        db,
        conversation_id=conversation_id,
        new_title=payload.title,
        document_ids=safe_docs,
        selected_document_id=safe_selected_doc_id,
        selected_version_id=payload.selected_version_id,
    )


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
def get_conversation_messages(
    conversation_id: str,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> list[MessageOut]:
    """Read messages strictly after verifying parent conversation ownership (no admin override)."""
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.", code="conversation_not_found")
    _assert_conversation_access(conv, ctx)
    rows = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conv.id)
            .order_by(Message.created_at.asc())
        ).all()
    )
    return [MessageOut.model_validate(m) for m in rows]


@router.post("/conversations/{conversation_id}/messages", response_model=ChatResponse)
async def send_message_in_conversation(
    conversation_id: str,
    payload: ConversationMessageCreate,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> ChatResponse:
    """Continue an existing conversation strictly verified to belong to the caller."""
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.", code="conversation_not_found")
    _assert_conversation_access(conv, ctx)
    chat_payload = ChatRequest(
        message=payload.message,
        conversation_id=conv.id,
        chat_type=conv.chat_type if conv.chat_type in ("general", "rag") else "general",
        use_rag=payload.use_rag,
        document_ids=payload.document_ids,
        selected_document_id=payload.selected_document_id,
        selected_version_id=payload.selected_version_id,
        confirm_action=payload.confirm_action,
        provider=payload.provider,
        model=payload.model,
    )
    return await chat_once(chat_payload, ctx=ctx, db=db)


@router.post("/conversations/{conversation_id}/regenerate", response_model=ChatResponse)
async def regenerate_conversation_response(
    conversation_id: str,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> ChatResponse:
    """Regenerate the latest assistant response strictly for the conversation owner."""
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.", code="conversation_not_found")
    _assert_conversation_access(conv, ctx)
    last_user = db.scalar(
        select(Message)
        .where(Message.conversation_id == conv.id, Message.role == "user")
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    if last_user is None:
        raise ValidationAppError("No user message found to regenerate.", code="no_user_message")
    chat_payload = ChatRequest(
        message=last_user.content,
        conversation_id=conv.id,
        chat_type=conv.chat_type if conv.chat_type in ("general", "rag") else "general",
        use_rag=True,
        document_ids=conv.document_ids_json,
        selected_document_id=conv.selected_document_id,
        selected_version_id=conv.selected_version_id,
    )
    return await chat_once(chat_payload, ctx=ctx, db=db)


@router.get("/conversations/{conversation_id}/export")
def export_conversation(
    conversation_id: str,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> dict:
    """Export a conversation strictly for its owner (never accessible by other users or admins)."""
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.", code="conversation_not_found")
    _assert_conversation_access(conv, ctx)
    detail = chat_history_service.get_conversation_detail(db, conv.id)
    return {
        "id": detail.id,
        "title": detail.title,
        "chat_type": detail.chat_type,
        "created_at": detail.created_at.isoformat() if detail.created_at else None,
        "updated_at": detail.updated_at.isoformat() if detail.updated_at else None,
        "message_count": detail.message_count,
        "messages": [m.model_dump(mode="json") for m in detail.messages],
    }


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: str,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> Response:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.", code="conversation_not_found")
    _assert_conversation_access(conv, ctx)
    db.delete(conv)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/chat", response_model=ChatResponse)
async def chat_once(
    payload: ChatRequest,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> ChatResponse:
    raw_active_docs = payload.document_ids or ([payload.selected_document_id] if payload.selected_document_id else None)
    active_docs = _validate_doc_ids_for_tenant(db, raw_active_docs, ctx)
    conv = _get_or_create_conversation(
        db,
        payload.conversation_id,
        payload.message,
        chat_type=payload.chat_type,
        document_ids=active_docs,
        selected_document_id=active_docs[0] if active_docs else None,
        selected_version_id=payload.selected_version_id,
        ctx=ctx,
    )
    if payload.chat_type == "general" and not active_docs and payload.selected_document_id is None and payload.document_ids is None:
        conv.selected_document_id = None
        conv.selected_version_id = None
        conv.document_ids_json = None
        conv.chat_type = "general"

    if conv.title in ("New Chat", "New Document Chat"):
        conv.title = _derive_title(payload.message)
    history = _load_history(db, conv.id)

    user_msg = Message(conversation_id=conv.id, role="user", content=payload.message.strip())
    db.add(user_msg)
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()

    # Independent per-message routing: NEVER inherit sticky RAG mode from previous conversation turns!
    explicit_req_docs = bool(payload.document_ids or payload.selected_document_id)
    resolved_doc_ids = active_docs
    # Re-validate member's assigned documents scope at runtime (supports multiple assigned docs)
    if ctx is not None and not ctx.is_admin:
        assigned_ids = document_assignment_service.get_assigned_document_ids(db, ctx.organization_id, ctx.user_id)
        resolved_doc_ids = [d for d in (active_docs or []) if d in assigned_ids] if active_docs else assigned_ids
        resolved_ver_id = None
        is_strict_rag = bool(payload.chat_type == "rag")
    else:
        resolved_ver_id = payload.selected_version_id if payload.selected_version_id is not None else None
        is_strict_rag = bool(explicit_req_docs)

    logger.info(
        "chat_request conversation_id=%s endpoint=/api/chat requested_provider=%s requested_model=%s has_selected_docs=%s",
        conv.id,
        payload.provider or "default",
        payload.model or "default",
        bool(resolved_doc_ids),
    )

    result = await orchestrator.run_sync(
        db=db,
        user_query=payload.message.strip(),
        history=history,
        conversation_id=conv.id,
        use_rag=payload.use_rag or is_strict_rag,
        document_ids=resolved_doc_ids,
        selected_version_id=resolved_ver_id,
        confirm_action=payload.confirm_action,
        force_rag=is_strict_rag,
        tenant_ctx=ctx,
        god_mode=bool(payload.god_mode),
        provider=payload.provider,
        model=payload.model,
    )

    sources_models = [
        s if isinstance(s, SourceReference) else SourceReference.model_validate(s)
        for s in result["sources"]
    ]
    tools_models = [
        t if isinstance(t, ToolExecutionSummary) else ToolExecutionSummary.model_validate(t)
        for t in result["tools"]
    ]

    assistant_msg = Message(
        conversation_id=conv.id,
        role="assistant",
        content=result["content"],
        intent=result["intent"],
        model=result["model"],
        sources_json=[s.model_dump() for s in sources_models],
        tools_json=[t.model_dump() for t in tools_models],
        metadata_json=result["metadata"],
    )
    db.add(assistant_msg)
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(assistant_msg)

    return ChatResponse(
        conversation_id=conv.id,
        message_id=assistant_msg.id,
        intent=result["intent"],
        response=result["content"],
        model=result["model"],
        sources=sources_models,
        tool_results=tools_models,
        metadata=result["metadata"],
        created_at=assistant_msg.created_at,
    )


@router.post("/chat/stream")
async def chat_stream(
    payload: ChatRequest,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    raw_active_docs = payload.document_ids or ([payload.selected_document_id] if payload.selected_document_id else None)
    active_docs = _validate_doc_ids_for_tenant(db, raw_active_docs, ctx)
    conv = _get_or_create_conversation(
        db,
        payload.conversation_id,
        payload.message,
        chat_type=payload.chat_type,
        document_ids=active_docs,
        selected_document_id=active_docs[0] if active_docs else None,
        selected_version_id=payload.selected_version_id,
        ctx=ctx,
    )
    if payload.chat_type == "general" and not active_docs and payload.selected_document_id is None and payload.document_ids is None:
        conv.selected_document_id = None
        conv.selected_version_id = None
        conv.document_ids_json = None
        conv.chat_type = "general"

    if conv.title in ("New Chat", "New Document Chat"):
        conv.title = _derive_title(payload.message)
    history = _load_history(db, conv.id)

    user_msg = Message(conversation_id=conv.id, role="user", content=payload.message.strip())
    db.add(user_msg)
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()

    # Independent per-message routing: NEVER inherit sticky RAG mode from previous conversation turns!
    explicit_req_docs = bool(payload.document_ids or payload.selected_document_id)
    active_doc_ids = active_docs
    if ctx is not None and not ctx.is_admin:
        assigned_ids = document_assignment_service.get_assigned_document_ids(db, ctx.organization_id, ctx.user_id)
        active_doc_ids = [d for d in (active_docs or []) if d in assigned_ids] if active_docs else assigned_ids
        active_ver_id = None
        is_strict_rag = bool(payload.chat_type == "rag")
    else:
        active_ver_id = payload.selected_version_id if payload.selected_version_id is not None else None
        is_strict_rag = bool(explicit_req_docs)

    logger.info(
        "chat_request conversation_id=%s endpoint=/api/chat/stream requested_provider=%s requested_model=%s has_selected_docs=%s",
        conv.id,
        payload.provider or "default",
        payload.model or "default",
        bool(active_doc_ids),
    )

    async def event_generator() -> AsyncIterator[str]:
        collected_tokens: list[str] = []
        final_event_data: dict | None = None
        try:
            async for event in orchestrator.run_stream(
                db=db,
                user_query=payload.message.strip(),
                history=history,
                conversation_id=conv.id,
                use_rag=payload.use_rag or is_strict_rag,
                document_ids=active_doc_ids,
                selected_version_id=active_ver_id,
                confirm_action=payload.confirm_action,
                force_rag=is_strict_rag,
                tenant_ctx=ctx,
                god_mode=bool(payload.god_mode),
                provider=payload.provider,
                model=payload.model,
            ):
                if event["type"] == "token":
                    collected_tokens.append(event["data"].get("token", ""))
                elif event["type"] == "done":
                    final_event_data = event["data"]
                yield f"data: {json.dumps(event, default=str)}\n\n"
        except Exception as exc:
            logger.exception("Streaming error in /api/chat/stream")
            err_evt = {"type": "error", "data": {"code": "stream_error", "message": str(exc)}}
            yield f"data: {json.dumps(err_evt)}\n\n"
        finally:
            content = (
                final_event_data.get("content", "")
                if final_event_data
                else "".join(collected_tokens).strip()
            )
            if content:
                try:
                    assistant_msg = Message(
                        conversation_id=conv.id,
                        role="assistant",
                        content=content,
                        intent=final_event_data.get("intent") if final_event_data else None,
                        model=final_event_data.get("model") if final_event_data else None,
                        sources_json=final_event_data.get("sources", []) if final_event_data else [],
                        tools_json=final_event_data.get("tools", []) if final_event_data else [],
                        metadata_json=(
                            final_event_data.get("metadata", {})
                            if final_event_data
                            else {"stopped_early": True}
                        ),
                    )
                    db.add(assistant_msg)
                    conv.updated_at = datetime.now(timezone.utc)
                    db.commit()
                except Exception as exc:
                    db.rollback()
                    logger.warning("Failed to save assistant message: %s", exc)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
