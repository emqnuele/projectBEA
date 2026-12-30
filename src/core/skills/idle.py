import random
import time
from collections import deque
from datetime import datetime
from typing import Any, Deque, Dict, List, NamedTuple, Optional

from src.core.memory.events import SOON, line
from src.core.persona import persona_of
from src.core.skills.base import Skill
from src.core.timeline import DAY, relative, resolve_timezone, timezone_of
from src.utils.logger import get_logger
from src.utils.prompts import load_text

logger = get_logger("bea.skills.idle")

# how many sparks back she will not be handed the same one again
SPARKS_REMEMBERED = 12
# how much of what she keeps is looked at for one
SPARKS_CONSIDERED = 20
SPARK_CHARS = 300
# how long before she is handed the same open matter again, with nothing new in it
MATTER_RESTS = 86400.0


YEARS_BACK = 5


class Spark(NamedTuple):
    """Something to start from, how readily it comes to mind, and the memory it is."""

    text: str
    weight: float = 1.0
    memory_id: int = 0


class IdleSurface(Skill):
    """The passage of time. Contributes the idle/monologue behaviour rules.

    It pushes no input itself — the bus synthesises IDLE perceptions via
    `wait_or_idle`. What this surface decides is how long a silence has to be,
    how many of them in a row are worth breaking, and what she is handed to
    start from, so an empty room does not get the same small remark all night.
    """

    name = "idle"
    skill_name = "monologue"

    def __init__(self, *args: Any, rng: Optional[random.Random] = None, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self._rng = rng or random.Random()
        self._rules = ""
        self._given: Deque[str] = deque(maxlen=SPARKS_REMEMBERED)
        # silences broken since something last happened
        self._alone = 0

    def initialize(self) -> None:
        path = self._block.get("prompt_path", "data/prompts/monologue.md")
        self._rules = persona_of(self.config).fill(load_text(path))

    @property
    def _block(self) -> dict:
        return self.config.skills.get("monologue") or {}

    def _number(self, key: str) -> float:
        try:
            return max(0.0, float(self._block.get(key) or 0))
        except (TypeError, ValueError):
            return 0.0

    @property
    def context_section(self) -> Optional[str]:
        # the owner's words ride along here: this section is only mounted on an
        # idle turn, and so must they be
        return "\n\n".join(t for t in (self._rules, self.owner_rules) if t) or None

    # --- when ----------------------------------------------------------------

    def patience(self, default: float) -> Optional[float]:
        """Seconds of silence before she fills it. None: she has said enough to nobody."""
        limit = int(self._number("in_a_row"))
        if limit and self._alone >= limit:
            return None
        return self._number("interval_seconds") or default

    def noticed(self, batch) -> None:
        """Something happened: the room is not empty any more."""
        if any(p.is_memorable for p in batch):
            self._alone = 0

    def filling(self) -> None:
        """She is about to break a silence. Counted here and not when the silence comes:
        asleep, or with no voice, she breaks none."""
        self._alone += 1

    # --- what about ----------------------------------------------------------

    def context_for(self, batch) -> Optional[str]:
        if not self.active or not batch or any(p.is_memorable or p.is_noise or p.is_poke
                                               for p in batch):
            return None
        spark = self._spark()
        if not spark:
            return None
        return ("[SOMETHING TO START FROM]\n"
                f"{spark}\n"
                "Take it somewhere of your own, in a line or two, or leave it if you have a "
                "thought of your own. Never say you were handed it.")

    def _spark(self) -> str:
        """What is open with somebody first, else a random drawer, and not one she just had."""
        still = self._still_open()
        if still:
            return still
        drawers = [self._topics(), *(self._from_memory() if self._block.get("sparks", True) else [])]
        drawers = [fresh for d in drawers
                   if (fresh := [s for s in d if s.text not in self._given])]
        if not drawers:
            return ""
        drawer = self._rng.choice(drawers)
        spark = self._rng.choices(drawer, weights=[s.weight for s in drawer])[0]
        self._given.append(spark.text)
        rag = getattr(getattr(self.context, "memory", None), "rag", None)
        if spark.memory_id and rag is not None:
            rag.came_back([spark.memory_id])
        return spark.text

    def _still_open(self) -> str:
        """Something open with somebody that everybody could hear being born.

        One told to her alone is never here: this is said to whoever is listening.
        """
        memory = getattr(self.context, "memory", None)
        if memory is None or not self._block.get("sparks", True):
            return ""
        now = time.time()
        try:
            for matter in memory.matters.open(now):
                if matter.private or (matter.aired_at >= matter.updated_at
                                      and now - matter.aired_at < MATTER_RESTS):
                    continue
                memory.matters.aired(matter.id, now)
                return (f"Something still open between you and {matter.name}, who may not be "
                        f"listening: {matter.what}")
        except Exception as e:
            logger.warning(f"Could not look at what is still open: {e}")
        return ""

    def _topics(self) -> List[Spark]:
        """What the owner would like her to go on about."""
        topics = self._block.get("topics") or []
        return [Spark(f"Something you like to go on about: {str(t).strip()}")
                for t in topics if str(t).strip()]

    def _from_memory(self) -> List[List[Spark]]:
        """What goes through somebody's head in a silence: things about herself, what she
        wrote down, days that were, how things went, what is coming.

        It is hers to say or to keep. Only what was told her as a secret is not here.
        """
        memory = getattr(self.context, "memory", None)
        if memory is None:
            return []
        now, zone = time.time(), timezone_of(self.config)
        drawers: List[List[Spark]] = []
        for read in (lambda: self._about_herself(memory), lambda: self._remembered(memory, now),
                     lambda: self._this_day(memory, now, zone),
                     lambda: self._around_now(memory, now, zone)):
            try:
                drawers += read()
            except Exception as e:
                # nothing to start from is no reason to lose the turn
                logger.warning(f"Could not look for something to start from: {e}")
        return drawers

    def _about_herself(self, memory) -> List[List[Spark]]:
        herself = memory.selflore.facts()[-SPARKS_CONSIDERED:]
        notes = memory.db.query(
            "SELECT id, text, importance FROM memories WHERE scope = 'note' "
            "AND scope_key NOT LIKE 'secret:%' ORDER BY id DESC LIMIT ?", (SPARKS_CONSIDERED,))
        return [[Spark(f"Something about you: {_cut(t)}") for t in herself],
                [_spark_of(r, "Something you wrote down") for r in notes]]

    def _remembered(self, memory, now: float) -> List[List[Spark]]:
        """Days that were, the ones that mattered more often than the others."""
        rows = memory.db.query(
            "SELECT id, scope, text, importance, created_at FROM memories "
            "WHERE scope IN ('diary', 'moment', 'event') AND created_at < ? "
            # what has not come up lately, and among those what counted
            "ORDER BY recalled_at > ?, importance DESC, RANDOM() LIMIT ?",
            (now - DAY, now - 7 * DAY, SPARKS_CONSIDERED * 2))
        by_kind: Dict[str, List[Spark]] = {}
        for r in rows:
            opening = {"diary": "A page of your diary", "event": "How something went"}.get(
                r["scope"], "Something that happened")
            by_kind.setdefault(r["scope"], []).append(
                _spark_of(r, f"{opening}, {relative(now - r['created_at'])}"))
        return list(by_kind.values())

    def _this_day(self, memory, now: float, zone: str) -> List[List[Spark]]:
        """What she was doing on this same day, a year ago or more."""
        here = datetime.fromtimestamp(now, resolve_timezone(zone)).replace(
            hour=0, minute=0, second=0, microsecond=0)
        out: List[Spark] = []
        for years in range(1, YEARS_BACK + 1):
            try:
                then = here.replace(year=here.year - years).timestamp()
            except ValueError:  # the 29th of february
                continue
            ago = "a year ago today" if years == 1 else f"{years} years ago today"
            out += [_spark_of(r, f"This was {ago}") for r in memory.db.query(
                "SELECT id, text, importance FROM memories WHERE scope IN "
                "('diary', 'moment', 'event') AND created_at >= ? AND created_at < ?",
                (then, then + DAY))]
        return [out]

    def _around_now(self, memory, now: float, zone: str) -> List[List[Spark]]:
        """What is coming, and what has just been."""
        events = memory.events
        return [[Spark(f"Something coming up: {line(e, zone, now)}")
                 for e in events.ahead(now, within=SOON)]
                + [Spark(f"You still don't know how it went: {line(e, zone, now)}")
                   for e in events.wondered(now)]]


def _spark_of(row, opening: str) -> Spark:
    # nothing is never picked, and what counted is picked more
    return Spark(f"{opening}: {_cut(row['text'])}", 0.2 + float(row["importance"]), int(row["id"]))


def _cut(text: str) -> str:
    """The beginning of it, up to a whole sentence when there is one."""
    text = " ".join(str(text).split())
    if len(text) <= SPARK_CHARS:
        return text
    head = text[:SPARK_CHARS]
    stop = max(head.rfind(mark) for mark in (". ", "! ", "? "))
    return head[:stop + 1] if stop > SPARK_CHARS // 3 else head.rstrip() + "…"
