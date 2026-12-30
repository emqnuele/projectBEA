"""What she already knew, for a pass that reads one day of hers.

A day read by itself is full of holes. "See you sunday, then" is a guess to whoever
has only that evening in front of them, and a plan to whoever remembers the week.
The diary was written that blind, so what had long been settled came out of it as a
"maybe", and recall gave her the "maybe" back as her own memory.

Everything here is dated, because "sunday" in a note means nothing without the day
it was written on. Nothing is held back: it is her own memory, and her own diary.
"""

import time
from typing import Any, Callable, Collection, Dict, Iterable, List, Optional

from src.core.memory.rag import MIN_REMEMBER_LEN
from src.core.memory.store import DASHBOARD_SURFACE, PersonCard
from src.core.memory.transcript import first_at, group_by_conversation, render_stream
from src.core.timeline import day_name
from src.utils.logger import get_logger

logger = get_logger("bea.memory.known")

# a line typed there may carry no account: only one person can have written it
OWNER_AT_DASHBOARD = "ui:owner"

PEOPLE_SHOWN = 6
FACTS_SHOWN = 30
AHEAD_SHOWN = 8
EVENTS_SHOWN = 20
PAGES_BEFORE = 3
ROOMS_SHOWN = 4
LINES_BEFORE = 8
RECALLED_SHOWN = 5

# the lines of a day that are looked up in her memory: the longest say the most
LINES_ASKED = 6
RECALLED_SCOPES = ("diary", "conversation", "note", "event", "moment")

MAX_CHARS = 700


def cards_in(rows: Iterable[Dict[str, Any]],
             card_of: Callable[[str], Optional[PersonCard]]) -> List[PersonCard]:
    """The cards of whoever spoke in these rows, first seen first, each one once."""
    cards: Dict[str, PersonCard] = {}
    accounts = (str(r.get("author_identity") or "")
                or (OWNER_AT_DASHBOARD if r.get("surface") == DASHBOARD_SURFACE else "")
                for r in rows if r.get("role") == "user")
    for identity in dict.fromkeys(a for a in accounts if a):
        card = card_of(identity)
        if card is not None:
            cards.setdefault(card.person_id, card)
    return list(cards.values())


def about_people(db, cards: Collection[PersonCard], timezone: str = "",
                 numbered: bool = False) -> str:
    """What is on their cards, with the day each thing was written down.

    `numbered` for a pass that may say one of them is not true any more.
    """
    def number(row) -> str:
        return f"#{row['id']} " if numbered else ""

    out = []
    for card in list(cards)[:PEOPLE_SHOWN]:
        rows = db.query("SELECT id, text, created_at FROM facts WHERE person_id = ? "
                        "AND ended_at = 0 ORDER BY created_at DESC, id DESC LIMIT ?",
                        (card.person_id, FACTS_SHOWN))
        out += [f"- {number(r)}{card.primary_name}: {_clip(r['text'])} "
                f"(noted {day_name(r['created_at'], timezone)})" for r in reversed(rows)]
        if card.bea_attitude:
            out.append(f"- {card.primary_name}, how you feel about them: {card.bea_attitude}")
    return "\n".join(out)


def planned(events, timezone: str = "", since: Optional[float] = None) -> str:
    """The events not over at that moment, numbered for whoever has something to say of them."""
    now = time.time() if since is None else since
    told = [e for e in events.ahead(now)][:EVENTS_SHOWN] + events.wondered(now)[:AHEAD_SHOWN]
    return "\n".join(f"- #{e.id} {_day_of(e, timezone)}: {_clip(e.what)}"
                     + (f", with {', '.join(e.people)}" if e.people else "")
                     + (f", at {e.place}" if e.place else "") for e in told)


def _day_of(event, timezone: str) -> str:
    if not event.starts_at:
        return event.when_text or "no day yet"
    return day_name(event.starts_at, timezone, clock=not event.all_day)


def ahead(hot, agenda=None, timezone: str = "") -> str:
    """The plans she has: what is coming up, and what she meant to do and when."""
    # what the morning works out by itself is about the morning, not a plan
    facts = [f for f in hot.active() if f.source != "morning_pass"]
    out = [f"- {_clip(f.text)} (noted {day_name(f.created_at, timezone)})"
           for f in facts[:AHEAD_SHOWN]]
    if agenda is not None:
        out += [f"- you meant to: {_clip(i.note)} ({day_name(i.due_ts, timezone, clock=True)})"
                for i in agenda.pending()[:AHEAD_SHOWN]]
    return "\n".join(out)


