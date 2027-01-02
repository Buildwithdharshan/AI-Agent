from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, check_permission, get_db, get_optional_tenant_context
from app.core.exceptions import ValidationAppError
from app.core.permissions import PERM_AUDIT_VIEW, PERM_CALCULATOR_USE, PERM_TASK_MANAGE
from app.mcp.client import mcp_client
from app.models.tool_log import ToolExecutionLog
from app.orchestrator.orchestrator import _log_tool_execution
from app.schemas.chat import ToolExecutionSummary
from app.schemas.tool import ToolExecuteRequest, ToolLogOut, ToolSpec
from app.services.auth_service import ForbiddenError, document_assignment_service
from app.services.security_guard import tool_permission_validator

router = APIRouter(prefix="/tools", tags=["MCP Tools"])


@router.get("", response_model=list[ToolSpec])
async def list_mcp_tools(
    _ctx: TenantContext | None = Depends(get_optional_tenant_context),
) -> list[ToolSpec]:
    return await mcp_client.list_tools()


@router.post("/execute", response_model=ToolExecutionSummary)
async def execute_mcp_tool(
    payload: ToolExecuteRequest,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> ToolExecutionSummary:
    args = dict(payload.arguments)
    assigned_doc_ids: list[str] = []
    tool_context = None

    # Enforce RBAC & tenant document scope FIRST (returns 403 Forbidden)
    if ctx is not None:
        if not ctx.is_admin:
            assigned_doc_ids = document_assignment_service.get_assigned_document_ids(db, ctx.organization_id, ctx.user_id)
        tool_context = {
            "organization_id": ctx.organization_id,
            "user_id": ctx.user_id,
            "is_admin": ctx.is_admin,
            "assigned_document_id": assigned_doc_ids[0] if assigned_doc_ids else None,
            "assigned_document_ids": assigned_doc_ids,
        }
        if payload.tool_name == "task_management":
            check_permission(ctx, PERM_TASK_MANAGE)
        elif payload.tool_name == "calculator":
            check_permission(ctx, PERM_CALCULATOR_USE)
        elif payload.tool_name == "document_management" and not ctx.is_admin:
            raise ForbiddenError("I don't have permission to perform this action.", code="forbidden")
        elif payload.tool_name == "document_retrieval" and not ctx.is_admin:
            if not assigned_doc_ids:
                raise ForbiddenError("No document is currently assigned to you.", code="no_assigned_document")
            req_docs = args.get("document_ids") or []
            if any(str(d) not in assigned_doc_ids for d in req_docs):
                raise ForbiddenError("I don't have access to that document. Please contact your organization administrator.", code="document_access_denied")
            args["document_ids"] = [str(d) for d in req_docs] if req_docs else assigned_doc_ids

    allowed, reason = tool_permission_validator.validate_call(
        payload.tool_name,
        args,
        db=db,
        conversation_id=payload.conversation_id,
        user_id=ctx.user_id if ctx else None,
        organization_id=ctx.organization_id if ctx else None,
        is_admin=ctx.is_admin if ctx else None,
        assigned_document_id=assigned_doc_ids[0] if assigned_doc_ids else None,
        assigned_document_ids=assigned_doc_ids if (ctx is not None and not ctx.is_admin) else None,
    )
    if not allowed:
        raise ValidationAppError(reason or "Tool execution denied by security policy.", code="tool_permission_denied")

    if payload.tool_name == "task_management" and args.get("action") == "delete":
        args["confirm_destructive"] = payload.confirm_destructive
    summary = await mcp_client.call_tool(payload.tool_name, args, context=tool_context)
    _log_tool_execution(
        db,
        payload.conversation_id,
        summary,
        organization_id=ctx.organization_id if ctx else None,
        user_id=ctx.user_id if ctx else None,
    )
    return summary


@router.get("/logs", response_model=list[ToolLogOut])
def list_tool_logs(
    limit: int = Query(default=50, ge=1, le=200),
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> list[ToolLogOut]:
    stmt = select(ToolExecutionLog).order_by(ToolExecutionLog.created_at.desc()).limit(limit)
    if ctx is not None:
        check_permission(ctx, PERM_AUDIT_VIEW)
        stmt = stmt.where(ToolExecutionLog.organization_id == ctx.organization_id)
    rows = list(db.scalars(stmt).all())
    return [ToolLogOut.model_validate(r) for r in rows]
