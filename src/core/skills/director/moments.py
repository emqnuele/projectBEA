"""What is worth a clip, told from what reaches her. Pure: no network, no clock of its own.

Two kinds of moment: something that says of itself that it is one (a raid, a big
gift, her dying in the game), and chat going off, which is what a room does when
something happened that nobody told her about.
"""

from collections import deque
from typing import Deque, Optional

from src.core.perception.types import Perception

# a gift this big is a moment, on the donation scale: ordinary subs are not.
# `donations.big_from` has the last word when the owner set it
BIG_GIFT = 20.0

# chat has gone off when this many lines land in `BURST_SECONDS`...
BURST_SECONDS = 8.0
BURST_LINES = 10
# ...and it is this many times faster than the minutes before it
BURST_TIMES = 3.0
USUAL_SECONDS = 180.0
# until this much of a stream has been heard, nobody knows what is usual for it
WARM_UP_SECONDS = 60.0

TITLE_LIMIT = 100


def moment(p: Perception, big: float = BIG_GIFT) -> Optional[str]:
    """The title of the clip this perception deserves, or None."""
    meta = p.meta or {}
    event = str(meta.get("event") or "")
    name = p.author.display_name if p.author else "someone"
    if event == "raid":
        return _short(f"{name} raids")
    if event == "death":
        return _short(f"Death by {meta.get('cause') or 'unknown'}")
    amount = float((p.author.extra.get("amount") if p.author else 0) or 0)
    if amount >= big:
        return _short(f"{name}'s gift")
    return None


class Crowd:
    """How fast chat is going, against how fast it usually goes."""

    def __init__(self) -> None:
        self._lines: Deque[float] = deque(maxlen=5000)
        self._since: Optional[float] = None

    def heard(self, now: float) -> bool:
        """Counts one line. True when this is the one that makes it a burst."""
        if self._since is None:
            self._since = now
        self._lines.append(now)
        while self._lines and now - self._lines[0] > USUAL_SECONDS:
            self._lines.popleft()
        heard_for = min(now - self._since, USUAL_SECONDS) - BURST_SECONDS
        if heard_for < WARM_UP_SECONDS - BURST_SECONDS:
            return False
        lately = sum(1 for at in self._lines if now - at <= BURST_SECONDS)
        if lately < BURST_LINES:
            return False
        usual = (len(self._lines) - lately) / heard_for * BURST_SECONDS
        return lately >= usual * BURST_TIMES


def _short(title: str) -> str:
    return title if len(title) <= TITLE_LIMIT else title[:TITLE_LIMIT - 1].rstrip() + "…"
