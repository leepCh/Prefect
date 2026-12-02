"""Timezone aware date and timestamp helpers for Asia/Kolkata."""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def now_ist() -> datetime:
    """Return the current aware time in the application timezone."""
    return datetime.now(IST)


def normalize_datetime(value: datetime) -> datetime:
    """Convert a datetime to Asia/Kolkata and reject naive values."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Naive datetimes are not allowed")
    return value.astimezone(IST)


def iso_timestamp(value: datetime) -> str:
    """Return a zero-padded ISO timestamp with the +05:30 offset."""
    return normalize_datetime(value).isoformat(timespec="seconds")


def day_bounds(day: date, start: time = time(0), end: time = time(23, 59, 59)) -> tuple[str, str]:
    """Build inclusive local day boundary timestamps."""
    return iso_timestamp(datetime.combine(day, start, tzinfo=IST)), iso_timestamp(datetime.combine(day, end, tzinfo=IST))
