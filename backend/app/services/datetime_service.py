from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.config import get_settings


def get_datetime_info(tz_name: str | None = None) -> dict[str, Any]:
    """Return current date, time, weekday, and ISO timestamps in requested timezone."""
    settings = get_settings()
    chosen = tz_name.strip() if tz_name else settings.default_timezone
    try:
        tz = ZoneInfo(chosen)
        resolved_tz = chosen
    except (ZoneInfoNotFoundError, KeyError):
        tz = timezone.utc
        resolved_tz = "UTC"

    now_local = datetime.now(tz)
    now_utc = datetime.now(timezone.utc)
    return {
        "timezone": resolved_tz,
        "date": now_local.strftime("%Y-%m-%d"),
        "time": now_local.strftime("%H:%M:%S"),
        "time_12h": now_local.strftime("%I:%M:%S %p"),
        "day_of_week": now_local.strftime("%A"),
        "formatted": now_local.strftime("%A, %d %B %Y %I:%M %p (%Z)"),
        "iso_local": now_local.isoformat(),
        "iso_utc": now_utc.isoformat(),
    }
