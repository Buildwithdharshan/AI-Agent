from __future__ import annotations

import logging
import math
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import NotFoundError, ServiceUnavailableError
from app.models.document import Document, DocumentChunk, Embedding
from app.schemas.chat import SourceReference
from app.services.document_processor import (
    chunk_pages,
    compute_sha256,
    extract_pages,
    sanitize_filename,
    validate_upload_file,
)
from app.services.embedding_service import embedding_service
from app.services.llm_service import llm_service
from app.services.prompt_builder import build_rag_messages

logger = logging.getLogger(__name__)

NO_CONTEXT_MESSAGE = "I couldn't find that information in your uploaded documents."


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class RagService:
    """End-to-end document ingestion, pgvector similarity search, and grounded QA."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def ingest_document(
        self,
        db: Session,
        filename: str,
        content: bytes,
    ) -> tuple[Document, bool]:
        """Validate, deduplicate, extract (with page-level OCR fallback), chunk, embed, and store."""
        file_type = validate_upload_file(filename, len(content))
        safe_name = sanitize_filename(filename)
        digest = compute_sha256(content)

        # Prevent duplicate document embeddings by SHA-256 hash
        existing = db.scalar(select(Document).where(Document.sha256 == digest).limit(1))
        if existing is not None:
            return existing, True

        from app.services.document_processor import extract_pages_with_report

        report = extract_pages_with_report(content, file_type)
        pages = report.pages
        steps = list(report.steps)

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

        # Generate 384-dim normalized embeddings with all-MiniLM-L6-v2
        vectors = embedding_service.embed_texts([c.content for c in chunks])
        steps.append(
            {
                "stage": "embed",
                "status": "done",
                "detail": f"Embedded {len(vectors)} chunk(s) with {embedding_service.model_name}",
            }
        )

        # Persist raw file under backend/uploads with UUID name (prevents path traversal)
        stored_filename = f"{uuid.uuid4().hex}.{file_type}"
        stored_path = self.settings.upload_path / stored_filename
        stored_path.write_bytes(content)

        total_chars = sum(len(p.text) for p in pages)
        doc = Document(
            filename=safe_name,
            stored_filename=stored_filename,
            file_type=file_type,
            file_size_bytes=len(content),
            sha256=digest,
            status="indexed",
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
                "chunk_size": self.settings.rag_chunk_size,
                "chunk_overlap": self.settings.rag_chunk_overlap,
                "embedding_model": embedding_service.model_name,
            },
        )
        db.add(doc)
        db.flush()

        for chunk, vec in zip(chunks, vectors):
            chunk_row = DocumentChunk(
                document_id=doc.id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                token_estimate=chunk.token_estimate,
                page_number=chunk.page_number,
                metadata_json={"filename": safe_name},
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

        try:
            db.commit()
            db.refresh(doc)
            return doc, False
        except Exception:
            db.rollback()
            if stored_path.exists():
                stored_path.unlink(missing_ok=True)
            raise

    def list_documents(self, db: Session) -> list[Document]:
        return list(db.scalars(select(Document).order_by(Document.created_at.desc())).all())

    def get_document_count(self, db: Session) -> int:
        return int(db.scalar(select(func.count(Document.id))) or 0)

    def delete_document(self, db: Session, document_id: str) -> str:
        doc = db.get(Document, document_id)
        if doc is None:
            raise NotFoundError(f"Document '{document_id}' not found.", code="document_not_found")
        filename = doc.filename
        stored_path: Path = self.settings.upload_path / doc.stored_filename
        db.delete(doc)
        db.commit()
        if stored_path.exists():
            stored_path.unlink(missing_ok=True)
        return filename

    def retrieve(
        self,
        db: Session,
        question: str,
        document_ids: list[str] | None = None,
        top_k: int | None = None,
        similarity_threshold: float | None = None,
    ) -> tuple[list[SourceReference], list[str], str]:
        """Embed user query and retrieve top-K chunks via pgvector cosine distance."""
        k = top_k if top_k is not None else self.settings.rag_top_k
        threshold = (
            similarity_threshold
            if similarity_threshold is not None
            else self.settings.rag_similarity_threshold
        )

        # Ensure at least one document exists before loading embedding model
        doc_count = self.get_document_count(db)
        if doc_count == 0:
            return [], [], "local_cosine" if (db.bind is not None and db.bind.dialect.name == "sqlite") else "pgvector"

        query_vec = embedding_service.embed_query(question)
        dialect = db.bind.dialect.name if db.bind is not None else "postgresql"
        from app.db.session import has_pgvector_cached

        use_pgvector = dialect == "postgresql" and has_pgvector_cached()

        sources: list[SourceReference] = []
        full_texts: list[str] = []

        if use_pgvector:
            distance = Embedding.vector.cosine_distance(query_vec).label("distance")
            stmt = (
                select(DocumentChunk, Document, distance)
                .join(Embedding, Embedding.chunk_id == DocumentChunk.id)
                .join(Document, Document.id == DocumentChunk.document_id)
                .order_by(distance.asc())
                .limit(k)
            )
            if document_ids:
                stmt = stmt.where(Document.id.in_(document_ids))

            rows = db.execute(stmt).all()
            for chunk, doc, dist in rows:
                score = max(0.0, min(1.0, 1.0 - float(dist)))
                if score < threshold:
                    continue
                sources.append(
                    SourceReference(
                        document_id=doc.id,
                        filename=doc.filename,
                        chunk_id=chunk.id,
                        chunk_index=chunk.chunk_index,
                        page_number=chunk.page_number,
                        score=round(score, 4),
                        excerpt=chunk.content[:320] + ("..." if len(chunk.content) > 320 else ""),
                    )
                )
                full_texts.append(chunk.content)
            return sources, full_texts, "pgvector"

        # Non-PostgreSQL fallback (used strictly by automated SQLite unit tests)
        stmt = (
            select(DocumentChunk, Document, Embedding)
            .join(Embedding, Embedding.chunk_id == DocumentChunk.id)
            .join(Document, Document.id == DocumentChunk.document_id)
        )
        if document_ids:
            stmt = stmt.where(Document.id.in_(document_ids))
        scored: list[tuple[float, DocumentChunk, Document]] = []
        for chunk, doc, emb in db.execute(stmt).all():
            score = _cosine_similarity(query_vec, emb.vector)
            if score >= threshold:
                scored.append((score, chunk, doc))
        scored.sort(key=lambda item: item[0], reverse=True)
        for score, chunk, doc in scored[:k]:
            sources.append(
                SourceReference(
                    document_id=doc.id,
                    filename=doc.filename,
                    chunk_id=chunk.id,
                    chunk_index=chunk.chunk_index,
                    page_number=chunk.page_number,
                    score=round(score, 4),
                    excerpt=chunk.content[:320] + ("..." if len(chunk.content) > 320 else ""),
                )
            )
            full_texts.append(chunk.content)
        return sources, full_texts, "postgres_cosine" if dialect == "postgresql" else "local_cosine"

    async def answer_question(
        self,
        db: Session,
        question: str,
        document_ids: list[str] | None = None,
        top_k: int | None = None,
        similarity_threshold: float | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        sources, chunk_texts, backend = self.retrieve(
            db,
            question=question,
            document_ids=document_ids,
            top_k=top_k,
            similarity_threshold=similarity_threshold,
        )
        if not sources:
            return {
                "question": question,
                "answer": NO_CONTEXT_MESSAGE,
                "found_relevant_context": False,
                "sources": [],
                "model": None,
                "retrieval_backend": backend,
            }

        messages = build_rag_messages(question, sources, chunk_texts, history=history)
        answer = await llm_service.chat(messages, temperature=0.2)
        return {
            "question": question,
            "answer": answer or NO_CONTEXT_MESSAGE,
            "found_relevant_context": True,
            "sources": sources,
            "model": llm_service.model,
            "retrieval_backend": backend,
        }


rag_service = RagService()
