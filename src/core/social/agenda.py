"""Things Bea means to do later, and the pass that makes her do them.

Without this she can only act inside the turn she is already in: the moment a
conversation ends, the thought ends with it. "I'll ask you tomorrow how it
went" was a thing she could say and never a thing she could do.

An intention is deliberately thin — a note and a time. What to actually say is
decided when the moment comes, with the conversation in front of her, not
frozen into a canned line hours earlier.
"""

import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import List, Optional

from src.core.timeline import resolve_timezone
from src.utils.logger import get_logger

logger = get_logger("bea.social.agenda")

# a note is a reminder to herself, not a script
MAX_NOTE_CHARS = 300

# past this a reminder is not a plan any more, it is a haunting
EXPIRES_AFTER = 7 * 86400.0

# how many she is shown at once, so the prompt never fills with to-do list
MAX_RENDERED = 5

ONCE = ""
DAILY = "daily"
WEEKDAYS = "weekdays"
WEEKLY = "weekly"
REPEATS = (ONCE, DAILY, WEEKDAYS, WEEKLY)

# the room with no channel: her voice, the dashboard, the game
STAGE_KEY = "stage"


def next_time(due_ts: float, repeat: str, *, now: float, timezone: str = "") -> float:
    """When something that repeats comes round again: the first time after `now`.

    Counted in days on the wall clock rather than in seconds, so nine in the
    morning is still nine in the morning after the clocks change.
    """
    zone = resolve_timezone(timezone)
    step = timedelta(days=7 if repeat == WEEKLY else 1)
    at = datetime.fromtimestamp(due_ts, zone).replace(tzinfo=None)
    # straight to around now: something forgotten for a year is not walked day by day
    behind = (datetime.fromtimestamp(now, zone).replace(tzinfo=None) - at) // step
    at += step * max(0, behind)
    while True:
        at += step
        if repeat == WEEKDAYS and at.weekday() >= 5:
            continue
        due = at.replace(tzinfo=zone).timestamp()
        if due > now:
            return due


@dataclass(frozen=True)
class AgendaItem:
    id: int
    note: str
    due_ts: float
    created_at: float
    person_id: str = ""
    conversation_key: str = ""
    repeat: str = ONCE
    # what is open with somebody that she is writing first about, or 0
    matter_id: int = 0


class Agenda:
    """Her own intentions, kept in the same file as everything else she knows."""

    def __init__(self, db):
        self.db = db

    def add(self, note: str, *, due_ts: float, person_id: str = "",
            conversation_key: str = "", repeat: str = ONCE,
            matter_id: int = 0) -> Optional[int]:
        if repeat not in REPEATS:
            raise ValueError(f"unknown repeat '{repeat}'")
        note = (note or "").strip()[:MAX_NOTE_CHARS]
        if not note:
            return None
        with self.db.cursor() as cur:
            cur.execute(
                "INSERT INTO agenda (note, person_id, conversation_key, due_ts, "
                "created_at, done, repeat, matter_id) VALUES (?, ?, ?, ?, ?, 0, ?, ?)",
                (note, person_id, conversation_key, float(due_ts), time.time(), repeat,
                 matter_id),
            )
            return cur.lastrowid

    def _items(self, rows) -> List[AgendaItem]:
        return [
            AgendaItem(
                id=r["id"], note=r["note"], due_ts=r["due_ts"],
                created_at=r["created_at"], person_id=r["person_id"] or "",
                conversation_key=r["conversation_key"] or "", repeat=r["repeat"] or ONCE,
                matter_id=int(r["matter_id"]),
            )
            for r in rows
        ]

    def get(self, item_id: int) -> Optional[AgendaItem]:
        """One intention that is still open, or None."""
        found = self._items(self.db.query(
            "SELECT * FROM agenda WHERE id = ? AND done = 0 AND matter_id = 0", (item_id,)))
        return found[0] if found else None

    def move(self, item_id: int, due_ts: float) -> None:
        self.db.execute("UPDATE agenda SET due_ts = ? WHERE id = ?", (float(due_ts), item_id))

    def pending(self) -> List[AgendaItem]:
        """What she decided herself. A matter she is about to write about is not in it:
        this is shown in every room, and that is between her and one person."""
        return self._items(self.db.query(
            "SELECT * FROM agenda WHERE done = 0 AND matter_id = 0 ORDER BY due_ts ASC"
        ))

    def due(self, now: Optional[float] = None) -> List[AgendaItem]:
        now = time.time() if now is None else now
        return self._items(self.db.query(
            "SELECT * FROM agenda WHERE done = 0 AND due_ts <= ? "
            "AND (due_ts > ? OR repeat != '') ORDER BY due_ts ASC",
            (now, now - EXPIRES_AFTER),
        ))

    def expire(self, now: Optional[float] = None) -> None:
        """Lets go of what came due too long ago to still mean anything."""
        now = time.time() if now is None else now
        self.db.execute(
            "UPDATE agenda SET done = 1 WHERE done = 0 AND repeat = '' AND due_ts <= ?",
            (now - EXPIRES_AFTER,))

    def mark_done(self, item_id: int) -> None:
        self.db.execute("UPDATE agenda SET done = 1 WHERE id = ?", (item_id,))

    def finish(self, item: AgendaItem, *, now: Optional[float] = None,
               timezone: str = "") -> None:
        """This round of it is over: put down for good, or until the next time."""
        if item.repeat == ONCE:
            self.mark_done(item.id)
            return
        now = time.time() if now is None else now
        self.move(item.id, next_time(item.due_ts, item.repeat, now=now, timezone=timezone))

    # dropping and finishing look the same from the outside; the difference is
    # only who decided, and nothing downstream cares
    cancel = mark_done

    def render(self, now: Optional[float] = None) -> str:
        """`[YOU MEANT TO]` for a prompt. Everything still open, soonest first."""
        pending = self.pending()
        if not pending:
            return ""
        now = time.time() if now is None else now
        lines = [f"- #{i.id} {i.note}{_when(i.due_ts - now, i.repeat)}"
                 for i in pending[:MAX_RENDERED]]
        if len(pending) > MAX_RENDERED:
            lines.append(f"- and {len(pending) - MAX_RENDERED} more, later")
        return "[YOU MEANT TO]\n" + "\n".join(lines)


