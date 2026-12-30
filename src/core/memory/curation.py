"""What the owner can change in her memory, from the dashboard.

Everything she writes down on her own (cards, facts, notes, diary pages, her
self-lore, her intentions) can be read, corrected and taken back here. Kept
apart from the stores themselves: those are what the engine speaks, this is
the hand that edits what the engine wrote, and the two change for different
reasons.

Rows are addressed by their id, never by their text: two facts may read alike
and an edit must land on the one that was clicked.
"""

import time
from typing import Any, Dict, List, Optional

from src.core.affect.rules import warmth_phrase
from src.core.memory.events import (
    CALLED_OFF,
    DONE,
    EVENT_SCOPE,
    PLANNED,
    YEARLY,
    When,
    leave_people,
    remember_ending,
    said_when,
)
from src.core.memory.matters import forget_with
from src.core.memory.weight import ORDINARY, STARRED
from src.core.memory.words import fold
from src.core.social.agenda import REPEATS
from src.utils.logger import get_logger

logger = get_logger("bea.memory.curation")

# what an owner wrote by hand, so it can be told apart from what she worked out
OWNER = "owner"

SCOPES = ("diary", "conversation", "person", "note", "moment", "event", "matter")
# an ending belongs to what it is the ending of: only that files one
WRITABLE_SCOPES = SCOPES[:-3]

MAX_TEXT = 4000


class NotFound(LookupError):
    """The row the caller named is not there (any more)."""


def _changed(db, sql: str, params: tuple = ()) -> int:
    """Runs a write and says how many rows it touched (`Database.execute` gives
    the rowid instead, which an UPDATE or a DELETE does not have)."""
    with db.cursor() as cur:
        cur.execute(sql, params)
        return cur.rowcount


def _clean(text: Any, limit: int = MAX_TEXT) -> str:
    return str(text or "").strip()[:limit]


# --- people -------------------------------------------------------------------


def person_summary(card) -> Dict[str, Any]:
    return {
        "person_id": card.person_id,
        "name": card.primary_name,
        "names": card.display_names,
        "identities": card.identities,
        "facts": card.facts,
        "past": card.past,
        "attitude": card.bea_attitude,
        # the words, never the number: a value nobody can read is a value
        # nobody can tell is stuck
        "mood": warmth_phrase(card.warmth),
        "mood_why": card.warmth_why if warmth_phrase(card.warmth) else "",
        "reason": card.promoted_reason,
        "created_at": card.created_at,
        "last_updated": card.last_updated,
    }


