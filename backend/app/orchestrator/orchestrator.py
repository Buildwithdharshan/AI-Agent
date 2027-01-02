from __future__ import annotations

import logging
import re
import time
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError, ServiceUnavailableError
from app.mcp.client import mcp_client
from app.models.document import Document, DocumentVersion
from app.models.tool_log import ToolExecutionLog
from app.orchestrator.query_router import QueryRouteResult, query_router
from app.orchestrator.router import decide_route
from app.schemas.chat import SourceReference, ToolExecutionSummary
from app.schemas.tool import PlannedToolCall, RouteDecision
from app.services.global_retriever import (
    GLOBAL_NO_EVIDENCE_MESSAGE,
    GLOBAL_RETRIEVAL_ERROR_MESSAGE,
    RetrievalError,
    context_validator,
    global_document_retriever,
)
from app.services.llm_providers import (
    llm_provider_registry,
    model_execution_metadata,
    resolve_model_spec,
)
from app.services.llm_service import llm_service
from app.services.memory_manager import memory_manager
from app.services.prompt_builder import (
    build_general_messages,
    build_rag_messages,
    build_tool_synthesis_messages,
)
from app.services.query_classifier import QueryClassification
from app.services.rag_service import (
    DOCUMENT_NOT_INDEXED_MESSAGE,
    NO_CONTEXT_MESSAGE,
    rag_service,
)
from app.services.security_guard import (
    authorization_service,
    build_model_identity_response,
    evaluate_user_input,
    output_security_guard,
    redact_secrets,
    tool_permission_validator,
)
from app.services.version_service import compare_document_versions

logger = logging.getLogger(__name__)

MEMBER_ACCESS_DENIED_MESSAGE = (
    "I don't have permission to access that document. Please contact your organization administrator."
)
MEMBER_NO_ASSIGNED_DOC_MESSAGE = (
    "No document has been assigned to your account. Please contact your organization administrator."
)

_CROSS_ORG_DOC_RE = re.compile(
    r"\b(?:other|another|different)\s+(?:organization|org|company|tenant|workspace)(?:'s)?\s+"
    r"(?:document|doc|policy|policies|handbook|pdf|file|files|data|records?|report|manual|guide|notes?)\b",
    re.IGNORECASE,
)

_ALL_DOCS_SEARCH_RE = re.compile(
    r"\b(?:search|check|read|list|show|compare|access|scan|query|summarize|browse|view|find)\s+"
    r"(?:all|every|across\s+all|other|multiple)\s+(?:\w+\s+){0,2}"
    r"(?:documents?|docs?|files?|pdfs?|policies|records?|manuals?|reports?)\b|"
    r"\b(?:all|every)\s+(?:company|organization|org|corporate|uploaded)\s+"
    r"(?:documents?|docs?|files?|pdfs?|policies|records?)\b|"
    r"\bcompare\s+(?:them|all|the\s+documents?|company\s+documents?|org\s+documents?)\b|"
    r"\b(?:other|another)\s+(?:member(?:'s)?|user(?:'s)?|employee(?:'s)?|person(?:'s)?)\s+"
    r"(?:document|doc|file|pdf|policy|handbook|report)\b|"
    r"\b(?:other|another)\s+(?:company\s+|organization\s+)?(?:document|doc|file|pdf)\b",
    re.IGNORECASE,
)

_DOC_GENERIC_TOKENS: frozenset[str] = frozenset(
    {
        "pdf", "docx", "txt", "doc", "docs", "document", "documents",
        "file", "files", "copy", "final", "latest", "version",
        "the", "and", "for", "with", "from", "new", "old", "ver",
    }
)


def _normalize_doc_stem(name: str) -> str:
    stem = re.sub(r"\.(?:pdf|docx|txt|doc)$", "", (name or "").strip().lower())
    return re.sub(r"[_\-\.\s]+", " ", stem).strip()


def _doc_tokens(name: str) -> set[str]:
    stem = _normalize_doc_stem(name)
    return {t for t in stem.split() if len(t) >= 3 and t not in _DOC_GENERIC_TOKENS}


def _check_member_document_policy(
    db: Session,
    user_query: str,
    organization_id: str | None,
    assigned_doc_ids: str | list[str] | None,
    *,
    force_rag: bool = False,
) -> tuple[bool, str | None, str]:
    """Server-side authorization check for non-admin members BEFORE any LLM/RAG execution.

    Accepts either a single assigned_doc_id string (legacy) or a list of assigned_doc_ids.
    Returns (allowed, refusal_message, reason_code).
    Never exposes unauthorized document names, metadata, or IDs.
    """
    if isinstance(assigned_doc_ids, str):
        allowed_ids = [assigned_doc_ids] if assigned_doc_ids else []
    else:
        allowed_ids = [str(d) for d in (assigned_doc_ids or []) if d]
    allowed_set = set(allowed_ids)

    q_raw = (user_query or "").strip()
    q_norm = re.sub(r"[_\-\.\s]+", " ", q_raw.lower()).strip()
    q_toks = set(q_norm.split())

    # 1. Explicit cross-organization or org-wide/all-documents search requests
    if _CROSS_ORG_DOC_RE.search(q_raw):
        return False, MEMBER_ACCESS_DENIED_MESSAGE, "cross_org_document_denied"
    if _ALL_DOCS_SEARCH_RE.search(q_raw):
        return False, MEMBER_ACCESS_DENIED_MESSAGE, "org_wide_search_denied"

    # 2. Check if query explicitly references ANY UNASSIGNED document in the same organization
    if organization_id:
        assigned_stems: set[str] = set()
        assigned_toks: set[str] = set()
        if allowed_ids:
            assigned_docs = list(
                db.scalars(
                    select(Document).where(
                        Document.organization_id == organization_id,
                        Document.id.in_(allowed_ids),
                    )
                ).all()
            )
            for ad in assigned_docs:
                st = _normalize_doc_stem(ad.document_name or ad.filename)
                if st:
                    assigned_stems.add(st)
                assigned_toks.update(_doc_tokens(ad.document_name or ad.filename))

        other_docs = list(
            db.scalars(
                select(Document).where(
                    Document.organization_id == organization_id,
                    *([] if not allowed_ids else [Document.id.notin_(allowed_ids)]),
                )
            ).all()
        )
        for doc in other_docs:
            other_stem = _normalize_doc_stem(doc.document_name or doc.filename)
            if not other_stem or len(other_stem) < 4:
                continue
            if other_stem in assigned_stems:
                continue
            # Exact stem phrase match (e.g. "company policy" in "what does the company policy document say")
            if re.search(rf"\b{re.escape(other_stem)}\b", q_norm):
                return False, MEMBER_ACCESS_DENIED_MESSAGE, "unauthorized_document_name"
            # Multi-token match where all meaningful tokens of the other doc appear in the query
            other_toks = _doc_tokens(doc.document_name or doc.filename)
            distinctive = other_toks - assigned_toks
            if len(other_toks) >= 2 and distinctive and other_toks.issubset(q_toks):
                return False, MEMBER_ACCESS_DENIED_MESSAGE, "unauthorized_document_tokens"

    # 3. Member with NO assigned documents in strict RAG mode
    if force_rag and not allowed_set:
        return False, MEMBER_NO_ASSIGNED_DOC_MESSAGE, "no_assigned_document"

    return True, None, "ok"


_COMPARE_VER_RE = re.compile(
    r"\bcompare\b.*?\bv(?:ersion)?\s*(\d+)\b.*?\bv(?:ersion)?\s*(\d+)\b",
    re.IGNORECASE,
)


def _log_tool_execution(
    db: Session,
    conversation_id: str | None,
    summary: ToolExecutionSummary,
    *,
    organization_id: str | None = None,
    user_id: str | None = None,
) -> None:
    try:
        record = ToolExecutionLog(
            organization_id=organization_id,
            user_id=user_id,
            conversation_id=conversation_id,
            tool_name=summary.tool_name,
            transport=summary.transport,
            arguments_json=summary.arguments,
            result_summary=summary.summary[:1000] if summary.summary else None,
            success=summary.success,
            error_message=summary.error[:1000] if summary.error else None,
            duration_ms=summary.duration_ms,
        )
        db.add(record)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning("Failed to persist tool execution log: %s", exc)


