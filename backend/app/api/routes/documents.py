from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.exceptions import NotFoundError
from app.models.conversation import Conversation, Message
from app.models.document import Document, DocumentChunk
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationDetailOut,
    ConversationOut,
    ConversationUpdate,
)
from app.schemas.document import (
    DocumentChunkOut,
    DocumentOut,
    DocumentUploadResponse,
    RagQueryRequest,
    RagQueryResponse,
)
from app.services import chat_history_service
from app.services.embedding_service import embedding_service
from app.services.ocr_service import get_ocr_capabilities
from app.services.rag_service import rag_service

router = APIRouter(tags=["Documents & RAG"])


def _derive_title(text: str) -> str:
    clean = " ".join(text.strip().split())
    return (clean[:57].rstrip() + "...") if len(clean) > 60 else (clean or "New Document Chat")


async def _handle_upload(file: UploadFile, db: Session) -> DocumentUploadResponse:
    content = await file.read()
    doc, duplicate = rag_service.ingest_document(db, filename=file.filename or "document", content=content)
    ocr_caps = get_ocr_capabilities()
    if duplicate:
        msg = "This document is already in your library. You can ask questions about it anytime."
    else:
        msg = "Your document is ready! You can now ask questions about it."
    return DocumentUploadResponse(
        document=DocumentOut.model_validate(doc),
        embedding_model=embedding_service.model_name,
        embedding_dimension=embedding_service.dimension,
        duplicate=duplicate,
        ocr_available=ocr_caps["ocr_ready"],
        message=msg,
    )


@router.post("/documents/upload", response_model=DocumentUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> DocumentUploadResponse:
    return await _handle_upload(file, db)


@router.post("/rag/upload", response_model=DocumentUploadResponse, status_code=status.HTTP_201_CREATED)
async def rag_upload_document(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> DocumentUploadResponse:
    return await _handle_upload(file, db)


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db)) -> list[DocumentOut]:
    docs = rag_service.list_documents(db)
    return [DocumentOut.model_validate(d) for d in docs]


@router.get("/documents/{document_id}/chunks", response_model=list[DocumentChunkOut])
def get_document_chunks(document_id: str, db: Session = Depends(get_db)) -> list[DocumentChunkOut]:
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError(f"Document '{document_id}' not found.", code="document_not_found")
    chunks = list(
        db.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.chunk_index.asc())
        ).all()
    )
    return [DocumentChunkOut.model_validate(c) for c in chunks]


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: str, db: Session = Depends(get_db)) -> Response:
    rag_service.delete_document(db, document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/rag/query", response_model=RagQueryResponse)
async def rag_query(payload: RagQueryRequest, db: Session = Depends(get_db)) -> RagQueryResponse:
    result = await rag_service.answer_question(
        db=db,
        question=payload.question,
        document_ids=payload.document_ids,
        top_k=payload.top_k,
        similarity_threshold=payload.similarity_threshold,
    )
    return RagQueryResponse(**result)


# ---- Dedicated RAG Conversation History Endpoints ----

@router.post("/rag/chat", response_model=ChatResponse)
async def rag_chat(payload: ChatRequest, db: Session = Depends(get_db)) -> ChatResponse:
    """Dedicated RAG chat persisting conversations with chat_type='rag' and document references."""
    if payload.conversation_id:
        conv = db.get(Conversation, payload.conversation_id)
        if conv is None:
            raise NotFoundError(f"RAG conversation '{payload.conversation_id}' not found.", code="conversation_not_found")
        if payload.document_ids is not None:
            conv.document_ids_json = payload.document_ids
    else:
        conv = Conversation(
            title=_derive_title(payload.message),
            chat_type="rag",
            document_ids_json=payload.document_ids,
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)

    recent_rows = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conv.id)
            .order_by(Message.created_at.desc())
            .limit(8)
        ).all()
    )
    recent_rows.reverse()
    history = [{"role": m.role, "content": m.content} for m in recent_rows]

    user_msg = Message(conversation_id=conv.id, role="user", content=payload.message.strip())
    db.add(user_msg)
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()

    rag_result = await rag_service.answer_question(
        db=db,
        question=payload.message.strip(),
        document_ids=payload.document_ids or conv.document_ids_json,
        history=history,
    )
    sources = rag_result["sources"]
    assistant_msg = Message(
        conversation_id=conv.id,
        role="assistant",
        content=rag_result["answer"],
        intent="rag",
        model=rag_result["model"],
        sources_json=[s.model_dump() for s in sources],
        tools_json=[],
        metadata_json={
            "found_relevant_context": rag_result["found_relevant_context"],
            "retrieval_backend": rag_result["retrieval_backend"],
            "document_ids": payload.document_ids or conv.document_ids_json,
        },
    )
    db.add(assistant_msg)
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(assistant_msg)

    return ChatResponse(
        conversation_id=conv.id,
        message_id=assistant_msg.id,
        intent="rag",
        response=rag_result["answer"],
        model=rag_result["model"],
        sources=sources,
        tool_results=[],
        metadata=assistant_msg.metadata_json or {},
        created_at=assistant_msg.created_at,
    )


@router.get("/rag/conversations", response_model=list[ConversationOut])
def list_rag_conversations(
    q: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
) -> list[ConversationOut]:
    return chat_history_service.list_conversations_with_meta(db, chat_type="rag", search=q)


@router.get("/rag/conversations/{conversation_id}", response_model=ConversationDetailOut)
def get_rag_conversation(conversation_id: str, db: Session = Depends(get_db)) -> ConversationDetailOut:
    return chat_history_service.get_conversation_detail(db, conversation_id)


@router.patch("/rag/conversations/{conversation_id}", response_model=ConversationOut)
def rename_rag_conversation(
    conversation_id: str,
    payload: ConversationUpdate,
    db: Session = Depends(get_db),
) -> ConversationOut:
    return chat_history_service.rename_conversation(
        db,
        conversation_id=conversation_id,
        new_title=payload.title,
        document_ids=payload.document_ids,
    )


@router.delete("/rag/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rag_conversation(conversation_id: str, db: Session = Depends(get_db)) -> Response:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"RAG conversation '{conversation_id}' not found.", code="conversation_not_found")
    db.delete(conv)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
