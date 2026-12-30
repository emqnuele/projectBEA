"""What she knows about people and about herself, kept whole and shown in part.

There used to be room for twelve facts on a card, and the thirteenth pushed the
first one out for good: who somebody is went, and what they said last week stayed.
Now nothing leaves by itself. A card in front of her shows the last few things she
learned and whatever else has to do with what is being said; the rest is one
`recall_person` away.

A fact that stops being true is not wrong, it is over. It stays as the past, so she
still knows somebody used to live in Rome after they have moved.
"""

import re
import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from src.core.memory.db import Database
from src.core.memory.vectors import NUMBER_BYTES, cosine_batch, stack, to_blob
from src.core.memory.words import fold, stem, telling
from src.utils.logger import get_logger

logger = get_logger("bea.memory.facts")

# on a card in front of her: what she learned last, and what belongs to the moment
FACTS_SHOWN = 8
NEWEST_SHOWN = 3

# how much a fact must have to do with a line to be brought up because of it
FLOOR = 0.4

# embedded in one go while somebody is waiting; the rest is filled in on its own time
EMBED_WAITING = 8
EMBED_BLOCK = 64

TABLES = ("facts", "self_facts")


@dataclass(frozen=True)
class Fact:
    id: int
    text: str
    source: str
    created_at: float
    # when it stopped being true, or 0 while it is
    ended_at: float = 0.0
    score: float = 0.0

    @property
    def current(self) -> bool:
        return not self.ended_at


def same(one: str, other: str) -> bool:
    """Whether two notes are the same one, spelled a little differently."""
    return _bare(one) == _bare(other)


def _bare(text: str) -> str:
    return " ".join(re.findall(r"\w+", fold(text)))


def akin(one: str, other: str) -> bool:
    """The same word, or the same one in another form: "vive", "viveva"."""
    return one == other or (min(len(one), len(other)) >= 4 and one[:4] == other[:4])


def meant(said: str, known: Iterable[Fact]) -> Optional[Fact]:
    """Which of these somebody is talking about when they say it from memory."""
    asked = telling(said)
    if not asked:
        return None
    best, much = None, 0.0
    for fact in known:
        if same(said, fact.text):
            return fact
        have = telling(fact.text)
        shared = sum(any(akin(a, h) for h in have) for a in asked)
        share = shared / max(len(asked), len(have))
        if share > much:
            best, much = fact, share
    return best if much > 0.5 else None


