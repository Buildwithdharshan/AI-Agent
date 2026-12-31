"""Chat & RAG conversation history management service (search, rename, previews, separate types)."""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.conversation import Conversation, Message
from app.schemas.chat import ConversationDetailOut, ConversationOut, MessageOut


def list_conversations_with_meta(
    db: Session,
    chat_type: str | None = None,
    search: str | None = None,
) -> list[ConversationOut]:
    """List conversations ordered by most recently updated with message count and preview."""
    stmt = select(Conversation).order_by(Conversation.updated_at.desc())
    if chat_type in ("general", "rag"):
        stmt = stmt.where(Conversation.chat_type == chat_type)
    if search and search.strip():
        q = f"%{search.strip()}%"
        msg_match = select(Message.conversation_id).where(Message.content.ilike(q))
        stmt = stmt.where(or_(Conversation.title.ilike(q), Conversation.id.in_(msg_match)))

    convs = list(db.scalars(stmt).all())
    if not convs:
        return []

    conv_ids = [c.id for c in convs]
    counts_rows = db.execute(
        select(Message.conversation_id, func.count(Message.id))
        .where(Message.conversation_id.in_(conv_ids))
        .group_by(Message.conversation_id)
    ).all()
    counts = {cid: int(cnt) for cid, cnt in counts_rows}

    # Fetch last message preview per conversation
    previews: dict[str, str] = {}
    for cid in conv_ids:
        last_content = db.scalar(
            select(Message.content)
            .where(Message.conversation_id == cid)
            .order_by(Message.created_at.desc())
            .limit(1)
        )
        if last_content:
            one_line = " ".join(last_content.strip().split())
            previews[cid] = (one_line[:110] + "...") if len(one_line) > 110 else one_line

    return [
        ConversationOut(
            id=c.id,
            title=c.title,
            chat_type=c.chat_type or "general",
            document_ids_json=c.document_ids_json,
            selected_document_id=c.selected_document_id,
            selected_version_id=c.selected_version_id,
            created_at=c.created_at,
            updated_at=c.updated_at,
            message_count=counts.get(c.id, 0),
            last_message_preview=previews.get(c.id),
        )
        for c in convs
    ]


def get_conversation_detail(db: Session, conversation_id: str) -> ConversationDetailOut:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.", code="conversation_not_found")
    messages = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc())
        ).all()
    )
    last_preview = None
    if messages:
        one_line = " ".join(messages[-1].content.strip().split())
        last_preview = (one_line[:110] + "...") if len(one_line) > 110 else one_line

    return ConversationDetailOut(
        id=conv.id,
        title=conv.title,
        chat_type=conv.chat_type or "general",
        document_ids_json=conv.document_ids_json,
        selected_document_id=conv.selected_document_id,
        selected_version_id=conv.selected_version_id,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        message_count=len(messages),
        last_message_preview=last_preview,
        messages=[MessageOut.model_validate(m) for m in messages],
    )


def rename_conversation(
    db: Session,
    conversation_id: str,
    new_title: str | None = None,
    document_ids: list[str] | None = None,
    selected_document_id: str | None = None,
    selected_version_id: str | None = None,
) -> ConversationOut:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.", code="conversation_not_found")
    if new_title is not None:
        conv.title = new_title.strip()[:200]
    if document_ids is not None:
        conv.document_ids_json = document_ids
    if selected_document_id is not None:
        conv.selected_document_id = selected_document_id or None
    if selected_version_id is not None:
        conv.selected_version_id = selected_version_id or None
    db.add(conv)
    db.commit()
    db.refresh(conv)
    msg_count = int(
        db.scalar(select(func.count(Message.id)).where(Message.conversation_id == conv.id)) or 0
    )
    return ConversationOut(
        id=conv.id,
        title=conv.title,
        chat_type=conv.chat_type or "general",
        document_ids_json=conv.document_ids_json,
        selected_document_id=conv.selected_document_id,
        selected_version_id=conv.selected_version_id,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        message_count=msg_count,
    )


def rename_previous_conversation(db: Session, new_title: str, chat_type: str | None = None) -> ConversationOut:
    stmt = select(Conversation).order_by(Conversation.updated_at.desc()).limit(1)
    if chat_type in ("general", "rag"):
        stmt = stmt.where(Conversation.chat_type == chat_type)
    conv = db.scalar(stmt)
    if conv is None:
        raise NotFoundError("No previous conversation found to rename.", code="conversation_not_found")
    return rename_conversation(db, conv.id, new_title)
