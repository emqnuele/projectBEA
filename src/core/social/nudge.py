"""Writing first about something left open: one message a day, and never twice.

It only decides whose turn it is and where. The message goes out through the
agenda like anything else she meant to do, with nothing in it about the matter:
what it is comes to her from the block next to the card, and only where that
person alone can read her.
"""

import time
from datetime import datetime
from typing import Callable, List, Optional

from src.core.attention.rules import in_quiet_hours
from src.core.memory.matters import Matter
from src.core.persona import owner_identities
from src.core.social.agenda import STAGE_KEY, AgendaItem
from src.core.social.rooms import owner_card
from src.core.timeline import DAY, HOUR, resolve_timezone, timezone_of
from src.utils.logger import get_logger

logger = get_logger("bea.social.nudge")

LAST_KEY = "matters.last_nudge"

# how long a matter rests after the last thing said about it
SETTLES_FOR = DAY
# somebody who was just here had their chance to bring it up, and so did she
AROUND_LATELY = 3 * HOUR
# one that waited longer than this to go out was not meant for now any more
STALE_AFTER = HOUR

LAST_ASKED_KEY = "events.last_asked"
HALF_A_DAY = DAY / 2
# not on their way home, and not when it is old news
ASKS_AFTER = 2 * HOUR
ASKS_WITHIN = 3 * DAY

NOTE = "write first to somebody about what is still open between you"


class MatterNudge:
    """Picks at most one open matter a day, and puts it on the agenda for now."""

    def __init__(self, *, config, memory, reach, ready: Callable[[], bool] = lambda: True,
                 clock: Optional[Callable[[], float]] = None):
        self.config = config
        self.memory = memory
        self.reach = reach
        # whether what is open would be in front of her when she writes
        self.ready = ready
        self._clock = clock or time.time

    @property
    def _cfg(self) -> dict:
        return getattr(self.config, "rhythm", {}) or {}

    def _may_write(self, now: float) -> bool:
        return self.ready() and may_write(self.config, now)

    async def run_once(self) -> int:
        """Always 0: the conversation it opens is counted by the agenda."""
        now = self._clock()
        if not self._may_write(now) or now - self._last() < DAY:
            return 0
        waiting = [m for m in self.memory.matters.open(now) if self._is_time(m, now)]
        for matter in sorted(waiting, key=lambda m: m.updated_at):
            key = self._door(matter)
            if not key:
                continue
            # before it goes out: a crash in between costs a message, not a second one
            self.memory.matters.asked(matter.id, now)
            self.memory.db.put_setting(LAST_KEY, repr(now))
            self.memory.agenda.add(NOTE, due_ts=now, person_id=matter.person_id,
                                   conversation_key=key, matter_id=matter.id)
            logger.info(f"Matters: writing first about #{matter.id}.")
            break
        return 0

    def still_stands(self, item: AgendaItem, now: float) -> bool:
        """Whether one already on the agenda may still go out."""
        return (now - item.created_at < STALE_AFTER and self._may_write(now)
                and self.memory.matters.get(item.matter_id, now) is not None)

    def _last(self) -> float:
        try:
            return float(self.memory.db.get_setting(LAST_KEY) or 0)
        except ValueError:
            return 0.0

    def _is_time(self, matter: Matter, now: float) -> bool:
        if matter.asked_at >= matter.updated_at or now - matter.updated_at < SETTLES_FOR:
            return False
        seen = float(self.memory.db.scalar(
            "SELECT MAX(last_seen) FROM identities WHERE person_id = ?", (matter.person_id,)))
        return now - seen >= AROUND_LATELY

    # --- where --------------------------------------------------------------

    def _door(self, matter: Matter) -> str:
        """The conversation to write in, or "" when there is none to be had."""
        doors = private_chats(self.config, self.memory, self.reach, matter.person_id)
        if matter.conversation_key in doors:
            return matter.conversation_key
        # anywhere else is following them to another place
        if not self._cfg.get("cross_platform", True):
            return ""
        if doors:
            return doors[0]
        # nobody ever wrote to her alone: she has to open one herself, and until
        # she does the turn is on the stage, where only a public matter may show
        if not matter.private and any(
                c.reachable for c in self.reach.channels(matter.person_id)):
            return STAGE_KEY
        return ""


def may_write(config, now: float) -> bool:
    """Whether she writes first at all, and not in the middle of the night."""
    if not (getattr(config, "rhythm", {}) or {}).get("enabled", True):
        return False
    quiet = (getattr(config, "attention", {}) or {}).get("quiet_hours", [3, 9])
    hour = datetime.fromtimestamp(now, resolve_timezone(timezone_of(config))).hour
    return not in_quiet_hours(hour, int(quiet[0]), int(quiet[1]))


def private_chats(config, memory, reach, person_id: str) -> List[str]:
    """The chats only this person writes in, on what is on now, the latest first."""
    accounts = [c for c in reach.channels(person_id) if c.reachable]
    owner = owner_card(config, memory)
    if owner is not None and owner.person_id == person_id:
        # an account that only wears the owner's name is not a way to them
        mine = set(owner_identities(config))
        accounts = [c for c in accounts if c.identity in mine]
    found = []
    for account in accounts:
        if not reach.is_on(account.platform):
            continue
        row = memory.db.query_one(
            "SELECT conversation_key FROM messages WHERE author_identity = ? "
            "AND role = 'user' AND (conversation_key = ? "
            # a discord chat has a number of its own, and only its lines say what it is
            "  OR (platform = 'discord' AND substr(content, 1, "
            "      length('[' || display_name || '] (discord dm')) "
            "      = '[' || display_name || '] (discord dm')) "
            "ORDER BY id DESC LIMIT 1", (account.identity, account.identity))
        if row is not None:
            found.append(row["conversation_key"])
    return found


class EventNudge:
    """Asks somebody how it went, once, when they have been gone since.

    Whoever comes back by themselves is asked in the conversation they are having:
    what is over is in front of her there. This is for the ones who do not.
    """

    def __init__(self, *, config, memory, reach, clock: Optional[Callable[[], float]] = None):
        self.config = config
        self.memory = memory
        self.reach = reach
        self._clock = clock or time.time

    async def run_once(self) -> int:
        """Always 0: the conversation it opens is counted by the agenda."""
        now = self._clock()
        self.memory.events.lapse(timezone_of(self.config), now)
        if not may_write(self.config, now) or now - self._last() < HALF_A_DAY:
            return 0
        for event in self.memory.events.wondered(now):
            if event.asked_at or not ASKS_AFTER <= now - event.ends_at < ASKS_WITHIN:
                continue
            for person_id in event.person_ids:
                if self._heard_since(person_id, event.ends_at):
                    continue
                doors = private_chats(self.config, self.memory, self.reach, person_id)
                if not doors:
                    continue
                # before it goes out, like a matter: better one message less than one twice
                self.memory.events.asked(event.id, now)
                self.memory.db.put_setting(LAST_ASKED_KEY, repr(now))
                self.memory.agenda.add(f"ask them how it went: {event.what}", due_ts=now,
                                       person_id=person_id, conversation_key=doors[0])
                logger.info(f"Events: asking how #{event.id} went.")
                return 0
        return 0

    def _last(self) -> float:
        try:
            return float(self.memory.db.get_setting(LAST_ASKED_KEY) or 0)
        except ValueError:
            return 0.0

    def _heard_since(self, person_id: str, since: float) -> bool:
        seen = self.memory.db.scalar(
            "SELECT MAX(last_seen) FROM identities WHERE person_id = ?", (person_id,))
        return float(seen or 0) >= since