class FactBook:
    """Which facts belong to a moment. Reading and choosing: the stores write them."""

    def __init__(self, db: Database, embedder=None) -> None:
        self.db = db
        self.embedder = embedder
        self._filling = threading.Lock()

    def of(self, person_id: str) -> List[Fact]:
        """Everything ever known about somebody, oldest first, the past included."""
        return [_fact(r) for r in self.db.query(
            "SELECT id, text, source, created_at, ended_at FROM facts WHERE person_id = ? "
            "ORDER BY created_at, id", (person_id,))]

    def for_card(self, person_id: str, about: str = "", qvec=None,
                 limit: int = FACTS_SHOWN) -> List[Fact]:
        """What to have in front of her about somebody while this is being said."""
        rows = self.db.query("SELECT id, text, source, created_at, ended_at, embedding FROM facts "
                             "WHERE person_id = ? ORDER BY created_at, id", (person_id,))
        now = [_fact(r) for r in rows if not r["ended_at"]]
        if len(now) <= limit and len(now) == len(rows):
            return now
        chosen: Dict[int, Fact] = {f.id: f for f in now[-NEWEST_SHOWN:]}
        for fact in self._close("facts", rows, about, qvec):
            if len(chosen) >= limit:
                break
            chosen.setdefault(fact.id, fact)
        for fact in reversed(now):
            if len(chosen) >= limit:
                break
            chosen.setdefault(fact.id, fact)
        return sorted(chosen.values(), key=lambda f: (f.created_at, f.id))

    def about_her(self, about: str, qvec=None, *, but: Sequence[str] = (),
                  limit: int = 3) -> List[Fact]:
        """What she knows of herself that has to do with this and is not already shown."""
        rows = [r for r in self.db.query(
            "SELECT id, text, source, created_at, 0 AS ended_at, embedding FROM self_facts")
            if r["text"] not in but]
        return self._close("self_facts", rows, about, qvec)[:limit]

    # --- how close -----------------------------------------------------------

    def _close(self, table: str, rows: Sequence[Any], about: str, qvec) -> List[Fact]:
        """The facts that have to do with a line, the closest first."""
        asked = [stem(w) for w in telling(about)]
        if not rows or not asked:
            return []
        vectors = self._vectors(table, rows, qvec)
        weight = float(getattr(self.embedder, "word_weight", 0.5))
        have = [fold(r["text"]) for r in rows]
        # a word every fact has is not what tells them apart, and one that none of them
        # has says nothing about any
        found = {w: sum(w in text for text in have) for w in asked}
        rare = {w: 1.0 / n for w, n in found.items() if n}
        whole = sum(rare.values()) or 1.0
        out = []
        for row, text in zip(rows, have, strict=True):
            words = sum(r for w, r in rare.items()
                        if re.search(rf"(?<!\w){re.escape(w)}", text)) / whole
            meaning = vectors.get(row["id"], 0.0)
            score = meaning + weight * words * (1.0 - meaning)
            if score >= FLOOR:
                out.append(_fact(row, score))
        return sorted(out, key=lambda f: f.score, reverse=True)

    def _vectors(self, table: str, rows: Sequence[Any], qvec) -> Dict[int, float]:
        if self.embedder is None or qvec is None or not len(qvec):
            return {}
        width = len(qvec) * NUMBER_BYTES
        blobs = {r["id"]: r["embedding"] for r in rows}
        missing = [r for r in rows if r["embedding"] is None or len(r["embedding"]) != width]
        blobs.update(self._embed(table, missing[-EMBED_WAITING:]))
        usable = [(i, b) for i, b in blobs.items() if b is not None and len(b) == width]
        if not usable:
            return {}
        close = cosine_batch(qvec, stack([b for _, b in usable]))
        return {i: max(0.0, float(s)) for (i, _), s in zip(usable, close, strict=True)}

    def _embed(self, table: str, rows: Sequence[Any]) -> Dict[int, bytes]:
        if not rows or self.embedder is None:
            return {}
        try:
            vectors = self.embedder.embed([r["text"] for r in rows])
        except Exception as e:
            logger.warning(f"Could not embed {len(rows)} fact(s): {e}")
            return {}
        blobs = {r["id"]: to_blob(v) for r, v in zip(rows, vectors, strict=True)}
        # the text is checked too: one corrected meanwhile must not get the old vector
        self.db.executemany(f"UPDATE {table} SET embedding = ? WHERE id = ? AND text = ?",
                            [(blobs[r["id"]], r["id"], r["text"]) for r in rows])
        return blobs

    def fill(self, told: Optional[Callable[[int], None]] = None) -> int:
        """Embeds every fact that has no vector yet. For a thread nobody is waiting on.

        `told` hears how many are done, as they are."""
        done = 0
        if self.embedder is None or not self._filling.acquire(blocking=False):
            return done
        try:
            for table in TABLES:
                while True:
                    rows = self.db.query(f"SELECT id, text FROM {table} WHERE embedding IS NULL "
                                         "ORDER BY id DESC LIMIT ?", (EMBED_BLOCK,))
                    if not rows or not self._embed(table, rows):
                        break
                    done += len(rows)
                    if told is not None:
                        told(done)
        finally:
            self._filling.release()
        return done

    def change_to(self, embedder) -> None:
        with self._filling:
            self.embedder = embedder
            self.forget_vectors()

    def forget_vectors(self) -> None:
        """Another model reads them from now on: these mean nothing to it."""
        for table in TABLES:
            self.db.execute(f"UPDATE {table} SET embedding = NULL")


def _fact(row: Any, score: float = 0.0) -> Fact:
    return Fact(int(row["id"]), row["text"], row["source"], float(row["created_at"]),
                float(row["ended_at"] or 0), score)
