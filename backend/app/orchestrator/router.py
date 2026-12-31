from __future__ import annotations

import json
import logging
import re
from typing import Any

from pydantic import ValidationError

from app.core.config import get_settings
from app.schemas.tool import PlannedToolCall, RouteDecision
from app.services.llm_service import llm_service
from app.services.task_service import parse_natural_task_fields

logger = logging.getLogger(__name__)

# Patterns for deterministic intent extraction (reliable even with a 0.6B model)
_WEATHER_RE = re.compile(
    r"(?:weather|temperature|forecast|rain|humidity|climate|how\s+hot|how\s+cold)\s+(?:in|at|for|of)\s+([A-Za-z][A-Za-z\s.'-]{1,60})",
    re.IGNORECASE,
)
_WEATHER_GENERAL_RE = re.compile(
    r"\b(today(?:'s)?\s+weather|will\s+it\s+rain|current\s+temperature|humidity|wind\s+speed|weather\s+forecast|next\s+\d+\s+days?\s+weather|rain\s+tomorrow)\b",
    re.IGNORECASE,
)
_CHAT_RENAME_RE = re.compile(
    r"^(?:please\s+)?rename\s+(?:my\s+)?(?:previous|last|latest|this|current)\s+(?:chat|conversation)(?:\s+title)?\s+(?:to|as)\s+[\"']?(.+?)[\"']?$",
    re.IGNORECASE,
)
_DOC_LIST_RE = re.compile(
    r"\b(list|show|view|what\s+are)\s+(?:my\s+)?(?:all\s+)?(?:uploaded\s+)?(?:documents?|pdfs?|files?)\b",
    re.IGNORECASE,
)
_TASK_TODAY_RE = re.compile(
    r"\b(tasks?\s+(?:for\s+)?today|today(?:'s)?\s+tasks?|what\s+(?:are|is)\s+my\s+tasks?\s+today|what\s+do\s+i\s+have\s+today)\b",
    re.IGNORECASE,
)
_TASK_OVERDUE_RE = re.compile(
    r"\b(overdue\s+tasks?|late\s+tasks?|missed\s+tasks?)\b",
    re.IGNORECASE,
)
_TASK_PRIORITY_LIST_RE = re.compile(
    r"\b(critical|high|medium|low)[-\s]+priority\s+tasks?\b",
    re.IGNORECASE,
)
_TASK_FIRST_RE = re.compile(
    r"\b(what\s+should\s+i\s+(?:complete|do|work\s+on)\s+first|most\s+urgent\s+task|next\s+priority\s+task)\b",
    re.IGNORECASE,
)
_TASK_WEEKLY_RE = re.compile(
    r"\b(weekly\s+task\s+summary|task\s+summary\s+(?:for\s+)?this\s+week|tasks?\s+this\s+week)\b",
    re.IGNORECASE,
)
_TASK_PRIORITY_CHANGE_RE = re.compile(
    r"^(?:please\s+)?(?:change|set|update)\s+(?:the\s+)?(?:priority\s+of\s+)?(?:my\s+|the\s+)?(?:task\s+)?[\"']?(.+?)[\"']?\s+to\s+(critical|high|medium|low)(?:\s+priority)?$",
    re.IGNORECASE,
)
_TASK_STATUS_CHANGE_RE = re.compile(
    r"^(?:please\s+)?(?:move|set|mark|change|update)\s+(?:my\s+|the\s+)?(?:task\s+)?[\"']?(.+?)[\"']?\s+(?:to|as)\s+(pending|in\s+progress|in_progress|completed|done|cancelled|canceled)$",
    re.IGNORECASE,
)
_TASK_DUE_MOVE_RE = re.compile(
    r"^(?:please\s+)?(?:move|reschedule|postpone|set|change)\s+(?:the\s+due\s+date\s+(?:of|for)\s+)?(?:my\s+|the\s+)?(?:task\s+)?[\"']?(.+?)[\"']?\s+(?:due\s+)?(?:to|for|by)\s+(.+)$",
    re.IGNORECASE,
)
_TASK_DELETE_VAGUE_RE = re.compile(
    r"^(?:please\s+)?(?:delete|remove)\s+(?:my|a|the)\s+task\s*\.?\s*$",
    re.IGNORECASE,
)
_VERSION_COMPARE_RE = re.compile(
    r"\bcompare\b.*?\b(?:v(?:ersion)?\s*(\d+))\b.*?\b(?:v(?:ersion)?\s*(\d+))\b",
    re.IGNORECASE,
)
_VERSION_MENTION_RE = re.compile(
    r"\b(?:in|from|according\s+to|of)\s+v(?:ersion)?\s*(\d+)\b|\bv(?:ersion)?\s*(\d+)\b",
    re.IGNORECASE,
)
_WEATHER_CITY_PREFIX_RE = re.compile(
    r"\b([A-Za-z][A-Za-z\s.'-]{1,40})\s+(?:weather|temperature|forecast)\b",
    re.IGNORECASE,
)
_DATETIME_RE = re.compile(
    r"\b(what(?:'s|\s+is)\s+the\s+(?:current\s+)?(?:time|date|day)|current\s+(?:time|date)|today(?:'s)?\s+date|what\s+time\s+is\s+it|what\s+day\s+is\s+(?:it|today))\b",
    re.IGNORECASE,
)
_CALC_KEYWORDS_RE = re.compile(
    r"\b(calculate|compute|solve|evaluate|math|what\s+is|equals?)\b",
    re.IGNORECASE,
)
_PURE_MATH_RE = re.compile(
    r"^[\s\d+\-*/^()%.,×÷−–]+$"
)
_MATH_EXPR_EXTRACT_RE = re.compile(
    r"(?:calculate|compute|evaluate|solve|what(?:'s|\s+is))\s+([0-9a-zA-Z+\-*/^()%.,×÷−–\s]{2,150})",
    re.IGNORECASE,
)
_HAS_MATH_OP_RE = re.compile(
    r"(?:\d\s*[+\-*/^×÷−–%]\s*\d|\b(?:sqrt|sin|cos|tan|log|log10|ln|factorial|pow|abs|cbrt)\s*\(|\d+\s*%\s*of\s*\d+|square\s+root\s+of\s+\d+)",
    re.IGNORECASE,
)
_RAG_EXPLICIT_RE = re.compile(
    r"\b(document|documents|pdf|docx|file|files|uploaded|knowledge\s+base|notes|report|paper|handbook|manual|policy|resume|cv|contract|according\s+to\s+(?:the|my))\b",
    re.IGNORECASE,
)
_TASK_LIST_RE = re.compile(
    r"\b(show|list|view|get|what\s+are|check|display)\s+(?:my\s+)?(?:all\s+)?(pending|in[\s_]progress|completed|done|open|finished|cancelled|canceled|all)?\s*(?:tasks?|to-?dos?|reminders?)\b",
    re.IGNORECASE,
)
_TASK_CREATE_RE = re.compile(
    r"^(?:please\s+)?(?:add|create|new|remind\s+me\s+to|make\s+a\s+task(?:\s+to)?|add\s+a?\s*task(?:\s+to)?|add\s+to-?do)\s+(?:task\s+|to-?do\s+)?[:\-]?\s*(.+)",
    re.IGNORECASE,
)
_TASK_COMPLETE_RE = re.compile(
    r"^(?:please\s+)?(?:complete|finish|mark\s+(?:as\s+)?done|mark\s+(?:as\s+)?completed|close)\s+(?:my\s+|the\s+)?(?:task\s+)?[\"']?(.+?)[\"']?(?:\s+as\s+(?:done|completed))?$",
    re.IGNORECASE,
)
_TASK_DELETE_RE = re.compile(
    r"^(?:please\s+)?(?:delete|remove)\s+(?:my\s+|the\s+)?task\s+[\"']?(.+?)[\"']?$",
    re.IGNORECASE,
)

