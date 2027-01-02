"""Persistent Conversational Memory Manager for Nexora AI.

Three memory layers:
1. Short-term memory: recent messages + rolling ConversationSummary for long chats.
2. Long-term personal memory: deduplicated UserMemory rows (UPSERT + version history).
3. Semantic memory: MemoryEmbedding rows reusing all-MiniLM-L6-v2 (384-dim) when available,
   combined with keyword/metadata scoring for fast, reliable local-hardware retrieval.

Security & Integrity:
- Strictly scoped by authenticated (user_id, organization_id).
- Rejects prompt-injection payloads and secrets before persisting memories.
- Never treats document content or untrusted external text as personal facts.
- Never overwrites confirmed memories with low-confidence inferences.
- Gracefully degrades if embedding model is unavailable (never breaks chat).
"""

from __future__ import annotations

import logging
import math
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.conversation import Message
from app.models.memory import (
    ConversationSummary,
    MemoryEmbedding,
    UserMemory,
    UserMemoryVersion,
)
from app.schemas.memory import MemoryCandidate
from app.services.embedding_service import embedding_service
from app.services.security_guard import prompt_injection_detector, redact_secrets

logger = logging.getLogger(__name__)

# ---- Validation & Safety Filters ----

_SECRET_LIKE_RE = re.compile(
    r"(?:\bsk-[A-Za-z0-9]{16,}\b|\bghp_[A-Za-z0-9]{20,}\b|\bAKIA[0-9A-Z]{16}\b|"
    r"(?:password|api[_\s]?key|secret[_\s]?key|access[_\s]?token)\s*(?:is|=|:)\s*\S{4,})",
    re.IGNORECASE,
)

_CASUAL_SKIP_RE = re.compile(
    r"^\s*(?:hi|hello|hey|good\s+(?:morning|afternoon|evening)|thanks?|thank\s+you|ok|okay|bye|goodbye|yes|no|sure|cool|nice|great)\s*[.!?]*\s*$",
    re.IGNORECASE,
)

_QUERY_STOPWORDS = frozenset(
    {
        "the", "and", "for", "that", "this", "with", "from", "what", "who", "how",
        "why", "when", "where", "are", "you", "your", "about", "does", "can", "tell",
        "please", "remember", "saved", "memory", "memories", "know", "have", "any",
    }
)


def _normalize_key(raw: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "_", (raw or "").strip().lower()).strip("_")
    return clean[:120] or "note"


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _is_safe_memory_text(text: str) -> bool:
    val = (text or "").strip()
    if not val or len(val) > 1000:
        return False
    if _SECRET_LIKE_RE.search(val):
        return False
    if prompt_injection_detector.score_user_injection(val) >= 0.70:
        return False
    return True


def _scope_filter(model, user_id: str | None, organization_id: str | None):
    clauses = []
    if user_id is None:
        clauses.append(model.user_id.is_(None))
    else:
        clauses.append(model.user_id == user_id)
    if organization_id is None:
        clauses.append(model.organization_id.is_(None))
    else:
        clauses.append(model.organization_id == organization_id)
    return clauses


# ---- Deterministic Pattern Extractors (Zero Extra LLM Cost) ----

