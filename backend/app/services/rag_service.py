from __future__ import annotations

import logging
import math
import time
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import DuplicateDocumentError, NotFoundError, ServiceUnavailableError
from app.models.document import Document, DocumentChunk, DocumentVersion, Embedding
from app.schemas.chat import SourceReference
from app.services.document_processor import (
    chunk_pages,
    compute_sha256,
    extract_pages_with_report,
    sanitize_filename,
    validate_upload_file,
)
from app.services.embedding_service import embedding_service
from app.services.llm_service import llm_service
from app.services.prompt_builder import build_rag_messages
from app.services.security_guard import sanitize_untrusted_chunk
from app.services.version_service import compare_texts, get_next_version_number

logger = logging.getLogger(__name__)

NO_CONTEXT_MESSAGE = (
    "I couldn't find relevant information in the selected document. "
    "Please try another question or check the document content."
)
DOCUMENT_NOT_INDEXED_MESSAGE = (
    "The selected document has no indexed searchable content yet. "
    "Please re-upload or retry processing the document."
)


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def classify_match_strength(score: float) -> tuple[str, str]:
    """Return honest retrieval match label and reliability explanation.

    Explicitly separates retrieval relevance from LLM answer confidence.
    """
    if score >= 0.55:
        return (
            "Strong source match",
            "The passage closely aligns with your question by topic and phrasing. Verify important details in the cited page.",
        )
    if score >= 0.35:
        return (
            "Moderate source match",
            "The passage appears related to your question, though exact wording may differ. Review the excerpt for full context.",
        )
    return (
        "Weak source match",
        "Only a loosely related passage was found. Treat this answer carefully or check the document directly.",
    )


