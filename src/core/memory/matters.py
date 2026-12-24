"""What is still open between her and the people she knows, and how it ended.

A short list, one matter per person at most: a promise, a debt, a question left
hanging. This is only where they are kept. Who may open or close one, and on
what proof, is decided in `src/core/social/matters.py`.
"""

import sqlite3
import time
from dataclasses import dataclass
from typing import List, Optional

from src.core.memory.db import Database
from src.utils.logger import get_logger

logger = get_logger("bea.memory.matters")

OPEN, SETTLED, LAPSED, DROPPED = "open", "settled", "lapsed", "dropped"

MAX_OPEN = 5

# with nothing new for this long she lets it go, and says nothing about it
LAPSE_AFTER = 14 * 86400.0

MAX_FIELD_CHARS = 240

# where the ending of a matter is filed among her long-term memories
OUTCOME_SCOPE = "matter"
PRIVATE_KEY = "private:"


def outcome_key(person_id: str, private: bool) -> str:
    return f"{PRIVATE_KEY}{person_id}" if private else person_id


@dataclass(frozen=True)
class Matter:
    id: int
    person_id: str
    name: str
    what: str
    why: str
    settles: str
    quote: str
    conversation_key: str
    # born, or gone on, where only the two of them could hear
    private: bool
    status: str
    opened_at: float
    # when the last thing that proves it was said
    updated_at: float
    # when she last wrote to them about it by herself, and last had it to herself
    asked_at: float = 0.0
    aired_at: float = 0.0
    closed_at: float = 0.0
    outcome: str = ""


_SELECT = ("SELECT m.*, p.primary_name AS name FROM matters m "
           "JOIN people p ON p.person_id = m.person_id ")


class Matters:
    """The table, and the two limits on it: how many are open, and one per person."""

    def __init__(self, db: Database):
        self.db = db

    # --- reading ------------------------------------------------------------

    def open(self, now: Optional[float] = None) -> List[Matter]:
        """The ones still open, the freshest first."""
        now = time.time() if now is None else now
        return [_matter(r) for r in self.db.query(
            _SELECT + "WHERE m.status = ? AND m.updated_at > ? "
            "ORDER BY m.updated_at DESC, m.id DESC", (OPEN, now - LAPSE_AFTER))]

    def get(self, matter_id: int, now: Optional[float] = None) -> Optional[Matter]:
        """One that is still open, or None."""
        return next((m for m in self.open(now) if m.id == matter_id), None)

    def of(self, person_id: str, now: Optional[float] = None) -> Optional[Matter]:
        return next((m for m in self.open(now) if m.person_id == person_id), None)

    def last_closed_at(self, person_id: str) -> float:
        return float(self.db.scalar(
            "SELECT MAX(closed_at) FROM matters WHERE person_id = ? AND status != ?",
            (person_id, OPEN)))

    # --- writing ------------------------------------------------------------

    def keep(self, person_id: str, *, what: str, why: str = "", settles: str = "",
             quote: str = "", conversation_key: str = "", private: bool = True,
             said_at: Optional[float] = None, now: Optional[float] = None) -> Optional[Matter]:
        """Opens one, or brings up to date the one already open with them.

        None when the list is full, when nobody has that card, and when what proves
        it is already older than she holds on to things.
        """
        now = time.time() if now is None else now
        said_at = now if said_at is None else said_at
        self.lapse(now)
        known = self.of(person_id, now)
        if known is not None:
            return self.move(known.id, what=what, why=why, settles=settles, quote=quote,
                             conversation_key=conversation_key, private=private,
                             said_at=said_at, now=now)
        if said_at <= now - LAPSE_AFTER or len(self.open(now)) >= MAX_OPEN or not self.db.query_one(
                "SELECT 1 FROM people WHERE person_id = ?", (person_id,)):
            return None
        new = self.db.execute(
            "INSERT INTO matters (person_id, what, why, settles, quote, conversation_key, "
            "private, opened_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (person_id, _clip(what), _clip(why), _clip(settles), _clip(quote),
             conversation_key, int(private), said_at, said_at))
        return self.get(new, now)

    def move(self, matter_id: int, *, what: str = "", why: str = "", settles: str = "",
             quote: str = "", conversation_key: str = "", private: bool = False,
             said_at: Optional[float] = None, now: Optional[float] = None) -> Optional[Matter]:
        """Something new about it. What is left empty stays as it was.

        One that touched a private room once is private for good.
        """
        now = time.time() if now is None else now
        known = self.get(matter_id, now)
        if known is None:
            return None
        # it goes on being about the room it can be talked of in
        moved_in = private and not known.private and conversation_key
        self.db.execute(
            "UPDATE matters SET what = ?, why = ?, settles = ?, quote = ?, "
            "conversation_key = ?, private = ?, updated_at = ? WHERE id = ?",
            (_clip(what) or known.what, _clip(why) or known.why,
             _clip(settles) or known.settles, _clip(quote) or known.quote,
             conversation_key if moved_in else known.conversation_key,
             int(private or known.private),
             max(known.updated_at, now if said_at is None else said_at), matter_id))
        return self.get(matter_id, now)

    def settle(self, matter_id: int, how: str, *, private: bool = False,
               said_at: Optional[float] = None) -> None:
        self.db.execute(
            "UPDATE matters SET status = ?, outcome = ?, private = MAX(private, ?), "
            "closed_at = ? WHERE id = ? AND status = ?",
            (SETTLED, _clip(how), int(private), time.time() if said_at is None else said_at,
             matter_id, OPEN))

    def drop(self, matter_id: int, now: Optional[float] = None) -> bool:
        """Taken off the list by hand. Whether there was one to take off."""
        with self.db.cursor() as cur:
            cur.execute("UPDATE matters SET status = ?, closed_at = ? WHERE id = ? AND status = ?",
                        (DROPPED, time.time() if now is None else now, matter_id, OPEN))
            return cur.rowcount > 0

    def lapse(self, now: Optional[float] = None) -> List[Matter]:
        """Lets go of what has had nothing new for too long. Returns which."""
        now = time.time() if now is None else now
        gone = [_matter(r) for r in self.db.query(
            _SELECT + "WHERE m.status = ? AND m.updated_at <= ?", (OPEN, now - LAPSE_AFTER))]
        for matter in gone:
            self.db.execute("UPDATE matters SET status = ?, closed_at = ? WHERE id = ?",
                            (LAPSED, now, matter.id))
        return gone

    def asked(self, matter_id: int, now: float) -> None:
        self.db.execute("UPDATE matters SET asked_at = ? WHERE id = ?", (now, matter_id))

    def aired(self, matter_id: int, now: float) -> None:
        self.db.execute("UPDATE matters SET aired_at = ? WHERE id = ?", (now, matter_id))


