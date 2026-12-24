import random
import time
from collections import deque
from typing import Any, Deque, List, Optional

from src.core.persona import persona_of
from src.core.skills.base import Skill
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
        drawers = [fresh for d in drawers if (fresh := [s for s in d if s not in self._given])]
        if not drawers:
            return ""
        spark = self._rng.choice(self._rng.choice(drawers))
        self._given.append(spark)
        return spark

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

    def _topics(self) -> List[str]:
        """What the owner would like her to go on about."""
        topics = self._block.get("topics") or []
        return [f"Something you like to go on about: {str(t).strip()}"
                for t in topics if str(t).strip()]

    def _from_memory(self) -> List[List[str]]:
        """What she knows about herself, and the notes she keeps in the open.

        Never the diary, a person or a secret note: this is said to whoever happens
        to be listening, and those were not.
        """
        memory = getattr(self.context, "memory", None)
        if memory is None:
            return []
        try:
            herself = memory.selflore.facts()[-SPARKS_CONSIDERED:]
            notes = [r["text"] for r in memory.db.query(
                "SELECT text FROM memories WHERE scope = 'note' AND scope_key NOT LIKE 'secret:%' "
                "ORDER BY id DESC LIMIT ?", (SPARKS_CONSIDERED,))]
        except Exception as e:
            # nothing to start from is no reason to lose the turn
            logger.warning(f"Could not look for something to start from: {e}")
            return []
        return [[f"Something about you: {t[:SPARK_CHARS]}" for t in herself],
                [f"Something you wrote down: {t[:SPARK_CHARS]}" for t in notes]]
