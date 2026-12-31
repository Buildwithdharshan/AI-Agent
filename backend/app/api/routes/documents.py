from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.exceptions import NotFoundError, ValidationAppError
from app.models.conversation import Conversation, Message
from app.models.document import (
    Document,
    DocumentChunk,
    DocumentProcessingJob,
    DocumentVersion,
)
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
    DocumentVersionOut,
    RagQueryRequest,
    RagQueryResponse,
)
from app.services import chat_history_service
from app.services.embedding_service import embedding_service
from app.services.ingestion_service import (
    create_upload_job,
    job_broker,
    launch_ingestion_job_background,
    serialize_job,
)
from app.services.ocr_service import get_ocr_capabilities
from app.services.rag_service import rag_service
from app.services.version_service import compare_document_versions

router = APIRouter(tags=["Documents & RAG"])


class JobDecisionRequest(BaseModel):
    action: Literal["new_version", "new_document", "cancel"]
    target_document_id: str | None = None


class JobRetryRequest(BaseModel):
    use_ocr: bool = False


def _derive_title(text: str) -> str:
    clean = " ".join(text.strip().split())
    return (clean[:57].rstrip() + "...") if len(clean) > 60 else (clean or "New Document Chat")


async def _handle_upload(file: UploadFile, db: Session) -> DocumentUploadResponse:
    content = await file.read()
    doc, duplicate = rag_service.ingest_document(db, filename=file.filename or "document", content=content)
    ocr_caps = get_ocr_capabilities()
    if duplicate:
        msg = "This document has already been uploaded. No duplicate was created."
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


# ---- Async Upload with Live SSE Processing Progress ----

