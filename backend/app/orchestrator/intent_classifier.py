"""Centralized Intent Classifier & Entity Extractor.

Classifies natural-language requests, short commands, reversed word orders,
and common typos cleanly into explicit intents before routing to tools or LLM.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.services.task_service import parse_natural_due_date, parse_natural_task_fields

# Public taxonomy requested for assistant routing
INTENT_GENERAL_QA = "GENERAL_QA"
INTENT_TASK_CREATE = "TASK_CREATE"
INTENT_TASK_LIST = "TASK_LIST"
INTENT_TASK_DELETE = "TASK_DELETE"
INTENT_TASK_UPDATE = "TASK_UPDATE"
INTENT_TASK_STATUS_UPDATE = "TASK_STATUS_UPDATE"
INTENT_TASK_PRIORITY_FILTER = "TASK_PRIORITY_FILTER"
INTENT_DOCUMENT_UPLOAD = "DOCUMENT_UPLOAD"
INTENT_DOCUMENT_QA = "DOCUMENT_QA"
INTENT_DOCUMENT_VERSION_QUERY = "DOCUMENT_VERSION_QUERY"
INTENT_DOCUMENT_COMPARE = "DOCUMENT_COMPARE"
INTENT_WEATHER_QUERY = "WEATHER_QUERY"
INTENT_MODEL_IDENTITY = "MODEL_IDENTITY"
INTENT_HELP = "HELP"
INTENT_UNKNOWN = "UNKNOWN"

# Ordinal lookup for follow-up commands ("delete the second one", "mark #2 done")
_ORDINALS: dict[str, int] = {
    "first": 0, "1st": 0, "one": 0,
    "second": 1, "2nd": 1, "two": 1,
    "third": 2, "3rd": 2, "three": 2,
    "fourth": 3, "4th": 3, "four": 3,
    "fifth": 4, "5th": 4, "five": 4,
    "sixth": 5, "6th": 5, "six": 5,
    "seventh": 6, "7th": 6, "seven": 6,
    "eighth": 7, "8th": 7, "eight": 7,
    "ninth": 8, "9th": 8, "nine": 8,
    "tenth": 9, "10th": 9, "ten": 9,
    "last": -1, "latest": -1, "newest": -1, "recent": -1,
}

# Common typo normalization (applied to tokens only for classification, never destroys user titles)
_TYPO_MAP = {
    "taks": "task",
    "tsak": "task",
    "takss": "tasks",
    "tasts": "tasks",
    "taskes": "tasks",
    "delte": "delete",
    "delet": "delete",
    "dlete": "delete",
    "remvoe": "remove",
    "prority": "priority",
    "priorty": "priority",
    "priotiy": "priority",
    "hight": "high",
    "hiqh": "high",
    "meduim": "medium",
    "medim": "medium",
    "wether": "weather",
    "weathr": "weather",
    "waether": "weather",
    "tempurature": "temperature",
    "complte": "complete",
    "complet": "complete",
    "pendng": "pending",
    "pnding": "pending",
    "latst": "latest",
    "lastest": "latest",
    "shwo": "show",
    "lsit": "list",
    "modle": "model",
    "documnt": "document",
    "compair": "compare",
    "verison": "version",
}

_AFFIRMATIVE_RE = re.compile(
    r"^\s*(?:yes|y|yeah|yep|yup|sure|ok|okay|confirm|confirmed|delete|delete\s+it|proceed|go\s+ahead|do\s+it|please\s+do|accept)\s*[.!]*\s*$",
    re.IGNORECASE,
)
_NEGATIVE_RE = re.compile(
    r"^\s*(?:no|n|nope|nah|cancel|cancelled|canceled|stop|abort|never\s*mind|dont|don't|don't\s+delete|dont\s+delete|do\s+not\s+delete|keep\s+it|skip|forget\s+it)\s*[.!]*\s*$",
    re.IGNORECASE,
)


def normalize_typos(text: str) -> str:
    """Normalize common spelling mistakes in command keywords."""
    words = text.split()
    fixed = []
    for w in words:
        bare = w.lower().strip(".,!?;:\"'()")
        if bare in _TYPO_MAP:
            fixed.append(_TYPO_MAP[bare])
        else:
            fixed.append(w)
    return " ".join(fixed)


def is_affirmative(text: str) -> bool:
    return bool(_AFFIRMATIVE_RE.match(text or ""))


def is_negative(text: str) -> bool:
    return bool(_NEGATIVE_RE.match(text or ""))


def parse_ordinal_index(text: str) -> int | None:
    """Extract 0-based index from phrases like 'the second one', '#2', 'task 3', 'last one'."""
    low = (text or "").lower()
    # Explicit "#2" or "number 2" or "task 2" or bare "2"
    m_num = re.search(r"(?:#|number\s+|num\s+|task\s+|item\s+|option\s+)(\d{1,2})\b", low)
    if m_num:
        idx = int(m_num.group(1))
        return idx - 1 if idx >= 1 else None
    if re.match(r"^\s*\d{1,2}\s*[.)]?\s*$", low):
        idx = int(re.sub(r"\D", "", low))
        return idx - 1 if idx >= 1 else None
    # Word ordinals ("first", "second", "2nd", "last", "latest")
    for word, idx in _ORDINALS.items():
        if re.search(rf"\b{re.escape(word)}\b", low):
            # Avoid matching bare "one" in unrelated sentences unless paired with "the one"/"this one"
            if word in ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"):
                if not re.match(rf"^\s*(?:delete|remove|complete|finish|mark|select|pick|choose)?\s*(?:the\s+|number\s+|#)?{word}\b", low):
                    continue
            return idx
    return None


@dataclass
class ClassifiedIntent:
    intent: str
    confidence: float = 0.9
    entities: dict[str, Any] = field(default_factory=dict)
    normalized_text: str = ""


_TASK_WORD_RE = re.compile(r"\b(?:tasks?|to-?dos?|reminders?)\b", re.IGNORECASE)
_QUESTION_ABOUT_CONCEPT_RE = re.compile(
    r"^\s*(?:what\s+is|what\s+are|explain|define|how\s+does|how\s+do|why\s+is|why\s+do|write\s+a\s+(?:python|code|script|function)|tell\s+me\s+about|difference\s+between)\b",
    re.IGNORECASE,
)

# Model identity (broad, catches "what is your model", "which llm", "what model", etc.)
_MODEL_ID_RE = re.compile(
    r"\b(?:what|which|tell\s+me|name)\s+(?:is\s+|are\s+)?(?:your|the\s+assistant(?:'s)?|this\s+app(?:'s)?|this)?\s*(?:ai\s+|llm\s+|language\s+)?model(?:\s+(?:are\s+you|do\s+you\s+use|is\s+this|are\s+you\s+using|name|version))?\b|"
    r"\b(?:what|which)\s+(?:ai\s+|llm\s+)?model\s+(?:are\s+you|do\s+you\s+use|powers?\s+this|is\s+running)\b|"
    r"\bwho\s+powered\s+you\b|\byour\s+model\s*(?:name)?\b|\bwhat\s+llm\b",
    re.IGNORECASE,
)

_HELP_RE = re.compile(
    r"^\s*(?:help|what\s+can\s+you\s+do|how\s+to\s+use|commands|features|capabilities|menu)\s*[?!.]*\s*$",
    re.IGNORECASE,
)

_DOC_UPLOAD_RE = re.compile(
    r"\b(?:how\s+(?:do|can)\s+i\s+upload|upload\s+(?:a\s+|my\s+)?(?:pdf|doc|docx|document|file))\b",
    re.IGNORECASE,
)

_COMPARE_VER_RE = re.compile(
    r"\bcompare\b.*?\bv(?:ersion)?\s*(\d+)\b.*?\bv(?:ersion)?\s*(\d+)\b",
    re.IGNORECASE,
)
_VERSION_QUERY_RE = re.compile(
    r"\b(?:in|from|according\s+to|of)\s+v(?:ersion)?\s*(\d+)\b|\bv(?:ersion)?\s*(\d+)\b",
    re.IGNORECASE,
)

_PRIORITY_WORD_RE = re.compile(r"\b(critical|high|urgent|medium|normal|low)\b", re.IGNORECASE)
_STATUS_WORD_RE = re.compile(
    r"\b(pending|in[\s_\-]progress|completed|complete|done|finished|cancelled|canceled|overdue|open)\b",
    re.IGNORECASE,
)
_DELETE_VERB_RE = re.compile(r"\b(?:delete|remove|drop|erase|clear)\b", re.IGNORECASE)
_LIST_VERB_RE = re.compile(r"\b(?:list|show|view|display|get|fetch|see|all|my|check|what\s+are)\b", re.IGNORECASE)
_CREATE_START_RE = re.compile(
    r"^\s*(?:please\s+)?(?:add|create|new|make|remind\s+me(?:\s+to)?|schedule|insert)\b",
    re.IGNORECASE,
)
_WEATHER_WORD_RE = re.compile(r"\b(?:weather|temperature|forecast|humidity|wind\s+speed|rain|climate)\b", re.IGNORECASE)


def _extract_task_title_for_create(text: str) -> str | None:
    """Extract real task title from a create command, returning None when user only said 'add task'."""
    t = text.strip()
    # Remove leading command words iteratively
    t = re.sub(
        r"^\s*(?:please\s+)?(?:add|create|make|new|schedule|remind\s+me\s+to|remind\s+me)\s+",
        "",
        t,
        count=1,
        flags=re.IGNORECASE,
    )
    t = re.sub(
        r"^(?:a\s+|an\s+|the\s+|my\s+|new\s+)?(?:task|to-?do|reminder)(?:\s+(?:to|for|called|named|titled|:|-))?\s*",
        "",
        t,
        count=1,
        flags=re.IGNORECASE,
    )
    t = t.strip(" :,-.")
    # Guard: if nothing left OR only the bare word "task"/"todo"/"reminder"
    if not t or t.lower() in {"task", "a task", "new task", "tasks", "todo", "to-do", "reminder", "it", "one", "something", "me"}:
        return None
    return t


def _map_priority(word: str) -> str:
    w = word.lower()
    if w == "urgent":
        return "high"
    if w == "normal":
        return "medium"
    return w


def _map_status(word: str) -> str:
    w = word.lower().replace("-", "_").replace(" ", "_")
    if w in ("complete", "done", "finished"):
        return "completed"
    if w in ("canceled",):
        return "cancelled"
    if w in ("open",):
        return "pending"
    return w


def classify_intent(raw_text: str, *, has_documents: bool = False) -> ClassifiedIntent:
    """Deterministically classify intent and extract entities cleanly."""
    text = (raw_text or "").strip()
    if not text:
        return ClassifiedIntent(intent=INTENT_UNKNOWN, confidence=0.0, normalized_text="")

    norm = normalize_typos(text)
    low = norm.lower().strip(" ?!.,")

    # 1. Model Identity (check BEFORE general QA)
    if _MODEL_ID_RE.search(low) and not _TASK_WORD_RE.search(low):
        return ClassifiedIntent(intent=INTENT_MODEL_IDENTITY, confidence=0.98, normalized_text=norm)

    # 2. Help
    if _HELP_RE.match(low):
        return ClassifiedIntent(intent=INTENT_HELP, confidence=0.98, normalized_text=norm)

    # 3. Weather query
    if _WEATHER_WORD_RE.search(low):
        city = None
        m1 = re.search(
            r"(?:weather|temperature|forecast|rain|humidity|climate)\s+(?:in|at|for|of)\s+([A-Za-z][A-Za-z\s.'-]{1,50})",
            norm,
            re.IGNORECASE,
        )
        m2 = re.search(r"\b([A-Za-z][A-Za-z\s.'-]{1,40})\s+(?:weather|temperature|forecast)\b", norm, re.IGNORECASE)
        if m1:
            city = m1.group(1)
        elif m2:
            cand = m2.group(1).strip()
            if cand.lower() not in {"the", "a", "my", "current", "today", "todays", "local", "is", "show", "get", "check", "what", "whats"}:
                city = cand
        if city:
            city = re.split(r"\b(?:and|also|today|tomorrow|now|please|this\s+week)\b", city, maxsplit=1, flags=re.I)[0].strip(" ?!.,;:")
        days = 7 if re.search(r"\b7[-\s]*days?\b|\bnext\s+week\b|\bweek\b", low) else 5
        return ClassifiedIntent(
            intent=INTENT_WEATHER_QUERY,
            confidence=0.95,
            entities={"city": city, "forecast_days": days},
            normalized_text=norm,
        )

    # 4. Document upload guidance / compare / version query
    if _DOC_UPLOAD_RE.search(low):
        return ClassifiedIntent(intent=INTENT_DOCUMENT_UPLOAD, confidence=0.9, normalized_text=norm)

    cmp_m = _COMPARE_VER_RE.search(low)
    if cmp_m and has_documents:
        return ClassifiedIntent(
            intent=INTENT_DOCUMENT_COMPARE,
            confidence=0.96,
            entities={"version_a": int(cmp_m.group(1)), "version_b": int(cmp_m.group(2))},
            normalized_text=norm,
        )

    # 5. Guard: obvious general knowledge questions ("What is Python?", "Explain OOP")
    # Do NOT misclassify into task management unless they explicitly mention tasks!
    if _QUESTION_ABOUT_CONCEPT_RE.match(low) and not _TASK_WORD_RE.search(low) and not _VERSION_QUERY_RE.search(low):
        if not re.search(r"\b(?:document|pdf|docx|file|uploaded|policy|handbook|manual|resume)\b", low):
            return ClassifiedIntent(intent=INTENT_GENERAL_QA, confidence=0.9, normalized_text=norm)

    # 6. Task DELETE (supports "delete task", "task delete", "delete latest task", "delete the second one", "remove task X")
    if _DELETE_VERB_RE.search(low):
        has_task = bool(_TASK_WORD_RE.search(low))
        ord_idx = parse_ordinal_index(low)
        is_latest = bool(re.search(r"\b(?:latest|last|newest|most\s+recent|recent)\b", low))
        if has_task or ord_idx is not None or is_latest:
            if is_latest:
                return ClassifiedIntent(
                    intent=INTENT_TASK_DELETE,
                    confidence=0.96,
                    entities={"mode": "latest"},
                    normalized_text=norm,
                )
            if ord_idx is not None and (re.search(r"\bone\b|\btask\b|\bitem\b|#\d", low) or ord_idx >= 0):
                return ClassifiedIntent(
                    intent=INTENT_TASK_DELETE,
                    confidence=0.94,
                    entities={"mode": "ordinal", "index": ord_idx},
                    normalized_text=norm,
                )
            # Extract explicit title query after stripping verb + task keyword
            target = re.sub(
                r"\b(?:please|delete|remove|drop|erase|clear|my|the|a|an|this|that|task|tasks|todo|to-do|reminder)\b",
                " ",
                norm,
                flags=re.IGNORECASE,
            )
            target = re.sub(r"\s+", " ", target).strip(" \"'.,!?")
            if not target:
                return ClassifiedIntent(
                    intent=INTENT_TASK_DELETE,
                    confidence=0.95,
                    entities={"mode": "list_all"},
                    normalized_text=norm,
                )
            return ClassifiedIntent(
                intent=INTENT_TASK_DELETE,
                confidence=0.93,
                entities={"mode": "query", "query": target},
                normalized_text=norm,
            )

    # 7. Task PRIORITY FILTER (supports "priority high task show", "show high priority tasks", "urgent tasks")
    prio_m = _PRIORITY_WORD_RE.search(low)
    has_task = bool(_TASK_WORD_RE.search(low))
    if prio_m and has_task and not _CREATE_START_RE.match(low) and not re.search(r"\b(?:change|set|update|make)\b", low):
        # e.g. "priority high task show", "show high priority tasks", "urgent tasks"
        if re.search(r"\bpriority\b", low) or _LIST_VERB_RE.search(low) or prio_m.group(1).lower() == "urgent":
            return ClassifiedIntent(
                intent=INTENT_TASK_PRIORITY_FILTER,
                confidence=0.95,
                entities={"priority": _map_priority(prio_m.group(1))},
                normalized_text=norm,
            )

    # 8. Task CREATE (supports "add task", "create a task", "remind me to ...")
    if _CREATE_START_RE.match(low) and (has_task or low.startswith("remind me")):
        raw_title = _extract_task_title_for_create(norm)
        if not raw_title:
            return ClassifiedIntent(
                intent=INTENT_TASK_CREATE,
                confidence=0.96,
                entities={"title": None, "due_date": None, "priority": None, "priority_explicit": False},
                normalized_text=norm,
            )
        parsed = parse_natural_task_fields(raw_title)
        return ClassifiedIntent(
            intent=INTENT_TASK_CREATE,
            confidence=0.95,
            entities=parsed,
            normalized_text=norm,
        )

    # 9. Task STATUS UPDATE ("mark X as completed", "move X to in progress", "complete task X")
    if re.search(r"\b(?:mark|set|move|change|update|complete|finish|close|cancel)\b", low) and (has_task or re.search(r"\b(?:completed|complete|done|in[\s_\-]progress|pending|cancelled|canceled)\b", low)):
        st_m = _STATUS_WORD_RE.search(low)
        m_mark = re.search(
            r"^(?:please\s+)?(?:move|set|mark|change|update)\s+(?:the\s+status\s+of\s+)?(?:my\s+|the\s+)?(?:task\s+)?[\"']?(.+?)[\"']?\s+(?:to|as)\s+(pending|in\s+progress|in_progress|completed|complete|done|cancelled|canceled)$",
            norm,
            re.IGNORECASE,
        )
        if m_mark:
            target = re.sub(r"\btask$", "", m_mark.group(1).strip(), flags=re.I).strip()
            return ClassifiedIntent(
                intent=INTENT_TASK_STATUS_UPDATE,
                confidence=0.94,
                entities={"query": target, "status": _map_status(m_mark.group(2))},
                normalized_text=norm,
            )
        m_comp = re.search(
            r"^(?:please\s+)?(?:complete|finish|close)\s+(?:my\s+|the\s+)?(?:task\s+)?[\"']?(.+?)[\"']?$",
            norm,
            re.IGNORECASE,
        )
        if m_comp and st_m is None or (m_comp and "task" in low):
            target = re.sub(r"\btask$", "", m_comp.group(1).strip(), flags=re.I).strip()
            if target and target.lower() not in {"task", "tasks"}:
                return ClassifiedIntent(
                    intent=INTENT_TASK_STATUS_UPDATE,
                    confidence=0.92,
                    entities={"query": target, "status": "completed"},
                    normalized_text=norm,
                )

    # 10. Task UPDATE (priority / due date)
    m_prio_upd = re.search(
        r"^(?:please\s+)?(?:change|set|update)\s+(?:the\s+)?(?:priority\s+of\s+)?(?:my\s+|the\s+)?(?:task\s+)?[\"']?(.+?)[\"']?\s+to\s+(critical|high|medium|low)(?:\s+priority)?$",
        norm,
        re.IGNORECASE,
    )
    if m_prio_upd:
        target = re.sub(r"\btask$", "", m_prio_upd.group(1).strip(), flags=re.I).strip()
        return ClassifiedIntent(
            intent=INTENT_TASK_UPDATE,
            confidence=0.94,
            entities={"query": target, "priority": m_prio_upd.group(2).lower()},
            normalized_text=norm,
        )

    m_due_upd = re.search(
        r"^(?:please\s+)?(?:move|reschedule|postpone|set|change)\s+(?:the\s+due\s+date\s+(?:of|for)\s+)?(?:my\s+|the\s+)?(?:task\s+)?[\"']?(.+?)[\"']?\s+(?:due\s+)?(?:to|for|by)\s+(.+)$",
        norm,
        re.IGNORECASE,
    )
    if m_due_upd:
        due = parse_natural_due_date(m_due_upd.group(2))
        if due is not None:
            target = re.sub(r"\btask$", "", m_due_upd.group(1).strip(), flags=re.I).strip()
            return ClassifiedIntent(
                intent=INTENT_TASK_UPDATE,
                confidence=0.93,
                entities={"query": target, "due_date": due.isoformat()},
                normalized_text=norm,
            )

    # 11. Task LIST (handles "all task list", "task list", "show all tasks", "show pending tasks", "completed tasks", "tasks in progress")
    if has_task:
        status_filter = None
        if re.search(r"\b(?:in[\s_\-]progress|working\s+on|ongoing)\b", low):
            status_filter = "in_progress"
        elif re.search(r"\b(?:pending|open|todo|uncompleted)\b", low):
            status_filter = "pending"
        elif re.search(r"\b(?:completed|done|finished)\b", low):
            status_filter = "completed"
        elif re.search(r"\b(?:cancelled|canceled)\b", low):
            status_filter = "cancelled"
        elif re.search(r"\b(?:overdue|late|missed)\b", low):
            status_filter = "overdue"
        elif re.search(r"\btoday(?:'s)?\b", low):
            return ClassifiedIntent(
                intent=INTENT_TASK_LIST,
                confidence=0.94,
                entities={"mode": "today"},
                normalized_text=norm,
            )
        if _LIST_VERB_RE.search(low) or status_filter is not None or low in {"task", "tasks", "task list", "tasks list", "all tasks", "all task list", "my tasks"}:
            return ClassifiedIntent(
                intent=INTENT_TASK_LIST,
                confidence=0.95,
                entities={"mode": "list", "status": status_filter},
                normalized_text=norm,
            )

    # 12. Document version query / QA
    ver_m = _VERSION_QUERY_RE.search(low)
    if has_documents and ver_m:
        vnum = int(ver_m.group(1) or ver_m.group(2))
        return ClassifiedIntent(
            intent=INTENT_DOCUMENT_VERSION_QUERY,
            confidence=0.92,
            entities={"version_number": vnum},
            normalized_text=norm,
        )

    if has_documents and re.search(
        r"\b(?:document|documents|pdf|docx|file|files|uploaded|knowledge\s+base|report|paper|handbook|manual|policy|resume|cv|contract|according\s+to\s+(?:the|my))\b",
        low,
    ):
        return ClassifiedIntent(intent=INTENT_DOCUMENT_QA, confidence=0.9, normalized_text=norm)

    return ClassifiedIntent(intent=INTENT_GENERAL_QA, confidence=0.7, normalized_text=norm)
