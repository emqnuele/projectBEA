"""How she is right now: state, skills, the event stream, and the home screen."""

import asyncio
import json
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from src.core.brain import AIVtuberBrain
from src.core.memory.models import GOING
from src.core.skills.base import Skill
from src.core.update.version import current_version
from src.modules.STT.providers import PROVIDERS as TRANSCRIBERS
from src.utils import aio
from src.web.deps import awake_brain, current_brain, get_brain
from src.web.routers.director import waiting as payout_waiting
from src.web.routers.memory import counts as memory_counts
from src.web.routers.plan import summary as plan_summary
from src.web.security.middleware import still_authorized

router = APIRouter(tags=["status"])

STARTED_AT = time.time()
KEEPALIVE_S = 15.0


def _engine_summary(brain: AIVtuberBrain) -> Dict[str, Any]:
    config = brain.config
    # every provider keeps its model in `<provider>_model`
    model = str(getattr(config, f"{config.llm_provider}_model", "") or "")
    stt = getattr(brain, "stt", None)
    stt_state: Dict[str, Any] = (
        stt.status() if stt is not None and hasattr(stt, "status")
        else {"provider": config.stt_provider, "loaded": stt is not None}
    )
    return {
        "llm_provider": config.llm_provider,
        "model": model,
        "tts_provider": config.tts_provider,
        "stt_provider": config.stt_provider,
        "stt": stt_state,
        "language": config.language,
        "obs_connected": bool(getattr(brain.obs, "client", None)),
    }


def _call_speed(brain: AIVtuberBrain) -> Dict[str, Any]:
    """Where the time of her answers in a call goes, and which provider is slow."""
    from src.core.skills.voice.speed import Engine, summary
    from src.modules.STT import mlx_engine

    registry = brain.skill_registry
    voice = registry.get("voice:discord") if registry is not None else None
    latency = getattr(voice, "latency", None)
    if latency is None:
        return {"turns": 0}
    config = brain.config
    stt = getattr(brain, "stt", None)
    stt_state = stt.status() if stt is not None and hasattr(stt, "status") else {}
    models = config.models or {}
    engine = Engine(
        stt_provider=config.stt_provider or "",
        stt_model=str(stt_state.get("model") or config.stt_model or ""),
        stt_device=str(stt_state.get("device") or ""),
        gpu_whisper_here=mlx_engine.available(),
        llm_provider=config.llm_provider,
        model=str(getattr(config, f"{config.llm_provider}_model", "") or ""),
        reasoning=str(models.get("reasoning", "off") or "off"),
        openrouter_sort=str(models.get("openrouter_sort", "") or ""),
        tts_provider=config.tts_provider or "",
    )
    return summary(latency.recent, engine)


def _toggleable(brain: AIVtuberBrain) -> List[Skill]:
    return brain.skill_registry.toggleable() if brain.skill_registry is not None else []


def _status(brain: AIVtuberBrain) -> Dict[str, Any]:
    active_skills = [skill.skill_name for skill in _toggleable(brain) if skill.active]
    return {
        "is_speaking": brain.is_speaking,
        "is_sleeping": brain.is_sleeping,
        # a word is enough to wake her
        "is_dozing": brain.is_sleeping and getattr(getattr(brain, "dream_skill", None), "light", False) is True,
        # another model is reading all her memories: she stands still until it is done
        "is_moving_memory": getattr(brain, "moving_memory", False) is True,
        "memory_change": _memory_change(brain),
        "active_skills": active_skills,
        "session_id": brain.history_manager.session_id,
        "uptime": time.time() - STARTED_AT,
        "voice": {"output": getattr(getattr(brain, "expression", None), "output_name", "device")},
        "version": current_version(),
        # what the companion screen offers to put right before anything is said
        "can_think": can_think(brain),
        "can_hear": can_hear(brain.config),
    }


def _memory_change(brain: AIVtuberBrain) -> Optional[Dict[str, Any]]:
    """A change of the memory model while it goes on, or the one that went wrong."""
    change = getattr(brain, "model_change", None)
    now = change.snapshot() if change is not None else {}
    return now if now.get("state") in (*GOING, "failed") else None


def can_think(brain: AIVtuberBrain) -> bool:
    return not getattr(getattr(brain, "llm", None), "missing", False)


def can_hear(config: Any) -> bool:
    """Whether her ears are ones that could work: a hosted one with no key cannot."""
    row = TRANSCRIBERS.get(getattr(config, "stt_provider", "") or "")
    if row is None:
        return False
    return not row.key_field or row.key_optional or bool(getattr(config, row.key_field, None))


@router.get("/status")
def get_status(brain: AIVtuberBrain = Depends(get_brain)):
    return _status(brain)


