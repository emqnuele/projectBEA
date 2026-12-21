"""Background pass that keeps the person cards fresh.

One count-triggered job on the `background` model, run after she has already
answered so it is never in the way of a reply: the person profile. Waiting
for the nightly dreamer instead would leave a regular a stranger all evening.
"""

import asyncio
from typing import Optional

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

PERSON_PROMPT = """You keep short notes about the people around you.
From the messages below, extract what is worth remembering about this person.

Return JSON only:
{"facts": ["short factual note", ...], "attitude": "one short line on how you feel about them"}

Rules:
- at most 2 facts, one short line each, and an empty list is a good answer
- only what a friend would still know in a month: who they are, what they do, what they
  care about, what the two of you share. Never a quote, a greeting or one evening's mood
- only things they actually revealed; never invent
- nothing you already know in other words
- write to yourself as "you", and call them by name or not at all
- "attitude" is optional; leave it out if nothing changed
"""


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

        known = "; ".join(card.facts) or "(nothing yet)"
        payload = (f"PERSON: {card.primary_name}\nWHAT YOU ALREADY KNOW: {known}\n\n"
                   "THEIR MESSAGES:\n" + "\n".join(f"- {m}" for m in messages))
        data = await self._ask(f"{PERSON_PROMPT}\n{write_in(self.language)}", payload)
        if data is None:
            return False

        for fact in (data.get("facts") or [])[:2]:
            text = str(fact).strip()
            if text:
                self.store.people.add_fact(card.person_id, text, source="profiler")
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
