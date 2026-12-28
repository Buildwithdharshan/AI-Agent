from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.models.task import TaskPriority, TaskStatus
from app.schemas.task import TaskCreate, TaskListResponse, TaskOut, TaskUpdate
from app.services import task_service

router = APIRouter(prefix="/tasks", tags=["Tasks"])


@router.get("", response_model=TaskListResponse)
def get_tasks(
    status_filter: TaskStatus | None = Query(default=None, alias="status"),
    priority: TaskPriority | None = Query(default=None),
    db: Session = Depends(get_db),
) -> TaskListResponse:
    tasks, _pending, _completed = task_service.list_tasks(db, status=status_filter, priority=priority)
    counts = task_service.get_task_counts(db)
    return TaskListResponse(
        tasks=[TaskOut.model_validate(t) for t in tasks],
        total=len(tasks),
        pending_count=counts.get("pending", 0),
        in_progress_count=counts.get("in_progress", 0),
        overdue_count=counts.get("overdue", 0),
        completed_count=counts.get("completed", 0),
    )


@router.get("/today", response_model=list[TaskOut])
def get_todays_tasks(db: Session = Depends(get_db)) -> list[TaskOut]:
    return [TaskOut.model_validate(t) for t in task_service.get_todays_tasks(db)]


@router.get("/overdue", response_model=list[TaskOut])
def get_overdue_tasks(db: Session = Depends(get_db)) -> list[TaskOut]:
    return [TaskOut.model_validate(t) for t in task_service.get_overdue_tasks(db)]


@router.get("/summary/weekly")
def get_weekly_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    return task_service.get_weekly_summary(db)


@router.post("", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(payload: TaskCreate, db: Session = Depends(get_db)) -> TaskOut:
    task = task_service.create_task(db, payload)
    return TaskOut.model_validate(task)


@router.get("/{task_id}", response_model=TaskOut)
def get_task(task_id: str, db: Session = Depends(get_db)) -> TaskOut:
    return TaskOut.model_validate(task_service.get_task(db, task_id))


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(task_id: str, payload: TaskUpdate, db: Session = Depends(get_db)) -> TaskOut:
    return TaskOut.model_validate(task_service.update_task(db, task_id, payload))


@router.post("/{task_id}/complete", response_model=TaskOut)
def complete_task(task_id: str, db: Session = Depends(get_db)) -> TaskOut:
    return TaskOut.model_validate(task_service.complete_task(db, task_id))


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(task_id: str, db: Session = Depends(get_db)) -> Response:
    task_service.delete_task(db, task_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
