"""What she is used for: the presets, and what the switches add up to."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from src.core import presets
from src.core.brain import AIVtuberBrain
from src.web.deps import get_brain

router = APIRouter(tags=["presets"])


class PresetRequest(BaseModel):
    voice: str = ""


@router.get("/presets")
def get_presets(brain: AIVtuberBrain = Depends(get_brain)):
    return presets.overview(brain.config)


@router.post("/presets/{key}")
async def apply_preset(key: str, request: PresetRequest, brain: AIVtuberBrain = Depends(get_brain)):
    """Sets the switches once. Everything it set stays editable."""
    preset = presets.find(key)
    if preset is None:
        raise HTTPException(status_code=404, detail=f"Unknown preset: {key}")
    try:
        await brain.apply_preset(preset, request.voice)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return presets.overview(brain.config)