@router.post("/documents/upload/async", status_code=status.HTTP_202_ACCEPTED)
async def upload_document_async(
    file: UploadFile = File(...),
    mode: str = Form(default="auto"),
    target_document_id: str | None = Form(default=None),
    use_ocr: bool = Form(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Accept a document upload immediately and stream live backend processing stages via SSE."""
    content = await file.read()
    if mode not in ("auto", "new_version", "new_document"):
        raise ValidationAppError("Invalid upload mode.", code="invalid_upload_mode")

    job = create_upload_job(
        db,
        filename=file.filename or "document",
        content=content,
        upload_mode=mode,
        target_document_id=target_document_id,
        use_ocr=use_ocr,
    )
    launch_ingestion_job_background(job.id)
    return {"job": serialize_job(job)}


@router.get("/documents/jobs")
def list_processing_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    jobs = list(
        db.scalars(
            select(DocumentProcessingJob)
            .order_by(DocumentProcessingJob.created_at.desc())
            .limit(limit)
        ).all()
    )
    return [serialize_job(j) for j in jobs]


@router.get("/documents/jobs/{job_id}")
def get_processing_job(job_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    job = db.get(DocumentProcessingJob, job_id)
    if job is None:
        raise NotFoundError(f"Processing job '{job_id}' not found.", code="job_not_found")
    return serialize_job(job)


@router.get("/documents/jobs/{job_id}/stream")
async def stream_processing_job(job_id: str, db: Session = Depends(get_db)) -> StreamingResponse:
    """Real-time Server-Sent Events stream reflecting actual backend ingestion stages."""
    job = db.get(DocumentProcessingJob, job_id)
    if job is None:
        raise NotFoundError(f"Processing job '{job_id}' not found.", code="job_not_found")

    initial = serialize_job(job)

    async def event_gen() -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        q = job_broker.subscribe(job_id, loop)
        try:
            # Always send current snapshot immediately
            yield f"data: {json.dumps(initial, default=str)}\n\n"
            if initial["status"] in ("completed", "failed", "awaiting_decision", "cancelled"):
                return
            while True:
                try:
                    payload = await asyncio.wait_for(q.get(), timeout=25.0)
                except asyncio.TimeoutError:
                    # Keep-alive heartbeat
                    yield ": keep-alive\n\n"
                    continue
                yield f"data: {json.dumps(payload, default=str)}\n\n"
                if payload.get("status") in ("completed", "failed", "awaiting_decision", "cancelled"):
                    break
        finally:
            job_broker.unsubscribe(job_id, q)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/documents/jobs/{job_id}/decide")
def decide_duplicate_job(
    job_id: str,
    payload: JobDecisionRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Resolve a modified-document or near-duplicate upload decision."""
    job = db.get(DocumentProcessingJob, job_id)
    if job is None:
        raise NotFoundError(f"Processing job '{job_id}' not found.", code="job_not_found")

    if payload.action == "cancel":
        if job.staged_file_path:
            Path(job.staged_file_path).unlink(missing_ok=True)
        job.status = "cancelled"
        job.stage = "cancelled"
        job.message = "Upload cancelled by user."
        db.add(job)
        db.commit()
        db.refresh(job)
        data = serialize_job(job)
        job_broker.publish(job.id, data)
        return {"job": data}

    if not job.staged_file_path or not Path(job.staged_file_path).exists():
        raise ValidationAppError("Staged upload file is no longer available. Please upload again.", code="missing_staged_file")

    target_doc_id = payload.target_document_id or (job.result_json or {}).get("matched_document_id")
    if payload.action == "new_version" and not target_doc_id:
        raise ValidationAppError("target_document_id is required to create a new version.", code="missing_target_document")

    job.upload_mode = payload.action
    job.target_document_id = target_doc_id if payload.action == "new_version" else None
    job.status = "processing"
    job.stage = "chunking"
    job.progress_percent = 60
    job.message = "Creating new version..." if payload.action == "new_version" else "Saving as separate document..."
    job.result_json = None
    db.add(job)
    db.commit()
    db.refresh(job)

    launch_ingestion_job_background(job.id)
    return {"job": serialize_job(job)}


@router.post("/documents/jobs/{job_id}/cancel")
def cancel_processing_job(job_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Cancel an active upload/processing job and remove its staged copy."""
    job = db.get(DocumentProcessingJob, job_id)
    if job is None:
        raise NotFoundError(f"Processing job '{job_id}' not found.", code="job_not_found")
    if job.status in ("completed", "cancelled"):
        return {"job": serialize_job(job)}
    if job.staged_file_path:
        Path(job.staged_file_path).unlink(missing_ok=True)
    job.status = "cancelled"
    job.stage = "cancelled"
    job.message = "Upload cancelled."
    db.add(job)
    db.commit()
    db.refresh(job)
    data = serialize_job(job)
    job_broker.publish(job.id, data)
    return {"job": data}


@router.get("/documents/search", response_model=list[DocumentOut])
def search_documents(
    q: str = Query(default="", max_length=200),
    file_type: str | None = Query(default=None, max_length=20),
    db: Session = Depends(get_db),
) -> list[DocumentOut]:
    """Search uploaded documents by filename, type, or latest extracted text."""
    docs = rag_service.list_documents(db)
    q_low = q.strip().lower()
    ft_low = (file_type or "").strip().lower().lstrip(".")
    matched = []
    for d in docs:
        if ft_low and ft_low != "all" and d.file_type.lower() != ft_low:
            continue
        if q_low:
            name_hit = q_low in (d.document_name or d.filename).lower()
            text_hit = False
            if not name_hit and d.latest_version_id:
                ver = db.get(DocumentVersion, d.latest_version_id)
                if ver and ver.extracted_text and q_low in ver.extracted_text.lower():
                    text_hit = True
            if not (name_hit or text_hit):
                continue
        matched.append(DocumentOut.model_validate(d))
    return matched


@router.post("/documents/jobs/{job_id}/retry")
def retry_processing_job(
    job_id: str,
    payload: JobRetryRequest | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retry a failed upload job, optionally forcing OCR for poor-quality PDFs."""
    job = db.get(DocumentProcessingJob, job_id)
    if job is None:
        raise NotFoundError(f"Processing job '{job_id}' not found.", code="job_not_found")
    if not job.staged_file_path or not Path(job.staged_file_path).exists():
        raise ValidationAppError("Original upload file is no longer available. Please re-upload.", code="missing_staged_file")

    job.retry_count = (job.retry_count or 0) + 1
    if payload and payload.use_ocr:
        job.use_ocr = True
    job.status = "processing"
    job.stage = "validating"
    job.progress_percent = 15
    job.error_message = None
    job.message = "Retrying document processing..."
    db.add(job)
    db.commit()
    db.refresh(job)

    launch_ingestion_job_background(job.id)
    return {"job": serialize_job(job)}


# ---- Legacy Synchronous Upload Endpoints (Preserved) ----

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


# ---- Document Library & Version Control Endpoints ----

@router.get("/documents", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db)) -> list[DocumentOut]:
    docs = rag_service.list_documents(db)
    return [DocumentOut.model_validate(d) for d in docs]


@router.get("/documents/{document_id}/versions", response_model=list[DocumentVersionOut])
def list_document_versions(document_id: str, db: Session = Depends(get_db)) -> list[DocumentVersionOut]:
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError(f"Document '{document_id}' not found.", code="document_not_found")
    versions = list(
        db.scalars(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version_number.desc())
        ).all()
    )
    return [DocumentVersionOut.model_validate(v) for v in versions]


@router.get("/documents/{document_id}/versions/{version_id}")
def get_document_version_detail(
    document_id: str,
    version_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ver = db.get(DocumentVersion, version_id)
    if ver is None or ver.document_id != document_id:
        raise NotFoundError("Document version not found.", code="version_not_found")
    doc = db.get(Document, document_id)
    out = DocumentVersionOut.model_validate(ver).model_dump(mode="json")
    out["document_name"] = (doc.document_name or doc.filename) if doc else ver.original_filename
    out["extracted_text"] = ver.extracted_text or ""
    out["pages"] = ver.pages_json or []
    return out


@router.get("/documents/{document_id}/versions/{version_id}/preview")
def preview_document_version_page(
    document_id: str,
    version_id: str,
    page: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return clean extracted text for a specific page (or all pages) to highlight cited passages."""
    ver = db.get(DocumentVersion, version_id)
    if ver is None or ver.document_id != document_id:
        raise NotFoundError("Document version not found.", code="version_not_found")
    doc = db.get(Document, document_id)
    pages = ver.pages_json or []
    if not pages and ver.extracted_text:
        # Legacy backfilled version: reconstruct per-page preview from chunks
        chunks = list(
            db.scalars(
                select(DocumentChunk)
                .where(DocumentChunk.version_id == version_id)
                .order_by(DocumentChunk.chunk_index.asc())
            ).all()
        )
        by_page: dict[int, list[str]] = {}
        for ch in chunks:
            pg = ch.page_number or 1
            by_page.setdefault(pg, []).append(ch.content)
        pages = [{"page_number": pg, "text": "\n\n".join(txts), "quality_label": "high"} for pg, txts in sorted(by_page.items())]

    if page is not None:
        matched = [p for p in pages if p.get("page_number") == page]
        selected_pages = matched if matched else pages[:1]
    else:
        selected_pages = pages

    return {
        "document_id": document_id,
        "document_name": (doc.document_name or doc.filename) if doc else ver.original_filename,
        "version_id": ver.id,
        "version_number": ver.version_number,
        "page_count": ver.page_count or len(pages),
        "extraction_quality": ver.extraction_quality,
        "extraction_quality_label": ver.extraction_quality_label,
        "quality_warnings": ver.quality_warnings_json or [],
        "pages": selected_pages,
    }


@router.post("/documents/{document_id}/versions/{version_id}/retry-ocr", status_code=status.HTTP_202_ACCEPTED)
def retry_version_with_ocr(
    document_id: str,
    version_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Re-process a stored document version with forced OCR as a new version."""
    ver = db.get(DocumentVersion, version_id)
    if ver is None or ver.document_id != document_id:
        raise NotFoundError("Document version not found.", code="version_not_found")
    raw_path = get_settings().upload_path / ver.stored_filename
    if not raw_path.exists():
        raise NotFoundError("Stored source file is missing on disk.", code="stored_file_missing")

    content = raw_path.read_bytes()
    job = create_upload_job(
        db,
        filename=ver.original_filename,
        content=content,
        upload_mode="new_version",
        target_document_id=document_id,
        use_ocr=True,
    )
    launch_ingestion_job_background(job.id)
    return {"job": serialize_job(job)}


@router.get("/documents/{document_id}/compare")
def compare_versions(
    document_id: str,
    version_a: str = Query(...),
    version_b: str = Query(...),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return compare_document_versions(db, document_id, version_a, version_b)


@router.get("/documents/{document_id}/file")
def get_document_file(
    document_id: str,
    version_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> FileResponse:
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError("Document not found.", code="document_not_found")
    stored = doc.stored_filename
    filename = doc.filename
    if version_id:
        ver = db.get(DocumentVersion, version_id)
        if ver and ver.document_id == document_id:
            stored = ver.stored_filename
            filename = ver.original_filename
    file_path = get_settings().upload_path / stored
    if not file_path.exists():
        raise NotFoundError("Stored file not found.", code="stored_file_missing")
    return FileResponse(path=str(file_path), filename=filename)


@router.get("/documents/{document_id}/chunks", response_model=list[DocumentChunkOut])
def get_document_chunks(
    document_id: str,
    version_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[DocumentChunkOut]:
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError(f"Document '{document_id}' not found.", code="document_not_found")
    stmt = select(DocumentChunk).where(DocumentChunk.document_id == document_id)
    target_ver = version_id or doc.latest_version_id
    if target_ver:
        stmt = stmt.where(DocumentChunk.version_id == target_ver)
    stmt = stmt.order_by(DocumentChunk.chunk_index.asc())
    chunks = list(db.scalars(stmt).all())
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
        version_id=payload.version_id,
        version_number=payload.version_number,
        top_k=payload.top_k,
        similarity_threshold=payload.similarity_threshold,
    )
    return RagQueryResponse(**result)


# ---- Dedicated RAG Conversation History Endpoints (Preserved) ----

@router.post("/rag/chat", response_model=ChatResponse)
async def rag_chat(payload: ChatRequest, db: Session = Depends(get_db)) -> ChatResponse:
    active_docs = payload.document_ids or ([payload.selected_document_id] if payload.selected_document_id else None)
    if payload.conversation_id:
        conv = db.get(Conversation, payload.conversation_id)
        if conv is None:
            raise NotFoundError(f"RAG conversation '{payload.conversation_id}' not found.", code="conversation_not_found")
        if active_docs is not None:
            conv.document_ids_json = active_docs
        if payload.selected_version_id is not None:
            conv.selected_version_id = payload.selected_version_id
    else:
        conv = Conversation(
            title=_derive_title(payload.message),
            chat_type="rag",
            document_ids_json=active_docs,
            selected_document_id=payload.selected_document_id,
            selected_version_id=payload.selected_version_id,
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
        document_ids=active_docs or conv.document_ids_json,
        version_id=payload.selected_version_id or conv.selected_version_id,
        history=history,
        conversation_id=conv.id,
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
            "status": rag_result.get("status", "answered"),
            "retrieval_backend": rag_result["retrieval_backend"],
            "document_ids": active_docs or conv.document_ids_json,
            "version_id": payload.selected_version_id or conv.selected_version_id,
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
        selected_document_id=payload.selected_document_id,
        selected_version_id=payload.selected_version_id,
    )


@router.delete("/rag/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rag_conversation(conversation_id: str, db: Session = Depends(get_db)) -> Response:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"RAG conversation '{conversation_id}' not found.", code="conversation_not_found")
    db.delete(conv)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
