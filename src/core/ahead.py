"""How much of her line is already made and still to be heard.

A voice on this machine makes speech several times quicker than it is spoken. The first
piece of a line is waited for, so it is worth every core; the next ones have until the
ones before are over, and a game or an encoder wants those cores meanwhile.
"""

from __future__ import annotations

import time
from contextvars import ContextVar
from typing import Any, Iterable, Tuple

# seconds of sound between the piece being made and the moment it is missed
in_hand: ContextVar[float] = ContextVar("speech_in_hand", default=0.0)


class Playhead:
    """When what has been made of a line so far will be over."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._over = 0.0

    def made(self, parts: Iterable[Tuple[Any, int]]) -> None:
        seconds = sum(len(audio) / rate for audio, rate in parts if rate)
        # counted from now when the line had run dry: it is heard as soon as it exists
        self._over = max(self._over, self._clock()) + seconds

    def left(self) -> float:
        return max(0.0, self._over - self._clock())