def person_detail(memory, person_id: str) -> Dict[str, Any]:
    """Everything known about one person, in one answer: the card, every account
    it covers with its tally, the facts with their ids, the notes the dream wrote
    about them, and whatever she means to do with them."""
    card = memory.people.get(person_id)
    if card is None:
        raise NotFound(f"No card {person_id}")
    db = memory.db

    facts = [
        {"id": r["id"], "text": r["text"], "source": r["source"],
         "created_at": float(r["created_at"]), "ended_at": float(r["ended_at"]),
         "replaced_by": r["replaced_by"]}
        for r in db.query(
            "SELECT id, text, source, created_at, ended_at, replaced_by FROM facts "
            "WHERE person_id = ? ORDER BY created_at, id", (person_id,))
    ]
    accounts = [
        {
            "identity": r["identity"], "platform": r["platform"],
            "name": r["display_name"], "first_seen": float(r["first_seen"]),
            "last_seen": float(r["last_seen"]),
            "message_count": int(r["message_count"] or 0),
            "donation_total": float(r["donation_total"] or 0),
            "marked": bool(r["marked_by_bea"]),
        }
        for r in db.query(
            "SELECT i.identity, i.platform, i.display_name, i.first_seen, i.last_seen, "
            "       r.message_count, r.donation_total, r.marked_by_bea "
            "FROM identities i LEFT JOIN roster r ON r.identity = i.identity "
            "WHERE i.person_id = ? ORDER BY i.last_seen DESC", (person_id,))
    ]
    idents = [a["identity"] for a in accounts]
    notes: List[Dict[str, Any]] = []
    if idents:
        marks = ",".join("?" * len(idents))
        notes = [
            _memory_row(r) for r in db.query(
                "SELECT id, scope, scope_key, who_name, text, source, created_at, "
                "       importance, recalled, embedding IS NOT NULL AS embedded FROM memories "
                f"WHERE (scope = 'person' AND scope_key IN ({marks})) "
                f"   OR who_identity IN ({marks}) "
                "ORDER BY id DESC LIMIT 200", tuple(idents) * 2)
        ]
    seen = {n["id"] for n in notes}
    mentions = []
    for name in _searchable_names(card.display_names):
        for r in db.query(
            "SELECT id, scope, scope_key, who_name, text, source, created_at, "
            "       importance, recalled, embedding IS NOT NULL AS embedded FROM memories "
            "WHERE LOWER(text) LIKE ? OR LOWER(who_name) = ? ORDER BY id DESC LIMIT 80",
            (f"%{name}%", name)):
            if r["id"] not in seen:
                seen.add(r["id"])
                mentions.append(_memory_row(r))
    mentions.sort(key=lambda m: m["id"], reverse=True)
    said: List[Dict[str, Any]] = []
    if idents:
        marks = ",".join("?" * len(idents))
        said = [
            {"id": r["id"], "content": r["content"], "ts": float(r["ts"]),
             "platform": r["platform"], "surface": r["surface"], "name": r["display_name"],
             "conversation_key": r["conversation_key"]}
            for r in reversed(db.query(
                "SELECT id, content, ts, platform, surface, display_name, conversation_key "
                f"FROM messages WHERE author_identity IN ({marks}) AND role = 'user' "
                "ORDER BY id DESC LIMIT ?", (*idents, MESSAGES_SHOWN)))
        ]
    plans = [
        _agenda_row(r) for r in db.query(
            "SELECT * FROM agenda WHERE person_id = ? ORDER BY done, due_ts", (person_id,))
    ]
    return {**person_summary(card), "fact_rows": facts, "accounts": accounts,
            "notes": notes, "mentions": mentions[:120], "messages": said,
            "agenda": plans}


# how many of their own lines the person page shows, newest last
MESSAGES_SHOWN = 80


def _searchable_names(names: List[str]) -> List[str]:
    """Every name on the card worth looking for in prose: short ones match
    half the dictionary ("al" is in "also"), so they are left out."""
    out: List[str] = []
    for name in names:
        low = (name or "").strip().lower()
        if len(low) >= 3 and low not in out:
            out.append(low)
    return out


def _require_person(memory, person_id: str) -> None:
    if not memory.db.query_one("SELECT 1 FROM people WHERE person_id = ?", (person_id,)):
        raise NotFound(f"No card {person_id}")


def update_person(memory, person_id: str, *, name: Optional[str] = None,
                  attitude: Optional[str] = None, reason: Optional[str] = None,
                  warmth: Optional[float] = None) -> None:
    _require_person(memory, person_id)
    sets, params = [], []
    if name is not None:
        name = _clean(name, 120)
        if not name:
            raise ValueError("A card needs a name")
        sets.append("primary_name = ?")
        params.append(name)
    if attitude is not None:
        sets.append("attitude = ?")
        params.append(_clean(attitude, 500))
    if reason is not None:
        sets.append("promoted_reason = ?")
        params.append(_clean(reason, 300))
    if warmth is not None:
        # set, not nudged: what the owner says is how she stands with them now
        now = time.time()
        sets += ["warmth = ?", "warmth_at = ?", "warmth_why = ''"]
        params += [max(-1.0, min(1.0, float(warmth))), now]
    if not sets:
        return
    sets.append("updated_at = ?")
    params += [time.time(), person_id]
    _changed(memory.db, f"UPDATE people SET {', '.join(sets)} WHERE person_id = ?", tuple(params))


