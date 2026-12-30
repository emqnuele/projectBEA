"""What she did in her sleep: one row per dream, and one per thing she did in it."""

import json
import time
from typing import Any, Dict, List, Optional

from src.core.memory.db import Database

RUNNING, DONE, FAILED = "running", "done", "failed"
# cut short: by the owner, or by the engine stopping
WOKEN, INTERRUPTED = "woken", "interrupted"


class DreamLog:
    """Append-only, written while she dreams, so a dream cut short is still on record."""

    def __init__(self, db: Database):
        self.db = db

    # --- writing ------------------------------------------------------------

    def begin(self, trigger: str = "", reason: str = "") -> int:
        return self.db.execute(
            "INSERT INTO dreams (started_at, trigger, reason) VALUES (?, ?, ?)",
            (time.time(), trigger, reason),
        )

    def add(self, dream_id: int, kind: str, line: str, data: Dict[str, Any]) -> None:
        self.db.execute(
            "INSERT INTO dream_steps (dream_id, at, kind, line, data) VALUES (?, ?, ?, ?, ?)",
            (dream_id, time.time(), kind, line, json.dumps(data, ensure_ascii=False)),
        )

    def finish(self, dream_id: int, status: str, error: str = "") -> None:
        self.db.execute(
            "UPDATE dreams SET ended_at = ?, status = ?, error = ? WHERE id = ?",
            (time.time(), status, error, dream_id),
        )

    def close_orphans(self) -> None:
        """Dreams a crash left open. When they really ended is whenever they last wrote."""
        self.db.execute(
            "UPDATE dreams SET status = ?, ended_at = COALESCE("
            "  (SELECT MAX(at) FROM dream_steps WHERE dream_id = dreams.id), started_at) "
            "WHERE status = ?", (INTERRUPTED, RUNNING),
        )

    # --- reading ------------------------------------------------------------

    def latest(self, limit: int = 30, before: Optional[int] = None) -> List[Dict[str, Any]]:
        """The newest dreams, each with what it came to and without its steps."""
        rows = self.db.query(
            "SELECT * FROM dreams WHERE (? IS NULL OR id < ?) ORDER BY id DESC LIMIT ?",
            (before, before, limit),
        )
        if not rows:
            return []
        steps: Dict[int, List[Dict[str, Any]]] = {}
        marks = ", ".join("?" for _ in rows)
        for step in self.db.query(
                f"SELECT * FROM dream_steps WHERE dream_id IN ({marks}) ORDER BY id",
                [row["id"] for row in rows]):
            steps.setdefault(step["dream_id"], []).append(_step(step))
        return [{**dict(row), **tally(steps.get(row["id"], []))} for row in rows]

    def get(self, dream_id: int) -> Optional[Dict[str, Any]]:
        row = self.db.query_one("SELECT * FROM dreams WHERE id = ?", (dream_id,))
        if row is None:
            return None
        steps = [_step(s) for s in self.db.query(
            "SELECT * FROM dream_steps WHERE dream_id = ? ORDER BY id", (dream_id,))]
        return {**dict(row), **tally(steps), "steps": steps}


def tally(steps: List[Dict[str, Any]]) -> Dict[str, Any]:
    """What a dream came to, counted from what it did."""

    def of(kind: str) -> List[Dict[str, Any]]:
        return [s["data"] for s in steps if s["kind"] == kind]

    people = of("person")
    return {
        "titles": [d["title"] for d in of("title")],
        "counts": {
            "sittings": len(of("reading")),
            "failed": len(of("unusable")),
            "people": len({str(p.get("name", "")).lower() for p in people}),
            "facts": sum(len(p.get("learned", [])) for p in people),
            "self_facts": sum(1 for d in of("self_fact") if d.get("new")),
            "hot_facts": len(of("hot_fact")),
            "events": len(of("event")),
            "recaps": sum(1 for d in of("recap") if d.get("kept")),
            "pages": len(of("page")),
            "matters": sum(1 for d in of("matter")
                           if d.get("change") in ("opened", "moved", "closed")),
        },
    }


def _step(row) -> Dict[str, Any]:
    return {"id": row["id"], "at": row["at"], "kind": row["kind"], "line": row["line"],
            "data": json.loads(row["data"])}


__all__ = ["DONE", "FAILED", "INTERRUPTED", "RUNNING", "WOKEN", "DreamLog", "tally"]
