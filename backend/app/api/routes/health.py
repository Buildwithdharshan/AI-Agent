from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import get_settings
from app.db.session import check_database_status
from app.models.security_event import SecurityEvent
from sqlalchemy import select
from app.schemas.health import DatabaseHealth, HealthResponse, OllamaHealth, SettingsSummary
from app.schemas.task import TaskOut
from app.services import chat_history_service, task_service
from app.services.embedding_service import embedding_service
from app.services.llm_service import llm_service
from app.services.ocr_service import get_ocr_capabilities
from app.services.rag_service import rag_service

router = APIRouter(tags=["Health & Settings"])


@router.get("/health", response_model=HealthResponse)
async def get_health() -> HealthResponse:
    settings = get_settings()
    db_info = check_database_status()
    ollama_info = await llm_service.check_health()

    overall = "healthy"
    if not db_info["connected"] or not ollama_info["reachable"]:
        overall = "degraded"
    elif db_info["dialect"] == "postgresql" and not db_info["pgvector_installed"]:
        overall = "degraded"

    return HealthResponse(
        status=overall,
        app_name=settings.app_name,
        database=DatabaseHealth(**db_info),
        ollama=OllamaHealth(**ollama_info),
        embedding_model=settings.embedding_model,
        mcp_transport=settings.mcp_transport,
    )


@router.get("/health/ollama", response_model=OllamaHealth)
async def get_ollama_health() -> OllamaHealth:
    info = await llm_service.check_health()
    return OllamaHealth(**info)


@router.get("/health/db", response_model=DatabaseHealth)
def get_db_health() -> DatabaseHealth:
    return DatabaseHealth(**check_database_status())


@router.get("/settings", response_model=SettingsSummary)
def get_public_settings() -> SettingsSummary:
    settings = get_settings()
    return SettingsSummary(
        app_name=settings.app_name,
        ollama_base_url=settings.ollama_base_url,
        ollama_model=settings.ollama_model,
        ollama_enable_thinking=settings.ollama_enable_thinking,
        ollama_temperature=settings.ollama_temperature,
        ollama_num_ctx=settings.ollama_num_ctx,
        embedding_model=settings.embedding_model,
        embedding_dimension=settings.embedding_dimension,
        rag_chunk_size=settings.rag_chunk_size,
        rag_chunk_overlap=settings.rag_chunk_overlap,
        rag_top_k=settings.rag_top_k,
        rag_similarity_threshold=settings.rag_similarity_threshold,
        max_upload_size_mb=settings.max_upload_size_mb,
        mcp_transport=settings.mcp_transport,
        default_timezone=settings.default_timezone,
        router_use_llm_fallback=settings.router_use_llm_fallback,
        features={
            "embedding_loaded": embedding_service.is_loaded(),
            "allowed_upload_types": ["pdf", "docx", "txt"],
            "weather_provider": "Open-Meteo (free, no API key)",
            "default_city": settings.default_city,
            "ocr": get_ocr_capabilities(),
        },
    )


@router.get("/dashboard/summary")
def get_dashboard_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return real live PostgreSQL data for the modern Dashboard view."""
    settings = get_settings()
    today_tasks = task_service.get_todays_tasks(db)
    task_counts = task_service.get_task_counts(db)
    recommended = task_service.get_recommended_first_task(db)
    weekly = task_service.get_weekly_summary(db)
    general_convs = chat_history_service.list_conversations_with_meta(db, chat_type="general")[:5]
    rag_convs = chat_history_service.list_conversations_with_meta(db, chat_type="rag")[:5]
    docs = rag_service.list_documents(db)[:5]
    all_docs_count = rag_service.get_document_count(db)

    return {
        "default_city": settings.default_city,
        "task_counts": task_counts,
        "todays_tasks": [TaskOut.model_validate(t).model_dump(mode="json") for t in today_tasks],
        "recommended_task": TaskOut.model_validate(recommended).model_dump(mode="json") if recommended else None,
        "weekly_summary": weekly,
        "recent_general_chats": [c.model_dump(mode="json") for c in general_convs],
        "recent_rag_chats": [c.model_dump(mode="json") for c in rag_convs],
        "document_count": all_docs_count,
        "recent_documents": [
            {
                "id": d.id,
                "filename": d.filename,
                "file_type": d.file_type,
                "chunk_count": d.chunk_count,
                "processing_method": d.processing_method or "text",
                "ocr_pages": d.ocr_pages or 0,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in docs
        ],
        "ocr": get_ocr_capabilities(),
    }


@router.get("/security/events")
def list_security_events(
    limit: int = 50,
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Read-only privacy-safe security event log (hashes only, no raw user prompts)."""
    rows = list(
        db.scalars(
            select(SecurityEvent)
            .order_by(SecurityEvent.created_at.desc())
            .limit(max(1, min(limit, 200)))
        ).all()
    )
    return [
        {
            "id": r.id,
            "event_type": r.event_type,
            "severity": r.severity,
            "action_taken": r.action_taken,
            "source": r.source,
            "reason_code": r.reason_code,
            "conversation_id": r.conversation_id,
            "input_hash": r.input_hash,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
