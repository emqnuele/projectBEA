"""What is going to happen, and how it went.

A plan used to be a line among the hot facts: it had no day anybody could count
from, it was pushed aside by what the morning noticed, and it ran out on its own.
So "see you sunday" was known on friday, a guess on saturday, and on monday nobody
asked how it had been.

Here it has a day, the people in it and an ending. Before it she looks forward to it,
on the day she knows it is today, and afterwards she wonders how it went until
somebody tells her. What they tell her becomes a memory like any other.

The model says what it understood; which event that is, and whether a day is a day,
is worked out here.
"""

import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Collection, Dict, Iterable, List, Optional, Sequence, Tuple

from src.core.memory.db import Database
from src.core.memory.facts import akin
from src.core.memory.weight import KEPT
from src.core.memory.words import telling
from src.core.timeline import DAY, HOUR, moment, resolve_timezone
from src.utils.logger import get_logger

logger = get_logger("bea.memory.events")

PLANNED = "planned"
DONE = "done"
CALLED_OFF = "called_off"
LAPSED = "lapsed"
STATUSES = (PLANNED, DONE, CALLED_OFF, LAPSED)

# the memories an ending becomes
EVENT_SCOPE = "event"

YEARLY = "yearly"

# something with an hour and no end is over by then
LASTS = 3 * HOUR
# how long she goes on wondering how it went, and how long once she has asked
WONDERS_FOR = 10 * DAY
WONDERS_AFTER_ASKING = 3 * DAY
# "one of these days" that never came
UNDATED_LASTS = 60 * DAY

# what is in front of her at once: today whole, the next while, a few with no day
SOON = 14 * DAY
SOON_SHOWN = 6
UNDATED_SHOWN = 3
WONDERED_SHOWN = 3

MAX_WHAT_CHARS = 200
MAX_OUTCOME_CHARS = 1000
MAX_PEOPLE = 12
# two wordings of one plan share at least this much of the shorter one
ALIKE = 0.5


@dataclass(frozen=True)
class Event:
    id: int
    what: str
    # epoch seconds, 0 when nobody said when. An `all_day` one starts at midnight
    starts_at: float
    # when it is surely over
    ends_at: float
    all_day: bool
    # how the day was said, for one that has none: "next month", "after the exam"
    when_text: str
    place: str
    status: str
    outcome: str
    repeat: str
    source: str
    conversation_key: str
    created_at: float
    updated_at: float
    asked_at: float
    # names as she knows them, and the cards of those who have one
    people: Tuple[str, ...] = ()
    person_ids: Tuple[str, ...] = ()


@dataclass(frozen=True)
class When:
    starts_at: float = 0.0
    ends_at: float = 0.0
    all_day: bool = False
    text: str = ""


def when(day: str, timezone: str = "", *, until: str = "", now: Optional[float] = None) -> When:
    """A day, or a day and an hour, as it was written. Anything else is kept as words."""
    zone = resolve_timezone(timezone)
    here = datetime.fromtimestamp(time.time() if now is None else now, zone)
    day = " ".join(str(day or "").split())
    start, all_day = _read(day, here)
    if start is None:
        return When(text=day[:80])
    end, whole = _read(" ".join(str(until or "").split()), here)
    if end is None or end < start:
        over = _next_midnight(start) if all_day else start.timestamp() + LASTS
    else:
        over = _next_midnight(end) if whole else end.timestamp()
    return When(start.timestamp(), over, all_day)


def _read(text: str, here: datetime) -> Tuple[Optional[datetime], bool]:
    if not text:
        return None, False
    timed = moment(text.replace("T", " "), here)
    if timed is not None:
        return timed, False
    try:
        day = datetime.strptime(text[:10], "%Y-%m-%d")
    except ValueError:
        return None, False
    return day.replace(tzinfo=here.tzinfo), True


def _next_midnight(at: datetime) -> float:
    return (at.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).timestamp()


