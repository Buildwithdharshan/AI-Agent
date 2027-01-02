"""In-process deduplication, cooldown limiting, and per-user concurrency locks."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict


class MessageGuard:
    """Prevents duplicate updates, rapid spam bursts, and overlapping LLM calls per user."""

    def __init__(self, *, cooldown_seconds: float = 1.5, max_seen: int = 4096) -> None:
        self._cooldown_seconds = max(0.0, cooldown_seconds)
        self._max_seen = max_seen
        self._seen: OrderedDict[tuple[int, int], float] = OrderedDict()
        self._last_request_at: dict[int, float] = {}
        self._user_locks: dict[int, asyncio.Lock] = {}

    def get_user_lock(self, telegram_user_id: int) -> asyncio.Lock:
        lock = self._user_locks.get(telegram_user_id)
        if lock is None:
            lock = asyncio.Lock()
            self._user_locks[telegram_user_id] = lock
        return lock

    def is_duplicate(self, chat_id: int, message_id: int | None) -> bool:
        """Return True if (chat_id, message_id) was already seen."""
        if message_id is None:
            return False
        key = (chat_id, message_id)
        if key in self._seen:
            self._seen.move_to_end(key)
            return True
        self._seen[key] = time.monotonic()
        while len(self._seen) > self._max_seen:
            self._seen.popitem(last=False)
        return False

    def check_cooldown(self, telegram_user_id: int) -> float:
        """Return remaining cooldown seconds (0.0 if request is allowed)."""
        if self._cooldown_seconds <= 0:
            return 0.0
        now = time.monotonic()
        last = self._last_request_at.get(telegram_user_id)
        if last is not None:
            elapsed = now - last
            if elapsed < self._cooldown_seconds:
                return round(self._cooldown_seconds - elapsed, 2)
        self._last_request_at[telegram_user_id] = now
        return 0.0

    def reset_user(self, telegram_user_id: int) -> None:
        self._last_request_at.pop(telegram_user_id, None)