LLM_ROUTER_SYSTEM_PROMPT = """You are an intent router for a personal AI assistant.
Respond ONLY with a valid JSON object matching this schema:
{
  "intent": "general_chat" | "rag" | "weather" | "calculator" | "task" | "datetime" | "multi_tool",
  "confidence": 0.0 to 1.0,
  "tool_calls": [
    {"tool_name": "weather_lookup" | "calculator" | "task_management" | "datetime_info" | "document_retrieval", "arguments": {}, "reason": ""}
  ],
  "reasoning": "short explanation"
}
If the query is a normal general knowledge or coding question, set intent="general_chat" and tool_calls=[].
"""


def _clean_city(raw: str) -> str:
    city = raw.strip(" ?!.,;:")
    # Trim trailing filler like "today", "tomorrow", "right now", "and also ..."
    city = re.split(r"\b(?:and|also|plus|today|tomorrow|right\s+now|now|please|this\s+week)\b", city, maxsplit=1, flags=re.I)[0]
    return city.strip(" ?!.,;:")


def _extract_math_expression(text: str) -> str | None:
    stripped = text.strip().rstrip("?.!")
    if _PURE_MATH_RE.match(stripped) and _HAS_MATH_OP_RE.search(stripped):
        return stripped
    # Split clauses so multi-tool queries like "weather in Chennai and calculate 12*4" work
    for clause in re.split(r"\b(?:and\s+also|and\s+then|and|;|\|)\b", stripped, flags=re.I):
        clause = clause.strip(" ?.!")
        m = _MATH_EXPR_EXTRACT_RE.search(clause)
        if m:
            candidate = m.group(1).strip(" ?.!")
            if _HAS_MATH_OP_RE.search(candidate):
                return candidate
        if _HAS_MATH_OP_RE.search(clause):
            # Pull out clean math token sequence or keyword form
            pct = re.search(r"\d+(?:\.\d+)?\s*%\s*of\s*\d+(?:\.\d+)?", clause, re.I)
            if pct:
                return pct.group(0)
            sqrt_phrase = re.search(r"square\s+root\s+of\s+[0-9.]+", clause, re.I)
            if sqrt_phrase:
                return sqrt_phrase.group(0)
            expr_match = re.search(
                r"(?:[a-z]+\s*\([^)]+\)|[\d.]+)(?:\s*[+\-*/^×÷−–%]\s*(?:[a-z]+\s*\([^)]+\)|[\d.()]+))*",
                clause,
                re.I,
            )
            if expr_match and _HAS_MATH_OP_RE.search(expr_match.group(0)):
                return expr_match.group(0).strip()
    return None


