"""Persistent multi-turn conversation state handler for task workflows & follow-up commands.

Uses conversations.state_json in PostgreSQL/SQLite to track:
- pending_operation: 'create_task' | 'delete_task' | None
- pending_step: 'awaiting_title' | 'awaiting_due_date' | 'awaiting_priority' |
                'awaiting_confirm_delete' | 'awaiting_task_selection' | None
- pending_task_draft: {'title', 'due_date', 'priority'}
- selected_task_id / selected_task_title
- last_displayed_task_ids: ordered list of task UUIDs from the previous response
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.conversation import Conversation
from app.models.task import Task, TaskPriority
from app.orchestrator.intent_classifier import (
    INTENT_TASK_CREATE,
    INTENT_TASK_DELETE,
    classify_intent,
    is_affirmative,
    is_negative,
    parse_ordinal_index,
)
from app.schemas.task import TaskCreate
from app.services import task_service

logger = logging.getLogger(__name__)


_STATE_TTL_MINUTES = 10


def get_conv_state(db: Session, conversation_id: str | None) -> dict[str, Any]:
    if not conversation_id:
        return {}
    conv = db.get(Conversation, conversation_id)
    if conv is None or not isinstance(conv.state_json, dict):
        return {}
    state = dict(conv.state_json)
    # Automatically clear expired pending confirmation/slot states so old prompts never hijack new chats
    expires_at = state.get("expires_at")
    if expires_at:
        try:
            exp = datetime.fromisoformat(expires_at)
            if datetime.now(timezone.utc) > exp:
                cleaned = {}
                if state.get("last_displayed_task_ids"):
                    cleaned["last_displayed_task_ids"] = state["last_displayed_task_ids"]
                conv.state_json = cleaned or None
                db.add(conv)
                db.commit()
                return cleaned
        except Exception:
            pass
    return state


def save_conv_state(db: Session, conversation_id: str | None, state: dict[str, Any]) -> None:
    if not conversation_id:
        return
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        return
    if state.get("pending_operation"):
        state = {
            **state,
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=_STATE_TTL_MINUTES)).isoformat(),
        }
    else:
        state = {k: v for k, v in state.items() if k != "expires_at"}
    conv.state_json = state or None
    db.add(conv)
    db.commit()


def clear_pending_state(db: Session, conversation_id: str | None, *, keep_task_list: bool = True) -> None:
    state = get_conv_state(db, conversation_id)
    new_state: dict[str, Any] = {}
    if keep_task_list and state.get("last_displayed_task_ids"):
        new_state["last_displayed_task_ids"] = state["last_displayed_task_ids"]
    save_conv_state(db, conversation_id, new_state)


def record_displayed_tasks(db: Session, conversation_id: str | None, tasks: list[dict[str, Any]]) -> None:
    if not conversation_id or not tasks:
        return
    state = get_conv_state(db, conversation_id)
    state["last_displayed_task_ids"] = [str(t["id"]) for t in tasks if t.get("id")]
    save_conv_state(db, conversation_id, state)


def _format_task_row_list(tasks: list[Task], heading: str) -> str:
    if not tasks:
        return "You don't have any tasks yet."
    lines = [f"**{heading} ({len(tasks)}):**"]
    for idx, t in enumerate(tasks, start=1):
        due = f" • due {t.due_date.isoformat()}" if t.due_date else ""
        prio = t.priority.value if isinstance(t.priority, TaskPriority) else str(t.priority)
        status = (t.status.value if hasattr(t.status, "value") else str(t.status)).replace("_", " ")
        lines.append(f"{idx}. **{t.title}** — `{prio.upper()}` • `{status}`{due}")
    return "\n".join(lines)


def _parse_priority_reply(text: str) -> str | None:
    low = (text or "").strip().lower()
    if re.search(r"\b(critical|p0)\b", low):
        return "critical"
    if re.search(r"\b(high|urgent|p1)\b", low):
        return "high"
    if re.search(r"\b(medium|normal|med|p2)\b", low):
        return "medium"
    if re.search(r"\b(low|minor|p3)\b", low):
        return "low"
    return None


def _build_result(
    content: str,
    intent: str = "task",
    *,
    model: str = "task_state",
    tasks_data: list[dict[str, Any]] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    tools = []
    if tasks_data is not None:
        tools = [
            {
                "tool_name": "task_management",
                "arguments": {},
                "success": True,
                "summary": content.splitlines()[0] if content else "",
                "data": {"action": "list", "tasks": tasks_data},
                "error": None,
                "duration_ms": 0.0,
                "transport": "db",
            }
        ]
    return {
        "content": content,
        "intent": intent,
        "model": model,
        "sources": [],
        "tools": tools,
        "metadata": metadata or {},
    }


def handle_stateful_turn(
    db: Session,
    conversation_id: str | None,
    user_query: str,
    *,
    confirm_action: bool = False,
    organization_id: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any] | None:
    """Intercept multi-turn task flows, confirmations, and ordinal follow-ups BEFORE routing.

    Returns a complete assistant response dict if handled deterministically, else None.
    Strictly scoped to the authenticated user & organization when provided.
    """
    if not conversation_id:
        return None
    text = (user_query or "").strip()
    if not text:
        return None

    def _in_scope(t: Task | None) -> bool:
        if t is None:
            return False
        if organization_id is None and user_id is None:
            return True
        return t.organization_id == organization_id and t.user_id == user_id

    def _scoped_list() -> list[Task]:
        rows, _, _ = task_service.list_tasks(db)
        return [t for t in rows if _in_scope(t)]

    def _scoped_matches(q: str) -> list[Task]:
        return [t for t in task_service.find_matching_tasks_by_query(db, q) if _in_scope(t)]

    def _scoped_latest() -> Task | None:
        scoped = _scoped_list()
        return max(scoped, key=lambda t: t.created_at) if scoped else None

    state = get_conv_state(db, conversation_id)
    pending_op = state.get("pending_operation")
    pending_step = state.get("pending_step")
    last_ids: list[str] = state.get("last_displayed_task_ids") or []

    # ---- 1. Pending DELETE Confirmation ----
    if pending_op == "delete_task" and pending_step == "awaiting_confirm_delete":
        task_id = state.get("selected_task_id")
        task_title = state.get("selected_task_title", "selected task")
        if is_affirmative(text) or confirm_action:
            if not task_id:
                clear_pending_state(db, conversation_id)
                return _build_result("No task was selected for deletion. Please choose a task first.")
            target = db.get(Task, task_id)
            if not _in_scope(target):
                clear_pending_state(db, conversation_id)
                return _build_result(f"The task **{task_title}** was already removed.")
            real_title = target.title
            task_service.delete_task(db, target.id)
            clear_pending_state(db, conversation_id, keep_task_list=False)
            return _build_result(f"Deleted task **{real_title}**.", metadata={"deleted_task_id": task_id})
        if is_negative(text):
            clear_pending_state(db, conversation_id)
            return _build_result("Deletion cancelled. Your task is safe.")
        # User changed topic completely — clear stale confirmation and let normal router handle it
        clear_pending_state(db, conversation_id)

    # ---- 2. Pending TASK SELECTION (after "delete task" / "task delete") ----
    if pending_op == "delete_task" and pending_step == "awaiting_task_selection":
        if is_negative(text):
            clear_pending_state(db, conversation_id)
            return _build_result("Cancelled task deletion.")
        target: Task | None = None
        ord_idx = parse_ordinal_index(text)
        if ord_idx is not None and last_ids:
            try:
                picked_id = last_ids[ord_idx]
                cand = db.get(Task, picked_id)
                target = cand if _in_scope(cand) else None
            except IndexError:
                return _build_result(f"Please pick a number between 1 and {len(last_ids)}.")
        elif re.search(r"\b(?:latest|last|newest)\b", text, re.I):
            target = _scoped_latest()
        else:
            matches = _scoped_matches(text)
            if len(matches) == 1:
                target = matches[0]
            elif len(matches) > 1:
                serialized = [task_service.serialize_task(t) for t in matches]
                state["last_displayed_task_ids"] = [t.id for t in matches]
                save_conv_state(db, conversation_id, state)
                return _build_result(
                    _format_task_row_list(matches, "Multiple matching tasks found — which one?")
                    + "\n\nReply with the task number (e.g., **1**).",
                    tasks_data=serialized,
                )
        if target is not None:
            state.update(
                {
                    "pending_operation": "delete_task",
                    "pending_step": "awaiting_confirm_delete",
                    "selected_task_id": target.id,
                    "selected_task_title": target.title,
                }
            )
            save_conv_state(db, conversation_id, state)
            return _build_result(
                f"I found **{target.title}** ({target.priority.value} priority). Would you like me to delete it?",
                metadata={
                    "requires_confirmation": True,
                    "pending_query": "yes",
                    "selected_task_id": target.id,
                },
            )
        # User may have switched to a totally different command — clear selection & fall through
        clear_pending_state(db, conversation_id)

    # ---- 3. Pending Multi-Turn TASK CREATE Slot-Filling ----
    if pending_op == "create_task":
        if is_negative(text) and pending_step in ("awaiting_title", "awaiting_due_date", "awaiting_priority"):
            clear_pending_state(db, conversation_id)
            return _build_result("Cancelled creating a task.")

        draft = dict(state.get("pending_task_draft") or {})

        if pending_step == "awaiting_title":
            # Avoid accidentally capturing "show tasks" or "weather in chennai" as a task title
            ci = classify_intent(text)
            if ci.intent not in ("GENERAL_QA", "UNKNOWN"):
                clear_pending_state(db, conversation_id)
                return None
            # Check if user supplied title + date/priority all at once!
            parsed = task_service.parse_natural_task_fields(text)
            draft["title"] = parsed["title"]
            if parsed.get("due_date"):
                draft["due_date"] = parsed["due_date"]
            if parsed.get("priority_explicit"):
                draft["priority"] = parsed["priority"]
            if draft.get("due_date") and draft.get("priority"):
                return _finalize_task_create(db, conversation_id, draft, organization_id=organization_id, user_id=user_id)
            if not draft.get("due_date"):
                state["pending_task_draft"] = draft
                state["pending_step"] = "awaiting_due_date"
                save_conv_state(db, conversation_id, state)
                return _build_result(
                    f"Got it: **{draft['title']}**. When should this task be completed? (Say a date like *tomorrow*, *next Monday*, or *skip*.)"
                )
            state["pending_task_draft"] = draft
            state["pending_step"] = "awaiting_priority"
            save_conv_state(db, conversation_id, state)
            return _build_result("What priority should I assign: **High**, **Medium**, or **Low**?")

        if pending_step == "awaiting_due_date":
            if text.lower() in ("skip", "none", "no date", "later", "anytime"):
                draft["due_date"] = None
            else:
                parsed_due = task_service.parse_natural_due_date(text)
                if parsed_due is None:
                    return _build_result(
                        "I couldn't recognize that date. Try *today*, *tomorrow*, *next Monday*, *YYYY-MM-DD*, or *skip*."
                    )
                draft["due_date"] = parsed_due.isoformat()
            if draft.get("priority"):
                return _finalize_task_create(db, conversation_id, draft, organization_id=organization_id, user_id=user_id)
            state["pending_task_draft"] = draft
            state["pending_step"] = "awaiting_priority"
            save_conv_state(db, conversation_id, state)
            return _build_result("What priority should I assign: **High**, **Medium**, or **Low**?")

        if pending_step == "awaiting_priority":
            prio = _parse_priority_reply(text)
            if prio is None:
                if text.lower() in ("skip", "default", "normal"):
                    prio = "medium"
                else:
                    return _build_result("Please choose a priority: **High**, **Medium**, or **Low**.")
            draft["priority"] = prio
            return _finalize_task_create(db, conversation_id, draft, organization_id=organization_id, user_id=user_id)

    # ---- 4. Fresh Commands that Initiate Stateful Flows ----
    ci = classify_intent(text)

    # Support natural-language task deletion even when user omits the word "task" (e.g. "Delete Review Application.")
    if ci.intent not in (INTENT_TASK_DELETE, INTENT_TASK_CREATE):
        m_nat_del = re.match(r"^\s*(?:please\s+)?(?:delete|remove)\s+(?:my\s+|the\s+)?(.+?)\s*[.!?]*\s*$", text, re.IGNORECASE)
        if m_nat_del:
            cand = m_nat_del.group(1).strip()
            if cand and not re.search(r"\b(?:document|pdf|docx|file|chat|conversation|history|message)\b", cand, re.I):
                if _scoped_matches(cand):
                    ci.intent = INTENT_TASK_DELETE
                    ci.entities = {"mode": "query", "query": cand}

    if ci.intent == INTENT_TASK_CREATE and not ci.entities.get("title"):
        state = {
            **state,
            "pending_operation": "create_task",
            "pending_step": "awaiting_title",
            "pending_task_draft": {},
        }
        save_conv_state(db, conversation_id, state)
        return _build_result("What task would you like to add?")

    if ci.intent == INTENT_TASK_DELETE:
        mode = ci.entities.get("mode")
        if mode == "latest":
            latest = _scoped_latest()
            if latest is None:
                clear_pending_state(db, conversation_id)
                return _build_result("You don't have any tasks yet.")
            state.update(
                {
                    "pending_operation": "delete_task",
                    "pending_step": "awaiting_confirm_delete",
                    "selected_task_id": latest.id,
                    "selected_task_title": latest.title,
                }
            )
            save_conv_state(db, conversation_id, state)
            due_note = f", due {latest.due_date.isoformat()}" if latest.due_date else ""
            return _build_result(
                f"I found your latest task: **{latest.title}** ({latest.priority.value} priority{due_note}). Would you like me to delete it?",
                metadata={
                    "requires_confirmation": True,
                    "pending_query": "yes",
                    "selected_task_id": latest.id,
                },
            )

        if mode == "ordinal" and last_ids:
            idx = int(ci.entities["index"])
            try:
                picked_id = last_ids[idx]
                cand = db.get(Task, picked_id)
                target = cand if _in_scope(cand) else None
            except IndexError:
                return _build_result(f"I couldn't find task #{idx + 1} in the last list ({len(last_ids)} tasks shown).")
            if target is None:
                return _build_result("That task no longer exists in your task list.")
            state.update(
                {
                    "pending_operation": "delete_task",
                    "pending_step": "awaiting_confirm_delete",
                    "selected_task_id": target.id,
                    "selected_task_title": target.title,
                }
            )
            save_conv_state(db, conversation_id, state)
            return _build_result(
                f"I found **{target.title}** ({target.priority.value} priority). Would you like me to delete it?",
                metadata={
                    "requires_confirmation": True,
                    "pending_query": "yes",
                    "selected_task_id": target.id,
                },
            )

        if mode == "list_all":
            tasks = _scoped_list()
            if not tasks:
                clear_pending_state(db, conversation_id)
                return _build_result("You don't have any tasks yet.")
            serialized = [task_service.serialize_task(t) for t in tasks]
            state.update(
                {
                    "pending_operation": "delete_task",
                    "pending_step": "awaiting_task_selection",
                    "last_displayed_task_ids": [t.id for t in tasks],
                }
            )
            save_conv_state(db, conversation_id, state)
            return _build_result(
                _format_task_row_list(tasks, "Here are your current tasks")
                + "\n\nWhich task would you like to delete? Reply with the number (e.g., **1**) or title.",
                tasks_data=serialized,
            )

        if mode == "query":
            q = ci.entities.get("query", "")
            matches = _scoped_matches(q)
            if not matches:
                all_tasks = _scoped_list()
                if not all_tasks:
                    return _build_result("You don't have any tasks yet.")
                serialized = [task_service.serialize_task(t) for t in all_tasks]
                state.update(
                    {
                        "pending_operation": "delete_task",
                        "pending_step": "awaiting_task_selection",
                        "last_displayed_task_ids": [t.id for t in all_tasks],
                    }
                )
                save_conv_state(db, conversation_id, state)
                return _build_result(
                    f"I couldn't find a task matching **{q}**. Here are your current tasks:\n\n"
                    + _format_task_row_list(all_tasks, "Your Tasks")
                    + "\n\nWhich one would you like to delete?",
                    tasks_data=serialized,
                )
            if len(matches) == 1:
                target = matches[0]
                state.update(
                    {
                        "pending_operation": "delete_task",
                        "pending_step": "awaiting_confirm_delete",
                        "selected_task_id": target.id,
                        "selected_task_title": target.title,
                    }
                )
                save_conv_state(db, conversation_id, state)
                return _build_result(
                    f"I found **{target.title}** ({target.priority.value} priority). Would you like me to delete it?",
                    metadata={
                        "requires_confirmation": True,
                        "pending_query": "yes",
                        "selected_task_id": target.id,
                    },
                )
            serialized = [task_service.serialize_task(t) for t in matches]
            state.update(
                {
                    "pending_operation": "delete_task",
                    "pending_step": "awaiting_task_selection",
                    "last_displayed_task_ids": [t.id for t in matches],
                }
            )
            save_conv_state(db, conversation_id, state)
            return _build_result(
                _format_task_row_list(matches, f"Multiple tasks matched '{q}'")
                + "\n\nWhich one would you like to delete? Reply with its number.",
                tasks_data=serialized,
            )

    return None


def _finalize_task_create(
    db: Session,
    conversation_id: str,
    draft: dict[str, Any],
    *,
    organization_id: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    from datetime import date as _date

    due_val = None
    if draft.get("due_date"):
        try:
            due_val = _date.fromisoformat(draft["due_date"])
        except ValueError:
            due_val = None
    prio_str = (draft.get("priority") or "medium").lower()
    if prio_str not in ("critical", "high", "medium", "low"):
        prio_str = "medium"

    created = task_service.create_task(
        db,
        TaskCreate(
            title=draft["title"],
            priority=TaskPriority(prio_str),
            due_date=due_val,
        ),
    )
    if organization_id is not None or user_id is not None:
        created.organization_id = organization_id
        created.user_id = user_id
        db.add(created)
        db.commit()
        db.refresh(created)
    clear_pending_state(db, conversation_id, keep_task_list=False)
    due_line = f"\n- **Due date:** {created.due_date.isoformat()}" if created.due_date else "\n- **Due date:** Not set"
    msg = (
        f"Task created!\n"
        f"- **Title:** {created.title}\n"
        f"- **Priority:** {created.priority.value.capitalize()}\n"
        f"- **Status:** {created.status.value.replace('_', ' ').capitalize()}"
        f"{due_line}"
    )
    return _build_result(msg, tasks_data=[task_service.serialize_task(created)])
