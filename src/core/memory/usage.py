"""The token count, kept by the hour."""

import time
from typing import Any, Dict, List, Optional

from src.core.agent.types import Usage
from src.core.memory.db import Database

HOUR = 3600


class UsageStore:
    """One row per hour, purpose and model, added to as calls come in."""

    def __init__(self, db: Database):
        self.db = db

    def record(self, purpose: str, model: str, usage: Usage,
               at: Optional[float] = None) -> None:
        hour = int((time.time() if at is None else at) // HOUR) * HOUR
        self.db.execute(
            "INSERT INTO token_usage (hour, purpose, model, calls, prompt_tokens, "
            "cached_tokens, completion_tokens, reasoning_tokens) "
            "VALUES (?, ?, ?, 1, ?, ?, ?, ?) "
            "ON CONFLICT(hour, purpose, model) DO UPDATE SET "
            "calls = calls + 1, "
            "prompt_tokens = prompt_tokens + excluded.prompt_tokens, "
            "cached_tokens = cached_tokens + excluded.cached_tokens, "
            "completion_tokens = completion_tokens + excluded.completion_tokens, "
            "reasoning_tokens = reasoning_tokens + excluded.reasoning_tokens",
            (hour, purpose, model, usage.prompt_tokens, usage.cached_tokens,
             usage.completion_tokens, usage.reasoning_tokens),
        )

    def since(self, start: float) -> List[Dict[str, Any]]:
        """Every hour that touches the time after `start`, oldest first."""
        rows = self.db.query(
            "SELECT hour, purpose, model, calls, prompt_tokens, cached_tokens, "
            "completion_tokens, reasoning_tokens FROM token_usage "
            "WHERE hour > ? ORDER BY hour, purpose, model",
            (start - HOUR,),
        )
        return [dict(row) for row in rows]


__all__ = ["HOUR", "UsageStore"]
