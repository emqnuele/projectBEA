"""The facade over `bea.db`: people, roster, conversations, hot facts, self-lore.

Keeps the shapes the rest of the code already speaks (`RosterEntry`,
`PersonCard`), so the storage underneath stays swappable.
"""

import datetime
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Collection, Dict, List, Optional, Sequence, Tuple

from src.core.affect.rules import (
    PERSON_HALF_LIFE_SECONDS,
    WARMTH_SHOWN,
    clamp,
    faded,
    warmth_phrase,
)
from src.core.expression import tags
from src.core.memory.db import Database
from src.core.memory.dreams import DreamLog
from src.core.memory.events import Events
from src.core.memory.facts import FACTS_SHOWN, Fact, FactBook, same
from src.core.memory.matters import Matters
from src.core.memory.plan import StreamPlan
from src.core.memory.usage import UsageStore
from src.core.memory.weight import ORDINARY
from src.core.memory.words import fold, stem
from src.core.mind.routing import DASHBOARD
from src.core.social.agenda import Agenda
from src.core.timeline import day_name
from src.utils.logger import get_logger

logger = get_logger("bea.memory.store")

# how many distinct sessions before a regular earns a card
REGULAR_SESSION_THRESHOLD = 3

# other names a card shows in the prompt, after its own
MAX_ALIASES_SHOWN = 3


@dataclass
class RosterEntry:
    """A tally for one identity (platform:native_id).

    Not a memory: no generated content, just counts, so it is cheap to keep for
    every chatter.
    """

    identity: str
    display_name: str
    platform: str
    first_seen: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    message_count: int = 0
    donation_total: float = 0.0
    had_1on1: bool = False
    marked_by_bea: bool = False
    promoted: bool = False
    person_id: Optional[str] = None
    session_count: int = 0


@dataclass
class PersonCard:
    """Rich, deduplicated memory of a regular or otherwise memorable person."""

    person_id: str
    identities: List[str] = field(default_factory=list)
    display_names: List[str] = field(default_factory=list)
    # what is true of them now, oldest first, and what used to be
    facts: List[str] = field(default_factory=list)
    past: List[str] = field(default_factory=list)
    bea_attitude: str = ""
    promoted_reason: str = ""
    # how she stands with them right now, already decayed
    warmth: float = 0.0
    # the line of theirs that did it, and whether only the two of them heard it
    warmth_why: str = ""
    warmth_why_private: bool = False
    created_at: float = field(default_factory=time.time)
    last_updated: float = field(default_factory=time.time)

    @property
    def primary_name(self) -> str:
        return self.display_names[0] if self.display_names else self.person_id

    def render(self, alone: bool = False, facts: Optional[Sequence[Fact]] = None) -> str:
        """Their card in a prompt. `alone` when nobody but them can read what comes of it.

        `facts` are the ones that belong to the moment (`FactBook.for_card`); without
        them, the last few she learned.
        """
        line = self._opening(alone)
        shown = (self.facts[-FACTS_SHOWN:] if facts is None else
                 [f.text if f.current else f"{f.text} (not any more)" for f in facts])
        if shown:
            line += ": " + "; ".join(shown)
        more = len(self.facts) + len(self.past) - len(shown)
        if more > 0:
            line += f" ({more} more with recall_person)"
        return line

    def _opening(self, alone: bool) -> str:
        """Who they are and how she stands with them."""
        line = f"- **{self.primary_name}**"
        # the other names they go by, so a name she reads in chat lands on them
        others = self.display_names[1:MAX_ALIASES_SHOWN + 1]
        if others:
            line += " (also known as " + ", ".join(others) + ")"
        # the settled attitude and the recent one, in that order: what she
        # thinks of them, then how the last few days went
        lately = warmth_phrase(self.warmth)
        if lately and self.warmth_why and (alone or not self.warmth_why_private):
            lately += f', over "{self.warmth_why}"'
        feelings = [f for f in (self.bea_attitude, lately) if f]
        if feelings:
            line += " (you: " + "; ".join(feelings) + ")"
        return line

    def render_whole(self, facts: Sequence[Fact], timezone: str = "",
                     alone: bool = False) -> str:
        """Everything there is on somebody, for when she stops to think about them."""
        out = [self._opening(alone)]
        now = [f for f in facts if f.current]
        if now:
            out.append("What you know:\n" + "\n".join(f"- {f.text}" for f in now))
        past = [f for f in facts if not f.current]
        if past:
            out.append("What used to be true:\n" + "\n".join(
                f"- {f.text} (until {day_name(f.ended_at, timezone)})" for f in past))
        return "\n".join(out)


@dataclass
class HotFact:
    """A volatile 'right now' fact that decays. Kept few and always in context."""

    text: str
    created_at: float
    expires_at: float
    source: str

    @property
    def alive(self) -> bool:
        return time.time() < self.expires_at


# --- roster -----------------------------------------------------------------


def _upsert_identity(cur, identity: str, platform: str, display_name: str) -> None:
    """One sighting of an account, inside the caller's transaction."""
    now = time.time()
    native_id = identity.split(":", 1)[1] if ":" in identity else identity
    cur.execute(
        "INSERT INTO identities (identity, platform, native_id, display_name, "
        "first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(identity) DO UPDATE SET last_seen = excluded.last_seen, "
        # a blank new name must not wipe the one we have
        "display_name = CASE WHEN excluded.display_name != '' "
        "  THEN excluded.display_name ELSE identities.display_name END",
        (identity, platform, native_id, display_name or "", now, now),
    )


# the session count rides along as a subquery: counting it per row made every
# roster listing one extra query per identity
_ROSTER_SELECT = (
    "SELECT i.identity, i.display_name, i.platform, i.first_seen, i.last_seen, "
    "       i.person_id, r.message_count, r.donation_total, r.had_1on1, "
    "       r.marked_by_bea, r.promoted, "
    "       (SELECT COUNT(*) FROM roster_sessions s WHERE s.identity = i.identity) "
    "       AS session_count "
    "FROM identities i JOIN roster r ON r.identity = i.identity "
)