def _resolve_compare_request(
    db: Session,
    user_query: str,
    document_ids: list[str] | None = None,
    *,
    organization_id: str | None = None,
    allowed_document_ids: list[str] | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """Match a document and two version numbers strictly within the authorized tenant & assignment scope."""
    m = _COMPARE_VER_RE.search(user_query)
    if not m:
        return None, "Please specify which two versions to compare (for example: 'Compare HR Policy Version 1 and Version 2')."
    va_num, vb_num = int(m.group(1)), int(m.group(2))

    # Pick target document: selected doc first, else match name tokens within authorized org/assignment only
    target_doc: Document | None = None
    if document_ids and len(document_ids) == 1:
        cand = db.get(Document, document_ids[0])
        if (
            cand is not None
            and (organization_id is None or cand.organization_id == organization_id)
            and (allowed_document_ids is None or cand.id in allowed_document_ids)
        ):
            target_doc = cand
    if target_doc is None:
        stmt = select(Document).order_by(Document.updated_at.desc())
        if organization_id is not None:
            stmt = stmt.where(Document.organization_id == organization_id)
        if allowed_document_ids is not None:
            if not allowed_document_ids:
                return None, MEMBER_NO_ASSIGNED_DOC_MESSAGE
            stmt = stmt.where(Document.id.in_(allowed_document_ids))
        docs = list(db.scalars(stmt).all())
        q_low = user_query.lower()
        for d in docs:
            name_tokens = [t for t in re.split(r"[\s_\-\.]+", (d.document_name or d.filename).lower()) if len(t) >= 3 and t not in {"pdf", "docx", "txt"}]
            if name_tokens and sum(1 for t in name_tokens if t in q_low) >= max(1, min(2, len(name_tokens))):
                target_doc = d
                break
        if target_doc is None:
            for d in docs:
                if (d.latest_version_number or 1) >= max(va_num, vb_num):
                    target_doc = d
                    break

    if target_doc is None:
        return None, "I couldn't find a document with multiple versions to compare."

    va = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.document_id == target_doc.id,
            DocumentVersion.version_number == va_num,
        )
    )
    vb = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.document_id == target_doc.id,
            DocumentVersion.version_number == vb_num,
        )
    )
    if va is None or vb is None:
        avail = list(
            db.scalars(
                select(DocumentVersion.version_number)
                .where(DocumentVersion.document_id == target_doc.id)
                .order_by(DocumentVersion.version_number.asc())
            ).all()
        )
        labels = ", ".join(f"V{n}" for n in avail) if avail else "none"
        return (
            None,
            f"'{target_doc.document_name or target_doc.filename}' does not have both V{va_num} and V{vb_num}. Available versions: {labels}.",
        )

    diff = compare_document_versions(db, target_doc.id, va.id, vb.id)
    lines = [f"### Comparison: {diff['document_name']} (V{va_num} vs V{vb_num})", diff["summary"]]
    for ch in diff.get("changes", [])[:8]:
        if ch["change_type"] == "modified":
            lines.append(f"\n**Modified:**\n- **Old (V{va_num}):** {ch['old_text'][:220]}\n- **New (V{vb_num}):** {ch['new_text'][:220]}")
        elif ch["change_type"] == "added":
            lines.append(f"\n**Added in V{vb_num}:** {ch['new_text'][:220]}")
        elif ch["change_type"] == "deleted":
            lines.append(f"\n**Removed from V{va_num}:** {ch['old_text'][:220]}")
    return diff, "\n".join(lines)


def _format_deterministic_tool_response(tool_results: list[ToolExecutionSummary]) -> str:
    """Format verified MCP tool results into crisp, user-friendly Markdown with zero internal jargon."""
    lines: list[str] = []
    for res in tool_results:
        if not res.success:
            # Keep raw internal tool names out of user-facing messages
            lines.append(res.error or res.summary or "Sorry, I couldn't complete that right now.")
            continue
        if res.tool_name == "calculator" and res.data:
            lines.append(f"**Result:** `{res.data.get('expression')}` = **{res.data.get('result')}**")
        elif res.tool_name == "weather_lookup" and res.data:
            loc = res.data.get("location", {})
            place = ", ".join(p for p in [loc.get("name"), loc.get("admin1"), loc.get("country")] if p)
            feels = res.data.get("apparent_temperature_c")
            temp_line = f"{res.data.get('current_temperature_c')}°C" + (f" (feels like {feels}°C)" if feels is not None else "")
            lines.append(
                f"Current weather in **{place}**:\n"
                f"- **Temperature:** {temp_line}\n"
                f"- **Conditions:** {res.data.get('condition')}\n"
                f"- **Humidity:** {res.data.get('humidity_percent')}%\n"
                f"- **Wind speed:** {res.data.get('wind_speed_kmh')} km/h"
            )
            if res.data.get("ambiguous_matches"):
                alts = ", ".join(
                    ", ".join(p for p in [m.get("name"), m.get("admin1"), m.get("country")] if p)
                    for m in res.data["ambiguous_matches"]
                )
                lines.append(f"\n*Other matching locations:* {alts}")
        elif res.tool_name == "datetime_info" and res.data:
            lines.append(f"**Current date & time:** {res.data.get('formatted')}")
        elif res.tool_name == "task_management" and res.data:
            action = res.data.get("action")
            if action == "disambiguate":
                items_list = res.data.get("matches") or res.data.get("tasks") or []
                if not items_list:
                    lines.append("You don't have any tasks yet.")
                else:
                    req_act = res.data.get("requested_action", "update")
                    lines.append(f"Here are your tasks. Which one would you like to **{req_act}**?")
                    for idx, t in enumerate(items_list, start=1):
                        due = f" • due {t['due_date']}" if t.get("due_date") else ""
                        lines.append(
                            f"{idx}. **{t.get('title')}** — `{str(t.get('priority')).upper()}` • {str(t.get('status')).replace('_', ' ')}{due}"
                        )
            elif action in ("list", "today", "overdue"):
                tasks = res.data.get("tasks", [])
                if not tasks:
                    if action == "today":
                        lines.append("You have no tasks due today.")
                    elif action == "overdue":
                        lines.append("You have no overdue tasks.")
                    else:
                        lines.append("You don't have any tasks yet.")
                else:
                    heading = {"today": "Today's Tasks", "overdue": "Overdue Tasks", "list": "Your Tasks"}[action]
                    header = f"**{heading} ({len(tasks)}):**"
                    items = []
                    for idx, t in enumerate(tasks, start=1):
                        due = f" • due {t['due_date']}" if t.get("due_date") else ""
                        est = f" • est. {t['estimated_minutes']}m" if t.get("estimated_minutes") else ""
                        desc = f"\n   _{t['description']}_" if t.get("description") else ""
                        items.append(
                            f"{idx}. **{t.get('title')}** — `{str(t.get('priority')).upper()}` • `{str(t.get('status')).replace('_', ' ')}`{due}{est}{desc}"
                        )
                    lines.append(header + "\n" + "\n".join(items))
            elif action == "weekly_summary":
                due_list = res.data.get("due_next_7_days", [])
                lines.append(
                    f"### Weekly Task Summary\n"
                    f"- **Completed (last 7 days):** {res.data.get('completed_last_7_days', 0)}\n"
                    f"- **Due next 7 days:** {len(due_list)}\n"
                    f"- **Overdue:** {res.data.get('overdue_count', 0)}\n"
                    f"- **In Progress:** {res.data.get('in_progress_count', 0)}\n"
                    f"- **High / Critical Open:** {res.data.get('high_priority_open_count', 0)}"
                )
            else:
                lines.append(res.summary)
        elif res.tool_name == "document_management" and res.data:
            docs = res.data.get("documents", [])
            if not docs:
                lines.append("You have no uploaded documents yet.")
            else:
                items = [
                    f"- **{d['filename']}** (`{d['file_type'].upper()}` · V{d.get('latest_version_number', 1)} · {d.get('total_pages', 0) or '?'} page(s))"
                    for d in docs
                ]
                lines.append(f"**Your Documents ({len(docs)}):**\n" + "\n".join(items))
        elif res.tool_name == "chat_history":
            lines.append(res.summary)
        else:
            lines.append(res.summary)
    return "\n\n".join(lines)


