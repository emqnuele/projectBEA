"""What she spends in tokens, when, and on what."""

import time
from typing import Any, Dict

from fastapi import APIRouter, Depends, Query

from src.core.brain import AIVtuberBrain
from src.web.deps import get_brain

router = APIRouter(tags=["usage"])

HOURS_MAX = 24 * 32


@router.get("/usage")
def get_usage(hours: int = Query(default=24, ge=1, le=HOURS_MAX),
              brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    """Hourly rows, left for the page to fold into days: only it knows the owner's timezone."""
    now = time.time()
    return {"now": now, "rows": brain.memory.usage.since(now - hours * 3600)}