@router.post("/dream/run")
async def run_dream(brain: AIVtuberBrain = Depends(get_brain)):
    """Put Bea to sleep and run a consolidation (dream) pass, then wake her."""
    result = await brain.run_dream()
    return {"status": "success" if result.get("ok") else "error", "result": result}


@router.post("/dream/wake")
async def wake_bea(brain: AIVtuberBrain = Depends(awake_brain)):
    brain.wake_up()
    return {"status": "success", "is_sleeping": brain.is_sleeping}


@router.get("/skills")
def list_skills(brain: AIVtuberBrain = Depends(get_brain)):
    # masked: this is unauthenticated, and a key pasted in settings sits in the block
    public = brain.config.public_skills()
    return {
        skill.skill_name: {
            "enabled": skill.enabled,
            "config": public.get(skill.skill_name, {}),
            "active": skill.active,
        }
        for skill in _toggleable(brain) if skill.skill_name
    }


@router.post("/skills/{name}/toggle")
async def toggle_skill(name: str, enable: bool, brain: AIVtuberBrain = Depends(get_brain)):
    if brain.skill_registry is None or not brain.skill_registry.get_by_key(name):
        raise HTTPException(status_code=404, detail="Skill not found")

    await brain.set_skill_enabled(name, enable)
    return {"status": "success", "enabled": enable}


@router.get("/skills/logs")
def get_skill_logs(brain: AIVtuberBrain = Depends(get_brain)):
    # backward compatibility
    events = brain.event_manager.get_events(limit=100)
    return [
        {"timestamp": e["timestamp"], "skill": e["source"], "message": e["message"]}
        for e in events if e["category"] in ["skill", "thought", "error"]
    ]


@router.get("/events")
def get_events(limit: int = 50, brain: AIVtuberBrain = Depends(get_brain)):
    return brain.event_manager.get_events(limit=limit)


@router.get("/events/stream")
async def stream_events(
    request: Request, backlog: int = 50, brain: AIVtuberBrain = Depends(get_brain)
):
    """Server-sent events: the dashboard stops polling every two seconds.

    Polling three endpoints on a timer meant the UI was always slightly stale and
    the brain paid for a request whether or not anything had happened. Here the
    events arrive when they occur.
    """
    queue = brain.event_manager.subscribe(backlog=backlog)

    async def pump():
        try:
            while True:
                if await request.is_disconnected() or not still_authorized(request):
                    break
                try:
                    event = await aio.wait_for(queue.get(), timeout=KEEPALIVE_S)
                except asyncio.TimeoutError:
                    # a comment keeps proxies from closing an idle connection
                    yield ": keep-alive\n\n"
                    continue
                # checked again: the sign-out may have happened while it waited
                if event.get("shutdown") or not still_authorized(request):
                    break
                # a named message passes by whoever only reads the unnamed ones
                if "live" in event:
                    yield f"event: {event['live']}\ndata: {json.dumps(event['data'])}\n\n"
                    continue
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            brain.event_manager.unsubscribe(queue)

    return StreamingResponse(pump(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",   # nginx would otherwise buffer the stream away
    })


@router.get("/overview")
def overview(brain: AIVtuberBrain = Depends(get_brain)):
    """One call for the home screen: status, plan, skills, memory and engine."""
    skills = [{"name": skill.skill_name, "enabled": skill.enabled, "active": skill.active}
              for skill in _toggleable(brain)]

    today = brain.history_manager.session_id
    day = brain.memory.sessions.day(today) or {}
    dream = brain.dream_skill
    try:
        last_night = dream.last_night() if dream is not None else ""
    except Exception:
        last_night = ""
    return {
        "status": _status(brain),
        "day": {
            "id": today,
            "title": day.get("title", ""),
            "started_at": day.get("started_at"),
            "messages": day.get("messages", 0),
        },
        "plan": plan_summary(brain),
        "skills": skills,
        "memory": memory_counts(brain),
        "engine": _engine_summary(brain),
        "call_speed": _call_speed(brain),
        "dream": {"last_night": last_night},
        "lines_said": brain.memory.conversations.lines_of_hers(100),
        "payout": payout_waiting(brain),
        "context": (brain.consciousness.window_status()
                    if brain.consciousness is not None else {"enabled": False}),
    }


@router.get("/health")
def health():
    return {"status": "ok", "brain": current_brain() is not None}


@router.get("/context")
def context_window(brain: AIVtuberBrain = Depends(get_brain)):
    """The one sliding window: budget, handoff state, continuity."""
    mind = getattr(brain, "consciousness", None)
    if mind is None:
        return {"enabled": False}
    return {"enabled": True, **mind.window_status()}
