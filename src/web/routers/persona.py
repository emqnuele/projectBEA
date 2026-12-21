"""Who she is: the structured fields, and the open questions that draft them."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.core.agent.registry import MIND
from src.core.brain import AIVtuberBrain
from src.core.onboarding import QUESTIONS, draft_soul, refine_soul
from src.core.onboarding import needed as onboarding_needed
from src.core.persona_store import (
    MAX_SOUL_CHARS,
    PersonaRefused,
    mark_onboarding_completed,
    onboarding_completed,
)
from src.core.persona_store import apply as persona_apply
from src.core.persona_store import describe as persona_describe
from src.utils.logger import get_logger
from src.web.deps import get_brain

logger = get_logger("bea.web.persona")

router = APIRouter(tags=["persona"])


@router.get("/persona")
def get_persona(brain: AIVtuberBrain = Depends(get_brain)):
    return persona_describe(brain.config)


@router.put("/persona")
def update_persona(payload: Dict[str, Any], brain: AIVtuberBrain = Depends(get_brain)):
    try:
        result = persona_apply(brain.config, payload)
    except PersonaRefused as e:
        raise HTTPException(status_code=e.status, detail=e.detail) from e

    brain.config.save_to_file()
    if "soul" in payload:
        mark_onboarding_completed(getattr(brain, "memory", None))
    # the brain re-reads the soul on reload, so the change is live immediately
    brain.reload_configuration()
    return result


@router.get("/onboarding")
def get_onboarding(brain: AIVtuberBrain = Depends(get_brain)):
    return {
        "questions": [q.describe() for q in QUESTIONS],
        "needed": onboarding_needed(
            customised=persona_describe(brain.config)["customised"],
            completed=onboarding_completed(getattr(brain, "memory", None)),
        ),
    }


@router.post("/onboarding/draft")
async def draft_onboarding(answers: Dict[str, Any], brain: AIVtuberBrain = Depends(get_brain)):
    """Writes nothing: you see the persona before it becomes hers."""
    name = str(answers.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="She needs a name.")

    # written once and read on every turn after: worth the better model
    draft = await draft_soul(brain.model_for(MIND), answers)
    return {"name": name, "soul": draft.soul, "problem": draft.problem}


class Refinement(BaseModel):
    soul: str = Field(..., min_length=1, max_length=MAX_SOUL_CHARS)
    instruction: str = Field(..., min_length=1, max_length=2000)
    name: str = Field(default="", max_length=120)


@router.post("/persona/refine")
async def refine_persona(request: Refinement, brain: AIVtuberBrain = Depends(get_brain)):
    """Rewrites the persona as asked. Writes nothing either."""
    try:
        soul = await refine_soul(brain.model_for(MIND), request.soul, request.instruction,
                                 request.name)
    except Exception as e:
        logger.warning(f"Could not refine the persona: {type(e).__name__}: {e}")
        raise HTTPException(status_code=502, detail="The model could not be asked. "
                            "Check the engine log.") from e
    if soul is None:
        raise HTTPException(status_code=502, detail="The model gave back something broken. "
                            "Nothing changed: try again, or say it another way.")
    return {"soul": soul}


@router.post("/onboarding/skip")
def skip_onboarding(brain: AIVtuberBrain = Depends(get_brain)):
    mark_onboarding_completed(getattr(brain, "memory", None))
    return {"status": "success"}
