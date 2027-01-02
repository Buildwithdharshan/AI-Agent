"""GlobalDocumentRetriever & ContextValidator for Nexora AI.

Automatically searches across ALL authorized, non-deleted, completed uploaded
documents' latest versions whenever a user asks a document-related question —
no manual document selection required.

Features:
- Hybrid pgvector cosine similarity + lexical keyword overlap boost
- Strict authorization filtering via AuthorizationService (prevents cross-user leakage)
- Excludes deleted, failed, or inaccessible documents and stale versions
- Near-duplicate / overlapping chunk deduplication
- Multi-document diversity selection so cross-document queries return evidence
  from EVERY contributing document
- Honest retrieval failure signaling via RetrievalError (never silently falls
  back to unrestricted Qwen general knowledge)
"""

from __future__ import annotations

import logging
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.document import Document, DocumentChunk, DocumentVersion, Embedding
from app.schemas.chat import SourceReference
from app.services.embedding_service import embedding_service
from app.services.security_guard import (
    authorization_service,
    prompt_injection_detector,
)

logger = logging.getLogger(__name__)

GLOBAL_NO_EVIDENCE_MESSAGE = (
    "I couldn't find sufficient information about this question in your uploaded documents. "
    "Please upload a relevant document or ask a general question."
)
GLOBAL_RETRIEVAL_ERROR_MESSAGE = (
    "I encountered an error while searching your uploaded documents, so I could not verify "
    "an answer from your files. Please try again in a moment."
)

_STOPWORDS = frozenset(
    {
        "the", "and", "for", "that", "this", "with", "from", "your", "our", "about",
        "what", "does", "say", "are", "is", "was", "were", "can", "you", "tell", "me",
        "explain", "based", "uploaded", "document", "documents", "file", "files", "pdf",
        "docx", "txt", "according", "show", "give", "how", "who", "when", "where", "why",
        "which", "their", "have", "has", "all", "any", "into", "please", "compare",
    }
)


class RetrievalError(RuntimeError):
    """Raised when document retrieval fails so callers NEVER silently bypass RAG."""


@dataclass
class GlobalRetrievalResult:
    sources: list[SourceReference] = field(default_factory=list)
    chunk_texts: list[str] = field(default_factory=list)
    retrieval_backend: str = "pgvector"
    retrieval_mode: str = "hybrid_rrf"
    god_mode: bool = False
    documents_searched: int = 0
    contributing_documents: list[str] = field(default_factory=list)
    top_similarity: float = 0.0
    dense_count: int = 0
    sparse_count: int = 0
    candidates_fused: int = 0
    rrf_k: int = 60
    chunk_ranks: list[dict[str, Any]] = field(default_factory=list)
    latency_ms: float = 0.0
    status: str = "ok"  # ok | no_documents | insufficient_evidence


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _extract_keywords(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]{3,}", (text or "").lower())
    return {t for t in tokens if t not in _STOPWORDS}


def _keyword_overlap_score(query_keywords: set[str], chunk_text: str, filename: str) -> float:
    if not query_keywords:
        return 0.0
    haystack = f"{filename} {chunk_text}".lower()
    hits = sum(1 for kw in query_keywords if kw in haystack)
    return hits / len(query_keywords)


def _classify_match_label(score: float) -> tuple[str, str]:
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


def _token_jaccard(a: str, b: str) -> float:
    sa = set(re.findall(r"[a-z0-9]{3,}", a.lower()))
    sb = set(re.findall(r"[a-z0-9]{3,}", b.lower()))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


class ContextValidator:
    """Validates retrieved chunks for relevance, grounding quality, and safety."""

    def validate(
        self,
        result: GlobalRetrievalResult,
        *,
        min_confidence: float | None = None,
    ) -> tuple[bool, str]:
        if result.status == "no_documents":
            return False, "no_documents"
        if not result.sources or not result.chunk_texts:
            return False, "insufficient_evidence"
        threshold = min_confidence if min_confidence is not None else get_settings().rag_similarity_threshold
        if result.top_similarity < threshold:
            return False, "insufficient_evidence"
        return True, "ok"


