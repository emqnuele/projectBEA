"""Trying every engine that runs on this machine, from the dashboard."""

import asyncio
import copy
from dataclasses import asdict
from typing import Any, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.core.brain import AIVtuberBrain
from src.modules.tuning import Tuner, candidates, spoken
from src.web.deps import get_brain

router = APIRouter(tags=["tuning"])

_tuner = Tuner()


class TuneRequest(BaseModel):
    voices: List[str] = Field(default_factory=list, max_length=20)
    ears: List[str] = Field(default_factory=list, max_length=20)
    # what to try them in; hers when it is left out
    language: str = Field(default="", max_length=20)


@router.get("/tuning")
def get_tuning(language: str = "", brain: AIVtuberBrain = Depends(get_brain)):
    config = _speaking(brain.config, language)
    return {**_tuner.state(), "tried_in": spoken(config),
            "candidates": [asdict(c) for c in candidates(config)]}


def _speaking(config: Any, language: str) -> Any:
    """Her config, as if this were her language."""
    config = copy.copy(config)
    if language:
        config.language = language
    return config


@router.post("/tuning")
async def start_tuning(request: TuneRequest, brain: AIVtuberBrain = Depends(get_brain)):
    named = {("voice", name) for name in request.voices} | {("ears", name) for name in request.ears}
    config = _speaking(brain.config, request.language)
    wanted = [c for c in await asyncio.to_thread(candidates, config) if (c.kind, c.id) in named]
    if not wanted:
        raise HTTPException(status_code=422, detail="Pick at least one engine to try.")
    if not _tuner.start(config, wanted):
        raise HTTPException(status_code=409, detail="They are already being tried.")
    return _tuner.state()


@router.delete("/tuning")
def stop_tuning():
    _tuner.stop()
    return _tuner.state()
