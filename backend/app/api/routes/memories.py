"""Memory Management API routes (strictly owner-isolated, no admin override)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, get_db, get_optional_tenant_context
from app.core.exceptions import NotFoundError, ValidationAppError
from app.models.memory import UserMemoryVersion
from app.schemas.memory import (
    MemoryCandidate,
    MemoryCreate,
    MemoryOut,
    MemorySummaryResponse,
    MemoryUpdate,
    MemoryVersionOut,
)
from app.services.memory_manager import memory_manager

router = APIRouter(prefix="/memories", tags=["Persistent Memory"])


def _scope(ctx: TenantContext | None) -> tuple[str | None, str | None]:
    if ctx is None:
        return None, None
    return ctx.user_id, ctx.organization_id


@router.get("", response_model=MemorySummaryResponse)
def list_memories(
    memory_type: str | None = Query(default=None, max_length=50),
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> MemorySummaryResponse:
    user_id, org_id = _scope(ctx)
    rows = memory_manager.list_memories(
        db,
        user_id=user_id,
        organization_id=org_id,
        memory_type=memory_type,
    )
    by_type: dict[str, int] = {}
    for r in rows:
        by_type[r.memory_type] = by_type.get(r.memory_type, 0) + 1
    return MemorySummaryResponse(
        total=len(rows),
        by_type=by_type,
        memories=[MemoryOut.model_validate(r) for r in rows],
    )


@router.post("", response_model=MemoryOut, status_code=status.HTTP_201_CREATED)
def create_or_upsert_memory(
    payload: MemoryCreate,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> MemoryOut:
    user_id, org_id = _scope(ctx)
    cand = MemoryCandidate(
        memory_type=payload.memory_type,
        memory_key=payload.memory_key,
        memory_value=payload.memory_value,
        confidence=payload.confidence,
        importance=payload.importance,
        is_correction=True,
        is_confirmed=True,
    )
    mem, action = memory_manager.upsert_memory(
        db,
        user_id=user_id,
        organization_id=org_id,
        candidate=cand,
        compute_embedding=False,
    )
    if mem is None or action == "rejected":
        raise ValidationAppError(
            "This memory could not be saved because it contains sensitive or unsafe content.",
            code="unsafe_memory_rejected",
        )
    return MemoryOut.model_validate(mem)


@router.patch("/{memory_id}", response_model=MemoryOut)
def update_memory(
    memory_id: str,
    payload: MemoryUpdate,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> MemoryOut:
    user_id, org_id = _scope(ctx)
    existing = memory_manager.get_memory(db, memory_id, user_id=user_id, organization_id=org_id)
    if existing is None:
        raise NotFoundError(f"Memory '{memory_id}' not found.", code="memory_not_found")
    cand = MemoryCandidate(
        memory_type=payload.memory_type or existing.memory_type,
        memory_key=existing.memory_key,
        memory_value=payload.memory_value,
        confidence=1.0,
        importance=payload.importance if payload.importance is not None else existing.importance,
        is_correction=True,
        is_confirmed=True,
    )
    updated, action = memory_manager.upsert_memory(
        db,
        user_id=user_id,
        organization_id=org_id,
        candidate=cand,
        compute_embedding=False,
    )
    if updated is None or action == "rejected":
        raise ValidationAppError(
            "Updated memory value contains sensitive or unsafe content.",
            code="unsafe_memory_rejected",
        )
    return MemoryOut.model_validate(updated)


@router.get("/{memory_id}/versions", response_model=list[MemoryVersionOut])
def get_memory_versions(
    memory_id: str,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> list[MemoryVersionOut]:
    user_id, org_id = _scope(ctx)
    existing = memory_manager.get_memory(db, memory_id, user_id=user_id, organization_id=org_id)
    if existing is None:
        raise NotFoundError(f"Memory '{memory_id}' not found.", code="memory_not_found")
    versions = list(
        db.scalars(
            select(UserMemoryVersion)
            .where(UserMemoryVersion.memory_id == existing.id)
            .order_by(UserMemoryVersion.version.desc())
        ).all()
    )
    return [MemoryVersionOut.model_validate(v) for v in versions]


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory(
    memory_id: str,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> Response:
    user_id, org_id = _scope(ctx)
    deleted = memory_manager.delete_memory(db, memory_id, user_id=user_id, organization_id=org_id)
    if not deleted:
        raise NotFoundError(f"Memory '{memory_id}' not found.", code="memory_not_found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("", status_code=status.HTTP_200_OK)
def clear_my_memories(
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    user_id, org_id = _scope(ctx)
    count = memory_manager.clear_memories(db, user_id=user_id, organization_id=org_id)
    return {"deleted_count": count}