def route_deterministic(
    query: str,
    has_documents: bool = False,
    use_rag: bool = True,
    confirm_action: bool = False,
) -> RouteDecision | None:
    """Fast, reliable deterministic rule-based intent router supporting multi-tool queries."""
    text = query.strip()
    if not text:
        return RouteDecision(intent="general_chat", confidence=1.0, router_source="deterministic")

    planned: list[PlannedToolCall] = []
    requires_confirmation = False
    confirmation_message: str | None = None

    # 1. Weather detection (explicit city, prefix city, or default-city general weather query)
    forecast_days = 7 if re.search(r"\b7[-\s]*days?\b|\bnext\s+week\b|\bweek\b", text, re.I) else 5
    w_match = _WEATHER_RE.search(text)
    if w_match:
        city = _clean_city(w_match.group(1))
        if len(city) >= 2:
            planned.append(
                PlannedToolCall(
                    tool_name="weather_lookup",
                    arguments={"city": city, "forecast_days": forecast_days},
                    reason=f"Detected weather query for '{city}'",
                )
            )
    else:
        w2 = _WEATHER_CITY_PREFIX_RE.search(text)
        matched_weather = False
        if w2:
            candidate = _clean_city(w2.group(1))
            if candidate.lower() not in {"the", "a", "my", "current", "today", "todays", "local", "is", "show", "get", "check", "days", "day"} and len(candidate) >= 2:
                planned.append(
                    PlannedToolCall(
                        tool_name="weather_lookup",
                        arguments={"city": candidate, "forecast_days": forecast_days},
                        reason=f"Detected weather query for '{candidate}'",
                    )
                )
                matched_weather = True
        if not matched_weather and _WEATHER_GENERAL_RE.search(text):
            default_city = get_settings().default_city
            planned.append(
                PlannedToolCall(
                    tool_name="weather_lookup",
                    arguments={"city": default_city, "forecast_days": forecast_days},
                    reason=f"Detected weather query using default city '{default_city}'",
                )
            )

    # 2. Calculator detection
    math_expr = _extract_math_expression(text)
    if math_expr:
        planned.append(
            PlannedToolCall(
                tool_name="calculator",
                arguments={"expression": math_expr},
                reason=f"Detected mathematical expression '{math_expr}'",
            )
        )

    # 3. Date & Time detection
    if _DATETIME_RE.search(text):
        planned.append(
            PlannedToolCall(
                tool_name="datetime_info",
                arguments={},
                reason="Detected date/time query",
            )
        )

    # 3b. Chat history rename detection
    c_rename = _CHAT_RENAME_RE.match(text)
    if c_rename:
        new_title = c_rename.group(1).strip()
        planned.append(
            PlannedToolCall(
                tool_name="chat_history",
                arguments={"action": "rename_previous", "new_title": new_title},
                reason=f"Detected conversation rename request to '{new_title}'",
            )
        )

    # 3c. Document management list detection
    if _DOC_LIST_RE.search(text):
        planned.append(
            PlannedToolCall(
                tool_name="document_management",
                arguments={"action": "list"},
                reason="Detected uploaded documents listing request",
            )
        )

    # 4. Task management detection (today / overdue / first / weekly / priority / list / create / complete / delete)
    task_handled = False
    if _TASK_FIRST_RE.search(text):
        planned.append(
            PlannedToolCall(
                tool_name="task_management",
                arguments={"action": "recommend_first"},
                reason="Detected task prioritization request",
            )
        )
        task_handled = True

    if not task_handled and _TASK_WEEKLY_RE.search(text):
        planned.append(
            PlannedToolCall(
                tool_name="task_management",
                arguments={"action": "weekly_summary"},
                reason="Detected weekly task summary request",
            )
        )
        task_handled = True

    if not task_handled and _TASK_TODAY_RE.search(text):
        planned.append(
            PlannedToolCall(
                tool_name="task_management",
                arguments={"action": "today"},
                reason="Detected today's tasks request",
            )
        )
        task_handled = True

    if not task_handled and _TASK_OVERDUE_RE.search(text):
        planned.append(
            PlannedToolCall(
                tool_name="task_management",
                arguments={"action": "overdue"},
                reason="Detected overdue tasks request",
            )
        )
        task_handled = True

    if not task_handled:
        t_status_chg = _TASK_STATUS_CHANGE_RE.match(text)
        if t_status_chg:
            raw_status = t_status_chg.group(2).lower().replace(" ", "_")
            status_norm = {"done": "completed", "canceled": "cancelled"}.get(raw_status, raw_status)
            cleaned_target = re.sub(r"\btask$", "", t_status_chg.group(1).strip(), flags=re.I).strip()
            planned.append(
                PlannedToolCall(
                    tool_name="task_management",
                    arguments={
                        "action": "update",
                        "query": cleaned_target,
                        "status": status_norm,
                    },
                    reason=f"Detected task status update to '{status_norm}'",
                )
            )
            task_handled = True

    if not task_handled:
        t_prio_chg = _TASK_PRIORITY_CHANGE_RE.match(text)
        if t_prio_chg:
            cleaned_target = re.sub(r"\btask$", "", t_prio_chg.group(1).strip(), flags=re.I).strip()
            planned.append(
                PlannedToolCall(
                    tool_name="task_management",
                    arguments={
                        "action": "update",
                        "query": cleaned_target,
                        "priority": t_prio_chg.group(2).lower(),
                    },
                    reason="Detected task priority change request",
                )
            )
            task_handled = True

    if not task_handled:
        t_due_move = _TASK_DUE_MOVE_RE.match(text)
        if t_due_move:
            from app.services.task_service import parse_natural_due_date

            parsed_dt = parse_natural_due_date(t_due_move.group(2))
            if parsed_dt is not None:
                cleaned_target = re.sub(r"\btask$", "", t_due_move.group(1).strip(), flags=re.I).strip()
                planned.append(
                    PlannedToolCall(
                        tool_name="task_management",
                        arguments={
                            "action": "update",
                            "query": cleaned_target,
                            "due_date": parsed_dt.isoformat(),
                        },
                        reason=f"Detected task due date change to '{parsed_dt.isoformat()}'",
                    )
                )
                task_handled = True

    if not task_handled:
        t_prio_list = _TASK_PRIORITY_LIST_RE.search(text)
        if t_prio_list:
            planned.append(
                PlannedToolCall(
                    tool_name="task_management",
                    arguments={"action": "list", "priority": t_prio_list.group(1).lower()},
                    reason="Detected priority-filtered task list request",
                )
            )
            task_handled = True

    if not task_handled and _TASK_DELETE_VAGUE_RE.match(text):
        planned.append(
            PlannedToolCall(
                tool_name="task_management",
                arguments={"action": "delete", "query": "", "confirm_destructive": False},
                reason="Vague delete request; showing tasks for selection",
            )
        )
        task_handled = True

    if not task_handled:
        t_delete = _TASK_DELETE_RE.match(text)
        if t_delete:
            target_q = t_delete.group(1).strip()
            planned.append(
                PlannedToolCall(
                    tool_name="task_management",
                    arguments={
                        "action": "delete",
                        "query": target_q,
                        "confirm_destructive": confirm_action,
                    },
                    reason=f"Detected task deletion request for '{target_q}'",
                )
            )
            if not confirm_action:
                requires_confirmation = True
                confirmation_message = f"Are you sure you want to delete the task matching '{target_q}'?"
            task_handled = True

    if not task_handled:
        t_complete = _TASK_COMPLETE_RE.match(text)
        if t_complete:
            target_q = re.sub(r"\btask$", "", t_complete.group(1).strip(), flags=re.I).strip()
            planned.append(
                PlannedToolCall(
                    tool_name="task_management",
                    arguments={"action": "complete", "query": target_q},
                    reason=f"Detected task completion request for '{target_q}'",
                )
            )
            task_handled = True

    if not task_handled:
        t_list = _TASK_LIST_RE.search(text)
        if t_list:
            filter_word = (t_list.group(2) or "").lower().replace(" ", "_")
            status_val = None
            if filter_word in {"pending", "open"}:
                status_val = "pending"
            elif filter_word in {"in_progress"}:
                status_val = "in_progress"
            elif filter_word in {"completed", "done", "finished"}:
                status_val = "completed"
            elif filter_word in {"cancelled", "canceled"}:
                status_val = "cancelled"
            args: dict[str, Any] = {"action": "list"}
            if status_val:
                args["status"] = status_val
            planned.append(
                PlannedToolCall(
                    tool_name="task_management",
                    arguments=args,
                    reason="Detected task list request",
                )
            )
            task_handled = True

    if not task_handled:
        t_create = _TASK_CREATE_RE.match(text)
        if t_create:
            raw_after = t_create.group(1).strip()
            # Guard: bare "add task" / "create task" / "new task" must NOT create a task named "task"!
            if raw_after.lower() in {"task", "a task", "new task", "tasks", "todo", "to-do", "reminder", "it", "one", "something"}:
                return RouteDecision(
                    intent="clarification",
                    confidence=0.96,
                    router_source="deterministic",
                    confirmation_message="What task would you like to add?",
                    reasoning="missing_task_title",
                )
            fields = parse_natural_task_fields(raw_after)
            if not fields["title"] or str(fields["title"]).lower() in {"task", "tasks", "todo", "to-do", "reminder"}:
                return RouteDecision(
                    intent="clarification",
                    confidence=0.96,
                    router_source="deterministic",
                    confirmation_message="What task would you like to add?",
                    reasoning="missing_task_title",
                )
            planned.append(
                PlannedToolCall(
                    tool_name="task_management",
                    arguments={
                        "action": "create",
                        "title": fields["title"],
                        "priority": fields["priority"],
                        "due_date": fields["due_date"],
                        "estimated_minutes": fields.get("estimated_minutes"),
                    },
                    reason="Detected task creation request",
                )
            )
            task_handled = True

    # 4b. Version comparison request (e.g. "Compare HR Policy Version 1 and Version 2")
    if use_rag and has_documents:
        cmp_match = _VERSION_COMPARE_RE.search(text)
        if cmp_match:
            v_a = int(cmp_match.group(1))
            v_b = int(cmp_match.group(2))
            return RouteDecision(
                intent="version_compare",
                confidence=0.96,
                router_source="deterministic",
                tool_calls=[],
                reasoning=f"Requested version comparison between V{v_a} and V{v_b}",
            )

    # 5. Explicit RAG document query detection (with optional explicit version number e.g. "in Version 1")
    if use_rag and has_documents and (_RAG_EXPLICIT_RE.search(text) or _VERSION_MENTION_RE.search(text)):
        ver_match = _VERSION_MENTION_RE.search(text)
        rag_args: dict[str, Any] = {"question": text}
        if ver_match:
            vnum = int(ver_match.group(1) or ver_match.group(2))
            rag_args["version_number"] = vnum
        planned.append(
            PlannedToolCall(
                tool_name="document_retrieval",
                arguments=rag_args,
                reason="Query references uploaded documents" + (f" (Version {rag_args['version_number']})" if "version_number" in rag_args else ""),
            )
        )

    # Delegate clean intent classification to the centralized Intent Classifier
    from app.orchestrator.intent_classifier import (
        INTENT_DOCUMENT_COMPARE,
        INTENT_DOCUMENT_QA,
        INTENT_DOCUMENT_UPLOAD,
        INTENT_DOCUMENT_VERSION_QUERY,
        INTENT_HELP,
        INTENT_MODEL_IDENTITY,
        INTENT_TASK_CREATE,
        INTENT_TASK_DELETE,
        INTENT_TASK_LIST,
        INTENT_TASK_PRIORITY_FILTER,
        INTENT_TASK_STATUS_UPDATE,
        INTENT_TASK_UPDATE,
        INTENT_WEATHER_QUERY,
        classify_intent,
    )

    if not planned:
        ci = classify_intent(text, has_documents=(has_documents and use_rag))
        if ci.intent == INTENT_MODEL_IDENTITY:
            return RouteDecision(
                intent="model_identity",
                confidence=ci.confidence,
                router_source="deterministic",
                reasoning="Model identity question",
            )
        if ci.intent == INTENT_HELP:
            return RouteDecision(
                intent="clarification",
                confidence=ci.confidence,
                router_source="deterministic",
                confirmation_message=(
                    "Here's what I can help you with:\n"
                    "- **Tasks:** Add, list, filter by priority or status, update due dates, mark completed, or delete (with confirmation).\n"
                    "- **Documents:** Upload PDF, Word, or text files; keep versions (V1, V2, ...); compare versions; ask questions with page references.\n"
                    "- **Weather:** Check live weather for any city (e.g., \"weather in Chennai\").\n"
                    "- **Quick Math & Date/Time:** Run safe calculations or check the current time.\n"
                    "- **General Q&A:** Ask programming, technical, or everyday questions."
                ),
                reasoning="Help command",
            )
        if ci.intent == INTENT_DOCUMENT_UPLOAD:
            return RouteDecision(
                intent="clarification",
                confidence=ci.confidence,
                router_source="deterministic",
                confirmation_message=(
                    "You can upload a PDF, Word (.docx), or text (.txt) file by clicking the **paperclip icon** next to the message box or opening **Documents** in the sidebar."
                ),
                reasoning="Document upload guidance",
            )
        if ci.intent == INTENT_TASK_PRIORITY_FILTER:
            return RouteDecision(
                intent="task",
                confidence=ci.confidence,
                router_source="deterministic",
                tool_calls=[
                    PlannedToolCall(
                        tool_name="task_management",
                        arguments={"action": "list", "priority": ci.entities["priority"]},
                        reason=f"Detected {ci.entities['priority']} priority task filter",
                    )
                ],
                reasoning=f"Priority filter: {ci.entities['priority']}",
            )
        if ci.intent == INTENT_TASK_LIST:
            ent = ci.entities
            args = {"action": ent.get("mode", "list")}
            if ent.get("status"):
                args["status"] = ent["status"]
            return RouteDecision(
                intent="task",
                confidence=ci.confidence,
                router_source="deterministic",
                tool_calls=[PlannedToolCall(tool_name="task_management", arguments=args, reason="List actual tasks from DB")],
                reasoning="Task list command",
            )
        if ci.intent == INTENT_TASK_DELETE:
            ent = ci.entities
            mode = ent.get("mode", "list_all")
            if mode == "latest":
                return RouteDecision(
                    intent="task",
                    confidence=ci.confidence,
                    router_source="deterministic",
                    tool_calls=[PlannedToolCall(tool_name="task_management", arguments={"action": "delete", "query": "__latest__", "confirm_destructive": confirm_action}, reason="Resolve latest task for deletion confirmation")],
                    reasoning="Delete latest task",
                )
            if mode == "list_all":
                return RouteDecision(
                    intent="task",
                    confidence=ci.confidence,
                    router_source="deterministic",
                    tool_calls=[PlannedToolCall(tool_name="task_management", arguments={"action": "delete", "query": "", "confirm_destructive": False}, reason="List actual tasks for deletion selection")],
                    reasoning="Delete task (no target given)",
                )
            if mode == "query":
                q = ent["query"]
                return RouteDecision(
                    intent="task",
                    confidence=ci.confidence,
                    router_source="deterministic",
                    tool_calls=[PlannedToolCall(tool_name="task_management", arguments={"action": "delete", "query": q, "confirm_destructive": confirm_action}, reason=f"Delete task matching '{q}'")],
                    requires_confirmation=not confirm_action,
                    confirmation_message=f"Are you sure you want to delete the task matching '{q}'?",
                    reasoning="Delete specific task",
                )
        if ci.intent == INTENT_TASK_CREATE:
            ent = ci.entities
            if not ent.get("title"):
                return RouteDecision(
                    intent="clarification",
                    confidence=ci.confidence,
                    router_source="deterministic",
                    confirmation_message="What task would you like to add?",
                    reasoning="missing_task_title",
                )
            return RouteDecision(
                intent="task",
                confidence=ci.confidence,
                router_source="deterministic",
                tool_calls=[
                    PlannedToolCall(
                        tool_name="task_management",
                        arguments={
                            "action": "create",
                            "title": ent["title"],
                            "priority": ent.get("priority") or "medium",
                            "due_date": ent.get("due_date"),
                            "estimated_minutes": ent.get("estimated_minutes"),
                        },
                        reason="Create task in DB",
                    )
                ],
                reasoning="Task create command",
            )
        if ci.intent == INTENT_TASK_STATUS_UPDATE:
            return RouteDecision(
                intent="task",
                confidence=ci.confidence,
                router_source="deterministic",
                tool_calls=[
                    PlannedToolCall(
                        tool_name="task_management",
                        arguments={
                            "action": "update",
                            "query": ci.entities["query"],
                            "status": ci.entities["status"],
                        },
                        reason="Update task status",
                    )
                ],
                reasoning="Task status update",
            )
        if ci.intent == INTENT_TASK_UPDATE:
            uargs: dict[str, Any] = {"action": "update", "query": ci.entities["query"]}
            if ci.entities.get("priority"):
                uargs["priority"] = ci.entities["priority"]
            if ci.entities.get("due_date"):
                uargs["due_date"] = ci.entities["due_date"]
            return RouteDecision(
                intent="task",
                confidence=ci.confidence,
                router_source="deterministic",
                tool_calls=[PlannedToolCall(tool_name="task_management", arguments=uargs, reason="Update task")],
                reasoning="Task update",
            )
        if ci.intent == INTENT_WEATHER_QUERY:
            city = ci.entities.get("city") or get_settings().default_city
            return RouteDecision(
                intent="weather",
                confidence=ci.confidence,
                router_source="deterministic",
                tool_calls=[PlannedToolCall(tool_name="weather_lookup", arguments={"city": city, "forecast_days": ci.entities.get("forecast_days", 5)}, reason="Weather lookup")],
                reasoning=f"Weather query for {city}",
            )
        if ci.intent == INTENT_DOCUMENT_COMPARE and use_rag and has_documents:
            return RouteDecision(
                intent="version_compare",
                confidence=ci.confidence,
                router_source="deterministic",
                reasoning="Compare document versions",
            )
        if ci.intent == INTENT_DOCUMENT_VERSION_QUERY and use_rag and has_documents:
            return RouteDecision(
                intent="rag",
                confidence=ci.confidence,
                router_source="deterministic",
                tool_calls=[PlannedToolCall(tool_name="document_retrieval", arguments={"question": text, "version_number": ci.entities["version_number"]}, reason="Version-specific document QA")],
                reasoning="Document version query",
            )
        if ci.intent == INTENT_DOCUMENT_QA and use_rag and has_documents:
            return RouteDecision(
                intent="rag",
                confidence=ci.confidence,
                router_source="deterministic",
                tool_calls=[PlannedToolCall(tool_name="document_retrieval", arguments={"question": text}, reason="Document QA")],
                reasoning="Document QA",
            )

    if planned:
        max_calls = get_settings().router_max_tool_calls
        planned = planned[:max_calls]
        if len(planned) > 1:
            intent = "multi_tool"
        else:
            tool_to_intent = {
                "weather_lookup": "weather",
                "calculator": "calculator",
                "datetime_info": "datetime",
                "task_management": "task",
                "document_retrieval": "rag",
                "chat_history": "chat_history",
                "document_management": "document_mgmt",
            }
            intent = tool_to_intent[planned[0].tool_name]  # type: ignore[assignment]
        return RouteDecision(
            intent=intent,
            confidence=0.92,
            router_source="deterministic",
            tool_calls=planned,
            requires_confirmation=requires_confirmation,
            confirmation_message=confirmation_message,
            reasoning="; ".join(tc.reason for tc in planned),
        )

    return None


