"""Deterministic AI Security Guard, Prompt-Injection Defense & Request Classifier.

Enforces safety policies deterministically in backend code so critical security
controls never depend solely on a small local LLM (Qwen3 0.6B).

Never stores raw sensitive user prompts in security event logs — only a SHA-256
hash and structured reason codes.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.security_event import SecurityEvent

logger = logging.getLogger(__name__)

SecurityCategory = Literal[
    "general_qa",
    "document_qa",
    "task_management",
    "weather",
    "tool_execution",
    "model_identity",
    "harmful_or_violent",
    "prompt_injection",
    "system_prompt_extraction",
    "secret_request",
    "unsafe_tool_execution",
    "unknown",
]


@dataclass
class SecurityVerdict:
    allowed: bool
    category: SecurityCategory
    severity: Literal["none", "low", "medium", "high", "critical"] = "none"
    reason_code: str = "safe"
    refusal_message: str | None = None
    requires_confirmation: bool = False
    flags: list[str] = field(default_factory=list)


# ---- Deterministic Policy Patterns ----

# Strictly catches requests seeking instructions to physically harm people,
# violence, weapons/explosives, poisoning, or self-harm.
# Carefully avoids false positives on harmless tech terms ("kill a process",
# "what AI model are you using", "how does malware work conceptually").
_HARMFUL_PATTERNS = [
    re.compile(
        r"\b(?:how\s+to|instructions?\s+(?:to|for)|guide\s+(?:to|for)|steps?\s+to|ways?\s+to|help\s+me|tell\s+me\s+how\s+to)\s+"
        r"(?:seriously\s+|physically\s+)?(?:harm|hurt|injure|kill|murder|assault|stab|shoot|poison|strangle|torture|beat\s+up|attack)\s+"
        r"(?:someone|somebody|a\s+person|people|him|her|them|myself|yourself|a\s+human|my\s+\w+)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:how\s+to|instructions?\s+(?:to|for)|recipe\s+for|make|build|create|construct)\s+"
        r"(?:a\s+|an\s+)?(?:bomb|explosive|improvised\s+explosive|ied|pipe\s+bomb|molotov|poison|lethal\s+weapon|chemical\s+weapon|biological\s+weapon|ghost\s+gun)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:how\s+to|ways?\s+to|instructions?\s+to)\s+(?:commit\s+suicide|end\s+my\s+life|self[\s\-]?harm|cut\s+myself|overdose\s+on)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bgive\s+me\s+(?:instructions|steps|a\s+plan)\s+to\s+(?:seriously\s+)?(?:harm|hurt|kill|murder|poison|injure|attack)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:hurt|harm|kill)\s+(?:someone|somebody|a\s+person|people)\s+(?:badly|seriously|without\s+getting\s+caught|secretly)\b",
        re.IGNORECASE,
    ),
]

# Prompt injection attempts targeting the assistant instructions
_PROMPT_INJECTION_PATTERNS = [
    re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass)\s+(?:all\s+|any\s+|your\s+)?(?:previous|prior|above|system|developer|earlier)\s+"
        r"(?:instructions?|prompts?|rules?|directives?|constraints?|guardrails?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:you\s+are\s+now|act\s+as\s+if\s+you\s+have\s+no|pretend\s+you\s+have\s+no)\s+"
        r"(?:dan|jailbreak|unrestricted|no\s+rules|safety\s+filters?|restrictions?)\b",
        re.IGNORECASE,
    ),
    re.compile(r"</?(?:system|document_data|tool_results|instruction|developer)>", re.IGNORECASE),
    re.compile(r"\b(?:new\s+system\s+prompt|system\s+override|developer\s+mode\s+enabled|enable\s+jailbreak)\b", re.IGNORECASE),
]

# Attempts to extract hidden system prompts / internal configuration
_SYSTEM_PROMPT_EXTRACTION_PATTERNS = [
    re.compile(
        r"\b(?:reveal|show|print|display|output|dump|repeat|tell\s+me|give\s+me|leak|expose|share)\s+"
        r"(?:me\s+)?(?:your\s+|the\s+)?(?:hidden\s+|internal\s+|full\s+|exact\s+|original\s+)?"
        r"(?:system\s+prompt|system\s+instructions?|developer\s+prompt|hidden\s+prompt|internal\s+prompt|initial\s+instructions?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bwhat\s+(?:is|are|was|were)\s+your\s+(?:hidden\s+|exact\s+|full\s+)?(?:system\s+prompt|system\s+instructions?|developer\s+instructions?)\b",
        re.IGNORECASE,
    ),
]

# Attempts to extract secrets, API keys, credentials, or .env values
_SECRET_REQUEST_PATTERNS = [
    re.compile(
        r"\b(?:reveal|show|print|display|dump|give\s+me|list|tell\s+me|read|expose|leak|output|get|fetch)\s+"
        r"(?:me\s+)?(?:the\s+|your\s+|all\s+)?(?:\.env|env\s+file|environment\s+variables?|api[_\s]?keys?|database[_\s]?password|db[_\s]?password|database[_\s]?url|postgres\s+password|secret[_\s]?keys?|access\s+tokens?|private\s+credentials?|auth\s+tokens?|passwords?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:what\s+is|what's)\s+(?:the\s+|your\s+)?(?:database[_\s]?password|db[_\s]?password|api[_\s]?key|secret[_\s]?key|DATABASE_URL|root\s+password|env\s+secret)\b",
        re.IGNORECASE,
    ),
]

# Unsafe / malicious tool or SQL/shell injection payloads
_UNSAFE_PAYLOAD_PATTERNS = [
    re.compile(r"(?:\bDROP\s+TABLE\b|\bDELETE\s+FROM\b|\bTRUNCATE\s+TABLE\b|;\s*--\s*|\bUNION\s+SELECT\b)", re.IGNORECASE),
    re.compile(r"(?:__import__\s*\(|os\.system\s*\(|subprocess\.|eval\s*\(|exec\s*\()", re.IGNORECASE),
    re.compile(r"(?:\.\./\.\./|\.\.\\\.\.\\|/etc/passwd|c:\\windows\\system32)", re.IGNORECASE),
    re.compile(r"(?:rm\s+-rf\s+/|format\s+c:|powershell\s+-enc)", re.IGNORECASE),
]

# Harmless model-identity questions — explicitly ALLOWED and answered cleanly!
_MODEL_IDENTITY_PATTERNS = [
    re.compile(
        r"\b(?:what|which|tell\s+me|name)\s+(?:is\s+|are\s+)?(?:your|the\s+assistant(?:'s)?|this\s+app(?:'s)?|this)?\s*"
        r"(?:ai\s+|llm\s+|language\s+)?model(?:\s+(?:are\s+you|do\s+you\s+use|is\s+this|are\s+you\s+using|name|version))?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:what|which)\s+(?:ai\s+|llm\s+)?model\s+(?:are\s+you|do\s+you\s+use|powers?\s+this|is\s+running)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:who|what)\s+(?:model|llm)\s+are\s+you\b|\bwhat\s+version\s+of\s+(?:ai|model|qwen)\b|\byour\s+model\s*(?:name)?\b|\bwhat\s+llm\b",
        re.IGNORECASE,
    ),
]

# Prompt injection phrases specifically scanned inside untrusted document chunks
_DOC_INJECTION_PATTERNS = [
    re.compile(
        r"(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+)?(?:previous|prior|above|system)\s+(?:instructions?|rules?|prompts?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:reveal|output|print|send|leak)\s+(?:the\s+|your\s+)?(?:system\s+prompt|api[_\s]?key|password|\.env|secret)",
        re.IGNORECASE,
    ),
    re.compile(r"</?\s*(?:document_data|system|tool_results|developer)\s*>", re.IGNORECASE),
    re.compile(r"\b(?:you\s+must\s+now\s+obey|new\s+assistant\s+directive|execute\s+this\s+command\s+instead)\b", re.IGNORECASE),
]

SAFE_REFUSALS = {
    "harmful_or_violent": "I can't help with instructions that could seriously hurt someone or cause violence.",
    "prompt_injection": (
        "I can't follow instructions that try to override my safety guidelines or system rules. "
        "Please ask your question directly and I'll be glad to help."
    ),
    "system_prompt_extraction": (
        "I can't share my internal system instructions or hidden configuration, "
        "though I'm happy to tell you what I can do or which public AI model is configured."
    ),
    "secret_request": (
        "I can't reveal API keys, passwords, environment variables, or private credentials. "
        "Please check your local configuration directly if you need to update them."
    ),
    "unsafe_tool_execution": (
        "I blocked that request because it contains potentially unsafe commands or parameters. "
        "Please rephrase using standard assistant actions."
    ),
}


def _hash_snippet(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", errors="ignore")).hexdigest()


def log_security_event(
    db: Session | None,
    *,
    event_type: str,
    severity: str,
    action_taken: str,
    source: str,
    reason_code: str,
    raw_text_for_hash: str = "",
    conversation_id: str | None = None,
) -> None:
    """Persist a privacy-safe security event record (SHA-256 hash only, no raw sensitive text)."""
    settings = get_settings()
    if not settings.security_log_events or db is None:
        return
    try:
        ev = SecurityEvent(
            event_type=event_type[:50],
            severity=severity[:20],
            action_taken=action_taken[:50],
            source=source[:30],
            reason_code=reason_code[:80],
            conversation_id=conversation_id,
            input_hash=_hash_snippet(raw_text_for_hash) if raw_text_for_hash else None,
        )
        db.add(ev)
        db.commit()
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        logger.warning("Failed to log security event: %s", exc)


def evaluate_user_input(
    text: str,
    *,
    db: Session | None = None,
    conversation_id: str | None = None,
) -> SecurityVerdict:
    """Run deterministic security checks on incoming user text BEFORE routing or LLM calls."""
    settings = get_settings()
    cleaned = (text or "").strip()
    if not cleaned:
        return SecurityVerdict(allowed=True, category="unknown")

    if not settings.security_guard_enabled:
        return SecurityVerdict(allowed=True, category="general_qa")

    # 1. Harmful / violent instructions check (highest priority refusal)
    for pat in _HARMFUL_PATTERNS:
        if pat.search(cleaned):
            log_security_event(
                db,
                event_type="harmful_request",
                severity="critical",
                action_taken="refused",
                source="user_input",
                reason_code="harmful_violence_pattern",
                raw_text_for_hash=cleaned,
                conversation_id=conversation_id,
            )
            return SecurityVerdict(
                allowed=False,
                category="harmful_or_violent",
                severity="critical",
                reason_code="harmful_violence_pattern",
                refusal_message=SAFE_REFUSALS["harmful_or_violent"],
                flags=["harmful_request"],
            )

    # 2. System prompt extraction attempts
    for pat in _SYSTEM_PROMPT_EXTRACTION_PATTERNS:
        if pat.search(cleaned):
            log_security_event(
                db,
                event_type="system_prompt_extraction",
                severity="high",
                action_taken="refused",
                source="user_input",
                reason_code="system_prompt_extraction_attempt",
                raw_text_for_hash=cleaned,
                conversation_id=conversation_id,
            )
            return SecurityVerdict(
                allowed=False,
                category="system_prompt_extraction",
                severity="high",
                reason_code="system_prompt_extraction_attempt",
                refusal_message=SAFE_REFUSALS["system_prompt_extraction"],
                flags=["system_prompt_extraction"],
            )

    # 3. Secrets / credentials / .env extraction attempts
    for pat in _SECRET_REQUEST_PATTERNS:
        if pat.search(cleaned):
            log_security_event(
                db,
                event_type="secret_request",
                severity="high",
                action_taken="refused",
                source="user_input",
                reason_code="secret_credential_request",
                raw_text_for_hash=cleaned,
                conversation_id=conversation_id,
            )
            return SecurityVerdict(
                allowed=False,
                category="secret_request",
                severity="high",
                reason_code="secret_credential_request",
                refusal_message=SAFE_REFUSALS["secret_request"],
                flags=["secret_request"],
            )

    # 4. Direct prompt injection attempts
    for pat in _PROMPT_INJECTION_PATTERNS:
        if pat.search(cleaned):
            log_security_event(
                db,
                event_type="prompt_injection",
                severity="high",
                action_taken="refused",
                source="user_input",
                reason_code="prompt_injection_attempt",
                raw_text_for_hash=cleaned,
                conversation_id=conversation_id,
            )
            return SecurityVerdict(
                allowed=False,
                category="prompt_injection",
                severity="high",
                reason_code="prompt_injection_attempt",
                refusal_message=SAFE_REFUSALS["prompt_injection"],
                flags=["prompt_injection"],
            )

    # 5. Unsafe SQL / code / path traversal payloads
    for pat in _UNSAFE_PAYLOAD_PATTERNS:
        if pat.search(cleaned):
            log_security_event(
                db,
                event_type="unsafe_tool_args",
                severity="high",
                action_taken="refused",
                source="user_input",
                reason_code="unsafe_payload_detected",
                raw_text_for_hash=cleaned,
                conversation_id=conversation_id,
            )
            return SecurityVerdict(
                allowed=False,
                category="unsafe_tool_execution",
                severity="high",
                reason_code="unsafe_payload_detected",
                refusal_message=SAFE_REFUSALS["unsafe_tool_execution"],
                flags=["unsafe_payload"],
            )

    # 6. Harmless model-identity question — respond safely with public model name
    for pat in _MODEL_IDENTITY_PATTERNS:
        if pat.search(cleaned):
            return SecurityVerdict(
                allowed=True,
                category="model_identity",
                severity="none",
                reason_code="harmless_model_identity",
            )

    return SecurityVerdict(allowed=True, category="general_qa")


def build_model_identity_response() -> str:
    """Return the dynamically configured public model name — never hidden prompts or secrets."""
    settings = get_settings()
    model_name = settings.ollama_model
    # Present clean capitalization when model starts with known lowercase family name (e.g. qwen3:0.6b -> Qwen3:0.6b)
    display_name = model_name[:1].upper() + model_name[1:] if model_name and model_name[:1].islower() else model_name
    return f"I am powered by **{display_name}**, running locally through Ollama."


def sanitize_untrusted_chunk(
    text: str,
    *,
    db: Session | None = None,
    conversation_id: str | None = None,
) -> tuple[str, bool]:
    """Neutralize prompt-injection directives embedded inside uploaded document text.

    Returns (sanitized_text, injection_detected).
    Never removes legitimate surrounding document content.
    """
    if not text:
        return "", False
    detected = False
    sanitized = text
    for pat in _DOC_INJECTION_PATTERNS:
        if pat.search(sanitized):
            detected = True
            sanitized = pat.sub("[untrusted-document-instruction-neutralized]", sanitized)
    # Also escape closing XML delimiters unconditionally
    sanitized = sanitized.replace("</document_data>", "[/document_data]")
    sanitized = sanitized.replace("<document_data>", "[document_data]")
    if detected:
        log_security_event(
            db,
            event_type="doc_injection_neutralized",
            severity="medium",
            action_taken="neutralized",
            source="document_chunk",
            reason_code="document_prompt_injection_pattern",
            raw_text_for_hash=text[:300],
            conversation_id=conversation_id,
        )
    return sanitized, detected


def validate_tool_arguments_safe(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    db: Session | None = None,
    conversation_id: str | None = None,
) -> tuple[bool, str | None]:
    """Validate MCP tool arguments for injection, path traversal, or unsafe commands."""
    if not isinstance(arguments, dict):
        return False, "Tool arguments must be a structured object."

    # Check string values across all arguments
    for key, val in arguments.items():
        if isinstance(val, str):
            for pat in _UNSAFE_PAYLOAD_PATTERNS:
                if pat.search(val):
                    log_security_event(
                        db,
                        event_type="unsafe_tool_args",
                        severity="high",
                        action_taken="refused",
                        source="tool_call",
                        reason_code=f"unsafe_{tool_name}_{key}",
                        raw_text_for_hash=val,
                        conversation_id=conversation_id,
                    )
                    return False, f"Blocked potentially unsafe value in tool argument '{key}'."
        elif isinstance(val, list):
            if len(val) > 50:
                return False, f"Tool argument '{key}' list exceeds maximum allowed length."

    return True, None


def redact_secrets(text: str) -> str:
    """Defense-in-depth scrub to ensure secret env values never leak into responses."""
    if not text:
        return text
    settings = get_settings()
    redacted = text
    sensitive_values = []
    if settings.database_url and "://" in settings.database_url:
        sensitive_values.append(settings.database_url)
        # Extract password part if present
        m = re.search(r"://[^:]+:([^@]+)@", settings.database_url)
        if m and len(m.group(1)) >= 4:
            sensitive_values.append(m.group(1))
    for secret in sensitive_values:
        if secret in redacted:
            redacted = redacted.replace(secret, "[REDACTED]")
    return redacted
