"""Bringing her to Discord from the dashboard: one token, and she does the rest."""

import asyncio
import os
import time
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from src.core.brain import AIVtuberBrain
from src.core.skills.voice import portal
from src.web.deps import get_brain
from src.web.routers.settings import store_secrets
from src.web.routers.status import can_hear

router = APIRouter(prefix="/discord/setup", tags=["discord"])

# the page asks every few seconds; discord need not be
FRESH_S = 4.0

_seen: Dict[str, Tuple[float, portal.Bot, list]] = {}


class Token(BaseModel):
    token: str = Field(max_length=400)


def _token(brain: AIVtuberBrain) -> str:
    return os.getenv("DISCORD_TOKEN", "") or brain.config.skills.get("discord", {}).get("token", "") or ""


def _surface(brain: AIVtuberBrain) -> Any:
    return brain.skill_registry.get("voice:discord") if brain.skill_registry else None


def _state(brain: AIVtuberBrain, bot: Optional[portal.Bot], servers: list, problem: str = "") -> Dict[str, Any]:
    surface = _surface(brain)
    return {
        "has_token": bool(_token(brain)),
        "enabled": bool(brain.config.skills.get("discord", {}).get("enabled")),
        # off, preparing, starting, online, failed
        "state": surface.standing if surface is not None else "off",
        "trouble": problem or (surface.trouble if surface is not None else ""),
        "bot": None if bot is None else {
            "name": bot.name, "invite": bot.invite, "portal": bot.portal,
            "reads_messages": bot.reads_messages},
        "servers": servers,
        "can_hear": can_hear(brain.config),
    }


@router.get("")
async def discord_standing(brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    token = _token(brain)
    if not token:
        return _state(brain, None, [])
    known = _seen.get(token)
    if known is None or time.monotonic() - known[0] > FRESH_S:
        try:
            bot = known[1] if known and known[1].reads_messages else await portal.look(token)
            known = (time.monotonic(), bot, await portal.servers(token))
            _seen.clear()
            _seen[token] = known
        except portal.Refused as e:
            return _state(brain, known[1] if known else None, known[2] if known else [], str(e))
    return _state(brain, known[1], known[2])


@router.post("")
async def connect_discord(given: Token, brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    """Checks the token against Discord, keeps it, and turns her bot on."""
    token = portal.clean(given.token)
    if not portal.looks_whole(token):
        return {"ok": False, "message": "This is not a whole bot token. It is long, with two dots in it, "
                                        "and it is on the “Bot” page, under “Reset Token”."}
    try:
        bot = await portal.look(token)
    except portal.Refused as e:
        return {"ok": False, "message": str(e)}

    await asyncio.to_thread(store_secrets, {"discord.token": token})
    mine = brain.config.skills.setdefault("discord", {})
    mine["token"] = token
    if not mine.get("admin_id"):
        mine["admin_id"] = bot.owner_id
    # without it nobody reaches her but a whitelist that is still empty
    mine.setdefault("access_mode", "boost")
    _seen.clear()
    if mine.get("enabled"):
        await brain.set_skill_enabled("discord", False)
    await brain.set_skill_enabled("discord", True)
    return {"ok": True, **_state(brain, bot, [])}
