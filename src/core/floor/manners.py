"""How she takes her turn among people who are talking.

With one or two people, waiting for quiet is manners. With eight, quiet never
comes: somebody is always halfway through a sentence, and a rule that waits for
all of them is a rule that keeps her mute. So a crowd is a different room with
different numbers, and `skills.discord.talk_over` moves them.

Pure: numbers in, numbers out.
"""

from dataclasses import dataclass
from typing import Any, Optional

# from this many people on, silence is not something to wait for, unless
# `skills.discord.group_size` says another number
CROWD = 3

# how many times one turn in a crowd is started over for the rest of a sentence
CROWD_RESTARTS = 1

# the least time between two times she cuts into somebody's speech
CUT_IN_GAP_S = 45.0


@dataclass(frozen=True)
class Manners:
    # how long a line that is ready waits for a gap in a crowd
    patience_s: float
    # how long a batch in a crowd waits for its own speakers to finish
    hold_s: float
    # how long one person talks before she is offered the chance to cut in
    cut_in_after_s: Optional[float]


POLITE = "polite"
NATURAL = "natural"
BOLD = "bold"

MANNERS = {
    POLITE: Manners(patience_s=3.0, hold_s=3.0, cut_in_after_s=None),
    NATURAL: Manners(patience_s=0.8, hold_s=1.5, cut_in_after_s=12.0),
    BOLD: Manners(patience_s=0.2, hold_s=0.8, cut_in_after_s=6.0),
}


def manners_of(raw: Any) -> Manners:
    """The numbers behind `talk_over`; anything unknown is the default."""
    return MANNERS.get(str(raw or "").strip().lower(), MANNERS[NATURAL])


def is_crowd(listeners: int, group_size: int = CROWD) -> bool:
    return listeners >= group_size


NEVER = "never"
IN_A_GROUP = "group"
ALWAYS = "always"


def whole_lines_of(raw: Any) -> str:
    """When a line she has started is said to its end; anything unknown is the default."""
    chosen = str(raw or "").strip().lower()
    return chosen if chosen in (NEVER, IN_A_GROUP, ALWAYS) else IN_A_GROUP


def finishes(when: str, crowded: bool) -> bool:
    """Whether nobody talking in the call stops a line of hers."""
    return when == ALWAYS or (when == IN_A_GROUP and crowded)


def may_cut_in(*, talking_for_s: float, manners: Manners,
               since_last_s: Optional[float]) -> bool:
    """Whether somebody has held the floor long enough for her to break in."""
    if manners.cut_in_after_s is None or talking_for_s < manners.cut_in_after_s:
        return False
    return since_last_s is None or since_last_s >= CUT_IN_GAP_S