def add_person_fact(memory, person_id: str, text: str) -> None:
    _require_person(memory, person_id)
    text = _clean(text, 500)
    if not text:
        raise ValueError("A fact needs some text")
    memory.people.add_fact(person_id, text, source=OWNER)


def edit_person_fact(memory, person_id: str, fact_id: int, text: str) -> None:
    text = _clean(text, 500)
    if not text:
        raise ValueError("A fact needs some text")
    with memory.db.cursor() as cur:
        cur.execute("SELECT 1 FROM facts WHERE id = ? AND person_id = ?", (fact_id, person_id))
        if cur.fetchone() is None:
            raise NotFound(f"No fact {fact_id}")
        # the same text twice on one card is refused by the table: the edit
        # then simply folds into the fact that already says it
        cur.execute("SELECT id FROM facts WHERE person_id = ? AND text = ? AND id != ?",
                    (person_id, text, fact_id))
        if cur.fetchone() is not None:
            cur.execute("DELETE FROM facts WHERE id = ?", (fact_id,))
        else:
            cur.execute("UPDATE facts SET text = ?, source = ?, embedding = NULL WHERE id = ?",
                        (text, OWNER, fact_id))
        cur.execute("UPDATE people SET updated_at = ? WHERE person_id = ?",
                    (time.time(), person_id))


def end_person_fact(memory, person_id: str, fact_id: int, ended: bool) -> None:
    """Not true any more, or true after all. It stays on the card either way."""
    if not memory.people.end_fact(person_id, fact_id, ended):
        raise NotFound(f"No fact {fact_id}")


def delete_person_fact(memory, person_id: str, fact_id: int) -> None:
    if not _changed(memory.db, "DELETE FROM facts WHERE id = ? AND person_id = ?",
                             (fact_id, person_id)):
        raise NotFound(f"No fact {fact_id}")


def delete_person(memory, person_id: str) -> None:
    """The card goes; the accounts stay on the roster as strangers she has met.

    Their tallies are kept and they lose the "card" mark, so whoever earns one
    again gets a fresh card rather than a ghost of this one.
    """
    _require_person(memory, person_id)
    forget_with(memory, person_id)
    with memory.db.cursor() as cur:
        cur.execute(
            "UPDATE roster SET promoted = 0 WHERE identity IN "
            "(SELECT identity FROM identities WHERE person_id = ?)", (person_id,))
        cur.execute("UPDATE identities SET person_id = NULL WHERE person_id = ?", (person_id,))
        cur.execute("UPDATE agenda SET person_id = '' WHERE person_id = ?", (person_id,))
        leave_people(cur, person_id)
        cur.execute("DELETE FROM people WHERE person_id = ?", (person_id,))


def unlink_account(memory, person_id: str, identity: str) -> None:
    """One account was put on the wrong card: take it off, keep its tally.

    An alias (`named:`) is only a name the card answers to, with no account
    and no tally behind it, so taking it off forgets it.
    """
    with memory.db.cursor() as cur:
        if identity.startswith("named:"):
            cur.execute("DELETE FROM identities WHERE identity = ? AND person_id = ?",
                        (identity, person_id))
            if not cur.rowcount:
                raise NotFound(f"{identity} is not on this card")
            return
        cur.execute("UPDATE identities SET person_id = NULL WHERE identity = ? AND person_id = ?",
                    (identity, person_id))
        if not cur.rowcount:
            raise NotFound(f"{identity} is not on this card")
        cur.execute("UPDATE roster SET promoted = 0 WHERE identity = ?", (identity,))


# --- roster -------------------------------------------------------------------


def set_noticed(memory, identity: str, noticed: bool) -> None:
    if not _changed(memory.db, "UPDATE roster SET marked_by_bea = ? WHERE identity = ?",
                             (1 if noticed else 0, identity)):
        raise NotFound(f"Nobody called {identity} on the roster")


