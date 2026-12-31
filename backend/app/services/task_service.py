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
    clean_title = payload.title.strip()
    # Prevent duplicate task creation on accidental retries within 60 seconds
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=60)
    recent_dup = db.scalar(
        select(Task)
        .where(
            func.lower(Task.title) == clean_title.lower(),
            Task.priority == payload.priority,
            Task.due_date == payload.due_date,
            Task.created_at >= cutoff,
        )
        .order_by(Task.created_at.desc())
        .limit(1)
    )
    if recent_dup is not None:
        return recent_dup

    initial_status = TaskStatus.overdue if (payload.due_date and payload.due_date < today) else TaskStatus.pending
    task = Task(
        title=clean_title,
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


def get_latest_task(db: Session) -> Task | None:
    """Return the most recently created task from the database."""
    return db.scalar(select(Task).order_by(Task.created_at.desc()).limit(1))


def find_matching_tasks_by_query(db: Session, query: str) -> list[Task]:
    """Return all tasks matching by ID, substring, or fuzzy similarity (catches typos like 'rewiew')."""
    import difflib

    q = query.strip()
    if not q:
        return []
    direct = db.get(Task, q)
    if direct:
        return [direct]

    all_tasks = list(db.scalars(select(Task)).all())
    q_low = q.lower()
    q_tokens = [tok for tok in re.findall(r"[a-z0-9]+", q_low) if len(tok) >= 2]

    scored: list[tuple[float, Task]] = []
    for t in all_tasks:
        t_low = t.title.lower()
        # Exact or substring match gets highest priority
        if q_low == t_low:
            scored.append((1.0, t))
            continue
        if q_low in t_low:
            scored.append((0.92, t))
            continue

        # Fuzzy word/phrase match (handles typos like "rewiew Application" vs "Review Application")
        t_tokens = [tok for tok in re.findall(r"[a-z0-9]+", t_low) if len(tok) >= 2]
        if q_tokens and t_tokens:
            matched_tok = 0.0
            for qt in q_tokens:
                best_tok = max(difflib.SequenceMatcher(None, qt, tt).ratio() for tt in t_tokens)
                if best_tok >= 0.72:
                    matched_tok += best_tok
            token_score = matched_tok / len(q_tokens)
        else:
            token_score = 0.0

        seq_score = difflib.SequenceMatcher(None, q_low, t_low).ratio()
        best = max(token_score, seq_score)
        if best >= 0.62:
            scored.append((best, t))

    scored.sort(key=lambda item: (-item[0], item[1].status == TaskStatus.completed, item[1].created_at))
    return [t for _, t in scored]


def find_task_by_query(db: Session, query: str) -> Task | None:
    """Find best matching task by ID or case-insensitive title substring."""
    matches = find_matching_tasks_by_query(db, query)
    return matches[0] if matches else None


_WEEKDAY_MAP = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}


def parse_natural_due_date(text: str) -> date | None:
    """Parse natural relative dates like today, tomorrow, next Monday, in 3 days, or YYYY-MM-DD."""
    today = _today_local()
    lower = (text or "").strip().lower()

    iso_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", lower)
    if iso_match:
        try:
            return date.fromisoformat(iso_match.group(1))
        except ValueError:
            pass

    if re.search(r"\btomorrow\b", lower):
        return today + timedelta(days=1)
    if re.search(r"\btoday\b", lower):
        return today
    if re.search(r"\bday\s+after\s+tomorrow\b", lower):
        return today + timedelta(days=2)

    in_days = re.search(r"\bin\s+(\d{1,3})\s+days?\b", lower)
    if in_days:
        return today + timedelta(days=int(in_days.group(1)))

    wd_match = re.search(
        r"\b(next|this)?\s*(monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tues?|wed|thurs?|fri|sat|sun)\b",
        lower,
    )
    if wd_match:
        qualifier = wd_match.group(1) or ""
        target_wd = _WEEKDAY_MAP[wd_match.group(2)]
        days_ahead = (target_wd - today.weekday()) % 7
        if qualifier == "next" or days_ahead == 0:
            days_ahead = days_ahead + 7 if qualifier == "next" and days_ahead < 7 else (days_ahead or 7)
        return today + timedelta(days=days_ahead)

    if re.search(r"\bnext\s+week\b", lower):
        return today + timedelta(days=7)

    return None


def parse_natural_task_fields(text: str) -> dict[str, object]:
    """Extract priority, due date, and estimated minutes from natural-language task text."""
    working = text.strip()
    priority: str | None = None
    due_date: date | None = parse_natural_due_date(working)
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
        priority = TaskPriority.critical.value
        working = re.sub(r"\b(with\s+)?(critical|p0|blocker)(\s+priority)?\b", "", working, flags=re.I)
    elif re.search(r"\b(urgent|high\s+priority|p1|asap)\b", working, re.I):
        priority = TaskPriority.high.value
        working = re.sub(r"\b(with\s+)?(urgent|high\s+priority|p1|asap)\b", "", working, flags=re.I)
    elif re.search(r"\b(low\s+priority|minor|p3|whenever)\b", working, re.I):
        priority = TaskPriority.low.value
        working = re.sub(r"\b(with\s+)?(low\s+priority|minor|p3|whenever)\b", "", working, flags=re.I)
    elif re.search(r"\b(medium\s+priority|normal\s+priority|p2)\b", working, re.I):
        priority = TaskPriority.medium.value
        working = re.sub(r"\b(with\s+)?(medium\s+priority|normal\s+priority|p2)\b", "", working, flags=re.I)

    # Strip recognized date phrases from title
    working = re.sub(r"\b(?:by|on|due)?\s*\d{4}-\d{2}-\d{2}\b", "", working, flags=re.I)
    working = re.sub(r"\b(?:by|on|due)?\s*(?:day\s+after\s+tomorrow|tomorrow|today|next\s+week)\b", "", working, flags=re.I)
    working = re.sub(r"\b(?:by|on|due)?\s*in\s+\d{1,3}\s+days?\b", "", working, flags=re.I)
    working = re.sub(
        r"\b(?:by|on|due)?\s*(?:next|this)?\s*(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
        "",
        working,
        flags=re.I,
    )

    working = re.sub(r"\s+", " ", working).strip(" ,.;:-")
    return {
        "title": working or text.strip(),
        "priority": priority or TaskPriority.medium.value,
        "priority_explicit": priority is not None,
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