_EVERY = {DAILY: ", every day", WEEKDAYS: ", every weekday", WEEKLY: ", every week"}


def _when(seconds: float, repeat: str = ONCE) -> str:
    every = _EVERY.get(repeat, "")
    if seconds <= 0:
        return f" (now{every})"
    if seconds < 3600:
        return f" (in {int(seconds // 60)} min{every})"
    if seconds < 86400:
        return f" (in {int(seconds // 3600)}h{every})"
    return f" (in {int(seconds // 86400)}d{every})"


class AgendaRunner:
    """Turns what is due into something she picks up by herself."""

    def __init__(self, *, agenda: Agenda, bus, reach=None, config=None, nudge=None):
        self.agenda = agenda
        self.bus = bus
        self.reach = reach
        self.config = config
        self.nudge = nudge

    @property
    def _timezone(self) -> str:
        return str(getattr(self.config, "timezone", "") or "")

    def _key_for(self, item: AgendaItem) -> str:
        """Where to pick it up, or "" when that place is out of reach for now."""
        if item.conversation_key and item.conversation_key != STAGE_KEY:
            platform = item.conversation_key.partition(":")[0]
            if self.reach is None or self.reach.is_on(platform):
                return item.conversation_key
            # a stream chat she can only read hears her where she speaks
            return STAGE_KEY if self.reach.is_watching(platform) else ""
        if not item.person_id:
            # a note to herself, about nobody: it comes back to her where she is
            return STAGE_KEY
        if self.reach is None:
            return ""
        usable = [c for c in self.reach.channels(item.person_id) if c.reachable]
        return f"{usable[0].platform}:{usable[0].native_id}" if usable else ""

    def _still_stands(self, item: AgendaItem, now: float) -> bool:
        if self.nudge is None or not self.nudge.still_stands(item, now):
            return False
        platform = item.conversation_key.partition(":")[0]
        return item.conversation_key == STAGE_KEY or (
            self.reach is not None and self.reach.is_on(platform))

    async def run_once(self, now: Optional[float] = None) -> int:
        """Acts on everything due. Returns how many she picked up."""
        from src.core.perception.types import Perception, PerceptionKind

        now = time.time() if now is None else now
        self.agenda.expire(now)
        acted = 0
        for item in self.agenda.due(now):
            if item.matter_id and not self._still_stands(item, now):
                self.agenda.mark_done(item.id)
                continue
            key = item.conversation_key if item.matter_id else self._key_for(item)
            if not key:
                # they may be back in an hour: it stays open until it expires.
                # One that repeats skips this round instead of piling up
                logger.debug(f"Nowhere to pick this up yet: intention #{item.id}")
                if item.repeat != ONCE:
                    self.agenda.finish(item, now=now, timezone=self._timezone)
                continue
            try:
                self.bus.put(Perception(
                    kind=PerceptionKind.SYSTEM,
                    surface="agenda",
                    content=(_matter_frame(on_stage=key == STAGE_KEY) if item.matter_id
                             else _frame(item.note, on_stage=key == STAGE_KEY)),
                    meta={"conversation_key": key,
                          **({"with_person": item.person_id} if item.matter_id else {})}
                ))
            except Exception as e:
                logger.error(f"Acting on an intention failed (#{item.id}): {e}")
                continue
            self.agenda.finish(item, now=now, timezone=self._timezone)
            acted += 1
        return acted


def _frame(note: str, on_stage: bool = False) -> str:
    opening = f"[YOU MEANT TO DO THIS]\nEarlier you decided: {note}\n\n"
    if on_stage:
        return opening + (
            "Nobody has written to you: the time you set has come. Do it now, in whatever "
            "way it needs: an action, a word out loud, a message to somebody. If it has "
            "stopped making sense, `stay_silent` and let it go."
        )
    return opening + (
        "Nobody has written to you — you are the one picking this up. Say it the "
        "way it makes sense now, not the way you phrased it to yourself. If it has "
        "stopped making sense, `say_nothing` and let it go."
    )


def _matter_frame(on_stage: bool = False) -> str:
    """Says that there is something, and never what: this line is kept and shown around."""
    opening = ("[YOU ARE THE ONE WRITING FIRST]\nNobody has written to you. Something has been "
               "left between you and somebody for a while: it is under [STILL OPEN BETWEEN YOU]. ")
    how = ("Write to them in private with message_person, and say nothing about it out loud. "
           if on_stage else "")
    return opening + how + (
        "One light message, the way you would text somebody you know, not a reminder. "
        f"If nothing is listed there, or today is not the day, `{'stay_silent' if on_stage else 'say_nothing'}`: "
        "it does not come back until something new happens."
    )
