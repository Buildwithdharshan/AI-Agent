from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import NotFoundError
from app.models.task import Task, TaskPriority, TaskStatus
from app.schemas.task import TaskCreate, TaskUpdate

PRIORITY_RANK = {
    TaskPriority.critical: 0,
    TaskPriority.high: 1,
    TaskPriority.medium: 2,
    TaskPriority.low: 3,
}


def _today_local() -> date:
    settings = get_settings()
    try:
        return datetime.now(ZoneInfo(settings.default_timezone)).date()
    except Exception:
        return date.today()


def _sync_overdue_flag(db: Session) -> None:
    """Promote non-completed tasks past their due_date to overdue status cleanly."""
    today = _today_local()
    overdue_tasks = list(
        db.scalars(
            select(Task).where(
                Task.status.in_([TaskStatus.pending, TaskStatus.in_progress]),
                Task.due_date.is_not(None),
                Task.due_date < today,
            )
        ).all()
    )
    if overdue_tasks:
        for t in overdue_tasks:
            t.status = TaskStatus.overdue
            db.add(t)
        db.commit()


def list_tasks(
    db: Session,
    status: TaskStatus | None = None,
    priority: TaskPriority | None = None,
) -> tuple[list[Task], int, int]:
    """Return filtered tasks plus (pending_count, completed_count) for backward compatibility."""
    _sync_overdue_flag(db)
    stmt = select(Task).order_by(
        Task.due_date.asc().nulls_last(),
        Task.created_at.desc(),
    )
    if status is not None:
        stmt = stmt.where(Task.status == status)
    if priority is not None:
        stmt = stmt.where(Task.priority == priority)

    tasks = list(db.scalars(stmt).all())
    # Sort completed tasks to bottom, then by priority rank
    tasks.sort(
        key=lambda t: (
            t.status == TaskStatus.completed,
            PRIORITY_RANK.get(t.priority, 2),
            t.due_date or date.max,
        )
    )
    pending_count = db.scalar(select(func.count(Task.id)).where(Task.status == TaskStatus.pending)) or 0
    completed_count = (
        db.scalar(select(func.count(Task.id)).where(Task.status == TaskStatus.completed)) or 0
    )
    return tasks, int(pending_count), int(completed_count)


def get_task_counts(db: Session) -> dict[str, int]:
    _sync_overdue_flag(db)
    counts = {s.value: 0 for s in TaskStatus}
    rows = db.execute(select(Task.status, func.count(Task.id)).group_by(Task.status)).all()
    for st, cnt in rows:
        key = st.value if isinstance(st, TaskStatus) else str(st)
        counts[key] = int(cnt)
    return counts


def get_todays_tasks(db: Session) -> list[Task]:
    _sync_overdue_flag(db)
    today = _today_local()
    tasks = list(
        db.scalars(
            select(Task).where(
                Task.due_date == today,
                Task.status != TaskStatus.completed,
            )
        ).all()
    )
    tasks.sort(key=lambda t: (PRIORITY_RANK.get(t.priority, 2), t.created_at))
    return tasks


def get_overdue_tasks(db: Session) -> list[Task]:
    _sync_overdue_flag(db)
    tasks = list(db.scalars(select(Task).where(Task.status == TaskStatus.overdue)).all())
    tasks.sort(key=lambda t: (PRIORITY_RANK.get(t.priority, 2), t.due_date or date.min))
    return tasks


def get_recommended_first_task(db: Session) -> Task | None:
    """Choose the single highest-urgency active task (overdue > critical/high > earliest due)."""
    _sync_overdue_flag(db)
    active = list(
        db.scalars(select(Task).where(Task.status != TaskStatus.completed)).all()
    )
    if not active:
        return None
    active.sort(
        key=lambda t: (
            t.status != TaskStatus.overdue,
            PRIORITY_RANK.get(t.priority, 2),
            t.due_date or date.max,
            t.estimated_minutes or 9999,
        )
    )
    return active[0]


def get_weekly_summary(db: Session) -> dict[str, object]:
    _sync_overdue_flag(db)
    today = _today_local()
    week_end = today + timedelta(days=7)
    week_start = today - timedelta(days=7)

    all_tasks = list(db.scalars(select(Task)).all())
    completed_this_week = [
        t
        for t in all_tasks
        if t.status == TaskStatus.completed and t.completed_at and t.completed_at.date() >= week_start
    ]
    due_next_7 = [
        t
        for t in all_tasks
        if t.status != TaskStatus.completed and t.due_date and today <= t.due_date <= week_end
    ]
    overdue = [t for t in all_tasks if t.status == TaskStatus.overdue]
    in_progress = [t for t in all_tasks if t.status == TaskStatus.in_progress]
    high_or_critical = [
        t
        for t in all_tasks
        if t.status != TaskStatus.completed and t.priority in (TaskPriority.critical, TaskPriority.high)
    ]

    return {
        "date": today.isoformat(),
        "total_tasks": len(all_tasks),
        "completed_last_7_days": len(completed_this_week),
        "due_next_7_days": [serialize_task(t) for t in due_next_7],
        "overdue_count": len(overdue),
        "in_progress_count": len(in_progress),
        "high_priority_open_count": len(high_or_critical),
    }


def get_task(db: Session, task_id: str) -> Task:
    task = db.get(Task, task_id)
    if task is None:
        raise NotFoundError(f"Task '{task_id}' not found.", code="task_not_found")
    return task