def forget_account(memory, identity: str) -> int:
    """Someone asked to be forgotten: their tally, and every memory attributed
    to them. Their messages in the conversation log stay, as a record of what
    happened, until the next consolidation has nothing more to do with them."""
    row = memory.db.query_one("SELECT person_id FROM identities WHERE identity = ?", (identity,))
    if row is None:
        raise NotFound(f"Nobody called {identity}")
    forgotten = forget_with(memory, row["person_id"]) if row["person_id"] else 0
    if memory.rag is not None:
        forgotten += memory.rag.forget_person(identity)
        forgotten += memory.rag.forget_scope("person", identity)
    _changed(memory.db, "DELETE FROM identities WHERE identity = ?", (identity,))
    return forgotten


# --- long-term memories ---------------------------------------------------------


def _memory_row(r) -> Dict[str, Any]:
    return {
        "id": int(r["id"]), "scope": r["scope"] or "", "scope_key": r["scope_key"] or "",
        "who": r["who_name"] or "", "text": r["text"], "source": r["source"],
        "created_at": float(r["created_at"] or 0), "embedded": bool(r["embedded"]),
        "importance": float(r["importance"]), "recalled": int(r["recalled"]),
    }


def list_memories(memory, *, scope: Optional[str] = None, q: str = "", source: str = "",
                  limit: int = 50, offset: int = 0) -> Dict[str, Any]:
    """A page of what is written down, newest first, filtered by plain text.

    Recall is "what is close in meaning"; this is the notebook itself, every
    line of it, so a wrong one can be found and taken out.
    """
    where, params = ["1=1"], []
    if scope:
        if scope not in SCOPES:
            raise ValueError(f"Unknown scope '{scope}'")
        where.append("scope = ?")
        params.append(scope)
    if source in ("person", "bea"):
        where.append("source = ?")
        params.append(source)
    needle = fold(q).strip()
    if needle:
        where.append("(bea_fold(text) LIKE ? OR bea_fold(who_name) LIKE ?)")
        params += [f"%{needle}%"] * 2
    clause = " AND ".join(where)
    total = int(memory.db.scalar(f"SELECT COUNT(*) FROM memories WHERE {clause}", tuple(params)))
    limit = max(1, min(int(limit), 200))
    rows = memory.db.query(
        "SELECT id, scope, scope_key, who_name, text, source, created_at, "
        "       importance, recalled, embedding IS NOT NULL AS embedded "
        f"FROM memories WHERE {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
        (*params, limit, max(0, int(offset))))
    by_scope = {r["scope"]: int(r["n"]) for r in memory.db.query(
        "SELECT scope, COUNT(*) AS n FROM memories GROUP BY scope")}
    return {"total": total, "items": [_memory_row(r) for r in rows], "by_scope": by_scope}


def _memory_text(text: Any) -> str:
    from src.core.memory.rag import MIN_REMEMBER_LEN

    text = _clean(text)
    # checked here, before anything is forgotten: `remember` would quietly
    # refuse a line this short, and an edit would then lose the original
    if len(text) < MIN_REMEMBER_LEN:
        raise ValueError(f"A memory needs at least {MIN_REMEMBER_LEN} characters")
    return text


def delete_memory(memory, memory_id: int) -> None:
    if memory.rag is None:
        raise RuntimeError("Memories need the memory skill enabled")
    if not memory.rag.forget_ids([int(memory_id)]):
        raise NotFound(f"No memory {memory_id}")


