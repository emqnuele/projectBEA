"""The owner's side of the director: what waits for a yes, and the scenes there are to choose from."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.core.brain import AIVtuberBrain
from src.core.skills.director.payout import PayoutRefused
from src.core.skills.director.scenes import read_scenes
from src.web.deps import get_brain

router = APIRouter(tags=["director"])


class PayoutAnswer(BaseModel):
    """Names what was on the screen: a click never pays an outcome that replaced it."""

    prediction_id: str = Field(..., min_length=1, max_length=200)
    outcome_id: str = Field(..., min_length=1, max_length=200)


def _skill(brain: AIVtuberBrain) -> Any:
    registry = getattr(brain, "skill_registry", None)
    return registry.get_by_key("director") if registry is not None else None


def waiting(brain: AIVtuberBrain) -> Optional[Dict[str, Any]]:
    skill = _skill(brain)
    return skill.payout_waiting() if skill is not None else None


@router.post("/director/payout/confirm")
async def confirm_payout(answer: PayoutAnswer, brain: AIVtuberBrain = Depends(get_brain)):
    return await _answer(brain, "confirm_payout", answer)


@router.post("/director/payout/refuse")
async def refuse_payout(answer: PayoutAnswer, brain: AIVtuberBrain = Depends(get_brain)):
    return await _answer(brain, "refuse_payout", answer)


async def _answer(brain: AIVtuberBrain, how: str, answer: PayoutAnswer) -> Dict[str, str]:
    skill = _skill(brain)
    if skill is None:
        raise HTTPException(status_code=404, detail="There is no director here")
    try:
        await getattr(skill, how)(answer.prediction_id, answer.outcome_id)
    except PayoutRefused as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return {"status": "success"}


@router.get("/director/scenes")
async def scenes(brain: AIVtuberBrain = Depends(get_brain)):
    found = await read_scenes(brain.obs)
    return {"connected": found.connected, "scenes": found.names, "on_air": found.on_air}