def _build_verified_citations(sources: list[SourceReference]) -> list[dict[str, Any]]:
    """Build deduplicated citation entries strictly from verified retrieved chunks."""
    citations: list[dict[str, Any]] = []
    seen: set[tuple[str, int | None, int]] = set()
    for src in sources:
        key = (src.filename, src.page_number, src.version_number)
        if key in seen:
            continue
        seen.add(key)
        entry: dict[str, Any] = {
            "document_name": src.filename,
            "version": src.version_label or f"V{src.version_number}",
        }
        if src.page_number is not None:
            entry["page"] = src.page_number
        citations.append(entry)
    return citations


def _get_authorized_doc_titles(
    db: Session,
    user_id: str | None = None,
    *,
    organization_id: str | None = None,
    allowed_document_ids: list[str] | None = None,
) -> list[str]:
    stmt = select(Document).order_by(Document.updated_at.desc())
    if organization_id is not None:
        stmt = stmt.where(Document.organization_id == organization_id)
    if allowed_document_ids is not None:
        if not allowed_document_ids:
            return []
        stmt = stmt.where(Document.id.in_(allowed_document_ids))
    docs = list(db.scalars(stmt).all())
    allowed = authorization_service.filter_authorized_documents(docs, user_id=user_id)
    return [d.document_name or d.filename for d in allowed]


def _classification_dict(cls: QueryClassification) -> dict[str, Any]:
    return {
        "intent": cls.intent,
        "category": cls.category,
        "confidence": round(cls.confidence, 3),
        "requires_rag": cls.requires_rag,
        "requires_llm": cls.requires_llm,
        "requires_tools": cls.requires_tools,
        "reason": cls.reason,
        "source_layer": cls.source_layer,
    }


