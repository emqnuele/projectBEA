"""How much a memory weighs: what it was worth when it was made, and how often it came back.

Every evening used to count the same, so a page about nothing sat in front of the day
she got her first donation as soon as it was a week newer. Now each one is kept with
how much it mattered, and what comes back again and again holds on for longer, the way
it does in anybody. What was small, is old and never came up fades: it is still there
for whoever asks about exactly that.
"""

import math
from typing import Any

# neither one way nor the other: everything from before there was a weight
ORDINARY = 0.5
# what she wrote down on purpose, and how something ended
KEPT = 0.75
STARRED = 1.0

# from "nobody would tell this again" to "she would still tell it in ten years"
_FROM_ONE_TO_FIVE = {1: 0.2, 2: 0.35, 3: ORDINARY, 4: KEPT, 5: 0.95}

# said beside what a pass reads, not only in a prompt an owner may have rewritten
HOW_MUCH = ('HOW MUCH IT MATTERED: "weight" is a number from 1 to 5. 1 is an evening like any '
            'other, 3 is one you would mention, 5 is one you would still tell in ten years. '
            'Most are 2 or 3.')

FADES_AFTER_DAYS = 90.0
FADED_FLOOR = 0.1


def weighed(value: Any, default: float = ORDINARY) -> float:
    """A 1 to 5 written by a model, which may not be one, as a weight from 0 to 1."""
    try:
        number = round(float(value))
    except (TypeError, ValueError, OverflowError):
        return default
    return _FROM_ONE_TO_FIVE[min(5, max(1, number))] if number else default


def strength(importance: float, recalled: int) -> float:
    """What it was worth, and a little more for each time it came back."""
    return min(1.0, max(0.0, importance) + min(0.25, 0.08 * math.log2(1 + max(0, recalled))))


def lasts(strong: float) -> float:
    """How many times longer than an ordinary one it stays fresh: from a quarter to four."""
    return 4.0 ** (2.0 * strong - 1.0)


def faded(strong: float, recalled: int, age_days: float) -> bool:
    return strong < 0.4 and not recalled and age_days > FADES_AFTER_DAYS