class Events:
    """The table, and what of it belongs in front of her now."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # --- reading -------------------------------------------------------------

    def get(self, event_id: int) -> Optional[Event]:
        found = self._read("WHERE id = ?", (event_id,))
        return found[0] if found else None

    def all(self, limit: int = 500) -> List[Event]:
        return self._read("ORDER BY starts_at = 0, starts_at, id LIMIT ?", (limit,))

    def open(self) -> List[Event]:
        """Everything not over with yet: dated first, soonest first."""
        return self._read("WHERE status = ? ORDER BY starts_at = 0, starts_at, id", (PLANNED,))

    def ahead(self, now: Optional[float] = None, *, within: float = 0.0) -> List[Event]:
        """What has not ended at this moment, the ones with no day last."""
        now = time.time() if now is None else now
        return [e for e in self.open() if not e.starts_at
                or (e.ends_at > now and (not within or e.starts_at < now + within))]

    def wondered(self, now: Optional[float] = None) -> List[Event]:
        """What is over and nobody has told her about, the last one first."""
        now = time.time() if now is None else now
        return [e for e in reversed(self.open()) if e.starts_at and e.ends_at <= now
                and now < e.ends_at + WONDERS_FOR
                and not (e.asked_at and now > e.asked_at + WONDERS_AFTER_ASKING)]

    def _read(self, clause: str, params: tuple) -> List[Event]:
        rows = self.db.query(f"SELECT * FROM events {clause}", params)
        if not rows:
            return []
        marks = ",".join("?" * len(rows))
        who: Dict[int, List[Tuple[str, str]]] = {}
        for r in self.db.query(
                "SELECT e.event_id, e.person_id, COALESCE(p.primary_name, '') AS card, e.name "
                "FROM event_people e LEFT JOIN people p ON p.person_id = e.person_id "
                f"AND e.person_id != '' WHERE e.event_id IN ({marks}) ORDER BY e.rowid",
                tuple(r["id"] for r in rows)):
            who.setdefault(r["event_id"], []).append((r["card"] or r["name"], r["person_id"]))
        return [_event(r, who.get(r["id"], [])) for r in rows]

    # --- writing -------------------------------------------------------------

    def note(self, what: str, at: When = When(), *, event_id: int = 0, place: str = "",
             people: Iterable[str] = (), repeat: str = "", source: str = "bea",
             conversation_key: str = "", now: Optional[float] = None) -> Tuple[Optional[Event], str]:
        """Writes one down, or brings up to date the one it already is.

        Returns it with "new", "changed" or "same". `event_id` when whoever says it
        knows which one they mean; otherwise the same plan on the same day is one
        event, however it was put this time.
        """
        now = time.time() if now is None else now
        what = _clip(what, MAX_WHAT_CHARS)
        cards = self._cards(people)
        known = self.get(event_id) if event_id else self.like(what, at, [n for n, _ in cards])
        if known is not None:
            return self._bring_up_to_date(known, what if event_id else "", at, place=place,
                                          cards=cards, repeat=repeat, now=now)
        if not what or event_id:
            return None, "same"
        with self.db.cursor() as cur:
            cur.execute(
                "INSERT INTO events (what, starts_at, ends_at, all_day, when_text, place, status, "
                "repeat, source, conversation_key, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (what, at.starts_at, at.ends_at, int(at.all_day), at.text, _clip(place, 120),
                 PLANNED, YEARLY if repeat == YEARLY else "", source, conversation_key, now, now))
            new_id = int(cur.lastrowid or 0)
            _add_people(cur, new_id, cards)
        return self.get(new_id), "new"

    def like(self, what: str, at: When, names: Sequence[str] = ()) -> Optional[Event]:
        """The event this already is: about the same thing, and no other day."""
        best, much = None, 0.0
        for event in self.open():
            dated = bool(at.starts_at and event.starts_at)
            # a day either way: "saturday night" is written down as either of two
            if dated and abs(at.starts_at - event.starts_at) > 1.5 * DAY:
                continue
            share = _alike(what, event.what, [*names, *event.people])
            # with no day to go by, the words have to say it all
            if share >= (ALIKE if dated else 0.75) and share > much:
                best, much = event, share
        return best

    def _bring_up_to_date(self, known: Event, what: str, at: When, *, place: str,
                          cards: Sequence[Tuple[str, str]], repeat: str,
                          now: float) -> Tuple[Optional[Event], str]:
        fields: Dict[str, Any] = {}
        if what and what != known.what:
            fields["what"] = what
        # the day alone says less than the day and the hour she already had
        vaguer = at.all_day and not known.all_day and known.starts_at \
            and at.starts_at <= known.starts_at < at.starts_at + DAY
        if at.starts_at and not vaguer and (at.starts_at, at.ends_at) != (known.starts_at,
                                                                          known.ends_at):
            fields.update(starts_at=at.starts_at, ends_at=at.ends_at, all_day=int(at.all_day),
                          when_text="", asked_at=0)
        elif at.text and not known.starts_at and at.text != known.when_text:
            fields["when_text"] = at.text
        if _clip(place, 120) and _clip(place, 120) != known.place:
            fields["place"] = _clip(place, 120)
        if repeat == YEARLY and known.repeat != YEARLY:
            fields["repeat"] = YEARLY
        with self.db.cursor() as cur:
            more = _add_people(cur, known.id, cards)
            if fields:
                _set(cur, known.id, now, **fields)
        return self.get(known.id), "changed" if fields or more else "same"

    def close(self, event_id: int, outcome: str = "", *, called_off: bool = False,
              timezone: str = "", now: Optional[float] = None) -> Optional[Event]:
        """It happened and this is how it went, or it is not happening. As it was closed."""
        now = time.time() if now is None else now
        known = self.get(event_id)
        if known is None:
            return None
        status = CALLED_OFF if called_off else DONE
        outcome = _clip(outcome, MAX_OUTCOME_CHARS)
        with self.db.cursor() as cur:
            _set(cur, event_id, now, status=status, outcome=outcome)
        closed = self.get(event_id)
        if known.repeat == YEARLY and known.status == PLANNED:
            self._next_year(known, timezone, now)
        return closed

    def lapse(self, timezone: str = "", now: Optional[float] = None) -> int:
        """Lets go of what nobody ever said another word about."""
        now = time.time() if now is None else now
        gone = [e for e in self.open()
                if (now >= e.ends_at + WONDERS_FOR if e.starts_at
                    else now >= e.updated_at + UNDATED_LASTS)]
        for event in gone:
            with self.db.cursor() as cur:
                cur.execute("UPDATE events SET status = ? WHERE id = ?", (LAPSED, event.id))
            if event.repeat == YEARLY:
                self._next_year(event, timezone, now)
        return len(gone)

    def _next_year(self, event: Event, timezone: str, now: float) -> None:
        """A birthday is over and comes round again: the next one is another row."""
        if not event.starts_at:
            return
        zone = resolve_timezone(timezone)
        at, length = datetime.fromtimestamp(event.starts_at, zone), event.ends_at - event.starts_at
        year = max(at.year + 1, datetime.fromtimestamp(now, zone).year)
        while True:
            try:
                start = at.replace(year=year).timestamp()
            except ValueError:  # the 29th of february
                start = at.replace(year=year, month=3, day=1).timestamp()
            if start > now:
                break
            year += 1
        with self.db.cursor() as cur:
            cur.execute(
                "INSERT INTO events (what, starts_at, ends_at, all_day, when_text, place, status, "
                "repeat, source, conversation_key, created_at, updated_at) SELECT what, ?, ?, "
                "all_day, '', place, ?, repeat, source, conversation_key, ?, ? "
                "FROM events WHERE id = ?",
                (start, start + length, PLANNED, now, now, event.id))
            cur.execute("INSERT OR IGNORE INTO event_people (event_id, name, person_id) "
                        "SELECT ?, name, person_id FROM event_people WHERE event_id = ?",
                        (cur.lastrowid, event.id))

    def asked(self, event_id: int, now: float) -> None:
        self.db.execute("UPDATE events SET asked_at = ? WHERE id = ?", (now, event_id))

    def delete(self, event_id: int) -> bool:
        with self.db.cursor() as cur:
            cur.execute("DELETE FROM event_people WHERE event_id = ?", (event_id,))
            cur.execute("DELETE FROM events WHERE id = ?", (event_id,))
            return cur.rowcount > 0

    def set_people(self, event_id: int, people: Iterable[str]) -> None:
        cards = self._cards(people)
        with self.db.cursor() as cur:
            cur.execute("DELETE FROM event_people WHERE event_id = ?", (event_id,))
            _add_people(cur, event_id, cards)

    def _cards(self, people: Iterable[str]) -> List[Tuple[str, str]]:
        """Each name with the card it is on, when exactly one card goes by it."""
        out: List[Tuple[str, str]] = []
        for name in people or ():
            name = _clip(name, 80)
            if not name or name.casefold() in {n.casefold() for n, _ in out}:
                continue
            found = {r["person_id"] for r in self.db.query(
                "SELECT person_id FROM people WHERE primary_name = ? COLLATE NOCASE UNION "
                "SELECT person_id FROM identities WHERE display_name = ? COLLATE NOCASE "
                "AND person_id IS NOT NULL", (name, name))}
            out.append((name, next(iter(found)) if len(found) == 1 else ""))
        return out[:MAX_PEOPLE]

    # --- in front of her ------------------------------------------------------

    def render(self, timezone: str = "", now: Optional[float] = None) -> str:
        now = time.time() if now is None else now
        parts = []
        ahead = self.ahead(now, within=SOON)
        today = [e for e in ahead if e.starts_at and _days_away(e, timezone, now) <= 0]
        soon = [e for e in ahead if e.starts_at and e not in today][:SOON_SHOWN]
        undated = [e for e in ahead if not e.starts_at]
        # the last ones mentioned are the ones still alive
        undated = sorted(undated, key=lambda e: e.updated_at)[-UNDATED_SHOWN:]
        if today or soon or undated:
            parts.append("[WHAT IS COMING UP]\n" + "\n".join(
                f"- #{e.id} {line(e, timezone, now)}" for e in [*today, *soon, *undated]))
        over = self.wondered(now)[:WONDERED_SHOWN]
        if over:
            parts.append(
                "[HOW DID IT GO? These are over and nobody has told you. Ask whoever was there, "
                "when it comes naturally, and close it with event_over once you know.]\n"
                + "\n".join(f"- #{e.id} {line(e, timezone, now)}"
                            + (" (you already asked)" if e.asked_at else "") for e in over))
        return "\n\n".join(parts)


def line(event: Event, timezone: str = "", now: Optional[float] = None) -> str:
    """One event as she would think of it: when, what, with whom, where."""
    now = time.time() if now is None else now
    out = f"{said_when(event, timezone, now)}: {event.what}"
    if event.people:
        out += f", with {', '.join(event.people)}"
    if event.place:
        out += f", at {event.place}"
    return out


def said_when(event: Event, timezone: str = "", now: Optional[float] = None) -> str:
    now = time.time() if now is None else now
    if not event.starts_at:
        return event.when_text or "no day yet"
    zone = resolve_timezone(timezone)
    at = datetime.fromtimestamp(event.starts_at, zone)
    day = f"{at.strftime('%A')} {at.day} {at.strftime('%B')}"
    if at.year != datetime.fromtimestamp(now, zone).year:
        day += f" {at.year}"
    away = _days_away(event, timezone, now)
    last = datetime.fromtimestamp(event.ends_at - 1, zone)
    # a night out that ends at two is one evening, not two days
    long = (event.ends_at - event.starts_at) > DAY + HOUR
    names = {0: "today", 1: "tomorrow", -1: "yesterday"}
    if long and event.starts_at <= now < event.ends_at:
        near = "going on now"
    elif away in names:
        near = names[away]
    else:
        near = f"in {away} days" if away > 0 else f"{-away} days ago"
    out = f"{near}, {day}"
    if not event.all_day:
        out += f" at {at.strftime('%H:%M')}"
    if long:
        out += f" to {last.day} {last.strftime('%B')}"
    return out


def _days_away(event: Event, timezone: str, now: float) -> int:
    zone = resolve_timezone(timezone)
    return (datetime.fromtimestamp(event.starts_at, zone).date()
            - datetime.fromtimestamp(now, zone).date()).days


# --- what a pass over a conversation says of one ---------------------------------


def keep_event(events: Events, rag, told: Dict[str, Any], *, source: str, timezone: str = "",
               said_at: Optional[float] = None, conversation_key: str = "",
               nobody: Collection[str] = ()) -> Optional[Tuple[Event, str]]:
    """What a pass said of one event, done: the event and what became of it, or None.

    The number is believed only when it is one of hers that is still open, and nothing
    is over before its day has come, whatever the pass made of it.
    """
    try:
        number = int(told.get("event") or 0)
    except (TypeError, ValueError):
        number = 0
    known = events.get(number) if number else None
    if known is not None and known.status != PLANNED:
        return None
    what = " ".join(str(told.get("what") or "").split())
    who = told.get("who")
    names = [str(n) for n in who if str(n or "").strip()] if isinstance(who, list) else []
    names = [n for n in names if n.strip().lower() not in nobody]
    at = when(str(told.get("day") or ""), timezone, until=str(told.get("until") or ""),
                  now=said_at)
    status = str(told.get("status") or "").strip().lower()
    outcome = str(told.get("how_it_went") or "").strip()
    closing = status == CALLED_OFF or (status == DONE and bool(outcome))
    if known is None and status == CALLED_OFF and events.like(what, at, names) is None:
        return None  # it was never on the list: there is nothing to take off it
    event, change = events.note(
        what, at, event_id=known.id if known else 0, place=str(told.get("where") or ""),
        people=names, repeat=YEARLY if told.get("every_year") is True else "",
        source=source, conversation_key=conversation_key)
    if event is None:
        return None
    if closing and (status == CALLED_OFF or event.starts_at <= time.time()):
        closed = events.close(event.id, outcome, called_off=status == CALLED_OFF,
                              timezone=timezone) or event
        remember_ending(rag, closed, timezone)
        return closed, closed.status
    return None if change == "same" else (event, change)


# --- an ending is a memory --------------------------------------------------------


def remember_ending(rag, event: Event, timezone: str = "") -> None:
    """Files how it went with everything else that comes back to her by itself."""
    if rag is None:
        return
    rag.forget_scope(EVENT_SCOPE, str(event.id))
    if not event.outcome or event.status not in (DONE, CALLED_OFF):
        return
    told = f"{event.what}{', with ' + ', '.join(event.people) if event.people else ''}"
    if event.status == CALLED_OFF:
        told += " (it did not happen)"
    rag.remember(scope=EVENT_SCOPE, scope_key=str(event.id), text=f"{told}: {event.outcome}",
                 who="", created_at=event.starts_at or event.updated_at, importance=KEPT)


# --- when a card moves or goes ----------------------------------------------------


def follow_people(cur, survivor: str, loser: str) -> None:
    """Two cards were one person: they were at those things together."""
    cur.execute("UPDATE event_people SET person_id = ? WHERE person_id = ?", (survivor, loser))


def leave_people(cur, person_id: str) -> None:
    """The card is gone and the name stays: it still happened with somebody."""
    cur.execute("UPDATE event_people SET person_id = '' WHERE person_id = ?", (person_id,))


# --- helpers ---------------------------------------------------------------------


def _alike(one: str, other: str, names: Sequence[str]) -> float:
    """How much of the shorter wording is in the longer one, names of people aside."""
    a, b = telling(one), telling(other)
    who = {w for n in names for w in telling(n)}
    a, b = [w for w in a if w not in who] or a, [w for w in b if w not in who] or b
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    return sum(any(akin(x, y) for y in b) for x in a) / len(a)


def _add_people(cur, event_id: int, cards: Sequence[Tuple[str, str]]) -> int:
    added = 0
    for name, person_id in cards:
        cur.execute("SELECT 1 FROM event_people WHERE event_id = ? AND (name = ? COLLATE NOCASE "
                    "OR (person_id != '' AND person_id = ?))", (event_id, name, person_id))
        if cur.fetchone() is None:
            cur.execute("INSERT INTO event_people (event_id, name, person_id) VALUES (?, ?, ?)",
                        (event_id, name, person_id))
            added += 1
    return added


def _set(cur, event_id: int, now: float, **fields) -> None:
    sets = ", ".join(f"{name} = ?" for name in fields)
    cur.execute(f"UPDATE events SET {sets}, updated_at = ? WHERE id = ?",
                (*fields.values(), now, event_id))


def _clip(text: Any, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def _event(r, who: Sequence[Tuple[str, str]]) -> Event:
    return Event(
        id=int(r["id"]), what=r["what"], starts_at=float(r["starts_at"]),
        ends_at=float(r["ends_at"]), all_day=bool(r["all_day"]), when_text=r["when_text"],
        place=r["place"], status=r["status"], outcome=r["outcome"], repeat=r["repeat"],
        source=r["source"], conversation_key=r["conversation_key"],
        created_at=float(r["created_at"]), updated_at=float(r["updated_at"]),
        asked_at=float(r["asked_at"]),
        people=tuple(n for n, _ in who), person_ids=tuple(p for _, p in who if p))