class RosterStore:
    """The tally for every identity Bea has ever seen."""

    def __init__(self, db: Database):
        self.db = db

    def get(self, identity: str) -> Optional[RosterEntry]:
        row = self.db.query_one(
            _ROSTER_SELECT + "WHERE i.identity = ?",
            (identity,),
        )
        return self._entry(row) if row else None

    def record(self, *, identity: str, display_name: str, platform: str,
               session_id: Optional[str] = None, is_1on1: bool = False,
               donation: float = 0.0) -> RosterEntry:
        """Registers one sighting. An INSERT, not a rewrite of the whole roster."""
        with self.db.cursor() as cur:
            _upsert_identity(cur, identity, platform, display_name)
            cur.execute(
                "INSERT INTO roster (identity, message_count, donation_total, had_1on1) "
                "VALUES (?, 1, ?, ?) "
                "ON CONFLICT(identity) DO UPDATE SET "
                "  message_count = roster.message_count + 1, "
                "  donation_total = roster.donation_total + excluded.donation_total, "
                "  had_1on1 = MAX(roster.had_1on1, excluded.had_1on1)",
                (identity, max(0.0, donation), 1 if is_1on1 else 0),
            )
            if session_id:
                cur.execute(
                    "INSERT OR IGNORE INTO roster_sessions (identity, session_id) VALUES (?, ?)",
                    (identity, session_id),
                )
        entry = self.get(identity)
        assert entry is not None  # just written
        return entry

    def mark(self, identity: str) -> Optional[RosterEntry]:
        """Bea explicitly noticed this person (an in-character decision)."""
        self.db.execute("UPDATE roster SET marked_by_bea = 1 WHERE identity = ?", (identity,))
        return self.get(identity)

    def set_promoted(self, identity: str, person_id: str) -> None:
        with self.db.cursor() as cur:
            cur.execute("UPDATE roster SET promoted = 1 WHERE identity = ?", (identity,))
            cur.execute("UPDATE identities SET person_id = ? WHERE identity = ?",
                        (person_id, identity))

    def link(self, *, identity: str, display_name: str, platform: str,
             person_id: str) -> None:
        """Tallies a sighting and attaches it to a card, in one transaction.

        What `link_person` needs: the speaker may never have been tallied, and
        two statements apart a crash would leave a tally with no card.
        """
        with self.db.cursor() as cur:
            _upsert_identity(cur, identity, platform, display_name)
            cur.execute(
                "INSERT INTO roster (identity, message_count, donation_total, had_1on1) "
                "VALUES (?, 1, 0, 0) "
                "ON CONFLICT(identity) DO UPDATE SET "
                "  message_count = roster.message_count + 1",
                (identity,),
            )
            cur.execute("UPDATE roster SET promoted = 1 WHERE identity = ?", (identity,))
            cur.execute("UPDATE identities SET person_id = ? WHERE identity = ?",
                        (person_id, identity))

    def find_by_name(self, name: str) -> Optional[RosterEntry]:
        """Best-effort name resolution; the most recently seen match wins."""
        low = name.strip().lower()
        if not low:
            return None
        row = self.db.query_one(
            "SELECT identity FROM identities WHERE LOWER(display_name) = ? "
            "ORDER BY last_seen DESC LIMIT 1", (low,),
        ) or self.db.query_one(
            "SELECT identity FROM identities WHERE LOWER(display_name) LIKE ? "
            "ORDER BY last_seen DESC LIMIT 1", (f"%{low}%",),
        )
        return self.get(row["identity"]) if row else None

    def count(self) -> int:
        return int(self.db.scalar(
            "SELECT COUNT(*) FROM identities i JOIN roster r ON r.identity = i.identity"))

    def all(self) -> List[RosterEntry]:
        rows = self.db.query(
            _ROSTER_SELECT + "ORDER BY i.last_seen DESC"
        )
        return [self._entry(r) for r in rows]

    @staticmethod
    def _entry(row) -> RosterEntry:
        return RosterEntry(
            identity=row["identity"],
            display_name=row["display_name"] or "",
            platform=row["platform"],
            first_seen=float(row["first_seen"]),
            last_seen=float(row["last_seen"]),
            message_count=int(row["message_count"]),
            donation_total=float(row["donation_total"]),
            had_1on1=bool(row["had_1on1"]),
            marked_by_bea=bool(row["marked_by_bea"]),
            promoted=bool(row["promoted"]),
            person_id=row["person_id"],
            session_count=int(row["session_count"]),
        )


# --- people -----------------------------------------------------------------


