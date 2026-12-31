from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.exceptions import NotFoundError
from app.models.conversation import Conversation, Message
from app.orchestrator.orchestrator import orchestrator
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationCreate,
    ConversationDetailOut,
    ConversationOut,
    ConversationUpdate,
    SourceReference,
    ToolExecutionSummary,
)
from app.services import chat_history_service

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Chat & Conversations"])


def _derive_title(text: str) -> str:
    clean = " ".join(text.strip().split())
    if len(clean) <= 60:
        return clean or "New Chat"
    return clean[:57].rstrip() + "..."


def _get_or_create_conversation(
    db: Session,
    conversation_id: str | None,
    first_message: str,
    chat_type: str = "general",
    document_ids: list[str] | None = None,
    selected_document_id: str | None = None,
    selected_version_id: str | None = None,
) -> Conversation:
    if conversation_id:
        conv = db.get(Conversation, conversation_id)
        if conv is not None:
            if document_ids is not None:
                conv.document_ids_json = document_ids
            if selected_document_id is not None:
                conv.selected_document_id = selected_document_id or None
            if selected_version_id is not None:
                conv.selected_version_id = selected_version_id or None
            return conv
        raise NotFoundError(f"Conversation '{conversation_id}' not found.", code="conversation_not_found")
    conv = Conversation(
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


def _load_history(db: Session, conversation_id: str) -> list[dict[str, str]]:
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
    return [{"role": m.role, "content": m.content} for m in rows]


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(
    chat_type: str | None = Query(default=None, pattern="^(general|rag)$"),
    q: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
) -> list[ConversationOut]:
    return chat_history_service.list_conversations_with_meta(db, chat_type=chat_type, search=q)


@router.post("/conversations", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate | None = None,
    db: Session = Depends(get_db),
) -> ConversationOut:
    title = (payload.title.strip() if payload and payload.title else None) or ("New Document Chat" if payload and payload.chat_type == "rag" else "New Chat")
    conv = Conversation(
        title=title,
        chat_type=payload.chat_type if payload else "general",
        document_ids_json=payload.document_ids if payload else None,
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
def get_conversation(conversation_id: str, db: Session = Depends(get_db)) -> ConversationDetailOut:
    return chat_history_service.get_conversation_detail(db, conversation_id)


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)
def update_conversation(
    conversation_id: str,
    payload: ConversationUpdate,
    db: Session = Depends(get_db),
) -> ConversationOut:
    return chat_history_service.rename_conversation(
        db,
        conversation_id=conversation_id,
        new_title=payload.title,
        document_ids=payload.document_ids,
        selected_document_id=payload.selected_document_id,
        selected_version_id=payload.selected_version_id,
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: str, db: Session = Depends(get_db)) -> Response:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.", code="conversation_not_found")
    db.delete(conv)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/chat", response_model=ChatResponse)
async def chat_once(payload: ChatRequest, db: Session = Depends(get_db)) -> ChatResponse:
    active_docs = payload.document_ids or ([payload.selected_document_id] if payload.selected_document_id else None)
    conv = _get_or_create_conversation(
        db,
        payload.conversation_id,
        payload.message,
        chat_type=payload.chat_type,
        document_ids=active_docs,
        selected_document_id=payload.selected_document_id,
        selected_version_id=payload.selected_version_id,
    )
    # If caller explicitly deselected the document in general mode, clear stale DB selection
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

    resolved_doc_ids = active_docs or conv.document_ids_json or ([conv.selected_document_id] if conv.selected_document_id else None)
    resolved_ver_id = payload.selected_version_id if payload.selected_version_id is not None else conv.selected_version_id
    # Mandatory strict RAG whenever a document is explicitly selected or chat_type == "rag"
    is_strict_rag = bool(payload.chat_type == "rag" or conv.chat_type == "rag" or resolved_doc_ids)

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
async def chat_stream(payload: ChatRequest, db: Session = Depends(get_db)) -> StreamingResponse:
    active_docs = payload.document_ids or ([payload.selected_document_id] if payload.selected_document_id else None)
    conv = _get_or_create_conversation(
        db,
        payload.conversation_id,
        payload.message,
        chat_type=payload.chat_type,
        document_ids=active_docs,
        selected_document_id=payload.selected_document_id,
        selected_version_id=payload.selected_version_id,
    )
    # If caller explicitly deselected the document in general mode, clear stale DB selection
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

    active_doc_ids = active_docs or conv.document_ids_json or ([conv.selected_document_id] if conv.selected_document_id else None)
    active_ver_id = payload.selected_version_id if payload.selected_version_id is not None else conv.selected_version_id
    # Mandatory strict RAG whenever a document is explicitly selected or chat_type == "rag"
    is_strict_rag = bool(payload.chat_type == "rag" or conv.chat_type == "rag" or active_doc_ids)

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