def edit_memory(memory, memory_id: int, text: str) -> Optional[int]:
    """A corrected memory is a new memory: the old vector says the old thing.

    Written as a fresh row with the same scope, key and author (so it is
    embedded again), and the old one goes. Returns the new id.
    """
    if memory.rag is None:
        raise RuntimeError("Memories need the memory skill enabled")
    text = _memory_text(text)
    row = memory.db.query_one(
        "SELECT scope, scope_key, who_identity, who_name, source, tags, created_at, importance "
        "FROM memories WHERE id = ?", (int(memory_id),))
    if row is None:
        raise NotFound(f"No memory {memory_id}")
    memory.rag.forget_ids([int(memory_id)])
    return memory.rag.remember(
        scope=row["scope"], scope_key=row["scope_key"], text=text, who=row["who_name"],
        who_identity=row["who_identity"], source=row["source"], tags=row["tags"],
        created_at=float(row["created_at"]), importance=float(row["importance"]))


def star_memory(memory, memory_id: int, starred: bool) -> None:
    """The owner says this one matters, or that it is one like the others."""
    if not _changed(memory.db, "UPDATE memories SET importance = ? WHERE id = ?",
                    (STARRED if starred else ORDINARY, int(memory_id))):
        raise NotFound(f"No memory {memory_id}")


def add_memory(memory, *, scope: str, text: str, who: str = "",
               scope_key: str = "") -> Optional[int]:
    if memory.rag is None:
        raise RuntimeError("Memories need the memory skill enabled")
    if scope not in WRITABLE_SCOPES:
        raise ValueError(f"Unknown scope '{scope}'")
    text = _memory_text(text)
    return memory.rag.remember(scope=scope, scope_key=scope_key or OWNER, text=text,
                               who=_clean(who, 120), tags=OWNER)


# --- herself --------------------------------------------------------------------


def self_snapshot(memory) -> Dict[str, Any]:
    db = memory.db
    return {
        "facts": [
            {"id": r["id"], "text": r["text"], "created_at": float(r["created_at"])}
            for r in db.query("SELECT id, text, created_at FROM self_facts ORDER BY id")
        ],
        "profile": memory.selflore.profile(),
        "hot_facts": [
            {"id": r["id"], "text": r["text"], "source": r["source"],
             "created_at": float(r["created_at"]), "expires_at": float(r["expires_at"])}
            for r in db.query(
                "SELECT id, text, source, created_at, expires_at FROM hot_facts "
                "WHERE expires_at > ? ORDER BY created_at DESC", (time.time(),))
        ],
    }


def add_self_fact(memory, text: str) -> bool:
    text = _clean(text, 500)
    if not text:
        raise ValueError("A fact needs some text")
    return memory.selflore.append_fact(text, OWNER)


def edit_self_fact(memory, fact_id: int, text: str) -> None:
    text = _clean(text, 500)
    if not text:
        raise ValueError("A fact needs some text")
    with memory.db.cursor() as cur:
        cur.execute("SELECT id FROM self_facts WHERE text = ? AND id != ?", (text, fact_id))
        if cur.fetchone() is not None:
            cur.execute("DELETE FROM self_facts WHERE id = ?", (fact_id,))
            return
        cur.execute("UPDATE self_facts SET text = ?, source = ?, embedding = NULL WHERE id = ?",
                    (text, OWNER, fact_id))
        if not cur.rowcount:
            raise NotFound(f"No fact {fact_id}")


def delete_self_fact(memory, fact_id: int) -> None:
    if not _changed(memory.db, "DELETE FROM self_facts WHERE id = ?", (fact_id,)):
        raise NotFound(f"No fact {fact_id}")


def set_profile(memory, key: str, value: str) -> None:
    key, value = _clean(key, 60), _clean(value, 500)
    if not key:
        raise ValueError("A profile entry needs a name")
    if not value:
        _changed(memory.db, "DELETE FROM self_profile WHERE key = ?", (key,))
        return
    memory.selflore.update_profile({key: value})


def delete_profile(memory, key: str) -> None:
    if not _changed(memory.db, "DELETE FROM self_profile WHERE key = ?", (key,)):
        raise NotFound(f"No profile entry {key}")


