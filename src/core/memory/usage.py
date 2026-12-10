"""The token count: by the hour to draw, by the job to explain."""

import time
from typing import Any, Dict, List, Optional

from src.core.memory.db import Database
from src.core.usage import Spent

HOUR = 3600
# the longest the page looks back
KEEP_JOBS = 32 * 24 * HOUR

_COUNTS = ("prompt_tokens", "cached_tokens", "completion_tokens", "reasoning_tokens",
           "instructions_tokens", "tools_tokens", "briefing_tokens", "cost", "priced_calls")
_COLUMNS = ", ".join(_COUNTS)
_MARKS = ", ".join("?" for _ in _COUNTS)
_ADD = ", ".join(f"{name} = {name} + excluded.{name}" for name in ("calls", *_COUNTS))

# tokens decide between jobs nobody put a price on
_ORDERS = {"cost": "cost DESC, prompt_tokens + completion_tokens DESC, at DESC", "latest": "at DESC"}


class UsageStore:
    """One row per hour, purpose and model, and one per job, added to as calls come in."""

    def __init__(self, db: Database):
        self.db = db
        self._pruned = 0.0

    def record(self, spent: Spent, at: Optional[float] = None) -> None:
        now = time.time() if at is None else at
        job, usage, parts = spent.job, spent.usage, spent.parts
        counts = (usage.prompt_tokens, usage.cached_tokens, usage.completion_tokens,
                  usage.reasoning_tokens, parts.instructions, parts.tools, parts.briefing,
                  usage.cost or 0.0, int(usage.cost is not None))
        with self.db.cursor() as cur:
            cur.execute(
                f"INSERT INTO token_usage (hour, purpose, model, calls, {_COLUMNS}) "
                f"VALUES (?, ?, ?, 1, {_MARKS}) "
                f"ON CONFLICT(hour, purpose, model) DO UPDATE SET {_ADD}",
                (int(now // HOUR) * HOUR, job.purpose, spent.model, *counts))
            cur.execute(
                f"INSERT INTO token_jobs (id, at, purpose, about, did, model, calls, {_COLUMNS}) "
                f"VALUES (?, ?, ?, ?, ?, ?, 1, {_MARKS}) "
                f"ON CONFLICT(id) DO UPDATE SET {_ADD}, model = excluded.model, "
                "did = trim(did || ',' || excluded.did, ',')",
                (job.id, job.at if at is None else at, job.purpose, job.about,
                 ",".join(spent.did), spent.model, *counts))
            if now - self._pruned > 24 * HOUR:
                cur.execute("DELETE FROM token_jobs WHERE at < ?", (now - KEEP_JOBS,))
                self._pruned = now

    def since(self, start: float) -> List[Dict[str, Any]]:
        """Every hour that touches the time after `start`, oldest first."""
        rows = self.db.query(
            f"SELECT hour, purpose, model, calls, {_COLUMNS} FROM token_usage "
            "WHERE hour > ? ORDER BY hour, purpose, model",
            (start - HOUR,),
        )
        return [dict(row) for row in rows]

    def jobs(self, start: float, purpose: str = "", order: str = "cost",
             limit: int = 30) -> List[Dict[str, Any]]:
        """What the tokens went on, one job at a time."""
        rows = self.db.query(
            f"SELECT id, at, purpose, about, did, model, calls, {_COLUMNS} FROM token_jobs "
            "WHERE at >= ? AND (? = '' OR purpose = ?) "
            f"ORDER BY {_ORDERS[order]} LIMIT ?",
            (start, purpose, purpose, limit),
        )
        return [{**dict(row), "did": [name for name in row["did"].split(",") if name]}
                for row in rows]


__all__ = ["HOUR", "UsageStore"]