class GlobalDocumentRetriever:
    """Automatic cross-document pgvector retriever across ALL authorized uploaded documents."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def _get_authorized_docs(
        self,
        db: Session,
        *,
        user_id: str | None = None,
        organization_id: str | None = None,
        document_ids: list[str] | None = None,
    ) -> list[Document]:
        stmt = select(Document).where(Document.status != "deleted").order_by(Document.updated_at.desc())
        if organization_id is not None:
            stmt = stmt.where(Document.organization_id == organization_id)
        if document_ids is not None:
            if not document_ids:
                return []
            stmt = stmt.where(Document.id.in_(document_ids))
        raw_docs = list(db.scalars(stmt).all())
        return authorization_service.filter_authorized_documents(raw_docs, user_id=user_id)

    def _extract_exact_identifiers(self, question: str) -> list[str]:
        """Extract IDs, project codes, ticket refs, or acronyms FTS stemming may split."""
        return list(
            dict.fromkeys(
                m.group(0)
                for m in re.finditer(r"\b(?:[A-Z]{2,}-\d+|\d{4,}|[A-Z]{3,}\d+)\b", question or "")
            )
        )[:5]

    def _run_sparse_search(
        self,
        db: Session,
        *,
        question: str,
        auth_doc_ids: list[str],
        target_version_ids: list[str],
        organization_id: str | None,
        dialect: str,
        limit: int,
    ) -> list[tuple[float, DocumentChunk, Document, DocumentVersion | None]]:
        """Authorized Sparse Keyword Search (PostgreSQL FTS GIN + exact ID boost; SQLite lexical fallback)."""
        from sqlalchemy import func, or_, text

        if not auth_doc_ids or not target_version_ids:
            return []

        exact_ids = self._extract_exact_identifiers(question)
        query_keywords = _extract_keywords(question)
        if not query_keywords and not exact_ids:
            return []

        results_map: dict[str, tuple[float, DocumentChunk, Document, DocumentVersion | None]] = {}

        if dialect == "postgresql":
            try:
                ts_vec = func.to_tsvector(
                    "english",
                    func.coalesce(DocumentChunk.content, "") + " " + func.coalesce(DocumentChunk.section_title, ""),
                )
                ts_q = func.websearch_to_tsquery("english", question)
                rank_col = func.ts_rank_cd(ts_vec, ts_q).label("fts_rank")
                stmt = (
                    select(DocumentChunk, Document, DocumentVersion, rank_col)
                    .join(Document, Document.id == DocumentChunk.document_id)
                    .outerjoin(DocumentVersion, DocumentVersion.id == DocumentChunk.version_id)
                    .where(
                        DocumentChunk.document_id.in_(auth_doc_ids),
                        DocumentChunk.version_id.in_(target_version_ids),
                        *([Document.organization_id == organization_id] if organization_id is not None else []),
                        ts_vec.op("@@")(ts_q),
                    )
                    .order_by(rank_col.desc())
                    .limit(limit)
                )
                for chunk, doc, ver, r_score in db.execute(stmt).all():
                    results_map[chunk.id] = (float(r_score or 0.0), chunk, doc, ver)
            except Exception as exc:
                logger.debug("PostgreSQL FTS query fallback: %s", exc)

            # Exact identifier / code match boost (catches IDs FTS stemming can miss)
            if exact_ids:
                like_clauses = [DocumentChunk.content.ilike(f"%{eid}%") for eid in exact_ids]
                id_stmt = (
                    select(DocumentChunk, Document, DocumentVersion)
                    .join(Document, Document.id == DocumentChunk.document_id)
                    .outerjoin(DocumentVersion, DocumentVersion.id == DocumentChunk.version_id)
                    .where(
                        DocumentChunk.document_id.in_(auth_doc_ids),
                        DocumentChunk.version_id.in_(target_version_ids),
                        *([Document.organization_id == organization_id] if organization_id is not None else []),
                        or_(*like_clauses),
                    )
                    .limit(limit)
                )
                for chunk, doc, ver in db.execute(id_stmt).all():
                    prev = results_map.get(chunk.id)
                    boost = 2.0 + (prev[0] if prev else 0.0)
                    results_map[chunk.id] = (boost, chunk, doc, ver)
        else:
            # SQLite / portable lexical fallback for unit tests
            stmt = (
                select(DocumentChunk, Document, DocumentVersion)
                .join(Document, Document.id == DocumentChunk.document_id)
                .outerjoin(DocumentVersion, DocumentVersion.id == DocumentChunk.version_id)
                .where(
                    DocumentChunk.document_id.in_(auth_doc_ids),
                    DocumentChunk.version_id.in_(target_version_ids),
                    *([Document.organization_id == organization_id] if organization_id is not None else []),
                )
            )
            for chunk, doc, ver in db.execute(stmt).all():
                kw_score = _keyword_overlap_score(
                    query_keywords, chunk.content, doc.document_name or doc.filename
                )
                id_hit = any(eid.lower() in (chunk.content or "").lower() for eid in exact_ids)
                if kw_score >= 0.34 or id_hit:
                    results_map[chunk.id] = (kw_score + (1.0 if id_hit else 0.0), chunk, doc, ver)

        ranked = list(results_map.values())
        ranked.sort(key=lambda item: item[0], reverse=True)
        return ranked[:limit]

    def retrieve_global(
        self,
        db: Session,
        question: str,
        *,
        user_id: str | None = None,
        organization_id: str | None = None,
        document_ids: list[str] | None = None,
        version_id: str | None = None,
        version_number: int | None = None,
        top_k: int | None = None,
        similarity_threshold: float | None = None,
        conversation_id: str | None = None,
        god_mode: bool = False,
    ) -> GlobalRetrievalResult:
        """Hybrid Dense + Sparse (PostgreSQL FTS GIN) + Reciprocal Rank Fusion (RRF) retrieval.

        Strictly enforces tenant (`organization_id`), assignment (`document_ids`), and
        version filters BEFORE dense search, sparse search, RRF fusion, and context assembly.
        `god_mode=True` increases retrieval depth/budget without relaxing ANY permission check.
        """
        t_start = time.perf_counter()
        settings = get_settings()
        hybrid_enabled = bool(settings.rag_hybrid_enabled)
        rrf_k = int(settings.rag_rrf_k)
        if god_mode:
            k = top_k if top_k is not None else max(settings.rag_god_mode_top_k, 8)
            dense_limit = settings.rag_god_mode_candidates
            sparse_limit = settings.rag_god_mode_candidates
            char_budget = settings.rag_god_mode_token_budget * 4
        else:
            k = top_k if top_k is not None else max(settings.rag_top_k, 6)
            dense_limit = max(settings.rag_dense_candidates, k * 3)
            sparse_limit = max(settings.rag_sparse_candidates, k * 3)
            char_budget = settings.rag_context_token_budget * 4

        threshold = (
            similarity_threshold
            if similarity_threshold is not None
            else settings.rag_similarity_threshold
        )

        try:
            authorized_docs = self._get_authorized_docs(
                db,
                user_id=user_id,
                organization_id=organization_id,
                document_ids=document_ids,
            )
            if not authorized_docs:
                return GlobalRetrievalResult(
                    status="no_documents",
                    god_mode=god_mode,
                    documents_searched=0,
                    rrf_k=rrf_k,
                    latency_ms=(time.perf_counter() - t_start) * 1000,
                )

            auth_doc_ids = [d.id for d in authorized_docs]
            target_version_ids: list[str] = []
            if version_id and version_id != "latest":
                ver = db.get(DocumentVersion, version_id)
                if ver is None or ver.document_id not in auth_doc_ids:
                    return GlobalRetrievalResult(
                        status="insufficient_evidence",
                        god_mode=god_mode,
                        documents_searched=len(authorized_docs),
                        rrf_k=rrf_k,
                        latency_ms=(time.perf_counter() - t_start) * 1000,
                    )
                target_version_ids = [ver.id]
            elif version_number is not None:
                target_version_ids = list(
                    db.scalars(
                        select(DocumentVersion.id).where(
                            DocumentVersion.document_id.in_(auth_doc_ids),
                            DocumentVersion.version_number == version_number,
                        )
                    ).all()
                )
            else:
                target_version_ids = [d.latest_version_id for d in authorized_docs if d.latest_version_id]

            if not target_version_ids:
                return GlobalRetrievalResult(
                    status="insufficient_evidence",
                    god_mode=god_mode,
                    documents_searched=len(authorized_docs),
                    rrf_k=rrf_k,
                    latency_ms=(time.perf_counter() - t_start) * 1000,
                )

            # 1. Dense Vector Search (strictly pre-filtered by authorization!)
            query_vec = embedding_service.embed_query(question)
            dialect = db.bind.dialect.name if db.bind is not None else "postgresql"
            from app.db.session import has_pgvector_cached

            use_pgvector = dialect == "postgresql" and has_pgvector_cached()
            backend = "pgvector" if use_pgvector else ("postgres_cosine" if dialect == "postgresql" else "local_cosine")

            dense_ranked: list[tuple[float, DocumentChunk, Document, DocumentVersion | None]] = []
            if use_pgvector:
                distance = Embedding.vector.cosine_distance(query_vec).label("distance")
                stmt = (
                    select(DocumentChunk, Document, DocumentVersion, distance)
                    .join(Embedding, Embedding.chunk_id == DocumentChunk.id)
                    .join(Document, Document.id == DocumentChunk.document_id)
                    .outerjoin(DocumentVersion, DocumentVersion.id == DocumentChunk.version_id)
                    .where(
                        DocumentChunk.document_id.in_(auth_doc_ids),
                        DocumentChunk.version_id.in_(target_version_ids),
                        *([Document.organization_id == organization_id] if organization_id is not None else []),
                    )
                    .order_by(distance.asc())
                    .limit(dense_limit)
                )
                for chunk, doc, ver, dist in db.execute(stmt).all():
                    vec_score = max(0.0, min(1.0, 1.0 - float(dist)))
                    if vec_score >= threshold * 0.65:
                        dense_ranked.append((vec_score, chunk, doc, ver))
            else:
                stmt = (
                    select(DocumentChunk, Document, DocumentVersion, Embedding)
                    .join(Embedding, Embedding.chunk_id == DocumentChunk.id)
                    .join(Document, Document.id == DocumentChunk.document_id)
                    .outerjoin(DocumentVersion, DocumentVersion.id == DocumentChunk.version_id)
                    .where(
                        DocumentChunk.document_id.in_(auth_doc_ids),
                        DocumentChunk.version_id.in_(target_version_ids),
                        *([Document.organization_id == organization_id] if organization_id is not None else []),
                    )
                )
                for chunk, doc, ver, emb in db.execute(stmt).all():
                    vec_score = _cosine_similarity(query_vec, emb.vector)
                    if vec_score >= threshold * 0.65:
                        dense_ranked.append((vec_score, chunk, doc, ver))
                dense_ranked.sort(key=lambda item: item[0], reverse=True)
                dense_ranked = dense_ranked[:dense_limit]

            # 2. Sparse Keyword / Full-Text Search (strictly pre-filtered by authorization!)
            sparse_ranked: list[tuple[float, DocumentChunk, Document, DocumentVersion | None]] = []
            if hybrid_enabled:
                sparse_ranked = self._run_sparse_search(
                    db,
                    question=question,
                    auth_doc_ids=auth_doc_ids,
                    target_version_ids=target_version_ids,
                    organization_id=organization_id,
                    dialect=dialect,
                    limit=sparse_limit,
                )

            # 3. Reciprocal Rank Fusion (RRF): sum(1 / (k + rank))
            fused: dict[str, dict[str, Any]] = {}
            for rank_idx, (d_score, chunk, doc, ver) in enumerate(dense_ranked, start=1):
                fused[chunk.id] = {
                    "chunk": chunk,
                    "doc": doc,
                    "ver": ver,
                    "dense_rank": rank_idx,
                    "dense_score": d_score,
                    "sparse_rank": None,
                    "sparse_score": 0.0,
                    "rrf_score": 1.0 / (rrf_k + rank_idx),
                    "sources": ["dense"],
                }

            for rank_idx, (s_score, chunk, doc, ver) in enumerate(sparse_ranked, start=1):
                entry = fused.get(chunk.id)
                if entry is None:
                    fused[chunk.id] = {
                        "chunk": chunk,
                        "doc": doc,
                        "ver": ver,
                        "dense_rank": None,
                        "dense_score": 0.0,
                        "sparse_rank": rank_idx,
                        "sparse_score": s_score,
                        "rrf_score": 1.0 / (rrf_k + rank_idx),
                        "sources": ["sparse"],
                    }
                else:
                    entry["sparse_rank"] = rank_idx
                    entry["sparse_score"] = s_score
                    entry["rrf_score"] += 1.0 / (rrf_k + rank_idx)
                    entry["sources"].append("sparse")

            # Filter out weak noise candidates unless matched by sparse/exact search or strong dense score
            candidates = [
                item
                for item in fused.values()
                if len((item["chunk"].content or "").strip()) >= 15
                and (item["dense_score"] >= threshold or item["sparse_rank"] is not None)
            ]
            candidates.sort(
                key=lambda item: (item["rrf_score"], item["dense_score"], item["sparse_score"]),
                reverse=True,
            )

            # 4. Deduplicate, respect multi-doc diversity & enforce context token budget
            selected: list[dict[str, Any]] = []
            seen_texts: list[str] = []
            per_doc_counts: dict[str, int] = {}
            max_per_doc = 4 if (god_mode and len(authorized_docs) > 1 and not document_ids) else (3 if len(authorized_docs) > 1 and not document_ids else k)
            used_chars = 0

            def _try_pick(item: dict[str, Any], *, enforce_doc_cap: bool) -> bool:
                nonlocal used_chars
                if len(selected) >= k:
                    return False
                chunk = item["chunk"]
                doc = item["doc"]
                if not authorization_service.is_document_accessible(doc, user_id=user_id):
                    return False
                if enforce_doc_cap and per_doc_counts.get(doc.id, 0) >= max_per_doc:
                    return False
                if any(_token_jaccard(chunk.content, prev) >= 0.80 for prev in seen_texts):
                    return False
                if used_chars > 0 and used_chars + len(chunk.content) > char_budget:
                    return False
                selected.append(item)
                seen_texts.append(chunk.content)
                per_doc_counts[doc.id] = per_doc_counts.get(doc.id, 0) + 1
                used_chars += len(chunk.content)
                return True

            for item in candidates:
                _try_pick(item, enforce_doc_cap=True)
            if len(selected) < k:
                picked_ids = {item["chunk"].id for item in selected}
                for item in candidates:
                    if item["chunk"].id not in picked_ids:
                        _try_pick(item, enforce_doc_cap=False)

            sources: list[SourceReference] = []
            chunk_texts: list[str] = []
            contributing: list[str] = []
            chunk_ranks: list[dict[str, Any]] = []

            for final_rank, item in enumerate(selected, start=1):
                chunk = item["chunk"]
                doc = item["doc"]
                ver = item["ver"]
                safe_text, _injected = prompt_injection_detector.sanitize_document_chunk(
                    chunk.content,
                    db=db,
                    conversation_id=conversation_id,
                    organization_id=organization_id,
                    user_id=user_id,
                )
                doc_name = doc.document_name or doc.filename
                if doc_name not in contributing:
                    contributing.append(doc_name)
                # Report honest display score (dense similarity when available, else lexical match indicator)
                display_score = item["dense_score"] if item["dense_score"] > 0 else min(0.85, 0.45 + 0.1 * (1.0 / (item["sparse_rank"] or 1)))
                match_label, reliability_note = _classify_match_label(display_score)
                ver_num = ver.version_number if ver else (doc.latest_version_number or 1)
                ver_id = ver.id if ver else (chunk.version_id or doc.latest_version_id)
                excerpt = safe_text[:340] + ("..." if len(safe_text) > 340 else "")

                sources.append(
                    SourceReference(
                        document_id=doc.id,
                        filename=doc_name,
                        version_id=ver_id,
                        version_number=ver_num,
                        version_label=f"V{ver_num}",
                        chunk_id=chunk.id,
                        chunk_index=chunk.chunk_index,
                        page_number=chunk.page_number,
                        section_title=chunk.section_title,
                        score=round(display_score, 4),
                        match_label=match_label,
                        reliability_note=reliability_note,
                        excerpt=excerpt,
                        snippet=excerpt,
                    )
                )
                chunk_texts.append(safe_text)
                chunk_ranks.append(
                    {
                        "chunk_id": chunk.id,
                        "document": doc_name,
                        "dense_rank": item["dense_rank"],
                        "sparse_rank": item["sparse_rank"],
                        "final_rank": final_rank,
                        "rrf_score": round(item["rrf_score"], 5),
                        "sources": item["sources"],
                    }
                )

            elapsed_ms = (time.perf_counter() - t_start) * 1000
            top_sim = sources[0].score if sources else 0.0
            status = "ok" if sources else "insufficient_evidence"
            mode_label = "god_mode_hybrid_rrf" if god_mode else ("hybrid_rrf" if hybrid_enabled else "dense_only")

            logger.info(
                "global_rag_completed mode=%s docs_searched=%d dense=%d sparse=%d fused=%d selected=%d contributing=%s top_sim=%.3f backend=%s latency_ms=%.1f",
                mode_label,
                len(authorized_docs),
                len(dense_ranked),
                len(sparse_ranked),
                len(fused),
                len(sources),
                contributing,
                top_sim,
                backend,
                elapsed_ms,
            )

            return GlobalRetrievalResult(
                sources=sources,
                chunk_texts=chunk_texts,
                retrieval_backend=backend,
                retrieval_mode=mode_label,
                god_mode=god_mode,
                documents_searched=len(authorized_docs),
                contributing_documents=contributing,
                top_similarity=top_sim,
                dense_count=len(dense_ranked),
                sparse_count=len(sparse_ranked),
                candidates_fused=len(fused),
                rrf_k=rrf_k,
                chunk_ranks=chunk_ranks,
                latency_ms=elapsed_ms,
                status=status,
            )
        except RetrievalError:
            raise
        except Exception as exc:
            logger.exception("Global document retrieval failed: %s", exc)
            raise RetrievalError(str(exc)) from exc


global_document_retriever = GlobalDocumentRetriever()
context_validator = ContextValidator()