def add_hot_fact(memory, text: str, hours: float) -> None:
    text = _clean(text, 300)
    if not text:
        raise ValueError("A fact needs some text")
    memory.hot.add(text, max(0.05, min(float(hours), 24 * 30)) * 3600, source=OWNER)


def delete_hot_fact(memory, fact_id: int) -> None:
    if not _changed(memory.db, "DELETE FROM hot_facts WHERE id = ?", (fact_id,)):
        raise NotFound(f"No fact {fact_id}")


# --- events ------------------------------------------------------------------------


def _event_row(event, timezone: str) -> Dict[str, Any]:
    return {
        "id": event.id, "what": event.what, "when": said_when(event, timezone),
        "starts_at": event.starts_at, "ends_at": event.ends_at, "all_day": event.all_day,
        "when_text": event.when_text, "place": event.place, "status": event.status,
        "outcome": event.outcome, "every_year": event.repeat == YEARLY,
        "people": list(event.people), "person_ids": list(event.person_ids),
        "source": event.source, "created_at": event.created_at,
    }


def list_events(memory, timezone: str = "", past_limit: int = 100) -> Dict[str, Any]:
    """What is ahead, what is over and nobody told her about, and what has been."""
    now = time.time()
    everything = memory.events.all(limit=2000)
    still = [e for e in everything if e.status == PLANNED]
    past = sorted((e for e in everything if e.status != PLANNED),
                  key=lambda e: e.starts_at or e.updated_at, reverse=True)
    return {
        "ahead": [_event_row(e, timezone) for e in still if not e.starts_at or e.ends_at > now],
        "over": [_event_row(e, timezone) for e in reversed(still)
                 if e.starts_at and e.ends_at <= now],
        "past": [_event_row(e, timezone) for e in past[:max(1, min(past_limit, 500))]],
    }


def save_event(memory, body: Dict[str, Any], event_id: int = 0, timezone: str = "") -> int:
    """Writes or corrects one. The owner's word is taken as it is: what they leave
    empty is emptied, and it is never folded into another that looks like it."""
    what = _clean(body.get("what"), 200)
    if not what:
        raise ValueError("An event needs a name")
    at = _when_of(body)
    events = memory.events
    known = events.get(event_id) if event_id else None
    if event_id and known is None:
        raise NotFound(f"No event {event_id}")
    status = body.get("status") or (known.status if known else PLANNED)
    if status not in (PLANNED, DONE, CALLED_OFF):
        status = PLANNED
    now = time.time()
    fields = {
        "what": what, "starts_at": at.starts_at, "ends_at": at.ends_at,
        "all_day": int(at.all_day), "when_text": at.text, "place": _clean(body.get("place"), 120),
        "status": status, "outcome": _clean(body.get("outcome"), 1000),
        "repeat": YEARLY if body.get("every_year") else "", "updated_at": now,
    }
    if known is not None and at.starts_at != known.starts_at:
        fields["asked_at"] = 0
    if known is None:
        fields |= {"source": OWNER, "created_at": now}
        event_id = int(memory.db.execute(
            f"INSERT INTO events ({', '.join(fields)}) VALUES ({', '.join('?' * len(fields))})",
            tuple(fields.values())) or 0)
    else:
        memory.db.execute(f"UPDATE events SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ?",
                          (*fields.values(), event_id))
    events.set_people(event_id, [str(n) for n in body.get("people") or []])
    if status != PLANNED and known is not None and known.status == PLANNED:
        # closed the way she closes one, so what comes round every year does
        memory.db.execute("UPDATE events SET status = ? WHERE id = ?", (PLANNED, event_id))
        events.close(event_id, fields["outcome"], called_off=status == CALLED_OFF,
                     timezone=timezone)
    remember_ending(memory.rag, events.get(event_id), timezone)
    return event_id


def _when_of(body: Dict[str, Any]) -> When:
    start, end = float(body.get("starts_at") or 0), float(body.get("ends_at") or 0)
    if start <= 0:
        return When(text=_clean(body.get("when_text"), 80))
    all_day = bool(body.get("all_day"))
    if end <= start:
        end = start + (86400 if all_day else 3 * 3600)
    return When(start, end, all_day)