def create_task(db: Session, payload: TaskCreate) -> Task:
    today = _today_local()
    initial_status = TaskStatus.overdue if (payload.due_date and payload.due_date < today) else TaskStatus.pending
    task = Task(
        title=payload.title.strip(),
        description=payload.description.strip() if payload.description else None,
        priority=payload.priority,
        status=initial_status,
        due_date=payload.due_date,
        estimated_minutes=payload.estimated_minutes,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def update_task(db: Session, task_id: str, payload: TaskUpdate) -> Task:
    task = get_task(db, task_id)
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        if field == "title" and value is not None:
            value = value.strip()
        if field == "description" and value is not None:
            value = value.strip()
        setattr(task, field, value)

    if "status" in data:
        if task.status == TaskStatus.completed:
            task.completed_at = task.completed_at or datetime.now(timezone.utc)
        else:
            task.completed_at = None

    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def complete_task(db: Session, task_id: str) -> Task:
    task = get_task(db, task_id)
    task.status = TaskStatus.completed
    task.completed_at = datetime.now(timezone.utc)
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def delete_task(db: Session, task_id: str) -> None:
    task = get_task(db, task_id)
    db.delete(task)
    db.commit()


def find_task_by_query(db: Session, query: str) -> Task | None:
    """Find best matching task by ID or case-insensitive title substring."""
    q = query.strip()
    if not q:
        return None
    direct = db.get(Task, q)
    if direct:
        return direct
    matches = list(db.scalars(select(Task).where(Task.title.ilike(f"%{q}%"))).all())
    if matches:
        matches.sort(key=lambda t: (t.status == TaskStatus.completed, t.created_at))
        return matches[0]
    return None


def parse_natural_task_fields(text: str) -> dict[str, object]:
    """Extract priority, due date, and estimated minutes from natural-language task text."""
    today = _today_local()
    working = text.strip()
    priority = TaskPriority.medium
    due_date: date | None = None
    estimated_minutes: int | None = None

    # Estimated duration detection (e.g., "30 mins", "2 hours")
    hr_match = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\b", working, re.I)
    min_match = re.search(r"\b(\d+)\s*(?:minutes?|mins?)\b", working, re.I)
    if hr_match:
        estimated_minutes = int(float(hr_match.group(1)) * 60)
        working = re.sub(r"\b(?:est(?:imated)?|takes?)?\s*\d+(?:\.\d+)?\s*(?:hours?|hrs?)\b", "", working, flags=re.I)
    elif min_match:
        estimated_minutes = int(min_match.group(1))
        working = re.sub(r"\b(?:est(?:imated)?|takes?)?\s*\d+\s*(?:minutes?|mins?)\b", "", working, flags=re.I)

    # Priority detection
    if re.search(r"\b(critical|p0|blocker)\b", working, re.I):
        priority = TaskPriority.critical
        working = re.sub(r"\b(with\s+)?(critical|p0|blocker)(\s+priority)?\b", "", working, flags=re.I)
    elif re.search(r"\b(urgent|high\s+priority|p1|asap)\b", working, re.I):
        priority = TaskPriority.high
        working = re.sub(r"\b(with\s+)?(urgent|high\s+priority|p1|asap)\b", "", working, flags=re.I)
    elif re.search(r"\b(low\s+priority|minor|p3|whenever)\b", working, re.I):
        priority = TaskPriority.low
        working = re.sub(r"\b(with\s+)?(low\s+priority|minor|p3|whenever)\b", "", working, flags=re.I)
    elif re.search(r"\b(medium\s+priority|normal\s+priority|p2)\b", working, re.I):
        priority = TaskPriority.medium
        working = re.sub(r"\b(with\s+)?(medium\s+priority|normal\s+priority|p2)\b", "", working, flags=re.I)

    # ISO date YYYY-MM-DD
    iso_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", working)
    if iso_match:
        try:
            due_date = date.fromisoformat(iso_match.group(1))
            working = re.sub(r"\b(by|on|due)?\s*" + re.escape(iso_match.group(1)), "", working, flags=re.I)
        except ValueError:
            pass
    elif re.search(r"\btomorrow\b", working, re.I):
        due_date = today + timedelta(days=1)
        working = re.sub(r"\b(by|on|due)?\s*tomorrow\b", "", working, flags=re.I)
    elif re.search(r"\btoday\b", working, re.I):
        due_date = today
        working = re.sub(r"\b(by|on|due)?\s*today\b", "", working, flags=re.I)
    elif re.search(r"\bnext\s+week\b", working, re.I):
        due_date = today + timedelta(days=7)
        working = re.sub(r"\b(by|on|due)?\s*next\s+week\b", "", working, flags=re.I)

    working = re.sub(r"\s+", " ", working).strip(" ,.;:-")
    return {
        "title": working or text.strip(),
        "priority": priority.value,
        "due_date": due_date.isoformat() if due_date else None,
        "estimated_minutes": estimated_minutes,
    }


def serialize_task(task: Task) -> dict[str, object]:
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "priority": task.priority.value if isinstance(task.priority, TaskPriority) else str(task.priority),
        "status": task.status.value if isinstance(task.status, TaskStatus) else str(task.status),
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "estimated_minutes": task.estimated_minutes,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "created_at": task.created_at.isoformat() if task.created_at else None,
    }
