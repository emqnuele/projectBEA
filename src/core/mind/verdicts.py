"""What became of everything she read in a turn, as the dashboard is told it.

She reads all that reaches her and nothing is filtered out beforehand, so the
only honest answer to "did she care" is what she did about it. Pure: what was
shown to her and what she did in, one verdict per perception out.
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Sequence, Set, Tuple

from src.core.perception.types import Perception

# the verdicts: she did something about it, she read it and let it pass, it never got to her
REACT, NOTE, DROP = "react", "note", "drop"

# enough of a line to know it again once the feed has let go of it
TEXT_CHARS = 200


@dataclass
class Did:
    """What she did in a turn, as far as a verdict needs to know."""

    rooms: Set[str] = field(default_factory=set)   # where she answered
    acted: bool = False                            # something other than answering
    failed: bool = False                           # the turn broke before its end


def shown(p: Perception, priority: float, why: Sequence[str] = ()) -> Dict[str, Any]:
    """One perception as she reads it: who, where, how hard it pulled and what made it."""
    author = p.author
    text = " ".join(p.kept.split())
    return {
        "perception": p.id,
        "kind": p.kind.value,
        "surface": p.surface,
        "who": author.display_name if author else "",
        "text": text if len(text) <= TEXT_CHARS else text[:TEXT_CHARS] + "…",
        "ts": p.ts,
        "priority": round(priority, 2),
        "why": list(why),
    }


def judge(read: Sequence[Tuple[Perception, float]], did: Did,
          room_of: Callable[[Perception], str]) -> List[Tuple[str, str]]:
    """`(verdict, how)` for each perception, in the order they were given.

    In a room where somebody spoke to her outright, that is who her answer was
    for: the rest of what was written there was read and left.
    """
    spoken_to = {room_of(p) for p, priority in read
                 if priority >= 1.0 and room_of(p) in did.rooms}
    out: List[Tuple[str, str]] = []
    for p, priority in read:
        room = room_of(p)
        if room in did.rooms:
            hers = priority >= 1.0 or room not in spoken_to
            out.append((REACT, "answered") if hers else (NOTE, "overheard"))
        elif did.failed:
            out.append((DROP, "failed"))
        elif did.acted and not did.rooms:
            out.append((REACT, "acted"))
        else:
            out.append((NOTE, "passed"))
    return out
