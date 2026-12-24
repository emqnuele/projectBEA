"""Donations: the one input that always deserves a reaction.

A webhook (StreamElements, Ko-fi, Streamlabs, a twitch cheer) becomes a
perception carrying the amount in `Author.extra`, which `is_addressed` turns
into an unconditional REACT.

A donor is also promoted to a person card immediately, so the next thing she
says already knows who they are.
"""

import hmac
import json
import threading
import time
from typing import Dict, List, Optional

from src.core.agent.tools import Tool
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.base import Skill
from src.utils.logger import get_logger

logger = get_logger("bea.skills.donation")

# how long a donation stays a "right now" fact she can bring up
HOT_FACT_TTL = 3 * 3600.0

# how far the goal has come, kept with the rest of what the engine remembers
GOAL_KEY = "donations.goal"


class DonationSkill(Skill):
    """Turns an incoming donation into a perception, a tally and a person card."""

    name = "donation"
    skill_name = "donations"
    platform = "donation"

    def initialize(self) -> None:
        self._seen: Dict[str, float] = {}   # webhook id -> when, for de-duplication
        # two webhooks at once must not both read the goal before either adds to it
        self._goal_lock = threading.Lock()

    @property
    def skill_config(self) -> dict:
        return self.config.skills.get("donations", {})

    def secret(self) -> str:
        import os
        return os.getenv("DONATION_SECRET", "") or self.skill_config.get("secret", "")

    def _amount(self, key: str) -> float:
        try:
            return max(0.0, float(self.skill_config.get(key) or 0))
        except (TypeError, ValueError):
            return 0.0

    # --- the goal -----------------------------------------------------------

    @property
    def _goal(self) -> Optional[Dict]:
        """What the money is for, how much it takes and how far it has come."""
        target = self._amount("goal_amount")
        if not target:
            return None
        label = str(self.skill_config.get("goal") or "").strip() or "the goal"
        currency = str(self.skill_config.get("goal_currency") or "EUR").strip().upper()
        return {"label": label, "target": target, "currency": currency,
                "raised": self._raised(label, currency)}

    def _raised(self, label: str, currency: str) -> float:
        """What came in for this goal. Another name or currency is another goal, from zero."""
        memory = getattr(self.context, "memory", None)
        if memory is None:
            return 0.0
        try:
            kept = json.loads(memory.db.get_setting(GOAL_KEY, "{}"))
            if (kept.get("label"), kept.get("currency")) == (label, currency):
                return float(kept.get("raised") or 0)
        except Exception as e:
            logger.warning(f"Could not read how far the goal has come: {e}")
        return 0.0

    def _towards_goal(self, amount: float, currency: str) -> str:
        """Counts a donation towards the goal; what to tell her when it gets there."""
        memory = getattr(self.context, "memory", None)
        with self._goal_lock:
            goal = self._goal
            if memory is None or goal is None or currency.strip().upper() != goal["currency"]:
                return ""
            raised = goal["raised"] + amount
            try:
                memory.db.put_setting(GOAL_KEY, json.dumps(
                    {"label": goal["label"], "currency": goal["currency"], "raised": raised}))
            except Exception as e:
                logger.error(f"Could not count a donation towards the goal: {e}")
                return ""
        if goal["raised"] < goal["target"] <= raised:
            return (f"That reaches the goal: {goal['target']:g} {goal['currency']} "
                    f"for {goal['label']}. Everybody did it: say so.")
        return ""

    def authorized(self, provided: Optional[str]) -> bool:
        """Anyone who can reach the endpoint could fake a donation; a shared
        secret is the minimum. With none configured the endpoint stays open,
        which is fine on loopback and nowhere else."""
        expected = self.secret()
        if not expected:
            return True
        return hmac.compare_digest((provided or "").encode(), str(expected).encode())

    # --- the event ----------------------------------------------------------

    def receive(self, *, name: str, amount: float, currency: str = "EUR",
                message: str = "", platform: str = "donation",
                donor_id: Optional[str] = None, event_id: Optional[str] = None,
                ) -> Optional[Perception]:
        """Records a donation and puts it on the bus. Returns None on a duplicate.

        Providers retry webhooks; without de-duplication a retry would be a second
        donation, a second thank-you and a wrong total.
        """
        name = (name or "someone").strip() or "someone"
        amount = max(0.0, float(amount or 0))
        if event_id and event_id in self._seen:
            logger.info(f"Donation {event_id} already handled; ignoring the retry.")
            return None
        if event_id:
            self._seen[event_id] = time.time()
            self._prune_seen()

        author = Author(
            platform=platform,
            native_id=str(donor_id or name.lower()),
            display_name=name,
            extra={"amount": amount, "currency": currency, "message": message},
        )
        reached = self._towards_goal(amount, currency)
        # a small one is still written down and still in front of her, she just
        # does not have to drop everything for it: the gate reads this amount
        small = amount < self._amount("react_from") and not reached
        if small:
            author.extra.pop("amount")
        self._remember(author, amount, currency, message)

        rendered = f"[{name}] donated {amount:g} {currency}"
        if message:
            rendered += f' and said: "{message}"'
        big = self._amount("big_from")
        if big and amount >= big:
            rendered += "\nThat is a lot of money from one person: do not rush past it."
        if reached:
            rendered += f"\n{reached}"
        perception = Perception(
            kind=PerceptionKind.CHAT,
            surface=self.name,
            content=rendered,
            salience=0.5 if small else 1.0,
            meta={"amount": amount, "currency": currency, "tallied": True,
                  "conversation_key": "stage"},
            author=author,
        )
        self.bus.put(perception)
        logger.info(f"Donation: {name} gave {amount:g} {currency}.")
        return perception

    def _remember(self, author: Author, amount: float, currency: str, message: str) -> None:
        """Tally, promote, and drop a hot fact she can mention for a while."""
        memory = getattr(self.context, "memory", None)
        if memory is None:
            return
        try:
            session = getattr(getattr(self.context, "history_manager", None), "session_id", None)
            entry = memory.roster.record(
                identity=author.identity, display_name=author.display_name,
                platform=author.platform, session_id=session, donation=amount,
            )
            card = memory.people.get_by_identity(author.identity)
            if card is None:
                # money is the strongest promotion trigger there is: no waiting
                # for the dreamer, she knows who they are on the next line
                card = memory.people.create_from_entry(entry, reason="donated")
                memory.roster.set_promoted(entry.identity, card.person_id)
            memory.people.add_fact(
                card.person_id, f"donated {amount:g} {currency}", source="donation",
            )
            if message:
                memory.people.add_fact(card.person_id, f'said: "{message}"', source="donation")
            memory.hot.add(
                f"{author.display_name} just donated {amount:g} {currency}",
                HOT_FACT_TTL, source="live",
            )
        except Exception as e:
            logger.error(f"Could not record the donation: {e}")

    def _prune_seen(self, keep_seconds: float = 86400.0) -> None:
        cutoff = time.time() - keep_seconds
        self._seen = {k: v for k, v in self._seen.items() if v >= cutoff}

    # --- prompt context -----------------------------------------------------

    async def start(self) -> None:
        await super().start()

    @property
    def context_section(self) -> Optional[str]:
        if not self.active:
            return None
        if getattr(self.expression, "voice_route", "local") is None:
            return (
                "## DONATIONS\n"
                "People can give you money. Nobody can hear you thank them: if the one who "
                "gave it is somewhere you can write, thank them there by name; otherwise "
                "let it be."
            )
        if self._amount("react_from"):
            return (
                "## DONATIONS\n"
                "People can give you money, and it genuinely delights you. Thank whoever "
                "gives it, by name; for a small one a word in passing is plenty."
            )
        return (
            "## DONATIONS\n"
            "People can give you money. When it happens you always react — money is "
            "one of the very few things that genuinely delights you. Say their name."
        )

    def tools(self) -> List[Tool]:
        if not self.active:
            return []
        return [Tool(
            "recall_donors",
            "Check who has given you money, and how much. Use it when you want to "
            "single someone out — or shame everyone who hasn't.",
            {"type": "object", "properties": {
                "limit": {"type": "integer", "description": "how many, default 5"}},
             "required": []},
            self._tool_recall_donors,
        )]

    def _tool_recall_donors(self, limit: int = 5) -> str:
        memory = getattr(self.context, "memory", None)
        if memory is None:
            return "You can't remember anything right now."
        donors = [e for e in memory.roster.all() if e.donation_total > 0]
        if not donors:
            return "Nobody has ever given you a cent. Outrageous."
        donors.sort(key=lambda e: e.donation_total, reverse=True)
        lines = [f"- {e.display_name}: {e.donation_total:g}" for e in donors[:max(1, limit)]]
        return "Who has paid you:\n" + "\n".join(lines)

    def live_state(self) -> Optional[str]:
        goal = self._goal if self.active else None
        if goal is None:
            return None
        state = f"{goal['raised']:g} of {goal['target']:g} {goal['currency']}"
        if goal["raised"] >= goal["target"]:
            state += ", reached"
        return (f"[DONATION GOAL]\n{goal['label']}: {state}. "
                "Bring it up when it fits, never beg.")