class PeopleStore:
    """The rich cards, and the identities that map onto them."""

    def __init__(self, db: Database):
        self.db = db

    def get(self, person_id: str) -> Optional[PersonCard]:
        row = self.db.query_one("SELECT * FROM people WHERE person_id = ?", (person_id,))
        return self.card_from_row(row) if row else None

    def get_by_identity(self, identity: str) -> Optional[PersonCard]:
        row = self.db.query_one(
            "SELECT p.* FROM people p JOIN identities i ON i.person_id = p.person_id "
            "WHERE i.identity = ?", (identity,),
        )
        return self.card_from_row(row) if row else None

    def find_by_name(self, name: str) -> Optional[PersonCard]:
        # oldest first: two cards sharing a name must not answer in whatever
        # order sqlite happens to return rows
        low = name.strip().lower()
        if not low:
            return None
        row = self.db.query_one(
            "SELECT * FROM people WHERE LOWER(primary_name) = ? "
            "ORDER BY created_at LIMIT 1", (low,)
        ) or self.db.query_one(
            "SELECT p.* FROM people p JOIN identities i ON i.person_id = p.person_id "
            "WHERE LOWER(i.display_name) = ? ORDER BY p.created_at LIMIT 1", (low,)
        ) or self.db.query_one(
            "SELECT * FROM people WHERE LOWER(primary_name) LIKE ? "
            "ORDER BY created_at LIMIT 1", (f"%{low}%",)
        )
        return self.card_from_row(row) if row else None

    def named_exactly(self, name: str) -> List[PersonCard]:
        """Every card with exactly this primary name, case-insensitive, oldest first.

        No substring fallback: this decides identity merges, where a near
        match is a different human.
        """
        low = name.strip().lower()
        if not low:
            return []
        return [self.card_from_row(r) for r in self.db.query(
            "SELECT * FROM people WHERE LOWER(primary_name) = ? ORDER BY created_at",
            (low,))]

    def known_as(self, name: str) -> List[PersonCard]:
        """Every card that answers to exactly this name, oldest first.

        Its primary name, or the name one of its accounts or aliases wears,
        case-insensitive. Exact like `named_exactly`, and for the same reason:
        it decides merges.
        """
        low = (name or "").strip().lower()
        if not low:
            return []
        return [self.card_from_row(r) for r in self.db.query(
            "SELECT DISTINCT p.* FROM people p "
            "LEFT JOIN identities i ON i.person_id = p.person_id "
            "WHERE LOWER(p.primary_name) = ? OR LOWER(i.display_name) = ? "
            "ORDER BY p.created_at", (low, low))]

    def names(self) -> List[Tuple[str, str]]:
        """(person_id, name) for every name anybody with a card goes by."""
        return [(r["person_id"], r["name"]) for r in self.db.query(
            "SELECT person_id, primary_name AS name FROM people WHERE primary_name != '' "
            "UNION SELECT person_id, display_name FROM identities "
            "WHERE person_id IS NOT NULL AND display_name != ''")]

    def add_alias(self, person_id: str, name: str) -> None:
        """Another name the person goes by, with no account behind it.

        Kept as a `named:` identity, the same shape a person known only by a
        name has always had, so every lookup by name already finds it.
        """
        name = (name or "").strip()
        if not name:
            return
        with self.db.cursor() as cur:
            _upsert_identity(cur, f"named:{name.lower()}", "named", name)
            cur.execute("UPDATE identities SET person_id = ? WHERE identity = ?",
                        (person_id, f"named:{name.lower()}"))

    def drop_identity(self, identity: str) -> None:
        """Forgets an account row (its tally goes with it). Only for `named:` ones."""
        self.db.execute("DELETE FROM identities WHERE identity = ?", (identity,))

    def rename(self, person_id: str, name: str) -> None:
        name = (name or "").strip()
        if name:
            self.db.execute(
                "UPDATE people SET primary_name = ?, updated_at = ? WHERE person_id = ?",
                (name, time.time(), person_id))

    def create_from_entry(self, entry: RosterEntry, reason: str = "",
                          seed_facts: Optional[List[str]] = None,
                          attitude: str = "") -> PersonCard:
        person_id = str(uuid.uuid4())
        now = time.time()
        with self.db.cursor() as cur:
            cur.execute(
                "INSERT INTO people (person_id, primary_name, attitude, promoted_reason, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (person_id, entry.display_name, attitude, reason, now, now),
            )
            cur.execute("UPDATE identities SET person_id = ? WHERE identity = ?",
                        (person_id, entry.identity))
            for fact in seed_facts or []:
                cur.execute(
                    "INSERT OR IGNORE INTO facts (person_id, text, source, created_at) "
                    "VALUES (?, ?, 'seed', ?)", (person_id, fact, now),
                )
        card = self.get(person_id)
        assert card is not None
        return card

    def add_fact(self, person_id: str, fact: str, source: str = "dreamer",
                 replaces: Collection[int] = ()) -> int:
        """Writes down something about somebody. The id of the fact, or 0 for none.

        `replaces` are the facts it makes no longer true: they become the past. One
        that was the past and is true again comes back as it was. Nothing is ever
        pushed off a card to make room: `FactBook` chooses what is shown.
        """
        fact = " ".join((fact or "").split())
        if not fact or not self.db.query_one(
            "SELECT 1 FROM people WHERE person_id = ?", (person_id,)
        ):
            return 0
        now = time.time()
        with self.db.cursor() as cur:
            cur.execute("SELECT id, text, ended_at FROM facts WHERE person_id = ?", (person_id,))
            known = next((r for r in cur.fetchall() if same(r["text"], fact)), None)
            if known is None:
                cur.execute("INSERT INTO facts (person_id, text, source, created_at) "
                            "VALUES (?, ?, ?, ?)", (person_id, fact, source, now))
                fact_id = int(cur.lastrowid or 0)
            else:
                fact_id = int(known["id"])
                if known["ended_at"]:
                    cur.execute("UPDATE facts SET ended_at = 0, replaced_by = 0, created_at = ? "
                                "WHERE id = ?", (now, fact_id))
            for old in replaces:
                cur.execute("UPDATE facts SET ended_at = ?, replaced_by = ? WHERE id = ? "
                            "AND person_id = ? AND id != ? AND ended_at = 0",
                            (now, fact_id, int(old), person_id, fact_id))
            cur.execute("UPDATE people SET updated_at = ? WHERE person_id = ?", (now, person_id))
        return fact_id

    def end_fact(self, person_id: str, fact_id: int, ended: bool = True) -> bool:
        """It is not true any more, or it is after all. Whether there was such a fact."""
        with self.db.cursor() as cur:
            cur.execute("UPDATE facts SET ended_at = ?, replaced_by = 0 "
                        "WHERE id = ? AND person_id = ?",
                        (time.time() if ended else 0, int(fact_id), person_id))
            return bool(cur.rowcount)

    def nudge_warmth(self, person_id: str, delta: float, *,
                     half_life: float = PERSON_HALF_LIFE_SECONDS,
                     now: Optional[float] = None, why: str = "", private: bool = False) -> float:
        """Moves how she stands with someone, on top of whatever is left of before.

        `why` is the line that did it. It lasts as long as the feeling shows: a
        newer one takes its place, and one on the other side of neutral ends it.
        """
        row = self.db.query_one("SELECT * FROM people WHERE person_id = ?", (person_id,))
        if row is None:
            return 0.0
        now = time.time() if now is None else now
        before = self._warmth(row, half_life, now)
        value = clamp(before + delta)
        if not why or delta * value <= 0:
            stays = before * value > 0 and abs(before) >= WARMTH_SHOWN
            why, private = (row["warmth_why"], bool(row["warmth_why_private"])) if stays else (
                "", False)
        self.db.execute(
            "UPDATE people SET warmth = ?, warmth_at = ?, warmth_why = ?, "
            "warmth_why_private = ?, updated_at = ? WHERE person_id = ?",
            (value, now, why, int(private), now, person_id),
        )
        return value

    def set_attitude(self, person_id: str, attitude: str) -> None:
        self.db.execute("UPDATE people SET attitude = ?, updated_at = ? WHERE person_id = ?",
                        (attitude, time.time(), person_id))

    def link_identity(self, person_id: str, identity: str) -> None:
        """Same person, another platform. Never automatic — always a decision."""
        self.db.execute("UPDATE identities SET person_id = ? WHERE identity = ?",
                        (person_id, identity))

    def count(self) -> int:
        return int(self.db.scalar("SELECT COUNT(*) FROM people"))

    def all(self) -> List[PersonCard]:
        rows = self.db.query("SELECT * FROM people ORDER BY updated_at DESC")
        # two queries for everybody, not two for each
        identities: Dict[str, list] = {}
        for r in self.db.query("SELECT person_id, identity, display_name FROM identities "
                               "WHERE person_id IS NOT NULL ORDER BY last_seen DESC"):
            identities.setdefault(r["person_id"], []).append(r)
        facts: Dict[str, list] = {}
        for r in self.db.query("SELECT person_id, text, ended_at FROM facts "
                               "ORDER BY created_at, id"):
            facts.setdefault(r["person_id"], []).append(r)
        return [self._card(r, identities.get(r["person_id"], []), facts.get(r["person_id"], []))
                for r in rows]

    def profile_due(self, person_id: str, total: int, *, first: int, every: int) -> bool:
        """Should this person's card be (re)built?

        The first one early (until it exists she has no idea who they are),
        refreshes far rarer.
        """
        row = self.db.query_one(
            "SELECT profiled_count FROM people WHERE person_id = ?", (person_id,)
        )
        if row is None:
            return False
        last = int(row["profiled_count"])
        return total >= first if last == 0 else total - last >= every

    def mark_profiled(self, person_id: str, total: int) -> None:
        self.db.execute(
            "UPDATE people SET profiled_count = ?, updated_at = ? WHERE person_id = ?",
            (total, time.time(), person_id),
        )

    def card_from_row(self, row) -> PersonCard:
        pid = row["person_id"]
        idents = self.db.query(
            "SELECT identity, display_name FROM identities WHERE person_id = ? "
            "ORDER BY last_seen DESC", (pid,),
        )
        facts = self.db.query(
            "SELECT text, ended_at FROM facts WHERE person_id = ? ORDER BY created_at, id", (pid,)
        )
        return self._card(row, idents, facts)

    def _card(self, row, idents, facts) -> PersonCard:
        names = [row["primary_name"]] if row["primary_name"] else []
        for r in idents:
            # case-insensitive: an alias and an account spelled "Mela" and
            # "mela" are one name, and the card should show it once
            if r["display_name"] and r["display_name"].lower() not in {n.lower() for n in names}:
                names.append(r["display_name"])
        return PersonCard(
            person_id=row["person_id"],
            identities=[r["identity"] for r in idents],
            display_names=names,
            facts=[f["text"] for f in facts if not f["ended_at"]],
            past=[f["text"] for f in facts if f["ended_at"]],
            bea_attitude=row["attitude"] or "",
            promoted_reason=row["promoted_reason"] or "",
            warmth=self._warmth(row),
            warmth_why=row["warmth_why"] or "",
            warmth_why_private=bool(row["warmth_why_private"]),
            created_at=float(row["created_at"]),
            last_updated=float(row["updated_at"]),
        )

    @staticmethod
    def _warmth(row, half_life: float = PERSON_HALF_LIFE_SECONDS,
                now: Optional[float] = None) -> float:
        """Decayed on read, so a grudge fades with no sweeper to forget to run."""
        try:
            value, since = float(row["warmth"]), float(row["warmth_at"])
        except (KeyError, IndexError, TypeError):
            return 0.0
        if not value or not since:
            return 0.0
        return faded(value, (now if now is not None else time.time()) - since, half_life)