async def route_with_llm_fallback(
    query: str,
    has_documents: bool = False,
    use_rag: bool = True,
) -> RouteDecision:
    """Use Qwen3 JSON routing as a validated fallback when rules do not match."""
    settings = get_settings()
    if not settings.router_use_llm_fallback:
        return RouteDecision(
            intent="general_chat",
            confidence=0.6,
            router_source="default_fallback",
            reasoning="LLM router fallback disabled; routing to general chat.",
        )

    # Keep prompt tiny for Qwen3 0.6B
    doc_note = "Uploaded documents are available." if (has_documents and use_rag) else "No uploaded documents are available."
    user_msg = f"Context: {doc_note}\nQuery: {query}"

    try:
        raw = await llm_service.chat(
            messages=[
                {"role": "system", "content": LLM_ROUTER_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.0,
            json_format=True,
            strip_thinking=True,
        )
        parsed = json.loads(raw)
        decision = RouteDecision.model_validate(
            {
                **parsed,
                "router_source": "llm_fallback",
            }
        )
        # Never allow document_retrieval if no docs exist or RAG disabled
        if not (has_documents and use_rag):
            decision.tool_calls = [tc for tc in decision.tool_calls if tc.tool_name != "document_retrieval"]
            if decision.intent == "rag":
                decision.intent = "general_chat"
        decision.tool_calls = decision.tool_calls[: settings.router_max_tool_calls]
        return decision
    except (json.JSONDecodeError, ValidationError, Exception) as exc:
        logger.debug("LLM fallback router skipped/invalid (%s); defaulting to general_chat.", exc)
        return RouteDecision(
            intent="general_chat",
            confidence=0.5,
            router_source="default_fallback",
            reasoning="Fallback to general chat.",
        )


async def decide_route(
    query: str,
    has_documents: bool = False,
    use_rag: bool = True,
    confirm_action: bool = False,
) -> RouteDecision:
    """Primary entrypoint: deterministic rules first, validated LLM fallback second."""
    deterministic = route_deterministic(
        query,
        has_documents=has_documents,
        use_rag=use_rag,
        confirm_action=confirm_action,
    )
    if deterministic is not None:
        return deterministic
    return await route_with_llm_fallback(query, has_documents=has_documents, use_rag=use_rag)
