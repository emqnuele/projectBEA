"""Her game, reached from the dashboard.

async on purpose: stopping her hands talks to the mod on the brain's asyncio loop,
which a worker thread must not touch.
"""

import asyncio

import websockets
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect

from src.core.brain import AIVtuberBrain
from src.utils.logger import get_logger
from src.web.deps import current_brain, get_brain

logger = get_logger("bea.web.minecraft")

router = APIRouter(tags=["minecraft"])

NOT_PLAYING = "She is not in the game right now"

DEFAULT_MOD_URL = "ws://127.0.0.1:8080"

# a screenshot from the mod is one frame of a few megabytes
MOD_FRAME_MAX = 32 * 1024 * 1024


@router.post("/minecraft/ask")
async def ask_what_she_is_doing(brain: AIVtuberBrain = Depends(get_brain)):
    """Asking her what she is doing, off the clock."""
    if not brain.ask_minecraft_for_a_word():
        raise HTTPException(status_code=409, detail=NOT_PLAYING)
    return {"status": "asked"}


@router.get("/minecraft/now")
async def what_she_is_doing(brain: AIVtuberBrain = Depends(get_brain)):
    """The action in her hands, how long it has been going, and the last one she finished.

    The same things her own frame carries, so the dashboard and she are never
    looking at different games.
    """
    snapshot = brain.minecraft_now()
    if snapshot is None:
        return {"active": False, "connected": False, "doing": "", "elapsed": 0.0,
                "progress": "", "last": ""}
    return snapshot


@router.post("/minecraft/stop")
async def put_her_hands_down(brain: AIVtuberBrain = Depends(get_brain)):
    result = await brain.stop_minecraft()
    if result is None:
        raise HTTPException(status_code=409, detail=NOT_PLAYING)
    return {"status": "stopped", "detail": result}


def _mod_url() -> str:
    config = getattr(current_brain(), "config", None)
    skills = getattr(config, "skills", None)
    minecraft = skills.get("minecraft", {}) if isinstance(skills, dict) else {}
    return str(minecraft.get("server_url") or DEFAULT_MOD_URL)


@router.websocket("/minecraft/console")
async def console(ws: WebSocket):
    """The dashboard console, relayed to the mod from here.

    The page cannot dial the mod itself once the dashboard is reached from
    another machine: the mod listens beside the game, which only this server reaches.
    """
    url = _mod_url()
    await ws.accept()
    try:
        mod = await websockets.connect(url, open_timeout=5, max_size=MOD_FRAME_MAX)
    except (OSError, asyncio.TimeoutError, websockets.InvalidURI, websockets.InvalidHandshake) as e:
        logger.info(f"Console could not reach the mod at {url}: {e}")
        await ws.close(code=1011, reason="the mod is not reachable")
        return

    async def page_to_mod() -> None:
        while True:
            await mod.send(await ws.receive_text())

    async def mod_to_page() -> None:
        async for message in mod:
            if isinstance(message, str):
                await ws.send_text(message)

    tasks = [asyncio.create_task(page_to_mod()), asyncio.create_task(mod_to_page())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        for result in await asyncio.gather(*tasks, return_exceptions=True):
            if isinstance(result, Exception) and not isinstance(
                    result, (WebSocketDisconnect, websockets.ConnectionClosed)):
                logger.warning(f"Console relay closed: {result}")
        await mod.close()
        try:
            await ws.close()
        except RuntimeError:
            pass