# --- hot facts --------------------------------------------------------------


MORNING = "morning_pass"
MORNING_SHOWN = 4


class HotFacts:
    """'Right now' facts with a TTL. Self-pruning; no sweeper job needed."""

    def __init__(self, db: Database):
        self.db = db

    def add(self, text: str, ttl_seconds: float, source: str = "dreamer") -> None:
        text = (text or "").strip()
        if not text:
            return
        now = time.time()
        self.db.execute(
            "INSERT INTO hot_facts (text, source, created_at, expires_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(text, source) DO UPDATE SET created_at = excluded.created_at, "
            "expires_at = excluded.expires_at",
            (text, source, now, now + ttl_seconds),
        )

    def active(self) -> List[HotFact]:
        rows = self.db.query(
            "SELECT text, source, created_at, expires_at FROM hot_facts "
            "WHERE expires_at > ? ORDER BY created_at DESC", (time.time(),),
        )
        return [HotFact(r["text"], float(r["created_at"]), float(r["expires_at"]), r["source"])
                for r in rows]

    def clear_source(self, source: str) -> None:
        self.db.execute("DELETE FROM hot_facts WHERE source = ?", (source,))

    def render(self, max_items: int = 6) -> str:
        # what the morning works out by itself never takes the place of a plan
        active = self.active()
        facts = ([f for f in active if f.source != MORNING][:max_items]
                 + [f for f in active if f.source == MORNING][:MORNING_SHOWN])
        if not facts:
            return ""
        lines = "\n".join(f"- {f.text}" for f in facts)
        return f"[HOT FACTS]\n{lines}"


# --- self -------------------------------------------------------------------


class SelfLore:
    """What Bea has learned about HERSELF — separate from her soul, which never moves."""

    def __init__(self, db: Database):
        self.db = db

    def facts(self) -> List[str]:
        return [r["text"] for r in self.db.query("SELECT text FROM self_facts ORDER BY id")]

    def append_fact(self, fact: str, source: str = "dreamer") -> bool:
        fact = (fact or "").strip().lstrip("- ").strip()
        if not fact:
            return False
        before = self.db.scalar("SELECT COUNT(*) FROM self_facts")
        self.db.execute(
            "INSERT OR IGNORE INTO self_facts (text, source, created_at) VALUES (?, ?, ?)",
            (fact, source, time.time()),
        )
        return self.db.scalar("SELECT COUNT(*) FROM self_facts") > before

    def shown(self, max_facts: int = 15) -> List[str]:
        """The ones always in front of her: what the owner wrote, then the newest."""
        rows = self.db.query("SELECT id, text FROM self_facts "
                             "ORDER BY source = 'owner' DESC, id DESC LIMIT ?", (max_facts,))
        return [r["text"] for r in sorted(rows, key=lambda r: r["id"])]

    def render_for_prompt(self, max_facts: int = 15) -> str:
        """Capped view: a growing self-lore must never take over the context."""
        facts = self.shown(max_facts)
        return "\n".join(f"- {f}" for f in facts) if facts else ""

    def render(self) -> str:
        return self.render_for_prompt(max_facts=1000)

    def profile(self) -> Dict[str, Any]:
        return {r["key"]: r["value"] for r in self.db.query("SELECT key, value FROM self_profile")}

    def update_profile(self, data: Dict[str, Any]) -> None:
        for key, value in (data or {}).items():
            if value in (None, ""):
                continue
            self.db.execute(
                "INSERT INTO self_profile (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(key), str(value)),
            )


# --- conversations ----------------------------------------------------------


# how much of one sitting the consolidation reads at once. The pass has its
# own context window, and a night in a game writes a few hundred rows an hour.
STREAM_LIMIT = 2000

# the one surface whose incoming lines belong in the dashboard chat: the owner
# typing or speaking into it. Everything else reaching the stage is someone
# else in another room.
DASHBOARD_SURFACE = "chat:ui"

# the `kind` of a line only one player in the game could read
WHISPER = "whisper"

# the rooms that are not simply a conversation key
DASHBOARD_ROOM, GAME_ROOM = "dashboard", "minecraft"

# the room a line was said in, as sql. The live room is one key and holds several:
# what is in the game is told apart from it, and so is the owner's chat, which had no
# conversation of its own before it was given one
ROOM = (
    f"CASE WHEN conversation_key = '{DASHBOARD}' THEN '{DASHBOARD_ROOM}' "
    "WHEN conversation_key != 'stage' THEN conversation_key "
    f"WHEN surface = '{DASHBOARD_SURFACE}' OR (role = 'bea' AND surface = 'stage' "
    f"  AND addressee_identity LIKE 'ui:%') THEN '{DASHBOARD_ROOM}' "
    f"WHEN surface IN ('game:mc', 'chat:minecraft') THEN '{GAME_ROOM}' "
    "ELSE 'stage' END")

