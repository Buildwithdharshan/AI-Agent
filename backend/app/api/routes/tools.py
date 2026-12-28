from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.mcp.client import mcp_client
from app.models.tool_log import ToolExecutionLog
from app.orchestrator.orchestrator import _log_tool_execution
from app.schemas.chat import ToolExecutionSummary
from app.schemas.tool import ToolExecuteRequest, ToolLogOut, ToolSpec

router = APIRouter(prefix="/tools", tags=["MCP Tools"])


@router.get("", response_model=list[ToolSpec])
async def list_mcp_tools() -> list[ToolSpec]:
    return await mcp_client.list_tools()


@router.post("/execute", response_model=ToolExecutionSummary)
async def execute_mcp_tool(
    payload: ToolExecuteRequest,
    db: Session = Depends(get_db),
) -> ToolExecutionSummary:
    args = dict(payload.arguments)
    if payload.tool_name == "task_management" and args.get("action") == "delete":
        args["confirm_destructive"] = payload.confirm_destructive
    summary = await mcp_client.call_tool(payload.tool_name, args)
    _log_tool_execution(db, payload.conversation_id, summary)
    return summary


@router.get("/logs", response_model=list[ToolLogOut])
def list_tool_logs(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[ToolLogOut]:
    rows = list(
        db.scalars(
            select(ToolExecutionLog).order_by(ToolExecutionLog.created_at.desc()).limit(limit)
        ).all()
    )
    return [ToolLogOut.model_validate(r) for r in rows]