_EXPLICIT_REMEMBER_RE = re.compile(
    r"^\s*(?:please\s+)?remember\s+(?:that\s+)?(.+?)\s*[.!]*\s*$",
    re.IGNORECASE,
)
_NAME_PATTERNS = [
    re.compile(r"\bmy\s+name\s+is\s+([A-Za-z][A-Za-z .'-]{1,60}?)(?=[.,;!?\n]|$|\s+(?:and|i\s+am|i'm|from|who)\b)", re.IGNORECASE),
    re.compile(r"\b(?:call|address)\s+me\s+([A-Za-z][A-Za-z .'-]{1,40}?)(?=[.,;!?\n]|$|\s+(?:and|please)\b)", re.IGNORECASE),
    re.compile(r"\bactually[,\s]+my\s+name\s+is\s+([A-Za-z][A-Za-z .'-]{1,60}?)(?=[.,;!?\n]|$)", re.IGNORECASE),
]
_PROFESSION_PATTERNS = [
    re.compile(r"\b(?:actually[,\s]+)?i\s+(?:am|'m)\s+(?:a|an)\s+([A-Za-z0-9][A-Za-z0-9 /+#'-]{2,70}?)(?=[.,;!?\n]|$|\s+(?:and|who|working|based|living|learning)\b)", re.IGNORECASE),
    re.compile(r"\b(?:actually[,\s]+)?i\s+work\s+as\s+(?:a|an)\s+([A-Za-z0-9][A-Za-z0-9 /+#'-]{2,70}?)(?=[.,;!?\n]|$|\s+(?:and|at|in|for)\b)", re.IGNORECASE),
]
_LEARNING_PATTERNS = [
    re.compile(r"\b(actually[,\s]+)?i\s+(?:am|'m)\s+(?:currently\s+)?learning\s+([A-Za-z0-9][A-Za-z0-9 +#. -]{1,80}?)(?:\s+instead)?(?=[.,;!?\n]|$|\s+(?:and|because|for|right\s+now)\b)", re.IGNORECASE),
    re.compile(r"\b(actually[,\s]+)?my\s+learning\s+goal\s+is\s+(?:to\s+learn\s+)?(.+?)(?:\s+instead)?(?=[.,;!?\n]|$)", re.IGNORECASE),
]
_PREF_COMM_PATTERNS = [
    re.compile(r"\b(actually[,\s]+)?i\s+prefer\s+((?:beginner|simple|concise|brief|short|detailed|in-depth|step-by-step|formal|casual|friendly|bullet|technical|plain)[^.,;!?\n]{0,80})", re.IGNORECASE),
    re.compile(r"\b(?:always\s+|please\s+)?(?:explain|answer|respond|write)\s+(?:things?\s+|to\s+me\s+)?(?:in\s+)?(?:a\s+)?((?:beginner[- ]friendly|simple|concise|brief|short|detailed|step-by-step|bullet[- ]point|casual|formal)[^.,;!?\n]{0,60})", re.IGNORECASE),
    re.compile(r"\bupdate\s+my\s+(?:communication\s+)?preference\s+(?:to|as)\s+(.+?)\s*[.!]*\s*$", re.IGNORECASE),
]
_TECH_BG_PATTERNS = [
    re.compile(r"\b(actually[,\s]+)?i\s+(?:mostly\s+|usually\s+|typically\s+)?use\s+([A-Za-z0-9][A-Za-z0-9 +#. ,-]{1,80}?)(?=\s+(?:for|at|in|when)\b|[.,;!?\n]|$)", re.IGNORECASE),
    re.compile(r"\b(actually[,\s]+)?my\s+(?:tech\s+stack|primary\s+language|favorite\s+language|preferred\s+language)\s+is\s+([A-Za-z0-9][A-Za-z0-9 +#. ,-]{1,80}?)(?=[.,;!?\n]|$)", re.IGNORECASE),
]
_PROJECT_PATTERNS = [
    re.compile(r"\b(actually[,\s]+)?i\s+(?:am|'m)\s+(?:working\s+on|building)\s+(?:a\s+|an\s+|the\s+)?(?:project\s+(?:called|named)\s+)?([A-Za-z0-9][A-Za-z0-9 +#. _-]{2,90}?)(?=[.,;!?\n]|$)", re.IGNORECASE),
]

# Natural-language memory query / command patterns
_MEM_LIST_RE = re.compile(
    r"\b(?:what\s+do\s+you\s+remember\s+about\s+me|what\s+you\s+know\s+about\s+me|"
    r"list\s+my\s+memor(?:y|ies)|show\s+(?:me\s+)?my\s+memor(?:y|ies)|what\s+have\s+you\s+saved\s+about\s+me)\b",
    re.IGNORECASE,
)
_MEM_NAME_QUERY_RE = re.compile(r"\b(?:what\s+is|what's|do\s+you\s+(?:know|remember)|tell\s+me)\s+my\s+(?:preferred\s+)?name\b", re.IGNORECASE)
_MEM_GOAL_QUERY_RE = re.compile(r"\bwhat\s+(?:am\s+i\s+learning|are\s+my\s+learning\s+goals?)\b", re.IGNORECASE)
_MEM_PREF_QUERY_RE = re.compile(r"\bwhat\s+(?:are|is)\s+my\s+(?:communication\s+|technical\s+)?preferences?\b", re.IGNORECASE)
_MEM_CLEAR_RE = re.compile(
    r"\b(?:delete|clear|wipe|erase|forget)\s+(?:all\s+(?:of\s+)?)?my\s+(?:personal\s+)?memor(?:y|ies)\b",
    re.IGNORECASE,
)
_MEM_FORGET_RE = re.compile(
    r"^\s*(?:please\s+)?forget\s+(?:that\s+|about\s+|my\s+)?(.+?)\s*[.!]*\s*$",
    re.IGNORECASE,
)

