"""What she did in her sleep: every dream on record, and what she concluded in it."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from src.core.brain import AIVtuberBrain
from src.web.deps import get_brain

router = APIRouter(tags=["dreams"])


@router.get("/dreams")
def list_dreams(limit: int = Query(default=30, ge=1, le=100),
                before: Optional[int] = Query(default=None, ge=1),
                brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    """The newest first, each with what it came to. `before` is the last id already seen."""
    return {"dreams": brain.memory.dreams.latest(limit, before)}


@router.get("/dreams/{dream_id}")
def get_dream(dream_id: int, brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    dream = brain.memory.dreams.get(dream_id)
    if dream is None:
        raise HTTPException(status_code=404, detail="No such dream")
    return dream
