"""Talking to her from the dashboard: the owner's own chat."""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, field_validator

from src.core.brain import AIVtuberBrain
from src.web.deps import awake_brain, get_brain

router = APIRouter(tags=["chat"])

class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    # the page's own name for the bubble it already drew, echoed on the event stream
    client_id: Optional[str] = Field(None, max_length=64)

    @field_validator("message")
    @classmethod
    def strip_message(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("message cannot be empty or whitespace-only")
        return stripped


@router.get("/history")
def get_history(limit: int = Query(default=50, ge=1, le=500),
                before: Optional[int] = Query(default=None, ge=1),
                brain: AIVtuberBrain = Depends(get_brain)):
    """The owner's chat with her, oldest first, across days. `before` is a line already shown."""
    return brain.memory.conversations.dashboard_history(limit=limit, before=before)


@router.post("/chat")
async def chat(request: ChatRequest, brain: AIVtuberBrain = Depends(awake_brain)):
    # she speaks it herself; this only waits to hand the words back
    mood, message, line = await brain.generate_response(request.message, client_id=request.client_id)
    return {
        "status": "success",
        "response": {
            "role": "assistant",
            "content": message,
            "mood": mood,
            # which line of the stream and of history this is
            **line,
        }
    }


@router.post("/interrupt")
async def interrupt_speech(brain: AIVtuberBrain = Depends(get_brain)):
    await brain.interrupt()
    return {"status": "success", "message": "Interrupted"}
