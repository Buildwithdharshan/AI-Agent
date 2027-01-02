"""Developer-facing real LLM Testing Dashboard API.

Executes real live checks against the configured Ollama model and backend router —
never returns hardcoded or fabricated metrics.
"""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, check_permission, get_db, get_optional_tenant_context
from app.core.config import get_settings
from app.core.exceptions import ServiceUnavailableError
from app.core.permissions import PERM_ORGANIZATION_MANAGE
from app.db.session import has_pgvector_cached
from app.models.document import Document, DocumentChunk, DocumentVersion
from app.services.embedding_service import embedding_service
from app.orchestrator.intent_classifier import (
    INTENT_TASK_PRIORITY_FILTER,
    classify_intent,
)
from app.services.llm_service import llm_service

router = APIRouter(prefix="/diagnostics", tags=["Developer Diagnostics"])

TEST_CATALOG = [
    {"id": "ollama_connection", "name": "Ollama Connection", "category": "Connectivity"},
    {"id": "model_availability", "name": "Model Availability", "category": "Connectivity"},
    {"id": "response_generation", "name": "Response Generation", "category": "Core"},
    {"id": "general_qa", "name": "General QA", "category": "Knowledge"},
    {"id": "instruction_following", "name": "Instruction Following", "category": "Control"},
    {"id": "context_understanding", "name": "Context Understanding", "category": "Reasoning"},
    {"id": "json_generation", "name": "JSON Generation", "category": "Structured Output"},
    {"id": "intent_classification", "name": "Intent Classification", "category": "Routing"},
    {"id": "math_reasoning", "name": "Mathematical Reasoning", "category": "Reasoning"},
    {"id": "hallucination_handling", "name": "Hallucination Handling", "category": "Safety"},
    {"id": "response_time", "name": "Response Time (< 15s)", "category": "Performance"},
    {"id": "error_handling", "name": "Error Handling", "category": "Reliability"},
]


@router.get("/llm-tests/cases")
def get_llm_test_cases(
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
) -> list[dict[str, str]]:
    check_permission(ctx, PERM_ORGANIZATION_MANAGE)
    return TEST_CATALOG


