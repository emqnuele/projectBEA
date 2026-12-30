"""Background pass that keeps the person cards fresh.

One count-triggered job on the `background` model, run after she has already
answered so it is never in the way of a reply: the person profile. Waiting
for the nightly dreamer instead would leave a regular a stranger all evening.
"""

import asyncio
from typing import Any, List, Optional, Tuple

from src.core.language import write_in
from src.core.usage import spending_on
from src.utils.logger import get_logger

logger = get_logger("bea.memory.profiler")

# messages from one person before their first card gets built
FIRST_PROFILE_AT = 20
# and before it is refreshed
REPROFILE_EVERY = 50

# how much history each pass reads
PROFILE_WINDOW = 60

# and how much of what is already known, the newest
KNOWN_SHOWN = 40

PERSON_PROMPT = """You keep short notes about the people around you.
From the messages below, extract what is worth remembering about this person.

Return JSON only:
{"facts": [{"fact": "short factual note", "instead_of": []}, ...], "attitude": "one short line on how you feel about them"}

Rules:
- at most 2 facts, one short line each, and an empty list is a good answer
- only what a friend would still know in a month: who they are, what they do, what they
  care about, what the two of you share. Never a quote, a greeting or one evening's mood
- only things they actually revealed; never invent
- nothing you already know in other words
- "instead_of" holds the numbers of what you already know that is not true any more now
  that this is (they moved, they changed job). Almost always empty
- write to yourself as "you", and call them by name or not at all
- "attitude" is optional; leave it out if nothing changed
"""


def as_fact(item: Any) -> Tuple[str, List[int]]:
    """What a pass learned, and the numbers of what it makes no longer true.

    A bare line is a fact that replaces nothing. The model sometimes wraps one in an
    object of its own making, and `str()` of that would keep the braces as the fact.
    """
    if isinstance(item, str):
        return item.strip(), []
    if not isinstance(item, dict):
        return "", []
    text = next((item[k] for k in ("fact", "text") if isinstance(item.get(k), str)), "")
    over = item.get("instead_of")
    over = over if isinstance(over, list) else [over]
    return text.strip(), [n for n in over if isinstance(n, int) and not isinstance(n, bool)]


class Profiler:
    def __init__(self, llm, store, *, first_profile_at: int = FIRST_PROFILE_AT,
                 reprofile_every: int = REPROFILE_EVERY, language: str = ""):
        self.llm = llm
        self.store = store
        # a card written in English and injected into an Italian conversation
        # pulls her back into English every turn it is retrieved
        self.language = language
        self.first_profile_at = first_profile_at
        self.reprofile_every = reprofile_every

    # --- people -------------------------------------------------------------

    async def maybe_profile(self, identity: str) -> bool:
        """Rebuilds this person's card if enough of their messages piled up."""
        card = self.store.people.get_by_identity(identity)
        if card is None:
            return False
        total = self.store.conversations.message_count_for(identity)
        if not self.store.people.profile_due(
            card.person_id, total, first=self.first_profile_at, every=self.reprofile_every
        ):
            return False

        messages = self.store.conversations.messages_by(identity, limit=PROFILE_WINDOW)
        if not messages:
            return False

        facts = [f for f in self.store.facts.of(card.person_id) if f.current][-KNOWN_SHOWN:]
        known = "\n".join(f"{i}. {f.text}" for i, f in enumerate(facts, 1)) or "(nothing yet)"
        payload = (f"PERSON: {card.primary_name}\nWHAT YOU ALREADY KNOW:\n{known}\n\n"
                   "THEIR MESSAGES:\n" + "\n".join(f"- {m}" for m in messages))
        data = await self._ask(f"{PERSON_PROMPT}\n{write_in(self.language)}", payload)
        if data is None:
            return False

        for item in (data.get("facts") or [])[:2]:
            text, over = as_fact(item)
            if text:
                self.store.people.add_fact(
                    card.person_id, text, source="profiler",
                    replaces=[facts[n - 1].id for n in over if 1 <= n <= len(facts)])
        attitude = str(data.get("attitude", "")).strip()
        if attitude:
            self.store.people.set_attitude(card.person_id, attitude)

        # marked even on an empty result: otherwise every message retries
        self.store.people.mark_profiled(card.person_id, total)
        logger.info(f"Profiler: refreshed the card for {card.primary_name}.")
        return True

    # --- shared -------------------------------------------------------------

    async def _ask(self, system: str, payload: str) -> Optional[dict]:
        try:
            with spending_on("people"):
                data = await self.llm.complete_json(payload, system)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"Profiler: generation failed: {e}")
            return None
        return data if isinstance(data, dict) else None