_LINE = ("id, session_id, role, kind, surface, display_name, author_identity, content, ts, "
         f"{ROOM} AS room")
_DAY = "session_id AS id, title, started_at, dreamed"


def in_room(room: str) -> str:
    """The condition for one room, with one placeholder for its name.

    A key of its own is looked up by the index; only the rooms inside the live
    one need every line of it looked at. A platform alone is every room on it.
    """
    if ":" not in room and room not in (DASHBOARD_ROOM, GAME_ROOM, "stage"):
        return "conversation_key LIKE ? || ':%'"
    whole = room not in (DASHBOARD_ROOM, GAME_ROOM, "stage")
    return "conversation_key = ?" if whole else f"{ROOM} = ?"


def _like(words: str) -> str:
    """Words as a LIKE that means them, whatever is in them, against a `bea_fold`ed line."""
    words = fold(words)
    for mark in ("\\", "%", "_"):
        words = words.replace(mark, "\\" + mark)
    return f"%{words}%"


def _rooms(db: Database, where: str, args: tuple) -> List[Dict[str, Any]]:
    """The rooms of a stretch of the stream, the one most was said in first."""
    out: Dict[str, Dict[str, Any]] = {}
    # by hand rather than with one more GROUP BY: who was there is a list
    for r in db.query(
            f"SELECT {ROOM} AS room, role, CASE WHEN role = 'user' THEN display_name ELSE '' END "
            "AS who, COUNT(*) AS n, MIN(id) AS first_id, MIN(ts) AS first_at, MAX(ts) AS last_at "
            f"FROM messages WHERE {where} GROUP BY 1, 2, 3 ORDER BY n DESC", args):
        room = out.setdefault(r["room"], {
            "room": r["room"], "messages": 0, "events": 0, "people": [],
            "first_id": r["first_id"], "first_at": r["first_at"], "last_at": r["last_at"]})
        room["events" if r["role"] == "world" else "messages"] += r["n"]
        if r["who"]:
            room["people"].append(r["who"])
        room["first_id"] = min(room["first_id"], r["first_id"])
        room["first_at"] = min(room["first_at"], r["first_at"])
        room["last_at"] = max(room["last_at"], r["last_at"])
    return sorted(out.values(), key=lambda r: (r["messages"], r["events"]), reverse=True)