class RagService:
    """End-to-end version-aware document ingestion, vector retrieval, and grounded QA."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def ingest_document(
        self,
        db: Session,
        filename: str,
        content: bytes,
        *,
        upload_mode: str = "auto",
        target_document_id: str | None = None,
        force_ocr: bool = False,
        organization_id: str | None = None,
        uploaded_by_user_id: str | None = None,
    ) -> tuple[Document, bool]:
        """Synchronous ingestion helper preserving legacy callers and scoping dedup per organization."""
        file_type = validate_upload_file(filename, len(content), content=content)
        safe_name = sanitize_filename(filename)
        digest = compute_sha256(content)

        # Level 1 exact file hash dedup (strictly scoped to organization!)
        if upload_mode == "auto":
            ver_stmt = (
                select(DocumentVersion)
                .join(Document, Document.id == DocumentVersion.document_id)
                .where(DocumentVersion.file_hash == digest, Document.status != "deleted")
            )
            doc_stmt = select(Document).where(Document.sha256 == digest, Document.status != "deleted")
            if organization_id is not None:
                ver_stmt = ver_stmt.where(Document.organization_id == organization_id)
                doc_stmt = doc_stmt.where(Document.organization_id == organization_id)
            else:
                ver_stmt = ver_stmt.where(Document.organization_id.is_(None))
                doc_stmt = doc_stmt.where(Document.organization_id.is_(None))
            existing_ver = db.scalar(ver_stmt.limit(1))
            if existing_ver is not None:
                existing_doc = db.get(Document, existing_ver.document_id)
                if existing_doc is not None:
                    return existing_doc, True
            existing = db.scalar(doc_stmt.limit(1))
            if existing is not None:
                return existing, True

        report = extract_pages_with_report(content, file_type, force_ocr=force_ocr)
        pages = report.pages
        steps = list(report.steps)

        # Level 2 content hash dedup (strictly scoped to organization!)
        if upload_mode == "auto":
            c_stmt = (
                select(DocumentVersion)
                .join(Document, Document.id == DocumentVersion.document_id)
                .where(DocumentVersion.content_hash == report.content_hash, Document.status != "deleted")
            )
            c_doc_stmt = select(Document).where(Document.content_hash == report.content_hash, Document.status != "deleted")
            if organization_id is not None:
                c_stmt = c_stmt.where(Document.organization_id == organization_id)
                c_doc_stmt = c_doc_stmt.where(Document.organization_id == organization_id)
            else:
                c_stmt = c_stmt.where(Document.organization_id.is_(None))
                c_doc_stmt = c_doc_stmt.where(Document.organization_id.is_(None))
            same_content_ver = db.scalar(c_stmt.limit(1))
            if same_content_ver is not None:
                existing_doc = db.get(Document, same_content_ver.document_id)
                if existing_doc is not None:
                    return existing_doc, True
            same_content_doc = db.scalar(c_doc_stmt.limit(1))
            if same_content_doc is not None:
                return same_content_doc, True

        chunks = chunk_pages(
            pages,
            chunk_size=self.settings.rag_chunk_size,
            chunk_overlap=self.settings.rag_chunk_overlap,
        )
        if not chunks:
            raise ServiceUnavailableError("Document produced no text chunks.", code="empty_chunks")
        steps.append(
            {
                "stage": "chunk",
                "status": "done",
                "detail": f"Created {len(chunks)} overlapping chunk(s)",
            }
        )

        vectors = embedding_service.embed_texts([c.content for c in chunks])
        steps.append(
            {
                "stage": "embed",
                "status": "done",
                "detail": f"Embedded {len(vectors)} chunk(s) with {embedding_service.model_name}",
            }
        )

        stored_filename = f"{uuid.uuid4().hex}.{file_type}"
        stored_path = self.settings.upload_path / stored_filename
        stored_path.write_bytes(content)

        total_chars = len(report.cleaned_text)
        pages_payload = [
            {
                "page_number": p.page_number,
                "text": p.text,
                "used_ocr": p.used_ocr,
                "quality_score": p.quality_score,
                "quality_label": p.quality_label,
                "warnings": p.warnings,
                "tables_found": p.tables_found,
            }
            for p in pages
        ]

        diff_summary = None
        if upload_mode == "new_version" and target_document_id:
            doc = db.get(Document, target_document_id)
            if doc is None:
                stored_path.unlink(missing_ok=True)
                raise NotFoundError(f"Document '{target_document_id}' not found.", code="document_not_found")
            prev_ver = db.get(DocumentVersion, doc.latest_version_id) if doc.latest_version_id else None
            next_num = get_next_version_number(db, doc.id)
            if prev_ver is not None:
                diff_summary = compare_texts(
                    prev_ver.extracted_text or "",
                    report.cleaned_text,
                    old_label=f"V{prev_ver.version_number}",
                    new_label=f"V{next_num}",
                )
        else:
            next_num = 1
            doc = Document(
                organization_id=organization_id,
                uploaded_by_user_id=uploaded_by_user_id,
                filename=safe_name,
                document_name=safe_name,
                stored_filename=stored_filename,
                file_type=file_type,
                file_size_bytes=len(content),
                sha256=digest,
                content_hash=report.content_hash,
                latest_version_number=1,
                status="completed",
                chunk_count=len(chunks),
                character_count=total_chars,
                processing_method=report.processing_method,
                ocr_pages=report.ocr_pages,
                total_pages=report.total_pages,
                processing_steps_json=steps,
                metadata_json={
                    "pages": report.total_pages,
                    "ocr_pages": report.ocr_pages,
                    "processing_method": report.processing_method,
                    "extraction_quality": report.overall_quality,
                    "extraction_quality_label": report.overall_quality_label,
                    "headings_detected": report.headings_detected,
                    "chunk_size": self.settings.rag_chunk_size,
                    "chunk_overlap": self.settings.rag_chunk_overlap,
                    "embedding_model": embedding_service.model_name,
                    "embedding_dimension": embedding_service.dimension,
                },
            )
            db.add(doc)
            db.flush()

        ver = DocumentVersion(
            organization_id=doc.organization_id,
            document_id=doc.id,
            version_number=next_num,
            original_filename=safe_name,
            stored_filename=stored_filename,
            file_type=file_type,
            file_size_bytes=len(content),
            file_hash=digest,
            content_hash=report.content_hash,
            extracted_text=report.cleaned_text,
            pages_json=pages_payload,
            page_count=report.total_pages,
            chunk_count=len(chunks),
            character_count=total_chars,
            processing_method=report.processing_method,
            ocr_pages=report.ocr_pages,
            processing_status="completed",
            extraction_quality=report.overall_quality,
            extraction_quality_label=report.overall_quality_label,
            quality_warnings_json=report.quality_warnings,
            diff_summary_json=diff_summary,
            processing_steps_json=steps,
            embedding_model=embedding_service.model_name,
            embedding_dimension=embedding_service.dimension,
        )
        db.add(ver)
        db.flush()

        for chunk, vec in zip(chunks, vectors):
            chunk_row = DocumentChunk(
                organization_id=doc.organization_id,
                document_id=doc.id,
                version_id=ver.id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                token_estimate=chunk.token_estimate,
                page_number=chunk.page_number,
                section_title=chunk.section_title,
                quality_score=chunk.quality_score,
                metadata_json={"filename": safe_name, "version_number": next_num},
            )
            db.add(chunk_row)
            db.flush()

            emb_row = Embedding(
                chunk_id=chunk_row.id,
                model_name=embedding_service.model_name,
                dimension=len(vec),
                vector=vec,
            )
            db.add(emb_row)

        doc.latest_version_id = ver.id
        doc.latest_version_number = ver.version_number
        doc.sha256 = digest
        doc.content_hash = report.content_hash
        doc.chunk_count = len(chunks)
        doc.character_count = total_chars
        doc.total_pages = report.total_pages
        doc.ocr_pages = report.ocr_pages
        doc.processing_method = report.processing_method
        doc.status = "completed"
        doc.processing_steps_json = steps

        try:
            db.commit()
            db.refresh(doc)
            return doc, False
        except IntegrityError as exc:
            db.rollback()
            if stored_path.exists():
                stored_path.unlink(missing_ok=True)
            raise DuplicateDocumentError(
                "This document already exists in your organization.",
                code="duplicate_document",
            ) from exc
        except Exception:
            db.rollback()
            if stored_path.exists():
                stored_path.unlink(missing_ok=True)
            raise

    def list_documents(
        self,
        db: Session,
        *,
        organization_id: str | None = None,
        only_document_ids: list[str] | None = None,
    ) -> list[Document]:
        stmt = select(Document).order_by(Document.updated_at.desc())
        if organization_id is not None:
            stmt = stmt.where(Document.organization_id == organization_id)
        if only_document_ids is not None:
            if not only_document_ids:
                return []
            stmt = stmt.where(Document.id.in_(only_document_ids))
        return list(db.scalars(stmt).all())

    def get_document_count(
        self,
        db: Session,
        *,
        organization_id: str | None = None,
    ) -> int:
        stmt = select(func.count(Document.id))
        if organization_id is not None:
            stmt = stmt.where(Document.organization_id == organization_id)
        return int(db.scalar(stmt) or 0)

    def delete_document(
        self,
        db: Session,
        document_id: str,
        *,
        organization_id: str | None = None,
    ) -> str:
        doc = db.get(Document, document_id)
        if doc is None or (organization_id is not None and doc.organization_id != organization_id):
            raise NotFoundError(f"Document '{document_id}' not found.", code="document_not_found")
        filename = doc.document_name or doc.filename
        stored_files = {doc.stored_filename}
        versions = list(db.scalars(select(DocumentVersion).where(DocumentVersion.document_id == document_id)).all())
        for v in versions:
            stored_files.add(v.stored_filename)
        db.delete(doc)
        db.commit()
        for sf in stored_files:
            path: Path = self.settings.upload_path / sf
            if path.exists():
                path.unlink(missing_ok=True)
        return filename

    def _resolve_target_version_ids(
        self,
        db: Session,
        document_ids: list[str] | None = None,
        version_id: str | None = None,
        version_number: int | None = None,
    ) -> list[str]:
        """Resolve exact version IDs so retrieval NEVER mixes chunks across versions or documents."""
        if version_id and version_id != "latest":
            ver = db.get(DocumentVersion, version_id)
            if ver is None:
                return []
            if document_ids and ver.document_id not in document_ids:
                # Never return a version that does not belong to the selected document(s)
                logger.warning(
                    "rag_version_mismatch requested_version=%s owner_doc=%s selected_docs=%s",
                    version_id,
                    ver.document_id,
                    document_ids,
                )
                return []
            return [ver.id]

        if version_number is not None and document_ids:
            vers = list(
                db.scalars(
                    select(DocumentVersion.id).where(
                        DocumentVersion.document_id.in_(document_ids),
                        DocumentVersion.version_number == version_number,
                    )
                ).all()
            )
            return vers

        stmt = select(Document)
        if document_ids:
            stmt = stmt.where(Document.id.in_(document_ids))
        docs = list(db.scalars(stmt).all())
        return [d.latest_version_id for d in docs if d.latest_version_id]

    def validate_selected_document(
        self,
        db: Session,
        document_ids: list[str] | None = None,
        version_id: str | None = None,
        version_number: int | None = None,
        organization_id: str | None = None,
    ) -> dict[str, Any]:
        """Validate selected document(s), organization ownership, version ownership, and indexed embeddings."""
        if not document_ids:
            stmt_cnt = (
                select(func.count(Embedding.id))
                .join(DocumentChunk, DocumentChunk.id == Embedding.chunk_id)
                .join(Document, Document.id == DocumentChunk.document_id)
            )
            if organization_id is not None:
                stmt_cnt = stmt_cnt.where(Document.organization_id == organization_id)
            total_emb = int(db.scalar(stmt_cnt) or 0)
            return {
                "valid": total_emb > 0,
                "reason": "ok" if total_emb > 0 else "no_indexed_embeddings",
                "target_version_ids": self._resolve_target_version_ids(db, None, version_id, version_number),
                "chunk_count": total_emb,
            }

        doc_stmt = select(Document).where(Document.id.in_(document_ids))
        if organization_id is not None:
            doc_stmt = doc_stmt.where(Document.organization_id == organization_id)
        existing_docs = list(db.scalars(doc_stmt).all())
        if not existing_docs:
            return {
                "valid": False,
                "reason": "document_not_found",
                "target_version_ids": [],
                "chunk_count": 0,
            }
        authorized_ids = [d.id for d in existing_docs]

        target_version_ids = self._resolve_target_version_ids(
            db, document_ids=authorized_ids, version_id=version_id, version_number=version_number
        )
        if not target_version_ids:
            return {
                "valid": False,
                "reason": "version_not_found",
                "target_version_ids": [],
                "chunk_count": 0,
            }

        indexed_count = int(
            db.scalar(
                select(func.count(Embedding.id))
                .join(DocumentChunk, DocumentChunk.id == Embedding.chunk_id)
                .where(
                    DocumentChunk.document_id.in_(authorized_ids),
                    DocumentChunk.version_id.in_(target_version_ids),
                )
            )
            or 0
        )
        if indexed_count == 0:
            return {
                "valid": False,
                "reason": "document_not_indexed",
                "target_version_ids": target_version_ids,
                "chunk_count": 0,
            }

        return {
            "valid": True,
            "reason": "ok",
            "target_version_ids": target_version_ids,
            "chunk_count": indexed_count,
        }

    def retrieve(
        self,
        db: Session,
        question: str,
        document_ids: list[str] | None = None,
        version_id: str | None = None,
        version_number: int | None = None,
        top_k: int | None = None,
        similarity_threshold: float | None = None,
        conversation_id: str | None = None,
        organization_id: str | None = None,
        user_id: str | None = None,
    ) -> tuple[list[SourceReference], list[str], str]:
        """Embed query and retrieve top-K deduplicated chunks strictly scoped to target org, document & version."""
        k = top_k if top_k is not None else self.settings.rag_top_k
        threshold = (
            similarity_threshold
            if similarity_threshold is not None
            else self.settings.rag_similarity_threshold
        )

        dialect = db.bind.dialect.name if db.bind is not None else "postgresql"
        from app.db.session import has_pgvector_cached

        use_pgvector = dialect == "postgresql" and has_pgvector_cached()
        backend = "pgvector" if use_pgvector else ("postgres_cosine" if dialect == "postgresql" else "local_cosine")

        logger.info(
            "rag_request_received conversation_id=%s org_id=%s document_ids=%s version_id=%s version_number=%s threshold=%.3f top_k=%d",
            conversation_id,
            organization_id,
            document_ids,
            version_id,
            version_number,
            threshold,
            k,
        )

        doc_count = self.get_document_count(db, organization_id=organization_id)
        if doc_count == 0:
            logger.info("rag_retrieval_skipped reason=no_documents")
            return [], [], backend

        if document_ids is not None and len(document_ids) == 0:
            return [], [], backend

        # Enforce organization boundary on requested document_ids before searching
        if document_ids and organization_id is not None:
            org_doc_ids = list(
                db.scalars(
                    select(Document.id).where(
                        Document.id.in_(document_ids),
                        Document.organization_id == organization_id,
                    )
                ).all()
            )
            if not org_doc_ids:
                return [], [], backend
            document_ids = org_doc_ids

        # Strict validation BEFORE embedding/searching: never leak across documents or versions
        target_version_ids = self._resolve_target_version_ids(
            db,
            document_ids=document_ids,
            version_id=version_id,
            version_number=version_number,
        )
        if (document_ids or (version_id and version_id != "latest") or version_number is not None) and not target_version_ids:
            logger.warning(
                "rag_retrieval_aborted reason=no_matching_version document_ids=%s version_id=%s version_number=%s",
                document_ids,
                version_id,
                version_number,
            )
            return [], [], backend

        t_emb = time.perf_counter()
        query_vec = embedding_service.embed_query(question)
        emb_ms = (time.perf_counter() - t_emb) * 1000
        logger.info(
            "rag_embedding_generated model=%s dim=%d duration_ms=%.1f",
            embedding_service.model_name,
            len(query_vec),
            emb_ms,
        )

        # Fetch extra candidates so we can deduplicate identical/overlapping snippets safely
        fetch_k = min(k * 3, 30)
        scored_rows: list[tuple[float, DocumentChunk, Document, DocumentVersion | None]] = []
        t_search = time.perf_counter()

        if use_pgvector:
            distance = Embedding.vector.cosine_distance(query_vec).label("distance")
            stmt = (
                select(DocumentChunk, Document, DocumentVersion, distance)
                .join(Embedding, Embedding.chunk_id == DocumentChunk.id)
                .join(Document, Document.id == DocumentChunk.document_id)
                .outerjoin(DocumentVersion, DocumentVersion.id == DocumentChunk.version_id)
                .order_by(distance.asc())
                .limit(fetch_k)
            )
            if organization_id is not None:
                stmt = stmt.where(Document.organization_id == organization_id)
            if document_ids:
                stmt = stmt.where(DocumentChunk.document_id.in_(document_ids))
            if target_version_ids:
                stmt = stmt.where(DocumentChunk.version_id.in_(target_version_ids))

            raw_rows = db.execute(stmt).all()
            for chunk, doc, ver, dist in raw_rows:
                score = max(0.0, min(1.0, 1.0 - float(dist)))
                if score >= threshold:
                    scored_rows.append((score, chunk, doc, ver))
            candidate_count = len(raw_rows)
        else:
            stmt = (
                select(DocumentChunk, Document, DocumentVersion, Embedding)
                .join(Embedding, Embedding.chunk_id == DocumentChunk.id)
                .join(Document, Document.id == DocumentChunk.document_id)
                .outerjoin(DocumentVersion, DocumentVersion.id == DocumentChunk.version_id)
            )
            if organization_id is not None:
                stmt = stmt.where(Document.organization_id == organization_id)
            if document_ids:
                stmt = stmt.where(DocumentChunk.document_id.in_(document_ids))
            if target_version_ids:
                stmt = stmt.where(DocumentChunk.version_id.in_(target_version_ids))

            raw_rows = db.execute(stmt).all()
            candidate_count = len(raw_rows)
            for chunk, doc, ver, emb in raw_rows:
                score = _cosine_similarity(query_vec, emb.vector)
                if score >= threshold:
                    scored_rows.append((score, chunk, doc, ver))
            scored_rows.sort(key=lambda item: item[0], reverse=True)

        search_ms = (time.perf_counter() - t_search) * 1000
        logger.info(
            "rag_vector_search_executed backend=%s candidates=%d passed_threshold=%d threshold=%.3f target_version_ids=%s duration_ms=%.1f",
            backend,
            candidate_count,
            len(scored_rows),
            threshold,
            target_version_ids,
            search_ms,
        )

        # Deduplicate near-identical chunks, verify ownership invariant, and neutralize prompt injections
        sources: list[SourceReference] = []
        full_texts: list[str] = []
        seen_signatures: set[str] = set()

        for score, chunk, doc, ver in scored_rows:
            if len(sources) >= k:
                break
            if organization_id is not None and doc.organization_id != organization_id:
                logger.error("rag_org_isolation_violation doc_id=%s expected_org=%s", doc.id, organization_id)
                continue
            if document_ids and doc.id not in document_ids:
                logger.error("rag_isolation_violation doc_id=%s expected=%s", doc.id, document_ids)
                continue
            if target_version_ids and chunk.version_id not in target_version_ids:
                logger.error("rag_version_violation chunk_ver=%s expected=%s", chunk.version_id, target_version_ids)
                continue
            sig = " ".join(chunk.content.lower().split())[:180]
            if sig in seen_signatures:
                continue
            seen_signatures.add(sig)

            safe_text, _injected = sanitize_untrusted_chunk(
                chunk.content,
                db=db,
                conversation_id=conversation_id,
                organization_id=organization_id,
                user_id=user_id,
            )
            match_label, reliability_note = classify_match_strength(score)
            ver_num = ver.version_number if ver else (doc.latest_version_number or 1)
            ver_id = ver.id if ver else (chunk.version_id or doc.latest_version_id)
            excerpt = safe_text[:340] + ("..." if len(safe_text) > 340 else "")

            sources.append(
                SourceReference(
                    document_id=doc.id,
                    filename=doc.document_name or doc.filename,
                    version_id=ver_id,
                    version_number=ver_num,
                    version_label=f"V{ver_num}",
                    chunk_id=chunk.id,
                    chunk_index=chunk.chunk_index,
                    page_number=chunk.page_number,
                    section_title=chunk.section_title,
                    score=round(score, 4),
                    match_label=match_label,
                    reliability_note=reliability_note,
                    excerpt=excerpt,
                    snippet=excerpt,
                )
            )
            full_texts.append(safe_text)

        logger.info(
            "rag_retrieval_result chunk_count=%d chunk_ids=%s scores=%s",
            len(sources),
            [s.chunk_id for s in sources],
            [s.score for s in sources],
        )
        return sources, full_texts, backend

    async def answer_question(
        self,
        db: Session,
        question: str,
        document_ids: list[str] | None = None,
        version_id: str | None = None,
        version_number: int | None = None,
        top_k: int | None = None,
        similarity_threshold: float | None = None,
        history: list[dict[str, str]] | None = None,
        conversation_id: str | None = None,
        organization_id: str | None = None,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        sources, chunk_texts, backend = self.retrieve(
            db,
            question=question,
            document_ids=document_ids,
            version_id=version_id,
            version_number=version_number,
            top_k=top_k,
            similarity_threshold=similarity_threshold,
            conversation_id=conversation_id,
            organization_id=organization_id,
            user_id=user_id,
        )
        if not sources:
            return {
                "question": question,
                "answer": NO_CONTEXT_MESSAGE,
                "found_relevant_context": False,
                "status": "insufficient_evidence",
                "sources": [],
                "model": None,
                "retrieval_backend": backend,
            }

        messages = build_rag_messages(question, sources, chunk_texts, history=history)
        answer = await llm_service.chat(messages, temperature=0.2)
        if not answer:
            answer = NO_CONTEXT_MESSAGE
        return {
            "question": question,
            "answer": answer,
            "found_relevant_context": True,
            "status": "answered",
            "sources": sources,
            "model": llm_service.model,
            "retrieval_backend": backend,
        }


rag_service = RagService()