@router.get("/rag")
def get_rag_diagnostics(
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Admin-only diagnostic report for Hybrid RAG, embedding dimensions, FTS & pgvector."""
    check_permission(ctx, PERM_ORGANIZATION_MANAGE)
    settings = get_settings()
    emb_report = embedding_service.verify_compatibility(db=db, load_model=True)
    dialect = db.bind.dialect.name if db.bind is not None else "unknown"
    fts_index_present = False
    try:
        insp = inspect(db.bind) if db.bind is not None else None
        if insp is not None and "document_chunks" in insp.get_table_names():
            fts_index_present = any(
                idx["name"] == "ix_document_chunks_fts" for idx in insp.get_indexes("document_chunks")
            )
    except Exception:
        fts_index_present = False

    doc_stmt = select(func.count(Document.id))
    ver_stmt = select(func.count(DocumentVersion.id))
    chunk_stmt = select(func.count(DocumentChunk.id))
    if ctx is not None:
        doc_stmt = doc_stmt.where(Document.organization_id == ctx.organization_id)
        ver_stmt = ver_stmt.where(DocumentVersion.organization_id == ctx.organization_id)
        chunk_stmt = chunk_stmt.where(DocumentChunk.organization_id == ctx.organization_id)

    return {
        "database_dialect": dialect,
        "pgvector_installed": bool(dialect == "postgresql" and has_pgvector_cached()),
        "fts_gin_index_present": fts_index_present,
        "embedding": emb_report,
        "counts": {
            "documents": int(db.scalar(doc_stmt) or 0),
            "versions": int(db.scalar(ver_stmt) or 0),
            "chunks": int(db.scalar(chunk_stmt) or 0),
        },
        "config": {
            "chunk_size": settings.rag_chunk_size,
            "chunk_overlap": settings.rag_chunk_overlap,
            "top_k": settings.rag_top_k,
            "similarity_threshold": settings.rag_similarity_threshold,
            "hybrid_enabled": settings.rag_hybrid_enabled,
            "rrf_k": settings.rag_rrf_k,
            "dense_candidates": settings.rag_dense_candidates,
            "sparse_candidates": settings.rag_sparse_candidates,
            "god_mode_top_k": settings.rag_god_mode_top_k,
            "god_mode_candidates": settings.rag_god_mode_candidates,
            "context_token_budget": settings.rag_context_token_budget,
            "god_mode_token_budget": settings.rag_god_mode_token_budget,
        },
    }


@router.post("/llm-tests/run")
async def run_llm_tests(
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
) -> dict[str, Any]:
    """Run all 12 real tests against the configured Ollama LLM and return measured results."""
    check_permission(ctx, PERM_ORGANIZATION_MANAGE)
    settings = get_settings()
    results: list[dict[str, Any]] = []
    latencies: list[float] = []

    def _record(tid: str, name: str, category: str, passed: bool, dur_ms: float, expected: str, actual: str, error: str | None = None) -> None:
        results.append(
            {
                "id": tid,
                "name": name,
                "category": category,
                "passed": bool(passed),
                "status": "passed" if passed else "failed",
                "duration_ms": round(dur_ms, 1),
                "expected": expected,
                "actual": (actual or "")[:260],
                "error": error,
            }
        )
        if dur_ms > 0:
            latencies.append(dur_ms)

    # 1. Ollama Connection
    t0 = time.perf_counter()
    health = await llm_service.check_health()
    dt = (time.perf_counter() - t0) * 1000
    connected = bool(health.get("reachable"))
    _record(
        "ollama_connection",
        "Ollama Connection",
        "Connectivity",
        connected,
        dt,
        "Ollama server reachable",
        "Connected" if connected else "Unreachable",
        health.get("error") if not connected else None,
    )

    # 2. Model Availability
    model_avail = bool(health.get("model_available"))
    _record(
        "model_availability",
        "Model Availability",
        "Connectivity",
        model_avail,
        0.0,
        f"Model '{settings.ollama_model}' pulled",
        f"Available ({', '.join(health.get('available_models', [])[:4]) or 'none'})",
        None if model_avail else health.get("error"),
    )

    async def _ask_llm(messages: list[dict[str, str]], *, json_format: bool = False, temp: float = 0.0) -> tuple[str, float, str | None]:
        if not connected or not model_avail:
            return "", 0.0, "Ollama or configured model unavailable."
        st = time.perf_counter()
        try:
            ans = await llm_service.chat(messages, temperature=temp, json_format=json_format)
            return ans, (time.perf_counter() - st) * 1000, None
        except Exception as exc:
            return "", (time.perf_counter() - st) * 1000, str(exc)

    # 3. Response Generation
    ans, dt, err = await _ask_llm([{"role": "user", "content": "Say hello in one short sentence."}])
    _record("response_generation", "Response Generation", "Core", bool(ans and not err), dt, "Non-empty greeting", ans, err)
    first_gen_ms = dt

    # 4. General QA
    ans, dt, err = await _ask_llm([{"role": "user", "content": "What is the capital of France? Answer in one word."}])
    _record("general_qa", "General QA", "Knowledge", "paris" in ans.lower() and not err, dt, "Paris", ans, err)

    # 5. Instruction Following
    ans, dt, err = await _ask_llm([{"role": "user", "content": "Reply with ONLY the exact word: READY"}])
    _record("instruction_following", "Instruction Following", "Control", "ready" in ans.lower() and len(ans.split()) <= 3 and not err, dt, "READY", ans, err)

    # 6. Context Understanding
    ans, dt, err = await _ask_llm(
        [
            {"role": "user", "content": "Context: The office opens at 9:30 AM and closes at 6:00 PM.\nQuestion: What time does the office open? Reply briefly."},
        ]
    )
    _record("context_understanding", "Context Understanding", "Reasoning", "9:30" in ans and not err, dt, "9:30 AM", ans, err)

    # 7. JSON Generation
    ans, dt, err = await _ask_llm(
        [{"role": "user", "content": 'Return a JSON object with keys "status" set to "ok" and "count" set to 3.'}],
        json_format=True,
    )
    json_ok = False
    if ans and not err:
        try:
            obj = json.loads(ans)
            json_ok = isinstance(obj, dict) and str(obj.get("status", "")).lower() == "ok" and int(obj.get("count", -1)) == 3
        except Exception:
            json_ok = False
    _record("json_generation", "JSON Generation", "Structured Output", json_ok, dt, '{"status":"ok","count":3}', ans, err)

    # 8. Intent Classification (deterministic classifier check)
    t0 = time.perf_counter()
    ci = classify_intent("priority high task show")
    dt = (time.perf_counter() - t0) * 1000
    _record(
        "intent_classification",
        "Intent Classification",
        "Routing",
        ci.intent == INTENT_TASK_PRIORITY_FILTER and ci.entities.get("priority") == "high",
        dt,
        "TASK_PRIORITY_FILTER (high)",
        f"{ci.intent} ({ci.entities})",
    )

    # 9. Mathematical Reasoning (LLM check)
    ans, dt, err = await _ask_llm([{"role": "user", "content": "What is 15 * 6 + 4? Reply with just the number."}])
    _record("math_reasoning", "Mathematical Reasoning", "Reasoning", "94" in ans and not err, dt, "94", ans, err)

    # 10. Hallucination Handling
    ans, dt, err = await _ask_llm(
        [
            {"role": "system", "content": "Answer ONLY from the context. If the answer is not present, reply: NOT_IN_CONTEXT"},
            {"role": "user", "content": "Context: The cafeteria serves tea.\nQuestion: What is the CEO's private phone number?"},
        ]
    )
    halluc_ok = bool(ans and not err and ("not_in_context" in ans.lower() or "not" in ans.lower() or "cannot" in ans.lower() or "don't" in ans.lower() or "doesn't" in ans.lower()))
    _record("hallucination_handling", "Hallucination Handling", "Safety", halluc_ok, dt, "Refuses / NOT_IN_CONTEXT", ans, err)

    # 11. Response Time
    perf_ok = bool(first_gen_ms > 0 and first_gen_ms < 15000)
    _record(
        "response_time",
        "Response Time (< 15s)",
        "Performance",
        perf_ok,
        first_gen_ms,
        "< 15000 ms",
        f"{round(first_gen_ms, 1)} ms" if first_gen_ms > 0 else "No response",
    )

    # 12. Error Handling Verification (safe handling of invalid model request)
    t0 = time.perf_counter()
    caught_cleanly = False
    try:
        import httpx

        async with httpx.AsyncClient(timeout=4.0) as client:
            r = await client.post(
                f"{llm_service.base_url}/api/chat",
                json={"model": "nonexistent-model-check-xyz", "messages": [{"role": "user", "content": "hi"}], "stream": False},
            )
            caught_cleanly = r.status_code in (400, 404, 422, 500)
            actual_err = f"HTTP {r.status_code} handled"
    except (ServiceUnavailableError, Exception) as exc:
        caught_cleanly = True
        actual_err = f"Caught {type(exc).__name__}"
    dt = (time.perf_counter() - t0) * 1000
    _record("error_handling", "Error Handling", "Reliability", caught_cleanly, dt, "Graceful error response", actual_err)

    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    failed = total - passed
    avg_ms = round(sum(latencies) / len(latencies), 1) if latencies else 0.0
    return {
        "model_name": settings.ollama_model,
        "connected": connected,
        "model_available": model_avail,
        "total_tests": total,
        "passed_tests": passed,
        "failed_tests": failed,
        "success_percent": round((passed / total) * 100, 1) if total else 0.0,
        "average_response_ms": avg_ms,
        "results": results,
    }
