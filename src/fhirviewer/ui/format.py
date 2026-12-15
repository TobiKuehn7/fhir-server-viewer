from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fhirviewer.settings import get_settings
from fhirviewer.timeutil import as_utc, humanize_age


def local_timezone():
    try:
        return ZoneInfo(get_settings().tz)
    except ZoneInfoNotFoundError:
        return timezone.utc


def fmt_dt(value: datetime | None) -> str:
    if value is None:
        return "—"
    return as_utc(value).astimezone(local_timezone()).strftime("%Y-%m-%d %H:%M:%S")


def fmt_age(value: datetime | None) -> str:
    return humanize_age(value)


def status_label(status: str) -> str:
    return {
        "up": "🟢 up",
        "down": "🔴 down",
        "pending": "⚪ pending",
        "disabled": "⏸ disabled",
    }.get(status, status)


def fmt_latency(value: int | None) -> str:
    return "—" if value is None else f"{value} ms"


def fmt_count(value: int | None) -> str:
    return "—" if value is None else f"{value:,}"


def fmt_delta(value: int | None) -> str:
    if value is None:
        return "—"
    if value > 0:
        return f"+{value:,}"
    return f"{value:,}"