def _chat_line(r: Any) -> Dict[str, Any]:
    """One line of the stream, as a page draws it."""
    try:
        stamp = datetime.datetime.fromtimestamp(
            float(r["ts"]), tz=datetime.timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        stamp = ""
    mine = r["role"] == "bea"
    return {
        "id": r["id"],
        "session_id": r["session_id"],
        "role": "assistant" if mine else r["role"],
        # rows written before direction was stripped on the way in still carry it
        "content": tags.strip(r["content"]) if mine else r["content"],
        "timestamp": stamp,
        "kind": r["kind"],
        "room": r["room"],
        "name": r["display_name"],
    }


class Conversations:
    """The whole stream: everything the dream consolidates and recall reads.

    Every perception the bus carries lands here as it is drained, and so does
    everything she says back. `role` separates the three things a row can be:
    somebody spoke (`user`), she answered (`bea`), or something happened with
    nobody behind it (`world` — a game event, a body action, a system note).
    """

    def __init__(self, db: Database):
        self.db = db

    def add(self, *, conversation_key: str, role: str, content: str,
            platform: str = "", channel_id: str = "", author_identity: Optional[str] = None,
            display_name: str = "", ts: Optional[float] = None,
            addressee_identity: str = "", kind: str = "chat", surface: str = "",
            session_id: str = "") -> int:
        return self.db.execute(
            "INSERT INTO messages (conversation_key, platform, channel_id, author_identity, "
            "display_name, role, content, ts, addressee_identity, kind, surface, session_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (conversation_key, platform, channel_id, author_identity, display_name,
             role, content, ts if ts is not None else time.time(), addressee_identity or "",
             kind, surface, session_id),
        )

    def add_many(self, entries: List[Dict[str, Any]]) -> int:
        """A drained batch in one transaction, not one per row.

        The loop thread calls this once per drain: N small commits would
        serialize the conversation behind fsyncs, one commit does not.
        """
        if not entries:
            return 0
        now = time.time()
        with self.db.cursor() as cur:
            cur.executemany(
                "INSERT INTO messages (conversation_key, platform, channel_id, author_identity, "
                "display_name, role, content, ts, addressee_identity, kind, surface, session_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(e.get("conversation_key", ""), e.get("platform", ""),
                  e.get("channel_id", ""), e.get("author_identity"),
                  e.get("display_name", ""), e.get("role", "user"),
                  e.get("content", ""), e.get("ts", now),
                  e.get("addressee_identity", "") or "", e.get("kind", "chat"),
                  e.get("surface", ""), e.get("session_id", ""))
                 for e in entries],
            )
            return cur.rowcount

    def stream(self, session_id: str, limit: int = STREAM_LIMIT) -> List[Dict[str, Any]]:
        """Everything that happened in one sitting, oldest first.

        What the consolidation reads. Capped because a long night in a game is
        thousands of lines and the pass has a context window of its own; the
        newest are kept, so what is dropped is the start of the evening. That
        is a real hole in a memory, so it says so rather than truncating
        quietly — see `stream_overflow`.
        """
        rows = self.db.query(
            "SELECT conversation_key, platform, role, kind, surface, display_name, "
            "       author_identity, addressee_identity, content, ts FROM messages "
            "WHERE session_id = ? ORDER BY id DESC LIMIT ?", (session_id, limit),
        )
        if len(rows) >= limit:
            logger.warning(
                f"Session {session_id} is longer than {limit} rows: the consolidation "
                f"reads the most recent {limit} and the start of it is not in the pass."
            )
        return [dict(r) for r in reversed(rows)]

    def stretch(self, session_id: str, *, after: int = 0, until: int = 0,
                limit: int = 400) -> List[Dict[str, Any]]:
        """A piece of a day, oldest first: from after one line on, or the last up to it."""
        where, order = ("id > ?", "ASC") if not until else ("id <= ?", "DESC")
        rows = self.db.query(
            "SELECT id, conversation_key, platform, role, kind, surface, display_name, "
            "       author_identity, addressee_identity, content, ts FROM messages "
            f"WHERE session_id = ? AND {where} ORDER BY id {order} LIMIT ?",
            (session_id, until or after, limit))
        return [dict(r) for r in (reversed(rows) if until else rows)]

    def stream_overflow(self, session_id: str, limit: int = STREAM_LIMIT) -> int:
        """How many rows of this sitting `stream` would leave behind."""
        total = int(self.db.scalar(
            "SELECT COUNT(*) FROM messages WHERE session_id = ?", (session_id,)))
        return max(0, total - limit)

    def sessions_with_content(self, exclude_dreamed: bool = True) -> List[str]:
        """Sessions the stream has anything for, oldest first."""
        sql = ("SELECT m.session_id AS sid FROM messages m "
               "WHERE m.session_id != '' ")
        if exclude_dreamed:
            sql += ("AND m.session_id NOT IN "
                    "(SELECT session_id FROM sessions WHERE dreamed = 1) ")
        sql += "GROUP BY m.session_id ORDER BY MIN(m.id)"
        return [r["sid"] for r in self.db.query(sql)]

    def oldest_undreamt(self) -> Optional[float]:
        """When the oldest line no dream has gone over was said."""
        ts = self.db.scalar(
            "SELECT MIN(ts) FROM messages WHERE session_id != '' AND session_id NOT IN "
            "(SELECT session_id FROM sessions WHERE dreamed = 1)", default=None)
        return None if ts is None else float(ts)

    def lines_of_hers(self, most: int) -> int:
        """How many things she has ever said, anywhere, counting no further than `most`."""
        return int(self.db.scalar(
            "SELECT COUNT(*) FROM (SELECT 1 FROM messages WHERE role = 'bea' LIMIT ?)", (most,)))

    def last_at(self) -> Optional[float]:
        """When the last line of all was written down, hers included."""
        ts = self.db.scalar("SELECT ts FROM messages ORDER BY id DESC LIMIT 1", default=None)
        return None if ts is None else float(ts)

    def last_said_at(self, session_id: str) -> Optional[float]:
        """When anybody last spoke in a day, her included."""
        ts = self.db.scalar("SELECT MAX(ts) FROM messages WHERE session_id = ? "
                            "AND role IN ('user', 'bea')", (session_id,), default=None)
        return None if ts is None else float(ts)

    def count(self, conversation_key: str) -> int:
        return int(self.db.scalar(
            "SELECT COUNT(*) FROM messages WHERE conversation_key = ?", (conversation_key,)
        ))

    def message_count_for(self, identity: str) -> int:
        return int(self.db.scalar(
            "SELECT COUNT(*) FROM messages WHERE author_identity = ? AND role = 'user'",
            (identity,),
        ))

    @staticmethod
    def _readable(readers: Optional[Collection[str]]) -> Tuple[str, tuple]:
        """The part of a WHERE that keeps what these accounts may be told.

        A room only one person ever wrote in is left out unless it is theirs.
        Whispers, and what she and the owner said to each other from the
        dashboard, are left out for everybody. None reads everything.
        """
        if readers is None:
            return "", ()
        who = tuple(readers)
        marks = ",".join("?" * len(who))
        return (
            "AND surface != ? AND platform != 'ui' AND addressee_identity NOT LIKE 'ui:%' "
            "AND kind != ? AND (conversation_key = 'stage' OR conversation_key IN ("
            "SELECT conversation_key FROM messages WHERE role = 'user' GROUP BY conversation_key "
            f"HAVING COUNT(DISTINCT author_identity) > 1 OR MAX(author_identity IN ({marks})))) ",
            (DASHBOARD_SURFACE, WHISPER, *who))

    def search(self, words: List[str], limit: int = 8,
               readers: Optional[Collection[str]] = None, *,
               phrases: Sequence[str] = (),
               since: Optional[float] = None, until: Optional[float] = None,
               by: Optional[Collection[str]] = None, hers: bool = False, room: str = "",
               skip: int = 0) -> List[Dict[str, Any]]:
        """Lines anybody said holding the most of these words, newest first among equals.

        `readers` are the accounts the answer is for (see `_readable`). `phrases`
        must be in the line exactly as they are. `since` and `until` keep to a
        stretch of time, `by` to what those accounts wrote, `hers` to what she said
        herself and `room` to one place; with any of them the words may be missing. `skip` leaves out the
        first ones, for whoever has already read them.
        """
        likes = [_like(stem(w)) for w in words[:8] if w.strip("%_ ")]
        exact = [p for p in phrases if p.strip()]
        narrow = since is not None or until is not None or by is not None or hers or bool(room)
        if not likes and not exact and not narrow:
            return []
        score = " + ".join(["(bea_fold(content) LIKE ? ESCAPE '\\')"] * len(likes)) or "1"
        only = ""
        args: List[Any] = []
        for phrase in exact:
            only += "AND bea_fold(content) LIKE ? ESCAPE '\\' "
            args.append(_like(phrase))
        if since is not None:
            only += "AND ts >= ? "
            args.append(float(since))
        if until is not None:
            only += "AND ts < ? "
            args.append(float(until))
        if by is not None:
            only += f"AND author_identity IN ({','.join('?' * len(by))}) "
            args.extend(by)
        if hers:
            only += "AND role = 'bea' "
        if room:
            only += f"AND {in_room(room)} "
            args.append(room)
        allowed, who = self._readable(readers)
        return [dict(r) for r in self.db.query(
            "SELECT * FROM (SELECT id, ts, role, display_name, platform, content, "
            f"{ROOM} AS room, {score} AS hits "
            f"FROM messages WHERE role IN ('user', 'bea') {only}{allowed}) WHERE hits > 0 "
            "ORDER BY hits DESC, ts DESC LIMIT ? OFFSET ?",
            (*likes, *args, *who, limit, max(0, skip)))]

    def around(self, line_id: int, *, before: int = 8, after: int = 12,
               readers: Optional[Collection[str]] = None) -> List[Dict[str, Any]]:
        """The lines around one, in the room it was said in, oldest first.

        Empty when there is no such line, or when it is not one these readers
        may be told: the two are told apart by nobody.
        """
        allowed, who = self._readable(readers)
        line = self.db.query_one(
            f"SELECT {ROOM} AS room FROM messages WHERE id = ? {allowed}", (line_id, *who))
        if line is None:
            return []
        room = line["room"]
        picked = f"SELECT {_LINE} FROM messages WHERE {in_room(room)} {allowed}"
        earlier = self.db.query(f"{picked} AND id <= ? ORDER BY id DESC LIMIT ?",
                                (room, *who, line_id, before + 1))
        later = self.db.query(f"{picked} AND id > ? ORDER BY id LIMIT ?",
                              (room, *who, line_id, after))
        return [dict(r) for r in (*reversed(earlier), *later)]

    def between(self, since: float, until: float, room: str, *, after: int = 0, limit: int = 40,
                readers: Optional[Collection[str]] = None) -> List[Dict[str, Any]]:
        """What was said in one room in a stretch of time, oldest first, from a line on."""
        allowed, who = self._readable(readers)
        return [dict(r) for r in self.db.query(
            f"SELECT {_LINE} FROM messages WHERE {in_room(room)} AND ts >= ? AND ts < ? "
            f"AND id > ? {allowed} ORDER BY id LIMIT ?",
            (room, float(since), float(until), after, *who, limit))]

    def last_before(self, conversation_key: str, ts: float, *, not_in: str = "",
                    limit: int = 8) -> List[Dict[str, Any]]:
        """The last things said in a conversation before a moment, oldest first."""
        rows = self.db.query(
            "SELECT conversation_key, platform, role, kind, surface, display_name, "
            "       author_identity, addressee_identity, content, ts FROM messages "
            "WHERE conversation_key = ? AND ts < ? AND session_id != ? "
            "AND role IN ('user', 'bea') ORDER BY id DESC LIMIT ?",
            (conversation_key, float(ts), not_in, limit))
        return [dict(r) for r in reversed(rows)]

    def rooms_between(self, since: float, until: float,
                      readers: Optional[Collection[str]] = None) -> List[Dict[str, Any]]:
        """Where something was said in a stretch of time, how much, and by whom."""
        allowed, who = self._readable(readers)
        return _rooms(self.db, "ts >= ? AND ts < ? " + allowed, (float(since), float(until), *who))

    def messages_by(self, identity: str, limit: int = 60) -> List[str]:
        rows = self.db.query(
            "SELECT content FROM messages WHERE author_identity = ? AND role = 'user' "
            "ORDER BY id DESC LIMIT ?", (identity, limit),
        )
        return [r["content"] for r in reversed(rows)]

    def dashboard_history(
        self, limit: int = 50, before: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """The owner's chat on the dashboard: what they wrote there, and what she wrote back.

        It goes on across days like any chat, so nothing here stops at a dream.
        What she said out loud, to a call or to herself, is not in it.

        Until the chat had a conversation of its own it was part of `stage`, so
        older lines are picked out of there: the owner's by the surface they
        came from, hers by whom she was answering. Roles follow the history
        shape the frontend already reads (`assistant`).
        """
        bound, last = (" AND id < ?", (before,)) if before is not None else ("", ())
        rows = self._chat_rows(f"conversation_key = ?{bound}", (DASHBOARD, *last), limit)
        if len(rows) < limit:
            rows += self._chat_rows(
                f"conversation_key = 'stage' AND {ROOM} = '{DASHBOARD_ROOM}'{bound}",
                last, limit - len(rows))
        return [_chat_line(r) for r in reversed(rows)]

    def _chat_rows(self, where: str, args: tuple, limit: int) -> List[Any]:
        return self.db.query(
            "SELECT id, session_id, role, kind, surface, display_name, content, ts, "
            f"{ROOM} AS room FROM messages WHERE role IN ('user', 'bea') AND {where} "
            "ORDER BY id DESC LIMIT ?", (*args, limit))


# --- the sliding window -----------------------------------------------------


class WindowStore:
    """The one sliding context window, carried over in one transaction.

    ram first: the window lives in memory while she talks, and a flush after
    each turn — plus a synchronous one at shutdown — is what writes it. A
    per-entry write-through used to stall every turn behind its own commit;
    a window that only reached disk at shutdown would instead be lost exactly
    when ctrl+c cancels the shutdown. One transaction per turn is neither.
    """

    VERSION_KEY = "context_window.version"
    WRITE_KEY = "context_window.write"

    def __init__(self, db: Database):
        self.db = db

    def replace(self, rows: List[Dict[str, Any]], version: int = 0,
                write_seq: Optional[int] = None) -> bool:
        """The whole window at once, in one transaction: what a swap produces.

        `write_seq` is what orders two writes, and it is not `version`:
        `version` only moves on a swap or a clear, so two flushes of the same
        window carry the same one and a guard on it cannot tell which is
        newer — a background flush snapshotted pages ago would be accepted on
        top of a fresher one. The seq comes from the window, rises on every
        snapshot, and anything not strictly newer than what is stored is
        dropped. Returns whether anything was written.
        """
        with self.db.cursor() as cur:
            if write_seq is not None:
                cur.execute("SELECT value FROM settings WHERE key = ?", (self.WRITE_KEY,))
                row = cur.fetchone()
                try:
                    current = int(row[0]) if row is not None and row[0] is not None else 0
                except (TypeError, ValueError):
                    current = 0
                if int(write_seq) <= current:
                    return False
            cur.execute("DELETE FROM context_window")
            cur.executemany(
                "INSERT INTO context_window (seq, ts, tokens, role, content, conv_key, "
                "author, addressee, mood, reply_to, tool) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(int(r["seq"]), float(r["ts"]), int(r["tokens"]), str(r["role"]),
                  str(r["content"]), str(r["key"]), str(r["author"]),
                  str(r["addressee"]), str(r.get("mood", "")),
                  str(r.get("reply_to", "")), str(r.get("tool", ""))) for r in rows],
            )
            cur.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (self.VERSION_KEY, str(int(version))),
            )
            if write_seq is not None:
                cur.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (self.WRITE_KEY, str(int(write_seq))),
                )
            return True

    def load(self) -> List[Dict[str, Any]]:
        rows = self.db.query(
            "SELECT seq, ts, tokens, role, content, conv_key, author, addressee, mood, "
            "reply_to, tool "
            "FROM context_window ORDER BY seq"
        )
        return [{"seq": r["seq"], "ts": r["ts"], "tokens": r["tokens"], "role": r["role"],
                 "content": r["content"], "key": r["conv_key"], "author": r["author"],
                 "addressee": r["addressee"], "mood": r["mood"],
                 "reply_to": r["reply_to"], "tool": r["tool"]} for r in rows]

    def version(self) -> int:
        return self._setting(self.VERSION_KEY)

    def write_seq(self) -> int:
        """The seq of the last write that landed, so a restart keeps rising."""
        return self._setting(self.WRITE_KEY)

    def _setting(self, key: str) -> int:
        try:
            return int(self.db.get_setting(key, default=0))
        except (TypeError, ValueError):
            return 0


