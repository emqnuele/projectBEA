"""When one of her days ends and the next begins.

A day goes from one dream to the next, not from one start of the program to
another: closing her for lunch does not make an afternoon a different life.
Pure, so it can be tested against any evening.
"""

import datetime
from typing import Any, Dict, Optional

from src.core.timeline import resolve_timezone


def date_of(ts: float, timezone: str = "") -> datetime.date:
    """The date a moment fell on, where she lives."""
    return datetime.datetime.fromtimestamp(ts, resolve_timezone(timezone)).date()


def day_to_resume(last: Optional[Dict[str, Any]], *, dreams: bool, now: float,
                  timezone: str = "") -> str:
    """The day she is still in when she starts, or "" when it is a new one.

    `last` is the open day, as `Sessions.open_day` gives it: None once a dream has
    closed it. Without dreams nothing ever would, so the date does it instead.
    """
    if last is None:
        return ""
    if dreams or date_of(last["last_at"], timezone) == date_of(now, timezone):
        return str(last["session_id"])
    return ""


__all__ = ["date_of", "day_to_resume"]
