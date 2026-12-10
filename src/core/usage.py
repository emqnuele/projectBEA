"""What every model call cost, and what it was for.

A call knows its model and its tokens; only the code that made it knows why.
The reason travels in a context variable rather than through every client's
signature, so a caller wraps its call in `spending_on("dream")` and whatever
provider ends up answering is counted under it.
"""

import contextvars
from contextlib import contextmanager
from typing import Callable, Iterator, Optional

from src.core.agent.types import Usage
from src.utils.logger import get_logger

logger = get_logger("bea.usage")

# what a call nobody labelled is counted under
OTHER = "other"

Listener = Callable[[str, str, Usage], None]

_purpose: contextvars.ContextVar[str] = contextvars.ContextVar("spending_on", default=OTHER)
_listener: Optional[Listener] = None


@contextmanager
def spending_on(purpose: str) -> Iterator[None]:
    """Counts every model call made inside under `purpose`."""
    token = _purpose.set(purpose or OTHER)
    try:
        yield
    finally:
        _purpose.reset(token)


def listen(listener: Optional[Listener]) -> None:
    """Who is told about each call, or None for nobody."""
    global _listener
    _listener = listener


def record(model: str, usage: Usage) -> None:
    """One answered call. A provider that reports no tokens still made a call."""
    if _listener is None:
        return
    try:
        _listener(_purpose.get(), model, usage)
    except Exception as e:
        # counting must never cost the answer it counts
        logger.warning(f"Could not count a model call: {e}")


__all__ = ["OTHER", "listen", "record", "spending_on"]