# --- days --------------------------------------------------------------------


class Sessions:
    """Her days. One goes from one dream to the next, however often she was restarted.

    The name in the database is older than the idea: a session used to be
    whatever was said between two starts of the program.
    """

    def __init__(self, db: Database):
        self.db = db

    def open_day(self) -> Optional[Dict[str, Any]]:
        """The last day there was, when no dream has closed it yet.

        `last_at` is when anything last happened in it, or when it began.
        """
        row = self.db.query_one(
            "SELECT session_id, title, started_at, dreamed, COALESCE("
            "  (SELECT MAX(ts) FROM messages m WHERE m.session_id = s.session_id), "
            "  started_at) AS last_at "
            "FROM sessions s ORDER BY started_at DESC, rowid DESC LIMIT 1")
        return None if row is None or row["dreamed"] else dict(row)

    def days(self, limit: int = 30, before: Optional[float] = None) -> List[Dict[str, Any]]:
        """The days something happened in, newest first, with what each of them held."""
        rows = self.db.query(
            f"SELECT {_DAY} FROM sessions s WHERE (? IS NULL OR started_at < ?) "
            "AND EXISTS (SELECT 1 FROM messages m WHERE m.session_id = s.session_id) "
            "ORDER BY started_at DESC, rowid DESC LIMIT ?", (before, before, limit))
        return [self._with_rooms(dict(r)) for r in rows]

    def day(self, session_id: str) -> Optional[Dict[str, Any]]:
        row = self.db.query_one(
            f"SELECT {_DAY} FROM sessions s WHERE session_id = ?", (session_id,))
        return None if row is None else self._with_rooms(dict(row))

    def _with_rooms(self, day: Dict[str, Any]) -> Dict[str, Any]:
        rooms = _rooms(self.db, "session_id = ?", (day["id"],))
        return {**day, "dreamed": bool(day["dreamed"]), "rooms": rooms,
                "ended_at": max((r["last_at"] for r in rooms), default=day["started_at"]),
                "messages": sum(r["messages"] for r in rooms),
                "events": sum(r["events"] for r in rooms)}

    def lines(self, session_id: str, *, room: str = "", limit: int = 100,
              before: Optional[int] = None, after: Optional[int] = None) -> List[Dict[str, Any]]:
        """What happened in a day, oldest first: the last of it, or what is before
        or after a line already read."""
        where = "session_id = ?"
        args: List[Any] = [session_id]
        if room:
            where += f" AND {in_room(room)}"
            args.append(room)
        if before is not None:
            where += " AND id < ?"
            args.append(before)
        if after is not None:
            where += " AND id > ?"
            args.append(after)
        rows = self.db.query(
            f"SELECT {_LINE} FROM messages WHERE {where} "
            f"ORDER BY id {'ASC' if after is not None else 'DESC'} LIMIT ?", (*args, limit))
        return [_chat_line(r) for r in (rows if after is not None else reversed(rows))]

    def dream_of(self, session_id: str) -> Optional[int]:
        """The dream that went over this day, the last one if it took several."""
        return self.db.scalar(
            "SELECT dream_id FROM dream_steps WHERE kind IN ('reading', 'page') "
            "AND json_extract(data, '$.session') = ? ORDER BY id DESC LIMIT 1",
            (session_id,), default=None)

    def page_of(self, session_id: str) -> str:
        """What she wrote in her diary about it, or nothing yet."""
        return str(self.db.scalar(
            "SELECT text FROM memories WHERE scope = 'diary' AND scope_key = ? "
            "ORDER BY id DESC LIMIT 1", (session_id,), default="") or "")

    def delete(self, session_id: str) -> int:
        """Strikes a day off the register. Returns how many lines went with it.

        What she learned from it (cards, self-lore, notes) is hers and stays.
        """
        with self.db.cursor() as cur:
            cur.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            gone = cur.rowcount
            cur.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            return gone + cur.rowcount

    def started_at(self, session_id: str) -> Optional[float]:
        value = self.db.scalar(
            "SELECT started_at FROM sessions WHERE session_id = ?", (session_id,), default=None,
        )
        return None if value is None else float(value)

    def record(self, session_id: str, started_at: Optional[float] = None) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO sessions (session_id, started_at) VALUES (?, ?)",
            (session_id, started_at if started_at is not None else time.time()),
        )

    def set_title(self, session_id: str, title: str) -> None:
        self.db.execute(
            "INSERT INTO sessions (session_id, title, started_at) VALUES (?, ?, ?) "
            "ON CONFLICT(session_id) DO UPDATE SET title = excluded.title",
            (session_id, title, time.time()),
        )

    def set_weight(self, session_id: str, weight: float) -> None:
        self.db.execute("UPDATE sessions SET weight = ? WHERE session_id = ?",
                        (weight, session_id))

    def weight(self, session_id: str) -> float:
        """How much a day mattered, or an ordinary one's when nobody said."""
        return float(self.db.scalar("SELECT weight FROM sessions WHERE session_id = ?",
                                    (session_id,)) or 0) or ORDINARY

    def mark_dreamed(self, session_id: str) -> None:
        self.db.execute(
            "INSERT INTO sessions (session_id, started_at, dreamed) VALUES (?, ?, 1) "
            "ON CONFLICT(session_id) DO UPDATE SET dreamed = 1",
            (session_id, time.time()),
        )

    def dream_failed(self, session_id: str) -> int:
        """Counts one unusable consolidation of this sitting; returns how many so far."""
        with self.db.cursor() as cur:
            cur.execute(
                "INSERT INTO sessions (session_id, started_at, dream_attempts) VALUES (?, ?, 1) "
                "ON CONFLICT(session_id) DO UPDATE SET dream_attempts = dream_attempts + 1",
                (session_id, time.time()),
            )
        return int(self.db.scalar(
            "SELECT dream_attempts FROM sessions WHERE session_id = ?", (session_id,)))

    def dreamed(self) -> set:
        return {r["session_id"] for r in
                self.db.query("SELECT session_id FROM sessions WHERE dreamed = 1")}

    def last_ended_at(self, exclude: Optional[str] = None) -> Optional[float]:
        row = self.db.query_one(
            "SELECT MAX(started_at) AS t FROM sessions WHERE session_id != ?",
            (exclude or "",),
        )
        return float(row["t"]) if row and row["t"] is not None else None


# --- the whole thing --------------------------------------------------------


class MemoryStore:
    """One handle for everything Bea remembers."""

    def __init__(self, path: str = "data/bea.db", embedder=None, **rag_kwargs):
        self.db = Database(path).init()
        self.roster = RosterStore(self.db)
        self.people = PeopleStore(self.db)
        self.hot = HotFacts(self.db)
        self.selflore = SelfLore(self.db)
        self.conversations = Conversations(self.db)
        self.window = WindowStore(self.db)
        self.sessions = Sessions(self.db)
        self.plan = StreamPlan(self.db)
        self.agenda = Agenda(self.db)
        self.matters = Matters(self.db)
        self.events = Events(self.db)
        self.usage = UsageStore(self.db)
        self.dreams = DreamLog(self.db)

        # kept rather than only handed to `Rag`: it is the one loaded embedding
        # model in the process, and matching a word she wrote to a mood or a
        # behaviour has no business loading a second copy of it
        self.embedder = embedder
        self.facts = FactBook(self.db, embedder)

        self.rag = None
        if embedder is not None:
            from src.core.memory.rag import Rag
            self.rag = Rag(self.db, embedder, **rag_kwargs)

    def close(self) -> None:
        self.db.close()