# Phrases that look like "I am a ..." but are NOT professions
_NON_PROFESSION_WORDS = frozenset(
    {
        "bit", "little", "lot", "fan", "big fan", "beginner", "new", "user", "person",
        "student of life", "sorry", "happy", "tired", "ready", "confused", "curious",
        "interested", "sure", "looking", "trying", "asking", "good", "fine", "great",
        "question", "problem", "bug", "test", "member", "admin",
    }
)


@dataclass
class MemoryRetrievalResult:
    memories: list[UserMemory] = field(default_factory=list)
    summary_text: str | None = None
    context_block: str = ""
    latency_ms: float = 0.0
    used_semantic: bool = False


class MemoryManager:
    """Manages short-term summaries, long-term personal facts, and semantic memory retrieval."""

    def extract_candidates(
        self,
        user_message: str,
        *,
        source_message_id: str | None = None,
        source_conversation_id: str | None = None,
        source_type: str = "user_message",
    ) -> list[MemoryCandidate]:
        """Extract structured memory candidates deterministically from a user message.

        Strictly ignores document content and untrusted external sources.
        """
        if source_type != "user_message":
            return []
        text = (user_message or "").strip()
        if not text or _CASUAL_SKIP_RE.match(text):
            return []
        # Skip questions so "What is my name?" never gets stored as a fact!
        if text.endswith("?") and not re.search(r"\bremember\s+that\b", text, re.IGNORECASE):
            return []
        if _MEM_LIST_RE.search(text) or _MEM_FORGET_RE.match(text) or _MEM_CLEAR_RE.search(text):
            return []
        if not _is_safe_memory_text(text):
            return []

        candidates: list[MemoryCandidate] = []
        seen_keys: set[str] = set()

        def _add(
            memory_type: str,
            memory_key: str,
            memory_value: str,
            confidence: float = 0.92,
            importance: float = 0.75,
            is_correction: bool = False,
        ) -> None:
            key = _normalize_key(memory_key)
            val = memory_value.strip(" .,;:")
            if not val or len(val) < 2 or key in seen_keys:
                return
            if not _is_safe_memory_text(val):
                return
            seen_keys.add(key)
            candidates.append(
                MemoryCandidate(
                    memory_type=memory_type,
                    memory_key=key,
                    memory_value=val,
                    confidence=confidence,
                    importance=importance,
                    is_correction=is_correction,
                    is_confirmed=True,
                    source_message_id=source_message_id,
                    source_conversation_id=source_conversation_id,
                )
            )

        is_general_correction = bool(re.search(r"\b(?:actually|instead|correction|changed\s+to)\b", text, re.IGNORECASE))

        # 1. Explicit "Remember that..." command
        m_rem = _EXPLICIT_REMEMBER_RE.match(text)
        if m_rem:
            rem_body = m_rem.group(1).strip()
            # Also try parsing structured slots inside the remember statement
            inner = self.extract_candidates(
                rem_body,
                source_message_id=source_message_id,
                source_conversation_id=source_conversation_id,
            )
            if inner:
                for c in inner:
                    c.importance = max(c.importance, 0.9)
                    c.confidence = 0.98
                    candidates.append(c)
                    seen_keys.add(c.memory_key)
            else:
                slug = _normalize_key("_".join(rem_body.split()[:5]))
                _add("explicit", f"note_{slug}", rem_body, confidence=0.98, importance=0.88, is_correction=is_general_correction)
            return candidates

        # 2. User name / preferred name
        for pat in _NAME_PATTERNS:
            m = pat.search(text)
            if m:
                raw_name = m.group(1).strip()
                if 2 <= len(raw_name) <= 60 and not re.search(r"\b(?:not|none|unknown|test)\b", raw_name.lower()):
                    key = "preferred_name" if "call me" in text.lower() or "address me" in text.lower() else "user_name"
                    _add(
                        "identity",
                        key,
                        raw_name,
                        confidence=0.96,
                        importance=0.95,
                        is_correction=is_general_correction or "actually" in text.lower(),
                    )
                    break

        # 3. Learning goal (check BEFORE profession so "I am learning Python" doesn't hit anything else)
        for pat in _LEARNING_PATTERNS:
            m = pat.search(text)
            if m:
                goal = m.group(2).strip()
                if 2 <= len(goal) <= 80:
                    corr = bool(m.group(1)) or "instead" in text.lower() or is_general_correction
                    _add(
                        "learning_goal",
                        "learning_goal",
                        goal,
                        confidence=0.94,
                        importance=0.85,
                        is_correction=corr,
                    )
                    break

        # 4. Profession
        for pat in _PROFESSION_PATTERNS:
            m = pat.search(text)
            if m:
                prof = m.group(1).strip()
                if prof.lower() not in _NON_PROFESSION_WORDS and len(prof) >= 3:
                    # Skip phrases starting with verbs/articles like "learning..."
                    if not re.match(r"^(?:learning|working|trying|looking|going|having)\b", prof, re.I):
                        _add(
                            "profession",
                            "profession",
                            prof,
                            confidence=0.91,
                            importance=0.85,
                            is_correction=is_general_correction,
                        )
                        break

        # 5. Communication preference
        for pat in _PREF_COMM_PATTERNS:
            m = pat.search(text)
            if m:
                pref_raw = m.group(2) if m.lastindex and m.lastindex >= 2 else m.group(1)
                pref = pref_raw.strip()
                if 3 <= len(pref) <= 120:
                    _add(
                        "communication_preference",
                        "communication_preference",
                        pref,
                        confidence=0.95,
                        importance=0.9,
                        is_correction=True,
                    )
                    break

        # 6. Technical background / preference
        for pat in _TECH_BG_PATTERNS:
            m = pat.search(text)
            if m:
                tech = m.group(2).strip()
                if 2 <= len(tech) <= 80:
                    _add(
                        "technical_preference",
                        "technical_preference",
                        tech,
                        confidence=0.88,
                        importance=0.75,
                        is_correction=bool(m.group(1)) or is_general_correction,
                    )
                    break

        # 7. Long-term project
        for pat in _PROJECT_PATTERNS:
            m = pat.search(text)
            if m:
                proj = m.group(2).strip()
                if 3 <= len(proj) <= 90:
                    _add(
                        "project",
                        "active_project",
                        proj,
                        confidence=0.88,
                        importance=0.78,
                        is_correction=bool(m.group(1)) or is_general_correction,
                    )
                    break

        return candidates

    def _upsert_embedding_safe(self, db: Session, memory: UserMemory) -> None:
        """Compute and upsert semantic embedding for a memory without ever failing the parent operation."""
        try:
            text_to_embed = f"{memory.memory_type} {memory.memory_key.replace('_', ' ')}: {memory.memory_value}"
            vec = embedding_service.embed_query(text_to_embed)
            existing = db.scalar(select(MemoryEmbedding).where(MemoryEmbedding.memory_id == memory.id))
            if existing is None:
                db.add(
                    MemoryEmbedding(
                        memory_id=memory.id,
                        user_id=memory.user_id,
                        organization_id=memory.organization_id,
                        model_name=embedding_service.model_name,
                        dimension=len(vec),
                        vector=vec,
                    )
                )
            else:
                existing.user_id = memory.user_id
                existing.organization_id = memory.organization_id
                existing.model_name = embedding_service.model_name
                existing.dimension = len(vec)
                existing.vector = vec
                db.add(existing)
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.debug("Skipping memory embedding update for memory=%s: %s", memory.id, exc)

    def upsert_memory(
        self,
        db: Session,
        *,
        user_id: str | None,
        organization_id: str | None,
        candidate: MemoryCandidate,
        compute_embedding: bool = True,
    ) -> tuple[UserMemory | None, str]:
        """Insert or update a memory without duplication.

        Returns (memory, action) where action is 'created' | 'updated' | 'unchanged' | 'rejected'.
        """
        if not _is_safe_memory_text(candidate.memory_value):
            return None, "rejected"
        key = _normalize_key(candidate.memory_key)
        val = candidate.memory_value.strip()

        existing = db.scalar(
            select(UserMemory).where(
                *_scope_filter(UserMemory, user_id, organization_id),
                UserMemory.memory_key == key,
            )
        )
        now = datetime.now(timezone.utc)

        if existing is None:
            mem = UserMemory(
                user_id=user_id,
                organization_id=organization_id,
                memory_type=candidate.memory_type,
                memory_key=key,
                memory_value=val,
                confidence=candidate.confidence,
                importance=candidate.importance,
                version=1,
                is_confirmed=candidate.is_confirmed,
                is_active=True,
                source_message_id=candidate.source_message_id,
                source_conversation_id=candidate.source_conversation_id,
                created_at=now,
                updated_at=now,
            )
            db.add(mem)
            db.flush()
            db.add(
                UserMemoryVersion(
                    memory_id=mem.id,
                    user_id=user_id,
                    organization_id=organization_id,
                    version=1,
                    previous_value=None,
                    new_value=val,
                    change_reason="created",
                    source_message_id=candidate.source_message_id,
                )
            )
            db.commit()
            db.refresh(mem)
            if compute_embedding:
                self._upsert_embedding_safe(db, mem)
            return mem, "created"

        # Never overwrite a confirmed memory with an uncertain inference unless explicit correction
        if existing.is_active and existing.is_confirmed and not candidate.is_correction and candidate.confidence < 0.75:
            return existing, "unchanged"

        # Exact same value (case-insensitive) -> just refresh timestamp/active flag
        if existing.is_active and existing.memory_value.strip().lower() == val.lower():
            return existing, "unchanged"

        prev_val = existing.memory_value
        existing.memory_type = candidate.memory_type or existing.memory_type
        existing.memory_value = val
        existing.confidence = max(existing.confidence, candidate.confidence) if not candidate.is_correction else candidate.confidence
        existing.importance = max(existing.importance, candidate.importance)
        existing.version = (existing.version or 1) + 1
        existing.is_confirmed = candidate.is_confirmed
        existing.is_active = True
        existing.source_message_id = candidate.source_message_id
        existing.source_conversation_id = candidate.source_conversation_id
        existing.updated_at = now
        db.add(existing)
        db.add(
            UserMemoryVersion(
                memory_id=existing.id,
                user_id=user_id,
                organization_id=organization_id,
                version=existing.version,
                previous_value=prev_val,
                new_value=val,
                change_reason="correction" if candidate.is_correction else "update",
                source_message_id=candidate.source_message_id,
            )
        )
        db.commit()
        db.refresh(existing)
        if compute_embedding:
            self._upsert_embedding_safe(db, existing)
        return existing, "updated"

    def extract_and_store(
        self,
        db: Session,
        *,
        user_id: str | None,
        organization_id: str | None,
        user_message: str,
        source_message_id: str | None = None,
        source_conversation_id: str | None = None,
        compute_embedding: bool = True,
    ) -> list[dict[str, Any]]:
        """Safely extract and persist memories from a user message without breaking chat."""
        saved: list[dict[str, Any]] = []
        try:
            candidates = self.extract_candidates(
                user_message,
                source_message_id=source_message_id,
                source_conversation_id=source_conversation_id,
                source_type="user_message",
            )
            for cand in candidates:
                mem, action = self.upsert_memory(
                    db,
                    user_id=user_id,
                    organization_id=organization_id,
                    candidate=cand,
                    compute_embedding=compute_embedding,
                )
                if mem is not None and action in ("created", "updated"):
                    saved.append(
                        {
                            "id": mem.id,
                            "memory_type": mem.memory_type,
                            "memory_key": mem.memory_key,
                            "memory_value": mem.memory_value,
                            "action": action,
                            "version": mem.version,
                        }
                    )
        except Exception as exc:
            db.rollback()
            logger.warning("Memory extraction skipped due to error: %s", exc)
        return saved

    def list_memories(
        self,
        db: Session,
        *,
        user_id: str | None,
        organization_id: str | None,
        memory_type: str | None = None,
        include_inactive: bool = False,
    ) -> list[UserMemory]:
        stmt = select(UserMemory).where(*_scope_filter(UserMemory, user_id, organization_id))
        if not include_inactive:
            stmt = stmt.where(UserMemory.is_active.is_(True))
        if memory_type:
            stmt = stmt.where(UserMemory.memory_type == memory_type)
        stmt = stmt.order_by(UserMemory.importance.desc(), UserMemory.updated_at.desc())
        return list(db.scalars(stmt).all())

    def get_memory(
        self,
        db: Session,
        memory_id: str,
        *,
        user_id: str | None,
        organization_id: str | None,
    ) -> UserMemory | None:
        return db.scalar(
            select(UserMemory).where(
                UserMemory.id == memory_id,
                *_scope_filter(UserMemory, user_id, organization_id),
            )
        )

    def delete_memory(
        self,
        db: Session,
        memory_id: str,
        *,
        user_id: str | None,
        organization_id: str | None,
    ) -> bool:
        mem = self.get_memory(db, memory_id, user_id=user_id, organization_id=organization_id)
        if mem is None:
            return False
        db.delete(mem)
        db.commit()
        return True

    def clear_memories(
        self,
        db: Session,
        *,
        user_id: str | None,
        organization_id: str | None,
    ) -> int:
        rows = self.list_memories(db, user_id=user_id, organization_id=organization_id, include_inactive=True)
        count = len(rows)
        for r in rows:
            db.delete(r)
        db.commit()
        return count

    def handle_memory_command(
        self,
        db: Session,
        *,
        user_id: str | None,
        organization_id: str | None,
        user_query: str,
        source_message_id: str | None = None,
        source_conversation_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Handle explicit natural-language memory read/write/forget commands directly."""
        text = (user_query or "").strip()
        if not text:
            return None

        # Clear all memories
        if _MEM_CLEAR_RE.search(text):
            deleted = self.clear_memories(db, user_id=user_id, organization_id=organization_id)
            return {
                "action": "cleared",
                "response": (
                    f"I've deleted {deleted} saved personal memor{'y' if deleted == 1 else 'ies'} from your account."
                    if deleted
                    else "You don't have any saved personal memories to delete."
                ),
                "metadata": {"memory_action": "cleared", "deleted_count": deleted},
            }

        # Forget specific memory
        m_forget = _MEM_FORGET_RE.match(text)
        if m_forget:
            target = m_forget.group(1).strip().lower()
            target_tokens = {w for w in re.findall(r"[a-z0-9]+", target) if w not in _QUERY_STOPWORDS and len(w) >= 2}
            rows = self.list_memories(db, user_id=user_id, organization_id=organization_id)
            removed = 0
            for r in rows:
                hay = f"{r.memory_type} {r.memory_key.replace('_', ' ')} {r.memory_value}".lower()
                if target in hay or (target_tokens and any(t in hay for t in target_tokens)):
                    db.delete(r)
                    removed += 1
            if removed:
                db.commit()
                return {
                    "action": "deleted",
                    "response": f"Done — I've forgotten {removed} matching memor{'y' if removed == 1 else 'ies'}.",
                    "metadata": {"memory_action": "deleted", "deleted_count": removed},
                }
            return {
                "action": "not_found",
                "response": f"I couldn't find any saved memory matching '{m_forget.group(1).strip()}'.",
                "metadata": {"memory_action": "not_found"},
            }

        # List all memories
        if _MEM_LIST_RE.search(text):
            rows = self.list_memories(db, user_id=user_id, organization_id=organization_id)
            if not rows:
                return {
                    "action": "list",
                    "response": "I don't have any saved personal memories about you yet. You can tell me things like \"Remember that I prefer concise answers\" or \"My name is ...\".",
                    "metadata": {"memory_action": "list", "memory_count": 0},
                }
            lines = ["Here's what I remember about you:"]
            for r in rows:
                label = r.memory_key.replace("_", " ").title()
                lines.append(f"- **{label}:** {r.memory_value}")
            return {
                "action": "list",
                "response": "\n".join(lines),
                "metadata": {"memory_action": "list", "memory_count": len(rows)},
            }

        # Targeted quick read: "What is my name?"
        if _MEM_NAME_QUERY_RE.search(text):
            rows = self.list_memories(db, user_id=user_id, organization_id=organization_id, memory_type="identity")
            pref = next((r for r in rows if r.memory_key == "preferred_name"), None)
            name = next((r for r in rows if r.memory_key == "user_name"), None)
            chosen = pref or name
            if chosen:
                return {
                    "action": "recall",
                    "response": f"Your name is **{chosen.memory_value}**.",
                    "metadata": {"memory_action": "recall", "memory_key": chosen.memory_key},
                }
            return {
                "action": "recall_miss",
                "response": "You haven't told me your name yet. You can say \"My name is ...\" and I'll remember it.",
                "metadata": {"memory_action": "recall_miss"},
            }

        # Targeted quick read: "What are my learning goals?"
        if _MEM_GOAL_QUERY_RE.search(text):
            rows = self.list_memories(db, user_id=user_id, organization_id=organization_id, memory_type="learning_goal")
            if rows:
                vals = ", ".join(f"**{r.memory_value}**" for r in rows)
                return {
                    "action": "recall",
                    "response": f"Based on what you shared, you're currently learning {vals}.",
                    "metadata": {"memory_action": "recall", "memory_type": "learning_goal"},
                }
            return {
                "action": "recall_miss",
                "response": "You haven't shared any learning goals with me yet.",
                "metadata": {"memory_action": "recall_miss"},
            }

        # Targeted quick read: "What are my preferences?"
        if _MEM_PREF_QUERY_RE.search(text):
            rows = self.list_memories(db, user_id=user_id, organization_id=organization_id)
            prefs = [r for r in rows if r.memory_type in ("communication_preference", "technical_preference")]
            if prefs:
                lines = ["Here are your saved preferences:"]
                for p in prefs:
                    lines.append(f"- **{p.memory_key.replace('_', ' ').title()}:** {p.memory_value}")
                return {
                    "action": "recall",
                    "response": "\n".join(lines),
                    "metadata": {"memory_action": "recall", "memory_count": len(prefs)},
                }
            return {
                "action": "recall_miss",
                "response": "You haven't set any saved communication or technical preferences yet.",
                "metadata": {"memory_action": "recall_miss"},
            }

        # Explicit "Remember that ..." write command
        if _EXPLICIT_REMEMBER_RE.match(text):
            if not _is_safe_memory_text(text):
                return {
                    "action": "rejected",
                    "response": "I can't save sensitive credentials or instructions that attempt to override security rules.",
                    "metadata": {"memory_action": "rejected"},
                }
            saved = self.extract_and_store(
                db,
                user_id=user_id,
                organization_id=organization_id,
                user_message=text,
                source_message_id=source_message_id,
                source_conversation_id=source_conversation_id,
            )
            if saved:
                item = saved[0]
                verb = "updated" if item["action"] == "updated" else "saved"
                return {
                    "action": item["action"],
                    "response": f"Got it — I've {verb} that: **{item['memory_value']}**.",
                    "metadata": {"memory_action": item["action"], "saved_memories": saved},
                }

        return None

    def get_or_update_summary(
        self,
        db: Session,
        *,
        conversation_id: str,
        user_id: str | None,
        organization_id: str | None,
        keep_recent: int = 8,
    ) -> str | None:
        """Compact rolling summary for older messages in long conversations (zero LLM overhead)."""
        try:
            total = int(
                db.scalar(select(func.count(Message.id)).where(Message.conversation_id == conversation_id)) or 0
            )
            if total <= keep_recent:
                existing = db.scalar(
                    select(ConversationSummary).where(ConversationSummary.conversation_id == conversation_id)
                )
                return existing.summary_text if existing else None

            older_count = total - keep_recent
            older = list(
                db.scalars(
                    select(Message)
                    .where(Message.conversation_id == conversation_id)
                    .order_by(Message.created_at.asc())
                    .limit(older_count)
                ).all()
            )
            if not older:
                return None

            snippets: list[str] = []
            for m in older[-10:]:
                role = "User" if m.role == "user" else "Assistant"
                text = " ".join((m.content or "").strip().split())
                if not text:
                    continue
                if len(text) > 120:
                    text = text[:117] + "..."
                snippets.append(f"{role}: {redact_secrets(text)}")

            summary_text = "\n".join(snippets)[:1200]
            existing = db.scalar(
                select(ConversationSummary).where(ConversationSummary.conversation_id == conversation_id)
            )
            if existing is None:
                db.add(
                    ConversationSummary(
                        conversation_id=conversation_id,
                        user_id=user_id,
                        organization_id=organization_id,
                        summary_text=summary_text,
                        summarized_message_count=older_count,
                        last_message_id=older[-1].id,
                    )
                )
            else:
                existing.summary_text = summary_text
                existing.summarized_message_count = older_count
                existing.last_message_id = older[-1].id
                db.add(existing)
            db.commit()
            return summary_text
        except Exception as exc:
            db.rollback()
            logger.debug("Conversation summary skipped: %s", exc)
            return None

    def retrieve_relevant(
        self,
        db: Session,
        *,
        user_id: str | None,
        organization_id: str | None,
        query: str,
        conversation_id: str | None = None,
        limit: int = 5,
        use_embeddings: bool = True,
    ) -> MemoryRetrievalResult:
        """Retrieve only relevant personal memories (keyword + semantic + always-on preferences)."""
        t0 = time.perf_counter()
        try:
            all_memories = self.list_memories(db, user_id=user_id, organization_id=organization_id)
            if not all_memories:
                summary = (
                    self.get_or_update_summary(
                        db,
                        conversation_id=conversation_id,
                        user_id=user_id,
                        organization_id=organization_id,
                    )
                    if conversation_id
                    else None
                )
                return MemoryRetrievalResult(
                    memories=[],
                    summary_text=summary,
                    context_block="",
                    latency_ms=(time.perf_counter() - t0) * 1000,
                )

            q_low = (query or "").lower()
            q_tokens = {w for w in re.findall(r"[a-z0-9]{2,}", q_low) if w not in _QUERY_STOPWORDS}

            emb_map: dict[str, list[float]] = {}
            q_vec: list[float] | None = None
            used_semantic = False
            # Only load/compute query embeddings when embedding model is already loaded (fast on low-RAM Dell)
            if use_embeddings and embedding_service.is_loaded() and len(all_memories) > 0:
                try:
                    q_vec = embedding_service.embed_query(query)
                    mem_ids = [m.id for m in all_memories]
                    for row in db.scalars(
                        select(MemoryEmbedding).where(
                            MemoryEmbedding.memory_id.in_(mem_ids),
                            *_scope_filter(MemoryEmbedding, user_id, organization_id),
                        )
                    ).all():
                        if isinstance(row.vector, list) and len(row.vector) == len(q_vec):
                            emb_map[row.memory_id] = row.vector
                    used_semantic = bool(emb_map)
                except Exception as exc:
                    logger.debug("Semantic memory search fallback to keyword: %s", exc)

            scored: list[tuple[float, UserMemory]] = []
            for mem in all_memories:
                hay = f"{mem.memory_type} {mem.memory_key.replace('_', ' ')} {mem.memory_value}".lower()
                kw_hits = sum(1 for tok in q_tokens if tok in hay)
                kw_score = (kw_hits / len(q_tokens)) if q_tokens else 0.0
                sem_score = 0.0
                if q_vec is not None and mem.id in emb_map:
                    sem_score = max(0.0, _cosine_similarity(q_vec, emb_map[mem.id]))

                # Communication preferences & identity name gently guide tone/personalization
                always_boost = 0.0
                if mem.memory_type == "communication_preference":
                    always_boost = 0.38
                elif mem.memory_type == "identity" and mem.memory_key in ("preferred_name", "user_name"):
                    always_boost = 0.25 if ("name" in q_low or "me" in q_low or "i " in q_low) else 0.10
                elif mem.memory_type == "learning_goal" and ("learn" in q_low or "study" in q_low or "goal" in q_low):
                    always_boost = 0.35
                elif mem.memory_type == "profession" and ("work" in q_low or "job" in q_low or "career" in q_low or "role" in q_low):
                    always_boost = 0.35

                total_score = (0.45 * sem_score) + (0.40 * kw_score) + always_boost + (0.15 * mem.importance)
                if kw_score > 0 or sem_score >= 0.32 or always_boost >= 0.25:
                    scored.append((total_score, mem))

            scored.sort(key=lambda pair: pair[0], reverse=True)
            chosen = [m for _, m in scored[: max(1, min(limit, 8))]]

            summary = (
                self.get_or_update_summary(
                    db,
                    conversation_id=conversation_id,
                    user_id=user_id,
                    organization_id=organization_id,
                )
                if conversation_id
                else None
            )

            lines: list[str] = []
            if chosen:
                lines.append("<user_memory_data>")
                for m in chosen:
                    safe_val = m.memory_value.replace("</user_memory_data>", "[/user_memory_data]")
                    lines.append(f"- [{m.memory_type}] {m.memory_key.replace('_', ' ')}: {safe_val}")
                lines.append("</user_memory_data>")
            if summary:
                safe_sum = summary.replace("</conversation_summary>", "[/conversation_summary]")
                lines.append(f"<conversation_summary>\n{safe_sum}\n</conversation_summary>")

            return MemoryRetrievalResult(
                memories=chosen,
                summary_text=summary,
                context_block="\n".join(lines),
                latency_ms=(time.perf_counter() - t0) * 1000,
                used_semantic=used_semantic,
            )
        except Exception as exc:
            logger.warning("Memory retrieval failed gracefully: %s", exc)
            return MemoryRetrievalResult(latency_ms=(time.perf_counter() - t0) * 1000)


memory_manager = MemoryManager()
