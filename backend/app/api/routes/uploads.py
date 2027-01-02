"""Resumable Large-Document Chunked Upload API routes for Nexora AI.

All endpoints enforce:
- Authentication & active organization membership (when AUTH_REQUIRED=true)
- `document.upload` RBAC permission
- Strict upload session ownership & organization isolation (no cross-tenant IDOR)
- Backend-authoritative file size, chunk size, signature & decompression limits
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, check_permission, get_db, get_optional_tenant_context
from app.core.permissions import PERM_DOCUMENT_UPLOAD, PERM_ORGANIZATION_MANAGE
from app.services.auth_service import audit_log_service
from app.services.chunk_upload_service import (
    chunk_upload_service,
    file_assembly_service,
    upload_cleanup_service,
    upload_session_service,
)

router = APIRouter(prefix="/documents/uploads", tags=["Chunked Large Uploads"])


class InitUploadRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=255)
    file_size_bytes: int = Field(..., gt=0)
    mime_type: str | None = Field(default=None, max_length=150)
    file_sha256: str | None = Field(default=None, max_length=64)
    upload_mode: Literal["auto", "new_version", "new_document"] = "auto"
    target_document_id: str | None = None
    use_ocr: bool = False


@router.get("/config")
def get_upload_config() -> dict[str, Any]:
    """Return authoritative backend upload limits & chunking parameters."""
    return upload_session_service.get_public_config()


@router.post("/init", status_code=status.HTTP_201_CREATED)
def init_chunked_upload(
    payload: InitUploadRequest,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    check_permission(ctx, PERM_DOCUMENT_UPLOAD)
    sess = upload_session_service.create_session(
        db,
        filename=payload.filename,
        file_size_bytes=payload.file_size_bytes,
        mime_type=payload.mime_type,
        file_sha256=payload.file_sha256,
        upload_mode=payload.upload_mode,
        target_document_id=payload.target_document_id,
        use_ocr=payload.use_ocr,
        organization_id=ctx.organization_id if ctx else None,
        user_id=ctx.user_id if ctx else None,
    )
    if ctx is not None:
        audit_log_service.record(
            db,
            action="upload.initialized",
            organization_id=ctx.organization_id,
            actor_user_id=ctx.user_id,
            resource_type="upload_session",
            resource_id=sess["session_id"],
            details={"filename": sess["filename"], "size_bytes": sess["expected_size_bytes"]},
        )
    return sess


@router.put("/{session_id}/parts/{chunk_index}")
async def upload_part(
    session_id: str,
    chunk_index: int,
    request: Request,
    x_chunk_sha256: str | None = Header(default=None, alias="X-Chunk-Sha256"),
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    check_permission(ctx, PERM_DOCUMENT_UPLOAD)
    raw_bytes = await request.body()
    return chunk_upload_service.store_part(
        db,
        session_id=session_id,
        chunk_index=chunk_index,
        data=raw_bytes,
        expected_sha256=x_chunk_sha256,
        organization_id=ctx.organization_id if ctx else None,
        user_id=ctx.user_id if ctx else None,
        is_admin=ctx.is_admin if ctx else False,
    )


@router.get("/{session_id}")
def get_upload_status(
    session_id: str,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    check_permission(ctx, PERM_DOCUMENT_UPLOAD)
    return upload_session_service.get_status(
        db,
        session_id,
        organization_id=ctx.organization_id if ctx else None,
        user_id=ctx.user_id if ctx else None,
        is_admin=ctx.is_admin if ctx else False,
    )


@router.post("/{session_id}/finalize", status_code=status.HTTP_202_ACCEPTED)
def finalize_upload(
    session_id: str,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    check_permission(ctx, PERM_DOCUMENT_UPLOAD)
    res = file_assembly_service.finalize_and_start_ingestion(
        db,
        session_id=session_id,
        organization_id=ctx.organization_id if ctx else None,
        user_id=ctx.user_id if ctx else None,
        is_admin=ctx.is_admin if ctx else False,
    )
    if ctx is not None:
        audit_log_service.record(
            db,
            action="upload.finalized",
            organization_id=ctx.organization_id,
            actor_user_id=ctx.user_id,
            resource_type="upload_session",
            resource_id=session_id,
            details={"job_id": res["job"]["id"] if res.get("job") else None},
        )
    return res


@router.delete("/{session_id}", status_code=status.HTTP_200_OK)
def cancel_upload(
    session_id: str,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    check_permission(ctx, PERM_DOCUMENT_UPLOAD)
    return upload_session_service.cancel_session(
        db,
        session_id,
        organization_id=ctx.organization_id if ctx else None,
        user_id=ctx.user_id if ctx else None,
        is_admin=ctx.is_admin if ctx else False,
    )


@router.post("/cleanup")
def cleanup_expired_uploads(
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    check_permission(ctx, PERM_ORGANIZATION_MANAGE)
    return upload_cleanup_service.cleanup_expired_sessions(db)
