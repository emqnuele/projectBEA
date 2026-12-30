"""Her days, one from each dream to the next: what happened, where, and what she made of it."""

from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from src.core.brain import AIVtuberBrain
from src.web.deps import get_brain

router = APIRouter(tags=["days"])


class DayRename(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)


def _safe_id(day_id: str) -> str:
    """The id also names a file on disk, so a path separator must never survive."""
    clean = Path(day_id).name
    if not clean or clean != day_id:
        raise HTTPException(status_code=400, detail="Invalid day id")
    return clean


def _day(brain: AIVtuberBrain, day_id: str) -> Dict[str, Any]:
    day = brain.memory.sessions.day(_safe_id(day_id))
    if day is None:
        raise HTTPException(status_code=404, detail="No such day")
    return {**day, "active": day["id"] == brain.history_manager.session_id}


@router.get("/days")
def list_days(limit: int = Query(default=30, ge=1, le=200),
              before: Optional[float] = Query(default=None),
              brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    """The newest first. `before` is the `started_at` of the last one already seen."""
    today = brain.history_manager.session_id
    return {"days": [{**day, "active": day["id"] == today}
                     for day in brain.memory.sessions.days(limit, before)]}


@router.get("/days/{day_id}")
def get_day(day_id: str, brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    """One day, with the page she wrote about it and the dream that went over it."""
    day = _day(brain, day_id)
    sessions = brain.memory.sessions
    return {**day, "page": sessions.page_of(day["id"]), "dream": sessions.dream_of(day["id"])}


@router.get("/days/{day_id}/messages")
def day_messages(day_id: str, room: str = Query(default="", max_length=200),
                 limit: int = Query(default=100, ge=1, le=500),
                 before: Optional[int] = Query(default=None, ge=1),
                 after: Optional[int] = Query(default=None, ge=0),
                 brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    """What was said and what happened, oldest first: the end of the day, unless asked
    for what comes before or after a line."""
    day = _day(brain, day_id)
    return {"messages": brain.memory.sessions.lines(
        day["id"], room=room, limit=limit, before=before, after=after)}


@router.patch("/days/{day_id}")
def rename_day(day_id: str, request: DayRename, brain: AIVtuberBrain = Depends(get_brain)):
    day = _day(brain, day_id)
    title = request.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="The title is empty")
    brain.memory.sessions.set_title(day["id"], title)
    # her own lines are in a file as well, with the name on it
    brain.history_manager.set_session_title(day["id"], title)
    return {"status": "success"}


@router.delete("/days/{day_id}")
def delete_day(day_id: str, brain: AIVtuberBrain = Depends(get_brain)):
    day = _day(brain, day_id)
    if day["active"]:
        raise HTTPException(status_code=409, detail="She is still in this day")
    brain.memory.sessions.delete(day["id"])
    brain.history_manager.delete_session(day["id"])
    return {"status": "success"}