def delete_event(memory, event_id: int) -> None:
    if not memory.events.delete(event_id):
        raise NotFound(f"No event {event_id}")
    if memory.rag is not None:
        memory.rag.forget_scope(EVENT_SCOPE, str(event_id))


# --- intentions -------------------------------------------------------------------


def _agenda_row(r) -> Dict[str, Any]:
    return {
        "id": int(r["id"]), "note": r["note"], "person_id": r["person_id"] or "",
        "conversation_key": r["conversation_key"] or "", "due_ts": float(r["due_ts"]),
        "created_at": float(r["created_at"]), "done": bool(r["done"]),
        "repeat": r["repeat"] or "",
    }


def list_agenda(memory, *, done_limit: int = 30) -> Dict[str, Any]:
    db = memory.db
    names = {r["person_id"]: r["primary_name"]
             for r in db.query("SELECT person_id, primary_name FROM people")}

    def shaped(rows):
        out = []
        for r in rows:
            item = _agenda_row(r)
            item["person"] = names.get(item["person_id"], "")
            out.append(item)
        return out

    return {
        "pending": shaped(db.query("SELECT * FROM agenda WHERE done = 0 ORDER BY due_ts")),
        "done": shaped(db.query("SELECT * FROM agenda WHERE done = 1 ORDER BY id DESC LIMIT ?",
                                (max(1, min(done_limit, 200)),))),
    }


def list_matters(memory) -> List[Dict[str, Any]]:
    """What is still open between her and people, the one that moved last first."""
    found = sorted(memory.matters.open(), key=lambda m: m.updated_at, reverse=True)
    return [{
        "id": m.id, "person_id": m.person_id, "person": m.name, "what": m.what, "why": m.why,
        "settles": m.settles, "quote": m.quote, "conversation_key": m.conversation_key,
        "private": m.private, "opened_at": m.opened_at, "updated_at": m.updated_at,
    } for m in found]


def close_matter(memory, matter_id: int) -> None:
    """Closed by hand: she stops thinking about it, and nothing is remembered as its ending."""
    if not memory.matters.drop(matter_id):
        raise NotFound(f"No open matter {matter_id}")


def add_agenda(memory, note: str, due_ts: float, person_id: str = "",
               conversation_key: str = "", repeat: str = "") -> Optional[int]:
    if person_id:
        _require_person(memory, person_id)
    item = memory.agenda.add(note, due_ts=due_ts, person_id=person_id,
                             conversation_key=_clean(conversation_key, 200), repeat=repeat)
    if item is None:
        raise ValueError("An intention needs a note")
    return item


def update_agenda(memory, item_id: int, *, note: Optional[str] = None,
                  due_ts: Optional[float] = None, done: Optional[bool] = None,
                  repeat: Optional[str] = None) -> None:
    sets, params = [], []
    if repeat is not None:
        if repeat not in REPEATS:
            raise ValueError(f"Unknown repeat '{repeat}'")
        sets.append("repeat = ?")
        params.append(repeat)
    if note is not None:
        note = _clean(note, 300)
        if not note:
            raise ValueError("An intention needs a note")
        sets.append("note = ?")
        params.append(note)
    if due_ts is not None:
        sets.append("due_ts = ?")
        params.append(float(due_ts))
    if done is not None:
        sets.append("done = ?")
        params.append(1 if done else 0)
    if not sets:
        return
    if not _changed(memory.db, f"UPDATE agenda SET {', '.join(sets)} WHERE id = ?",
                             (*params, item_id)):
        raise NotFound(f"No intention {item_id}")


def delete_agenda(memory, item_id: int) -> None:
    if not _changed(memory.db, "DELETE FROM agenda WHERE id = ?", (item_id,)):
        raise NotFound(f"No intention {item_id}")
