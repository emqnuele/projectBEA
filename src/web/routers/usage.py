"""What she spends in tokens, when, and on what."""

import time
from typing import Any, Dict, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from src.core.brain import AIVtuberBrain
from src.web.deps import get_brain

router = APIRouter(tags=["usage"])

HOURS_MAX = 24 * 32


@router.get("/usage")
def get_usage(hours: int = Query(default=24, ge=1, le=HOURS_MAX),
              brain: AIVtuberBrain = Depends(get_brain)) -> JSONResponse:
    """Hourly rows, left for the page to fold into days: only it knows the owner's timezone."""
    now = time.time()
    # plain already: a month is thousands of rows, and checking each took longer than reading them
    return JSONResponse({"now": now, "rows": brain.memory.usage.since(now - hours * 3600)})


@router.get("/usage/jobs")
def get_usage_jobs(since: float = Query(ge=0), purpose: str = Query(default="", max_length=40),
                   order: Literal["cost", "latest"] = "cost",
                   limit: int = Query(default=30, ge=1, le=200),
                   brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    """The turns and errands behind the numbers, the dearest first unless told otherwise."""
    return {"jobs": brain.memory.usage.jobs(since, purpose, order, limit)}