def before_the_day(memory, rows: List[Dict[str, Any]], *, session_id: str,
                   card_of: Callable[[str], Optional[PersonCard]], timezone: str = "") -> str:
    """Everything she had to go on when this day began, as labelled lists. "" for nothing."""
    start = first_at(rows)
    parts = [
        ("The people in this day", lambda: about_people(memory.db, cards_in(rows, card_of),
                                                        timezone)),
        ("What is planned", lambda: "\n".join(t for t in (
            planned(memory.events, timezone, start),
            ahead(memory.hot, memory.agenda, timezone)) if t)),
        ("Still open with somebody", lambda: _open_matters(memory, timezone)),
        ("Your last pages", lambda: _last_pages(memory.db, session_id, start, timezone)),
        ("How these same conversations were going before",
         lambda: _earlier(memory, rows, session_id, start, timezone)),
        ("Other things it reminds you of",
         lambda: _reminded(memory.rag, rows, session_id, start, timezone)),
    ]
    out = []
    for title, read in parts:
        try:
            text = read()
        except Exception as e:
            # a page with less behind it is still a page
            logger.warning(f"Could not read back '{title}': {e}")
            continue
        if text:
            out.append(f"{title}:\n{text}")
    return "\n\n".join(out)


def _open_matters(memory, timezone: str) -> str:
    return "\n".join(
        f"- with {m.name}: {_clip(m.what)} (since {day_name(m.opened_at, timezone)})"
        for m in memory.matters.open())


def _last_pages(db, session_id: str, start: float, timezone: str) -> str:
    rows = db.query("SELECT text, created_at FROM memories WHERE scope = 'diary' "
                    "AND scope_key != ? AND created_at < ? ORDER BY created_at DESC LIMIT ?",
                    (session_id, start, PAGES_BEFORE))
    return "\n".join(f"- {day_name(r['created_at'], timezone)}: {_clip(r['text'])}"
                     for r in reversed(rows))


def _earlier(memory, rows: List[Dict[str, Any]], session_id: str, start: float,
             timezone: str) -> str:
    """How each conversation of the day had been left: its last recap, its last lines."""
    spoken = {key: sum(r.get("role") in ("user", "bea") for r in group)
              for key, group in group_by_conversation(rows).items()}
    keys = sorted((k for k, n in spoken.items() if n), key=lambda k: -spoken[k])[:ROOMS_SHOWN]
    out = []
    for key in keys:
        recap = memory.db.query_one(
            "SELECT text, created_at FROM memories WHERE scope = 'conversation' "
            "AND scope_key = ? AND created_at < ? ORDER BY created_at DESC LIMIT 1", (key, start))
        if recap:
            out.append(f"- {key}, {day_name(recap['created_at'], timezone)}: "
                       f"{_clip(recap['text'])}")
        lines = memory.conversations.last_before(key, start, not_in=session_id,
                                                 limit=LINES_BEFORE)
        if lines:
            out.append(render_stream([{**r, "content": _clip(r["content"], 300)} for r in lines],
                                     timezone))
    return "\n".join(out)


def _reminded(rag, rows: List[Dict[str, Any]], session_id: str, start: float,
              timezone: str) -> str:
    """What the day resembles among her older memories, asked with its fullest lines."""
    if rag is None:
        return ""
    said = {" ".join(str(r.get("content") or "").split()) for r in rows if r.get("role") == "user"}
    asked = sorted((s for s in said if len(s) >= MIN_REMEMBER_LEN),
                   key=lambda s: (-len(s), s))[:LINES_ASKED]
    found: Dict[int, Any] = {}
    for line in asked:
        qvec = rag.embed_query(line)
        if qvec is None:
            return ""
        for scope in RECALLED_SCOPES:
            theirs, hers = rag.recall_split(line, scope=scope, qvec=qvec, k=RECALLED_SHOWN)
            for r in theirs + hers:
                if r.created_at < start and r.scope_key != session_id:
                    if r.id not in found or found[r.id].score < r.score:
                        found[r.id] = r
    # already there by their own right
    shown = {r["id"] for r in rag.db.query(
        "SELECT id FROM memories WHERE scope = 'diary' AND scope_key != ? AND created_at < ? "
        "ORDER BY created_at DESC LIMIT ?", (session_id, start, PAGES_BEFORE))}
    best = sorted((r for r in found.values() if r.id not in shown),
                  key=lambda r: r.score, reverse=True)[:RECALLED_SHOWN]
    return "\n".join(f"- {day_name(r.created_at, timezone)}: {_clip(r.text)}" for r in best)


def _clip(text: str, limit: int = MAX_CHARS) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"