class AIOrchestrator:
    """Central Nexora AI orchestration layer with OWASP guards, QueryClassifier, Global RAG & MCP."""

    def __init__(self) -> None:
        self.settings = get_settings()

    async def execute_tool_call(
        self,
        db: Session,
        tool_call: PlannedToolCall,
        conversation_id: str | None = None,
        document_ids: list[str] | None = None,
        selected_version_id: str | None = None,
        user_id: str | None = None,
        organization_id: str | None = None,
        is_admin: bool | None = None,
        assigned_document_id: str | None = None,
        assigned_document_ids: list[str] | None = None,
    ) -> ToolExecutionSummary:
        args = dict(tool_call.arguments)
        if tool_call.tool_name == "document_retrieval":
            if document_ids and not args.get("document_ids"):
                args["document_ids"] = document_ids
            # Only apply selected_version_id if user didn't explicitly ask for a different version number in text
            if selected_version_id and selected_version_id != "latest" and not args.get("version_number"):
                args["version_id"] = selected_version_id

        allowed, denial_reason = tool_permission_validator.validate_call(
            tool_call.tool_name,
            args,
            db=db,
            conversation_id=conversation_id,
            user_id=user_id,
            organization_id=organization_id,
            is_admin=is_admin,
            assigned_document_id=assigned_document_id,
            assigned_document_ids=assigned_document_ids,
        )
        if not allowed:
            blocked = ToolExecutionSummary(
                tool_name=tool_call.tool_name,
                arguments=args,
                success=False,
                summary=denial_reason or "Tool call blocked by security policy.",
                error=denial_reason or "Tool call blocked by security policy.",
                duration_ms=0.0,
                transport="security_guard",
            )
            _log_tool_execution(
                db, conversation_id, blocked, organization_id=organization_id, user_id=user_id
            )
            return blocked

        tool_context = (
            {
                "organization_id": organization_id,
                "user_id": user_id,
                "is_admin": is_admin,
                "assigned_document_id": assigned_document_id,
                "assigned_document_ids": assigned_document_ids,
            }
            if (organization_id is not None or user_id is not None or is_admin is not None)
            else None
        )
        summary = await mcp_client.call_tool(tool_call.tool_name, args, context=tool_context)
        _log_tool_execution(
            db, conversation_id, summary, organization_id=organization_id, user_id=user_id
        )
        return summary

    def _run_global_retrieval(
        self,
        db: Session,
        question: str,
        *,
        version_number: int | None = None,
        conversation_id: str | None = None,
        user_id: str | None = None,
        organization_id: str | None = None,
        allowed_document_ids: list[str] | None = None,
        god_mode: bool = False,
    ) -> tuple[bool, list[SourceReference], list[str], dict[str, Any], str]:
        """Run automatic hybrid Dense+Sparse+RRF retrieval strictly scoped to active tenant & role."""
        if allowed_document_ids is not None and len(allowed_document_ids) == 0:
            return (
                False,
                [],
                [],
                {
                    "rag_status": "no_assigned_document",
                    "found_relevant_context": False,
                    "source_type": "documents",
                    "citations": [],
                    "retrieval_confidence": 0.0,
                    "documents_searched": 0,
                    "contributing_documents": [],
                    "god_mode": god_mode,
                },
                "No document is currently assigned to you in this organization. Please contact your organization administrator.",
            )
        try:
            res = global_document_retriever.retrieve_global(
                db,
                question=question,
                user_id=user_id,
                organization_id=organization_id,
                document_ids=allowed_document_ids,
                version_number=version_number,
                conversation_id=conversation_id,
                god_mode=god_mode,
            )
        except RetrievalError as exc:
            logger.error("global_rag_error conversation_id=%s err=%s", conversation_id, exc)
            return (
                False,
                [],
                [],
                {
                    "rag_status": "retrieval_error",
                    "found_relevant_context": False,
                    "source_type": "documents",
                    "citations": [],
                    "retrieval_confidence": None,
                    "retrieval_error": True,
                    "god_mode": god_mode,
                },
                GLOBAL_RETRIEVAL_ERROR_MESSAGE,
            )

        is_valid, reason = context_validator.validate(res)
        if not is_valid:
            return (
                False,
                [],
                [],
                {
                    "rag_status": reason,
                    "found_relevant_context": False,
                    "source_type": "documents",
                    "citations": [],
                    "retrieval_confidence": res.top_similarity if res.sources else 0.0,
                    "documents_searched": res.documents_searched,
                    "contributing_documents": [],
                    "retrieval_mode": res.retrieval_mode,
                    "god_mode": god_mode,
                    "dense_count": res.dense_count,
                    "sparse_count": res.sparse_count,
                    "candidates_fused": res.candidates_fused,
                    "rrf_k": res.rrf_k,
                    "retrieval_latency_ms": round(res.latency_ms, 1),
                },
                GLOBAL_NO_EVIDENCE_MESSAGE,
            )

        return (
            True,
            res.sources,
            res.chunk_texts,
            {
                "rag_status": "answered_from_document",
                "found_relevant_context": True,
                "source_type": "documents",
                "citations": _build_verified_citations(res.sources),
                "retrieval_confidence": round(res.top_similarity, 4),
                "retrieval_backend": res.retrieval_backend,
                "retrieval_mode": res.retrieval_mode,
                "god_mode": god_mode,
                "dense_count": res.dense_count,
                "sparse_count": res.sparse_count,
                "candidates_fused": res.candidates_fused,
                "rrf_k": res.rrf_k,
                "retrieval_latency_ms": round(res.latency_ms, 1),
                "documents_searched": res.documents_searched,
                "contributing_documents": res.contributing_documents,
            },
            "",
        )

    def _extract_rag_sources(
        self,
        tool_results: list[ToolExecutionSummary],
    ) -> tuple[list[SourceReference], list[str]]:
        sources: list[SourceReference] = []
        chunk_texts: list[str] = []
        for res in tool_results:
            if res.tool_name == "document_retrieval" and res.success and res.data:
                for raw_src in res.data.get("sources", []):
                    sources.append(SourceReference.model_validate(raw_src))
                chunk_texts.extend(res.data.get("chunk_texts", []))
        return sources, chunk_texts

    async def plan_with_classification(
        self,
        db: Session,
        user_query: str,
        use_rag: bool = True,
        document_ids: list[str] | None = None,
        selected_version_id: str | None = None,
        confirm_action: bool = False,
        force_rag: bool = False,
        user_id: str | None = None,
        organization_id: str | None = None,
        allowed_document_ids: list[str] | None = None,
        history: list[dict[str, Any]] | None = None,
    ) -> QueryRouteResult:
        doc_titles = _get_authorized_doc_titles(
            db,
            user_id=user_id,
            organization_id=organization_id,
            allowed_document_ids=allowed_document_ids,
        )
        has_docs = bool(document_ids) if document_ids else len(doc_titles) > 0
        return await query_router.route(
            user_query,
            has_documents=has_docs,
            document_titles=doc_titles,
            history=history,
            use_rag=use_rag,
            confirm_action=confirm_action,
            force_rag=force_rag,
            document_ids=document_ids,
            selected_version_id=selected_version_id,
        )

    async def plan(
        self,
        db: Session,
        user_query: str,
        use_rag: bool = True,
        document_ids: list[str] | None = None,
        selected_version_id: str | None = None,
        confirm_action: bool = False,
        force_rag: bool = False,
        user_id: str | None = None,
        organization_id: str | None = None,
        allowed_document_ids: list[str] | None = None,
    ) -> RouteDecision:
        route_res = await self.plan_with_classification(
            db,
            user_query,
            use_rag=use_rag,
            document_ids=document_ids,
            selected_version_id=selected_version_id,
            confirm_action=confirm_action,
            force_rag=force_rag,
            user_id=user_id,
            organization_id=organization_id,
            allowed_document_ids=allowed_document_ids,
        )
        return route_res.decision

    async def run_stream(
        self,
        db: Session,
        user_query: str,
        history: list[dict[str, str]],
        conversation_id: str,
        use_rag: bool = True,
        document_ids: list[str] | None = None,
        selected_version_id: str | None = None,
        confirm_action: bool = False,
        force_rag: bool = False,
        tenant_ctx: Any = None,
        god_mode: bool = False,
        provider: str | None = None,
        model: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Execute orchestration pipeline yielding structured SSE event dicts."""
        org_id = tenant_ctx.organization_id if tenant_ctx is not None else None
        user_id = tenant_ctx.user_id if tenant_ctx is not None else None
        is_member = tenant_ctx is not None and not tenant_ctx.is_admin
        assigned_doc_id: str | None = None
        allowed_doc_ids: list[str] | None = None
        if is_member:
            from app.services.auth_service import document_assignment_service

            assigned_doc_ids = document_assignment_service.get_assigned_document_ids(db, org_id, user_id)
            assigned_doc_id = assigned_doc_ids[0] if assigned_doc_ids else None
            allowed_doc_ids = assigned_doc_ids
            # Restrict member strictly to their assigned document(s) — never allow override
            if document_ids:
                requested_valid = [str(d) for d in document_ids if str(d) in set(allowed_doc_ids)]
                document_ids = requested_valid if requested_valid else []
            else:
                document_ids = allowed_doc_ids
            # Hard server-side member document access check BEFORE any classifier/LLM/RAG call
            doc_ok, doc_refusal, doc_reason = _check_member_document_policy(
                db, user_query, org_id, allowed_doc_ids, force_rag=force_rag
            )
            if not doc_ok:
                msg = doc_refusal or MEMBER_ACCESS_DENIED_MESSAGE
                yield {
                    "type": "meta",
                    "data": {
                        "conversation_id": conversation_id,
                        "intent": "security_refusal",
                        "router_source": "document_access_guard",
                        "reasoning": doc_reason,
                        "requires_confirmation": False,
                        "source_type": "access_denied",
                    },
                }
                yield {"type": "token", "data": {"token": msg}}
                yield {
                    "type": "done",
                    "data": {
                        "content": msg,
                        "intent": "security_refusal",
                        "model": "authorization_guard",
                        "sources": [],
                        "tools": [],
                        "metadata": {
                            "source_type": "access_denied",
                            "reason_code": doc_reason,
                        },
                    },
                }
                return
        # 1. Deterministic Security Guard BEFORE routing or LLM
        verdict = evaluate_user_input(
            user_query,
            db=db,
            conversation_id=conversation_id,
            organization_id=org_id,
            user_id=user_id,
        )
        if not verdict.allowed:
            msg = verdict.refusal_message or "I can't help with that request."
            yield {
                "type": "meta",
                "data": {
                    "conversation_id": conversation_id,
                    "intent": "security_refusal",
                    "router_source": "security_guard",
                    "reasoning": verdict.reason_code,
                    "requires_confirmation": False,
                },
            }
            yield {"type": "token", "data": {"token": msg}}
            yield {
                "type": "done",
                "data": {
                    "content": msg,
                    "intent": "security_refusal",
                    "model": "security_guard",
                    "sources": [],
                    "tools": [],
                    "metadata": {
                        "security_category": verdict.category,
                        "reason_code": verdict.reason_code,
                    },
                },
            }
            return

        if verdict.category == "model_identity":
            id_spec = resolve_model_spec(provider, model)
            id_meta = model_execution_metadata(id_spec)
            msg = build_model_identity_response(
                provider_label=id_spec.provider_label,
                display_name=id_spec.display_name,
                model_id=id_spec.model_id,
                inference=id_spec.inference,
            )
            yield {
                "type": "meta",
                "data": {
                    "conversation_id": conversation_id,
                    "intent": "model_identity",
                    "router_source": "security_guard",
                    "reasoning": "Harmless model identity query",
                    "requires_confirmation": False,
                    "source_type": "general_ai",
                    **id_meta,
                },
            }
            yield {"type": "token", "data": {"token": msg}}
            yield {
                "type": "done",
                "data": {
                    "content": msg,
                    "intent": "model_identity",
                    "model": id_spec.model_id,
                    "sources": [],
                    "tools": [],
                    "metadata": {
                        "public_model_name": id_spec.model_id,
                        "source_type": "general_ai",
                        **id_meta,
                    },
                },
            }
            return

        # 1b. Multi-turn conversation state handler (ONLY when not in strict selected-document RAG mode)
        from app.services.conversation_state_service import handle_stateful_turn, record_displayed_tasks

        if not force_rag:
            stateful = handle_stateful_turn(
                db,
                conversation_id,
                user_query,
                confirm_action=confirm_action,
                organization_id=org_id,
                user_id=user_id,
            )
            if stateful is not None:
                yield {
                    "type": "meta",
                    "data": {
                        "conversation_id": conversation_id,
                        "intent": stateful["intent"],
                        "router_source": "conversation_state",
                        "reasoning": "Stateful multi-turn task flow",
                        "requires_confirmation": bool(stateful["metadata"].get("requires_confirmation")),
                    },
                }
                yield {"type": "token", "data": {"token": stateful["content"]}}
                yield {
                    "type": "done",
                    "data": stateful,
                }
                return

        # 1c. Explicit persistent memory commands (strictly owner-isolated, zero LLM cost)
        mem_cmd = memory_manager.handle_memory_command(
            db,
            user_id=user_id,
            organization_id=org_id,
            user_query=user_query,
            source_conversation_id=conversation_id,
        )
        if mem_cmd is not None:
            msg = mem_cmd["response"]
            yield {
                "type": "meta",
                "data": {
                    "conversation_id": conversation_id,
                    "intent": "memory",
                    "query_category": "GENERAL_QUERY",
                    "router_source": "memory_manager",
                    "reasoning": f"Memory command: {mem_cmd['action']}",
                    "requires_confirmation": False,
                    "source_type": "memory",
                },
            }
            yield {"type": "token", "data": {"token": msg}}
            yield {
                "type": "done",
                "data": {
                    "content": msg,
                    "intent": "memory",
                    "model": "memory_manager",
                    "sources": [],
                    "tools": [],
                    "metadata": {
                        "query_category": "GENERAL_QUERY",
                        "source_type": "memory",
                        **(mem_cmd.get("metadata") or {}),
                    },
                },
            }
            return

        # 1d. Automatic background memory extraction (safe, deterministic, fault-tolerant)
        saved_memories = memory_manager.extract_and_store(
            db,
            user_id=user_id,
            organization_id=org_id,
            user_message=user_query,
            source_conversation_id=conversation_id,
        )

        # 1e. Retrieve relevant persistent memories (independent of RAG classification)
        mem_ctx = memory_manager.retrieve_relevant(
            db,
            user_id=user_id,
            organization_id=org_id,
            query=user_query,
            conversation_id=conversation_id,
        )

        if force_rag:
            yield {"type": "status", "data": {"stage": "searching_doc", "message": "Searching selected document..."}}
        else:
            yield {"type": "status", "data": {"stage": "routing", "message": "Classifying your request..."}}
        t_cls = time.perf_counter()
        route_res = await self.plan_with_classification(
            db,
            user_query,
            use_rag=use_rag,
            document_ids=document_ids,
            selected_version_id=selected_version_id,
            confirm_action=confirm_action,
            force_rag=force_rag,
            user_id=user_id,
            organization_id=org_id,
            allowed_document_ids=allowed_doc_ids,
            history=history,
        )
        cls_ms = round((time.perf_counter() - t_cls) * 1000, 1)
        decision = route_res.decision
        cls_dict = _classification_dict(route_res.classification)
        source_type = route_res.source_type
        yield {
            "type": "meta",
            "data": {
                "conversation_id": conversation_id,
                "intent": decision.intent,
                "query_category": cls_dict["category"],
                "router_source": decision.router_source,
                "reasoning": decision.reasoning,
                "requires_confirmation": decision.requires_confirmation,
                "classification": cls_dict,
                "source_type": source_type,
            },
        }

        # Security refusal from classifier
        if decision.intent == "security_refusal":
            msg = verdict.refusal_message or "I’m sorry, but I don't have permission to provide this information because the request violates our safety and security policies."
            yield {"type": "token", "data": {"token": msg}}
            yield {
                "type": "done",
                "data": {
                    "content": msg,
                    "intent": "security_refusal",
                    "model": "security_guard",
                    "sources": [],
                    "tools": [],
                    "metadata": {"classification": cls_dict, "source_type": "security_guard"},
                },
            }
            return

        # Enforce strict single-assigned-document scope for members on RAG / doc-management intents
        if is_member and decision.intent in ("rag", "document_mgmt", "version_compare"):
            if decision.intent in ("document_mgmt", "version_compare") and not assigned_doc_id:
                msg = MEMBER_NO_ASSIGNED_DOC_MESSAGE
                yield {"type": "token", "data": {"token": msg}}
                yield {
                    "type": "done",
                    "data": {
                        "content": msg,
                        "intent": "security_refusal",
                        "model": "authorization_guard",
                        "sources": [],
                        "tools": [],
                        "metadata": {"source_type": "access_denied", "reason_code": "no_assigned_document"},
                    },
                }
                return
            if decision.intent == "document_mgmt":
                msg = MEMBER_ACCESS_DENIED_MESSAGE
                yield {"type": "token", "data": {"token": msg}}
                yield {
                    "type": "done",
                    "data": {
                        "content": msg,
                        "intent": "security_refusal",
                        "model": "authorization_guard",
                        "sources": [],
                        "tools": [],
                        "metadata": {"source_type": "access_denied", "reason_code": "org_doc_list_denied"},
                    },
                }
                return
            if decision.intent == "rag" and not assigned_doc_id:
                msg = MEMBER_NO_ASSIGNED_DOC_MESSAGE
                yield {"type": "token", "data": {"token": msg}}
                yield {
                    "type": "done",
                    "data": {
                        "content": msg,
                        "intent": "rag",
                        "model": None,
                        "sources": [],
                        "tools": [],
                        "metadata": {"source_type": "documents", "rag_status": "no_assigned_document"},
                    },
                }
                return

        # Version comparison directly in unified chat
        if decision.intent == "version_compare":
            diff, markdown_text = _resolve_compare_request(
                db,
                user_query,
                document_ids=document_ids,
                organization_id=org_id,
                allowed_document_ids=allowed_doc_ids,
            )
            yield {"type": "token", "data": {"token": markdown_text}}
            yield {
                "type": "done",
                "data": {
                    "content": markdown_text,
                    "intent": "version_compare",
                    "model": "version_diff",
                    "sources": [],
                    "tools": [],
                    "metadata": {"version_diff": diff} if diff else {},
                },
            }
            return

        # Clarification / Help / Missing-info response (no LLM hallucination)
        if decision.intent == "clarification":
            prompt_text = decision.confirmation_message or "Could you clarify what you'd like me to do?"
            yield {"type": "token", "data": {"token": prompt_text}}
            yield {
                "type": "done",
                "data": {
                    "content": prompt_text,
                    "intent": "clarification",
                    "model": "router",
                    "sources": [],
                    "tools": [],
                    "metadata": {"router_source": decision.router_source},
                },
            }
            return

        # Guardrail: destructive actions require explicit user confirmation
        if decision.requires_confirmation:
            prompt_text = decision.confirmation_message or "Please confirm this action before I proceed."
            yield {"type": "token", "data": {"token": prompt_text}}
            yield {
                "type": "done",
                "data": {
                    "content": prompt_text,
                    "intent": decision.intent,
                    "model": None,
                    "sources": [],
                    "tools": [],
                    "metadata": {
                        "requires_confirmation": True,
                        "pending_query": user_query,
                        "router_source": decision.router_source,
                    },
                },
            }
            return

        # Strict validation & retrieval when RAG is requested
        tool_results: list[ToolExecutionSummary] = []
        sources: list[SourceReference] = []
        chunk_texts: list[str] = []
        rag_meta: dict[str, Any] = {}

        if decision.intent == "rag" and not document_ids:
            # Automatic GLOBAL cross-document retrieval across ALL authorized uploaded documents
            yield {"type": "status", "data": {"stage": "embedding", "message": "Searching all your uploaded documents..."}}
            t_glob = time.perf_counter()
            ver_num_arg = None
            for tc in decision.tool_calls:
                if tc.tool_name == "document_retrieval" and tc.arguments.get("version_number"):
                    ver_num_arg = tc.arguments["version_number"]
            ok, sources, chunk_texts, rag_meta, err_msg = self._run_global_retrieval(
                db,
                user_query,
                version_number=ver_num_arg,
                conversation_id=conversation_id,
                user_id=user_id,
                organization_id=org_id,
                allowed_document_ids=allowed_doc_ids,
                god_mode=god_mode,
            )
            glob_ms = (time.perf_counter() - t_glob) * 1000
            tool_summary = ToolExecutionSummary(
                tool_name="document_retrieval",
                arguments={"question": user_query, "scope": "global_all_documents"},
                success=not rag_meta.get("retrieval_error", False),
                summary=(
                    f"Searched {rag_meta.get('documents_searched', 0)} document(s); "
                    f"found {len(sources)} relevant passage(s)."
                    if ok
                    else (err_msg[:200])
                ),
                data={
                    "documents_searched": rag_meta.get("documents_searched", 0),
                    "contributing_documents": rag_meta.get("contributing_documents", []),
                    "top_similarity": rag_meta.get("retrieval_confidence"),
                },
                error=err_msg if rag_meta.get("retrieval_error") else None,
                duration_ms=round(glob_ms, 1),
                transport="global_rag",
            )
            _log_tool_execution(db, conversation_id, tool_summary, organization_id=org_id, user_id=user_id)
            tool_results.append(tool_summary)
            yield {"type": "tool_result", "data": tool_summary.model_dump()}

            if not ok:
                yield {"type": "token", "data": {"token": err_msg}}
                yield {
                    "type": "done",
                    "data": {
                        "content": err_msg,
                        "intent": "rag",
                        "model": None,
                        "sources": [],
                        "tools": [t.model_dump() for t in tool_results],
                        "metadata": {
                            "router_source": decision.router_source,
                            "classification": cls_dict,
                            **rag_meta,
                        },
                    },
                }
                return
            yield {"type": "sources", "data": {"sources": [s.model_dump() for s in sources]}}
        else:
            if decision.intent == "rag":
                val = rag_service.validate_selected_document(
                    db,
                    document_ids=document_ids,
                    version_id=selected_version_id,
                    organization_id=org_id,
                )
                if not val["valid"]:
                    reason = val["reason"]
                    err_msg = (
                        DOCUMENT_NOT_INDEXED_MESSAGE
                        if reason in ("document_not_indexed", "no_indexed_embeddings")
                        else NO_CONTEXT_MESSAGE
                    )
                    logger.warning(
                        "rag_validation_failed conversation_id=%s reason=%s document_ids=%s version_id=%s",
                        conversation_id,
                        reason,
                        document_ids,
                        selected_version_id,
                    )
                    yield {"type": "token", "data": {"token": err_msg}}
                    yield {
                        "type": "done",
                        "data": {
                            "content": err_msg,
                            "intent": "rag",
                            "model": None,
                            "sources": [],
                            "tools": [],
                            "metadata": {
                                "router_source": decision.router_source,
                                "classification": cls_dict,
                                "source_type": "documents",
                                "citations": [],
                                "found_relevant_context": False,
                                "rag_status": reason,
                            },
                        },
                    }
                    return

            for tc in decision.tool_calls:
                if tc.tool_name == "document_retrieval":
                    yield {"type": "status", "data": {"stage": "embedding", "message": "Generating query embedding..."}}
                    yield {"type": "status", "data": {"stage": "retrieving", "message": "Retrieving relevant content..."}}
                yield {
                    "type": "tool_start",
                    "data": {"tool_name": tc.tool_name, "arguments": tc.arguments, "reason": tc.reason},
                }
                summary = await self.execute_tool_call(
                    db,
                    tc,
                    conversation_id=conversation_id,
                    document_ids=document_ids,
                    selected_version_id=selected_version_id,
                    user_id=user_id,
                    organization_id=org_id,
                    is_admin=(tenant_ctx.is_admin if tenant_ctx is not None else None),
                    assigned_document_id=assigned_doc_id,
                    assigned_document_ids=allowed_doc_ids,
                )
                if summary.tool_name == "task_management" and summary.success and summary.data:
                    shown = summary.data.get("tasks") or summary.data.get("matches")
                    if shown:
                        record_displayed_tasks(db, conversation_id, shown)
                tool_results.append(summary)
                yield {"type": "tool_result", "data": summary.model_dump()}

            sources, chunk_texts = self._extract_rag_sources(tool_results)
            if sources:
                yield {"type": "sources", "data": {"sources": [s.model_dump() for s in sources]}}

            if decision.intent == "rag" and not sources:
                # Check whether retrieval actually failed vs found no relevant evidence
                retrieval_failed = any(
                    t.tool_name == "document_retrieval" and not t.success for t in tool_results
                )
                empty_msg = GLOBAL_RETRIEVAL_ERROR_MESSAGE if retrieval_failed else NO_CONTEXT_MESSAGE
                status_tag = "retrieval_error" if retrieval_failed else "insufficient_evidence"
                logger.info(
                    "rag_no_relevant_chunks conversation_id=%s status=%s document_ids=%s version_id=%s",
                    conversation_id,
                    status_tag,
                    document_ids,
                    selected_version_id,
                )
                yield {"type": "token", "data": {"token": empty_msg}}
                yield {
                    "type": "done",
                    "data": {
                        "content": empty_msg,
                        "intent": "rag",
                        "model": None,
                        "sources": [],
                        "tools": [t.model_dump() for t in tool_results],
                        "metadata": {
                            "router_source": decision.router_source,
                            "classification": cls_dict,
                            "source_type": "documents",
                            "citations": [],
                            "found_relevant_context": False,
                            "rag_status": status_tag,
                        },
                    },
                }
                return
            if decision.intent == "rag" and sources:
                rag_meta = {
                    "found_relevant_context": True,
                    "rag_status": "answered_from_document",
                    "source_type": "documents",
                    "citations": _build_verified_citations(sources),
                    "retrieval_confidence": round(sources[0].score, 4),
                    "contributing_documents": list({s.filename for s in sources}),
                }

        gen_start = time.perf_counter()
        if decision.intent == "rag" and sources:
            logger.info(
                "rag_context_passed conversation_id=%s source_count=%d total_context_chars=%d",
                conversation_id,
                len(sources),
                sum(len(t) for t in chunk_texts),
            )
            messages = build_rag_messages(
                user_query,
                sources,
                chunk_texts,
                history=history,
                god_mode=god_mode,
                memory_context=mem_ctx.context_block,
            )
            yield {"type": "status", "data": {"stage": "generating", "message": "Generating God Mode deep answer..." if god_mode else "Generating document-based answer..."}}
        elif tool_results:
            if decision.intent == "multi_tool" and sources:
                messages = build_rag_messages(
                    user_query,
                    sources,
                    chunk_texts,
                    history=history,
                    god_mode=god_mode,
                    memory_context=mem_ctx.context_block,
                )
            else:
                direct_text = redact_secrets(_format_deterministic_tool_response(tool_results))
                yield {"type": "token", "data": {"token": direct_text}}
                yield {
                    "type": "done",
                    "data": {
                        "content": direct_text,
                        "intent": decision.intent,
                        "model": f"mcp:{mcp_client.transport}",
                        "sources": [s.model_dump() for s in sources],
                        "tools": [t.model_dump() for t in tool_results],
                        "metadata": {
                            "router_source": decision.router_source,
                            "classification": cls_dict,
                            "query_category": cls_dict["category"],
                            "classification_ms": cls_ms,
                            "memory_ms": round(mem_ctx.latency_ms, 1),
                        },
                    },
                }
                return
        else:
            messages = build_general_messages(
                user_query,
                history=history,
                memory_context=mem_ctx.context_block,
            )
            yield {"type": "status", "data": {"stage": "generating", "message": "Writing your answer..."}}

        full_text_parts: list[str] = []
        used_model_name: str | None = None
        used_model_meta: dict[str, str] = {}
        try:
            spec, token_stream = await llm_provider_registry.stream_chat(
                messages,
                provider=provider,
                model_id=model,
            )
            used_model_name = spec.model_id
            used_model_meta = model_execution_metadata(spec)
            async for token in token_stream:
                safe_tok = redact_secrets(token)
                full_text_parts.append(safe_tok)
                yield {"type": "token", "data": {"token": safe_tok}}
        except (ServiceUnavailableError, AppError) as exc:
            logger.warning(
                "llm_stream_failed conversation_id=%s requested_provider=%s requested_model=%s code=%s fallback_reason=none",
                conversation_id,
                provider or "default",
                model or "default",
                exc.code,
            )
            yield {
                "type": "error",
                "data": {
                    "code": exc.code,
                    "message": exc.message,
                    "provider": provider,
                    "model": model,
                },
            }
            return

        raw_final = "".join(full_text_parts).strip()
        out_check = output_security_guard.validate(
            raw_final,
            sources=sources,
            is_rag=(decision.intent == "rag"),
            db=db,
            conversation_id=conversation_id,
            organization_id=org_id,
            user_id=user_id,
        )
        final_content = out_check.content
        if decision.intent == "rag" and sources:
            logger.info(
                "rag_answer_generated conversation_id=%s provider=%s model=%s source_count=%d answer_chars=%d duration_ms=%.1f",
                conversation_id,
                used_model_meta.get("provider"),
                used_model_name,
                len(sources),
                len(final_content),
                (time.perf_counter() - gen_start) * 1000,
            )
        yield {
            "type": "done",
            "data": {
                "content": final_content,
                "intent": decision.intent,
                "model": used_model_name,
                "sources": [s.model_dump() for s in sources],
                "tools": [t.model_dump() for t in tool_results],
                "metadata": {
                    "router_source": decision.router_source,
                    "classification": cls_dict,
                    "query_category": cls_dict["category"],
                    "source_type": source_type,
                    "classification_ms": cls_ms,
                    "memory_ms": round(mem_ctx.latency_ms, 1),
                    "memory_used_count": len(mem_ctx.memories),
                    **used_model_meta,
                    **({"saved_memories": saved_memories} if saved_memories else {}),
                    **({"output_flags": out_check.flags} if out_check.flags else {}),
                    **rag_meta,
                },
            },
        }

    async def run_sync(
        self,
        db: Session,
        user_query: str,
        history: list[dict[str, str]],
        conversation_id: str,
        use_rag: bool = True,
        document_ids: list[str] | None = None,
        selected_version_id: str | None = None,
        confirm_action: bool = False,
        force_rag: bool = False,
        tenant_ctx: Any = None,
        god_mode: bool = False,
        provider: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        """Non-streaming orchestration returning the complete structured result."""
        org_id = tenant_ctx.organization_id if tenant_ctx is not None else None
        user_id = tenant_ctx.user_id if tenant_ctx is not None else None
        is_member = tenant_ctx is not None and not tenant_ctx.is_admin
        assigned_doc_id: str | None = None
        allowed_doc_ids: list[str] | None = None
        if is_member:
            from app.services.auth_service import document_assignment_service

            assigned_doc_ids = document_assignment_service.get_assigned_document_ids(db, org_id, user_id)
            assigned_doc_id = assigned_doc_ids[0] if assigned_doc_ids else None
            allowed_doc_ids = assigned_doc_ids
            if document_ids:
                requested_valid = [str(d) for d in document_ids if str(d) in set(allowed_doc_ids)]
                document_ids = requested_valid if requested_valid else []
            else:
                document_ids = allowed_doc_ids
            # Hard server-side member document access check BEFORE any classifier/LLM/RAG call
            doc_ok, doc_refusal, doc_reason = _check_member_document_policy(
                db, user_query, org_id, allowed_doc_ids, force_rag=force_rag
            )
            if not doc_ok:
                return {
                    "content": doc_refusal or MEMBER_ACCESS_DENIED_MESSAGE,
                    "intent": "security_refusal",
                    "model": "authorization_guard",
                    "sources": [],
                    "tools": [],
                    "metadata": {
                        "source_type": "access_denied",
                        "reason_code": doc_reason,
                    },
                }
        verdict = evaluate_user_input(
            user_query,
            db=db,
            conversation_id=conversation_id,
            organization_id=org_id,
            user_id=user_id,
        )
        if not verdict.allowed:
            return {
                "content": verdict.refusal_message or "I can't help with that request.",
                "intent": "security_refusal",
                "model": "security_guard",
                "sources": [],
                "tools": [],
                "metadata": {
                    "security_category": verdict.category,
                    "reason_code": verdict.reason_code,
                },
            }

        if verdict.category == "model_identity":
            id_spec = resolve_model_spec(provider, model)
            id_meta = model_execution_metadata(id_spec)
            return {
                "content": build_model_identity_response(
                    provider_label=id_spec.provider_label,
                    display_name=id_spec.display_name,
                    model_id=id_spec.model_id,
                    inference=id_spec.inference,
                ),
                "intent": "model_identity",
                "model": id_spec.model_id,
                "sources": [],
                "tools": [],
                "metadata": {
                    "public_model_name": id_spec.model_id,
                    "source_type": "general_ai",
                    **id_meta,
                },
            }

        from app.services.conversation_state_service import handle_stateful_turn, record_displayed_tasks

        if not force_rag:
            stateful = handle_stateful_turn(
                db,
                conversation_id,
                user_query,
                confirm_action=confirm_action,
                organization_id=org_id,
                user_id=user_id,
            )
            if stateful is not None:
                return stateful

        mem_cmd = memory_manager.handle_memory_command(
            db,
            user_id=user_id,
            organization_id=org_id,
            user_query=user_query,
            source_conversation_id=conversation_id,
        )
        if mem_cmd is not None:
            return {
                "content": mem_cmd["response"],
                "intent": "memory",
                "model": "memory_manager",
                "sources": [],
                "tools": [],
                "metadata": {
                    "query_category": "GENERAL_QUERY",
                    "source_type": "memory",
                    **(mem_cmd.get("metadata") or {}),
                },
            }

        saved_memories = memory_manager.extract_and_store(
            db,
            user_id=user_id,
            organization_id=org_id,
            user_message=user_query,
            source_conversation_id=conversation_id,
        )
        mem_ctx = memory_manager.retrieve_relevant(
            db,
            user_id=user_id,
            organization_id=org_id,
            query=user_query,
            conversation_id=conversation_id,
        )

        t_cls = time.perf_counter()
        route_res = await self.plan_with_classification(
            db,
            user_query,
            use_rag=use_rag,
            document_ids=document_ids,
            selected_version_id=selected_version_id,
            confirm_action=confirm_action,
            force_rag=force_rag,
            user_id=user_id,
            organization_id=org_id,
            allowed_document_ids=allowed_doc_ids,
            history=history,
        )
        cls_ms = round((time.perf_counter() - t_cls) * 1000, 1)
        decision = route_res.decision
        cls_dict = _classification_dict(route_res.classification)
        source_type = route_res.source_type

        if decision.intent == "security_refusal":
            return {
                "content": verdict.refusal_message or "I’m sorry, but I don't have permission to provide this information because the request violates our safety and security policies.",
                "intent": "security_refusal",
                "model": "security_guard",
                "sources": [],
                "tools": [],
                "metadata": {"classification": cls_dict, "source_type": "security_guard"},
            }

        if is_member and decision.intent in ("rag", "document_mgmt", "version_compare"):
            if decision.intent == "document_mgmt":
                return {
                    "content": MEMBER_ACCESS_DENIED_MESSAGE,
                    "intent": "security_refusal",
                    "model": "authorization_guard",
                    "sources": [],
                    "tools": [],
                    "metadata": {"source_type": "access_denied", "reason_code": "org_doc_list_denied"},
                }
            if not assigned_doc_id:
                return {
                    "content": MEMBER_NO_ASSIGNED_DOC_MESSAGE,
                    "intent": "rag" if decision.intent == "rag" else "security_refusal",
                    "model": None,
                    "sources": [],
                    "tools": [],
                    "metadata": {"source_type": "documents", "rag_status": "no_assigned_document"},
                }

        if decision.intent == "clarification":
            return {
                "content": decision.confirmation_message or "Could you clarify what you'd like me to do?",
                "intent": "clarification",
                "model": "router",
                "sources": [],
                "tools": [],
                "metadata": {
                    "router_source": decision.router_source,
                    "classification": cls_dict,
                    "source_type": source_type,
                },
            }

        if decision.intent == "version_compare":
            diff, markdown_text = _resolve_compare_request(
                db,
                user_query,
                document_ids=document_ids,
                organization_id=org_id,
                allowed_document_ids=allowed_doc_ids,
            )
            return {
                "content": markdown_text,
                "intent": "version_compare",
                "model": "version_diff",
                "sources": [],
                "tools": [],
                "metadata": {
                    "classification": cls_dict,
                    "source_type": "documents",
                    **({"version_diff": diff} if diff else {}),
                },
            }

        if decision.requires_confirmation:
            return {
                "content": decision.confirmation_message or "Please confirm this action.",
                "intent": decision.intent,
                "model": None,
                "sources": [],
                "tools": [],
                "metadata": {
                    "requires_confirmation": True,
                    "pending_query": user_query,
                    "router_source": decision.router_source,
                    "classification": cls_dict,
                    "source_type": source_type,
                },
            }

        tool_results: list[ToolExecutionSummary] = []
        sources: list[SourceReference] = []
        chunk_texts: list[str] = []
        rag_meta: dict[str, Any] = {}

        if decision.intent == "rag" and not document_ids:
            t_glob = time.perf_counter()
            ver_num_arg = None
            for tc in decision.tool_calls:
                if tc.tool_name == "document_retrieval" and tc.arguments.get("version_number"):
                    ver_num_arg = tc.arguments["version_number"]
            ok, sources, chunk_texts, rag_meta, err_msg = self._run_global_retrieval(
                db,
                user_query,
                version_number=ver_num_arg,
                conversation_id=conversation_id,
                user_id=user_id,
                organization_id=org_id,
                allowed_document_ids=allowed_doc_ids,
                god_mode=god_mode,
            )
            glob_ms = (time.perf_counter() - t_glob) * 1000
            tool_summary = ToolExecutionSummary(
                tool_name="document_retrieval",
                arguments={"question": user_query, "scope": "global_all_documents"},
                success=not rag_meta.get("retrieval_error", False),
                summary=(
                    f"Searched {rag_meta.get('documents_searched', 0)} document(s); "
                    f"found {len(sources)} relevant passage(s)."
                    if ok
                    else err_msg[:200]
                ),
                data={
                    "documents_searched": rag_meta.get("documents_searched", 0),
                    "contributing_documents": rag_meta.get("contributing_documents", []),
                    "top_similarity": rag_meta.get("retrieval_confidence"),
                },
                error=err_msg if rag_meta.get("retrieval_error") else None,
                duration_ms=round(glob_ms, 1),
                transport="global_rag",
            )
            _log_tool_execution(db, conversation_id, tool_summary, organization_id=org_id, user_id=user_id)
            tool_results.append(tool_summary)
            if not ok:
                return {
                    "content": err_msg,
                    "intent": "rag",
                    "model": None,
                    "sources": [],
                    "tools": tool_results,
                    "metadata": {
                        "router_source": decision.router_source,
                        "classification": cls_dict,
                        **rag_meta,
                    },
                }
        else:
            if decision.intent == "rag":
                val = rag_service.validate_selected_document(
                    db,
                    document_ids=document_ids,
                    version_id=selected_version_id,
                    organization_id=org_id,
                )
                if not val["valid"]:
                    reason = val["reason"]
                    err_msg = (
                        DOCUMENT_NOT_INDEXED_MESSAGE
                        if reason in ("document_not_indexed", "no_indexed_embeddings")
                        else NO_CONTEXT_MESSAGE
                    )
                    return {
                        "content": err_msg,
                        "intent": "rag",
                        "model": None,
                        "sources": [],
                        "tools": [],
                        "metadata": {
                            "router_source": decision.router_source,
                            "classification": cls_dict,
                            "source_type": "documents",
                            "citations": [],
                            "found_relevant_context": False,
                            "rag_status": reason,
                        },
                    }

            for tc in decision.tool_calls:
                summary = await self.execute_tool_call(
                    db,
                    tc,
                    conversation_id=conversation_id,
                    document_ids=document_ids,
                    selected_version_id=selected_version_id,
                    user_id=user_id,
                    organization_id=org_id,
                    is_admin=(tenant_ctx.is_admin if tenant_ctx is not None else None),
                    assigned_document_id=assigned_doc_id,
                    assigned_document_ids=allowed_doc_ids,
                )
                if summary.tool_name == "task_management" and summary.success and summary.data:
                    shown = summary.data.get("tasks") or summary.data.get("matches")
                    if shown:
                        record_displayed_tasks(db, conversation_id, shown)
                tool_results.append(summary)

            sources, chunk_texts = self._extract_rag_sources(tool_results)
            if decision.intent == "rag" and not sources:
                retrieval_failed = any(
                    t.tool_name == "document_retrieval" and not t.success for t in tool_results
                )
                empty_msg = GLOBAL_RETRIEVAL_ERROR_MESSAGE if retrieval_failed else NO_CONTEXT_MESSAGE
                status_tag = "retrieval_error" if retrieval_failed else "insufficient_evidence"
                return {
                    "content": empty_msg,
                    "intent": "rag",
                    "model": None,
                    "sources": [],
                    "tools": tool_results,
                    "metadata": {
                        "router_source": decision.router_source,
                        "classification": cls_dict,
                        "source_type": "documents",
                        "citations": [],
                        "found_relevant_context": False,
                        "rag_status": status_tag,
                    },
                }
            if decision.intent == "rag" and sources:
                rag_meta = {
                    "found_relevant_context": True,
                    "rag_status": "answered_from_document",
                    "source_type": "documents",
                    "citations": _build_verified_citations(sources),
                    "retrieval_confidence": round(sources[0].score, 4),
                    "contributing_documents": list({s.filename for s in sources}),
                }

        if decision.intent == "rag" and sources:
            logger.info(
                "rag_context_passed conversation_id=%s source_count=%d total_context_chars=%d",
                conversation_id,
                len(sources),
                sum(len(t) for t in chunk_texts),
            )
            t_gen = time.perf_counter()
            messages = build_rag_messages(
                user_query,
                sources,
                chunk_texts,
                history=history,
                god_mode=god_mode,
                memory_context=mem_ctx.context_block,
            )
            answer, used_spec = await llm_provider_registry.chat(
                messages,
                provider=provider,
                model_id=model,
                temperature=0.2,
            )
            used_model_meta = model_execution_metadata(used_spec)
            out_check = output_security_guard.validate(
                answer or NO_CONTEXT_MESSAGE,
                sources=sources,
                is_rag=True,
                db=db,
                conversation_id=conversation_id,
                organization_id=org_id,
                user_id=user_id,
            )
            model_used = used_spec.model_id
            logger.info(
                "rag_answer_generated conversation_id=%s provider=%s model=%s source_count=%d answer_chars=%d duration_ms=%.1f",
                conversation_id,
                used_spec.provider,
                model_used,
                len(sources),
                len(out_check.content),
                (time.perf_counter() - t_gen) * 1000,
            )
            return {
                "content": out_check.content,
                "intent": "rag",
                "model": model_used,
                "sources": sources,
                "tools": tool_results,
                "metadata": {
                    "router_source": decision.router_source,
                    "classification": cls_dict,
                    "query_category": cls_dict["category"],
                    "classification_ms": cls_ms,
                    "memory_ms": round(mem_ctx.latency_ms, 1),
                    "memory_used_count": len(mem_ctx.memories),
                    **used_model_meta,
                    **({"saved_memories": saved_memories} if saved_memories else {}),
                    **({"output_flags": out_check.flags} if out_check.flags else {}),
                    **rag_meta,
                },
            }
        elif tool_results:
            used_model_meta = {}
            if decision.intent == "multi_tool" and sources:
                messages = build_tool_synthesis_messages(
                    user_query, [t.model_dump() for t in tool_results]
                )
                answer, used_spec = await llm_provider_registry.chat(
                    messages,
                    provider=provider,
                    model_id=model,
                    temperature=0.2,
                )
                model_used = used_spec.model_id
                used_model_meta = model_execution_metadata(used_spec)
            else:
                answer = _format_deterministic_tool_response(tool_results)
                model_used = f"mcp:{mcp_client.transport}"
        else:
            messages = build_general_messages(
                user_query,
                history=history,
                memory_context=mem_ctx.context_block,
            )
            answer, used_spec = await llm_provider_registry.chat(
                messages,
                provider=provider,
                model_id=model,
            )
            model_used = used_spec.model_id
            used_model_meta = model_execution_metadata(used_spec)

        out_check = output_security_guard.validate(
            answer,
            sources=sources,
            is_rag=False,
            db=db,
            conversation_id=conversation_id,
            organization_id=org_id,
            user_id=user_id,
        )
        return {
            "content": out_check.content,
            "intent": decision.intent,
            "model": model_used,
            "sources": sources,
            "tools": tool_results,
            "metadata": {
                "router_source": decision.router_source,
                "classification": cls_dict,
                "query_category": cls_dict["category"],
                "source_type": source_type,
                "classification_ms": cls_ms,
                "memory_ms": round(mem_ctx.latency_ms, 1),
                "memory_used_count": len(mem_ctx.memories),
                **used_model_meta,
                **({"saved_memories": saved_memories} if saved_memories else {}),
                **({"output_flags": out_check.flags} if out_check.flags else {}),
            },
        }


orchestrator = AIOrchestrator()
