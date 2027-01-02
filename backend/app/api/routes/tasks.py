from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, check_permission, get_db, get_optional_tenant_context
from app.core.exceptions import NotFoundError
from app.core.permissions import PERM_TASK_MANAGE
from app.models.task import Task, TaskPriority, TaskStatus
from app.schemas.task import TaskCreate, TaskListResponse, TaskOut, TaskUpdate
from app.services import task_service

router = APIRouter(prefix="/tasks", tags=["Tasks"])


def _scope_stmt(stmt, ctx: TenantContext | None):
    if ctx is None:
        return stmt
    return stmt.where(
        Task.organization_id == ctx.organization_id,
        Task.user_id == ctx.user_id,
    )


def _get_scoped_task(db: Session, task_id: str, ctx: TenantContext | None) -> Task:
    task = db.get(Task, task_id)
    if task is None:
        raise NotFoundError(f"Task '{task_id}' not found.", code="task_not_found")
    if ctx is not None:
        if task.organization_id != ctx.organization_id or task.user_id != ctx.user_id:
            raise NotFoundError(f"Task '{task_id}' not found.", code="task_not_found")
    return task


def _scoped_counts(db: Session, ctx: TenantContext | None) -> dict[str, int]:
    if ctx is None:
        return task_service.get_task_counts(db)
    task_service._sync_overdue_flag(db)
    counts = {s.value: 0 for s in TaskStatus}
    stmt = _scope_stmt(select(Task.status, func.count(Task.id)).group_by(Task.status), ctx)
    for st, cnt in db.execute(stmt).all():
        key = st.value if isinstance(st, TaskStatus) else str(st)
        counts[key] = int(cnt)
    return counts


@router.get("", response_model=TaskListResponse)
def get_tasks(
    status_filter: TaskStatus | None = Query(default=None, alias="status"),
    priority: TaskPriority | None = Query(default=None),
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> TaskListResponse:
    check_permission(ctx, PERM_TASK_MANAGE)
    if ctx is None:
        tasks, _pending, _completed = task_service.list_tasks(db, status=status_filter, priority=priority)
        counts = task_service.get_task_counts(db)
    else:
        task_service._sync_overdue_flag(db)
        stmt = _scope_stmt(select(Task).order_by(Task.due_date.asc().nulls_last(), Task.created_at.desc()), ctx)
        if status_filter is not None:
            stmt = stmt.where(Task.status == status_filter)
        if priority is not None:
            stmt = stmt.where(Task.priority == priority)
        tasks = list(db.scalars(stmt).all())
        counts = _scoped_counts(db, ctx)

    return TaskListResponse(
        tasks=[TaskOut.model_validate(t) for t in tasks],
        total=len(tasks),
        pending_count=counts.get("pending", 0),
        in_progress_count=counts.get("in_progress", 0),
        overdue_count=counts.get("overdue", 0),
        completed_count=counts.get("completed", 0),
    )


@router.get("/today", response_model=list[TaskOut])
def get_todays_tasks(
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> list[TaskOut]:
    check_permission(ctx, PERM_TASK_MANAGE)
    rows = task_service.get_todays_tasks(db)
    if ctx is not None:
        rows = [t for t in rows if t.organization_id == ctx.organization_id and t.user_id == ctx.user_id]
    return [TaskOut.model_validate(t) for t in rows]


@router.get("/overdue", response_model=list[TaskOut])
def get_overdue_tasks(
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> list[TaskOut]:
    check_permission(ctx, PERM_TASK_MANAGE)
    rows = task_service.get_overdue_tasks(db)
    if ctx is not None:
        rows = [t for t in rows if t.organization_id == ctx.organization_id and t.user_id == ctx.user_id]
    return [TaskOut.model_validate(t) for t in rows]


@router.get("/summary/weekly")
def get_weekly_summary(
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    check_permission(ctx, PERM_TASK_MANAGE)
    if ctx is None:
        return task_service.get_weekly_summary(db)
    counts = _scoped_counts(db, ctx)
    return {
        "completed_last_7_days": counts.get("completed", 0),
        "due_next_7_days": [],
        "overdue_count": counts.get("overdue", 0),
        "in_progress_count": counts.get("in_progress", 0),
        "high_priority_open_count": counts.get("pending", 0) + counts.get("in_progress", 0),
    }


@router.post("", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreate,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> TaskOut:
    check_permission(ctx, PERM_TASK_MANAGE)
    task = task_service.create_task(db, payload)
    if ctx is not None:
        task.organization_id = ctx.organization_id
        task.user_id = ctx.user_id
        db.add(task)
        db.commit()
        db.refresh(task)
    return TaskOut.model_validate(task)


@router.get("/{task_id}", response_model=TaskOut)
def get_task(
    task_id: str,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> TaskOut:
    check_permission(ctx, PERM_TASK_MANAGE)
    return TaskOut.model_validate(_get_scoped_task(db, task_id, ctx))


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(
    task_id: str,
    payload: TaskUpdate,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> TaskOut:
    check_permission(ctx, PERM_TASK_MANAGE)
    _get_scoped_task(db, task_id, ctx)
    return TaskOut.model_validate(task_service.update_task(db, task_id, payload))


@router.post("/{task_id}/complete", response_model=TaskOut)
def complete_task(
    task_id: str,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> TaskOut:
    check_permission(ctx, PERM_TASK_MANAGE)
    _get_scoped_task(db, task_id, ctx)
    return TaskOut.model_validate(task_service.complete_task(db, task_id))


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(
    task_id: str,
    ctx: TenantContext | None = Depends(get_optional_tenant_context),
    db: Session = Depends(get_db),
) -> Response:
    check_permission(ctx, PERM_TASK_MANAGE)
    _get_scoped_task(db, task_id, ctx)
    task_service.delete_task(db, task_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
