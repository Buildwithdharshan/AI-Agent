"""Reusable RateLimitService for Nexora AI (OWASP LLM10: Unbounded Consumption).

Provides sliding-window rate limiting per IP, per authenticated user, and per
endpoint tier (auth, llm/chat, general API) without requiring external Redis in
local single-instance deployments.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass

from app.core.config import get_settings


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int = 0
    scope: str = "global"


class RateLimitService:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _window_check(self, key: str, limit: int, window_seconds: float) -> RateLimitResult:
        now = time.monotonic()
        with self._lock:
            bucket = self._buckets[key]
            cutoff = now - window_seconds
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, int(window_seconds - (now - bucket[0])) + 1)
                return RateLimitResult(
                    allowed=False,
                    limit=limit,
                    remaining=0,
                    retry_after_seconds=retry_after,
                    scope=key.split(":", 1)[0],
                )
            bucket.append(now)
            return RateLimitResult(
                allowed=True,
                limit=limit,
                remaining=max(0, limit - len(bucket)),
                retry_after_seconds=0,
                scope=key.split(":", 1)[0],
            )

    def check_request(
        self,
        *,
        client_ip: str,
        path: str,
        user_id: str | None = None,
    ) -> RateLimitResult:
        """Apply endpoint-tier limits (stricter on auth & expensive LLM/chat routes)."""
        settings = get_settings()
        base_rpm = max(10, settings.rate_limit_requests_per_minute)
        ip = (client_ip or "unknown").strip() or "unknown"

        # Tier 1: Authentication brute-force protection
        if path.startswith("/api/auth/login") or path.startswith("/api/auth/register") or path.startswith("/api/auth/password-reset"):
            auth_limit = min(base_rpm, max(20, base_rpm // 4))
            return self._window_check(f"auth:{ip}", auth_limit, 60.0)

        # Tier 2: Expensive LLM / RAG / Diagnostic endpoints (OWASP LLM10)
        if path in (
            "/api/chat",
            "/api/chat/stream",
            "/api/rag/chat",
            "/api/rag/query",
            "/api/diagnostics/llm-tests/run",
            "/api/integrations/telegram/message",
        ):
            llm_limit = min(base_rpm, max(30, base_rpm // 2))
            subject = f"user:{user_id}" if user_id else f"ip:{ip}"
            return self._window_check(f"llm:{subject}", llm_limit, 60.0)

        # Tier 3: General API sliding window
        subject = f"user:{user_id}" if user_id else f"ip:{ip}"
        return self._window_check(f"api:{subject}", base_rpm, 60.0)

    def reset(self) -> None:
        """Clear all rate-limit buckets (used by automated tests)."""
        with self._lock:
            self._buckets.clear()


rate_limit_service = RateLimitService()
