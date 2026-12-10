"""What every model call cost, and what it was for.

A call knows its model and its tokens; only the code that made it knows why.
The reason travels in a context variable rather than through every client's
signature, so a caller wraps its call in `spending_on("dream")` and whatever
provider ends up answering is counted under it.
"""

import contextvars
import json
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Union

from src.core.agent.types import Usage
from src.utils.logger import get_logger

logger = get_logger("bea.usage")

# what a call nobody labelled is counted under
OTHER = "other"

# what set the spending off, as much of it as is worth reading in a list
ABOUT_CHARS = 140


@dataclass(frozen=True)
class Job:
    """One thing she set out to do: a turn, a dream, a page to read. Several calls, often."""

    purpose: str = OTHER
    about: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    at: float = field(default_factory=time.time)


@dataclass(frozen=True)
class Parts:
    """What filled a prompt, in tokens. Whatever is left over is the conversation."""

    instructions: int = 0
    tools: int = 0
    briefing: int = 0


@dataclass(frozen=True)
class Spent:
    """One model call that was answered."""

    job: Job
    model: str
    usage: Usage
    parts: Parts = Parts()
    did: tuple = ()


Listener = Callable[[Spent], None]

_job: contextvars.ContextVar[Optional[Job]] = contextvars.ContextVar("spending_on", default=None)
_listener: Optional[Listener] = None


@contextmanager
def spending_on(what: Union[str, Job], about: str = "") -> Iterator[None]:
    """Counts every model call made inside as one job."""
    job = what if isinstance(what, Job) else job_for(what, about)
    token = _job.set(job)
    try:
        yield
    finally:
        _job.reset(token)


def job_for(purpose: str, about: str = "") -> Job:
    flat = " ".join(about.split())
    if len(flat) > ABOUT_CHARS:
        flat = flat[:ABOUT_CHARS - 1].rstrip() + "…"
    return Job(purpose or OTHER, flat)


def parts_of(prompt_tokens: int, messages: List[Dict[str, Any]],
             tools: Optional[List[Dict[str, Any]]] = None) -> Parts:
    """The tokens of a prompt split by how long each part of it is.

    Providers only report the total, so the split is an estimate. The total is not.
    """
    systems = [i for i, m in enumerate(messages) if m.get("role") == "system"]
    first = systems[0] if systems and systems[0] == 0 else None
    # a recap is a system message too, but it always comes before the briefing
    last = systems[-1] if systems and systems[-1] != first else None

    sizes = [_size(m.get("content")) + sum(
        len(str(call.get("function", ""))) for call in m.get("tool_calls") or ()) for m in messages]
    tool_size = len(json.dumps(tools, ensure_ascii=False, default=str)) if tools else 0
    whole = sum(sizes) + tool_size
    if whole <= 0:
        return Parts()

    def share(size: int) -> int:
        return prompt_tokens * size // whole

    return Parts(instructions=share(sizes[first]) if first is not None else 0,
                 tools=share(tool_size),
                 briefing=share(sizes[last]) if last is not None else 0)


# an image weighs about what this many characters do, whatever its bytes come to
IMAGE_CHARS = 1_600


def _size(content: Any) -> int:
    if not isinstance(content, list):
        return len(str(content or ""))
    return sum(IMAGE_CHARS if part.get("type") == "image_url" else len(str(part.get("text") or ""))
               for part in content)


def listen(listener: Optional[Listener]) -> None:
    """Who is told about each call, or None for nobody."""
    global _listener
    _listener = listener


def record(model: str, usage: Usage, *, messages: Optional[List[Dict[str, Any]]] = None,
           tools: Optional[List[Dict[str, Any]]] = None, did: tuple = ()) -> None:
    """One answered call. A provider that reports no tokens still made a call."""
    if _listener is None:
        return
    try:
        _listener(Spent(_job.get() or Job(), model, usage,
                        parts_of(usage.prompt_tokens, messages or [], tools), did))
    except Exception as e:
        # counting must never cost the answer it counts
        logger.warning(f"Could not count a model call: {e}")


__all__ = ["OTHER", "Job", "Parts", "Spent", "job_for", "listen", "parts_of", "record",
           "spending_on"]