# --- when a card moves or goes ----------------------------------------------


def follow_card(cur, survivor: str, loser: str) -> None:
    """Two cards were one person: what was open and how it ended goes with them.

    Inside the merge's own transaction. One matter per person holds here too,
    so of two open ones the freshest stays.
    """
    cur.execute("SELECT id FROM matters WHERE status = ? AND person_id IN (?, ?) "
                "ORDER BY updated_at DESC, id DESC", (OPEN, survivor, loser))
    for row in cur.fetchall()[1:]:
        cur.execute("UPDATE matters SET status = ?, closed_at = ? WHERE id = ?",
                    (DROPPED, time.time(), row[0]))
    cur.execute("UPDATE matters SET person_id = ? WHERE person_id = ?", (survivor, loser))
    for private in (False, True):
        old, new = outcome_key(loser, private), outcome_key(survivor, private)
        cur.execute("SELECT id, embedding FROM memories WHERE scope = ? AND scope_key = ?",
                    (OUTCOME_SCOPE, old))
        for memory_id, embedding in cur.fetchall():
            cur.execute("UPDATE OR IGNORE memories SET scope_key = ? WHERE id = ?",
                        (new, memory_id))
            _reindex(cur, memory_id, new, embedding)


def _reindex(cur, memory_id: int, key: str, embedding) -> None:
    # the index cannot update a row, and may not be there at all
    try:
        cur.execute("DELETE FROM vec_memories WHERE rowid = ?", (memory_id,))
        if cur.rowcount and embedding is not None:
            cur.execute("INSERT INTO vec_memories (rowid, scope, scope_key, embedding) "
                        "VALUES (?, ?, ?, ?)", (memory_id, OUTCOME_SCOPE, key, embedding))
    except sqlite3.Error as e:
        logger.debug(f"No vector to move for memory {memory_id}: {e}")


def forget_with(memory, person_id: str) -> int:
    """Everything open with somebody, and every ending, gone. How many memories went."""
    memory.db.execute("DELETE FROM matters WHERE person_id = ?", (person_id,))
    if memory.rag is None:
        memory.db.execute("DELETE FROM memories WHERE scope = ? AND scope_key IN (?, ?)",
                          (OUTCOME_SCOPE, person_id, outcome_key(person_id, True)))
        return 0
    return sum(memory.rag.forget_scope(OUTCOME_SCOPE, outcome_key(person_id, private))
               for private in (False, True))


def _clip(text: str) -> str:
    return " ".join(str(text or "").split())[:MAX_FIELD_CHARS]


def _matter(r) -> Matter:
    return Matter(
        id=int(r["id"]), person_id=r["person_id"], name=r["name"] or "", what=r["what"],
        why=r["why"], settles=r["settles"], quote=r["quote"],
        conversation_key=r["conversation_key"], private=bool(r["private"]),
        status=r["status"], opened_at=float(r["opened_at"]), updated_at=float(r["updated_at"]),
        asked_at=float(r["asked_at"]), aired_at=float(r["aired_at"]),
        closed_at=float(r["closed_at"]), outcome=r["outcome"],
    )
