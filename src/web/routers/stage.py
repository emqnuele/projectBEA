"""The stage: what an OBS browser source draws, and what it is allowed to read."""

import asyncio
import json
from pathlib import Path
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse

from src.core.brain import AIVtuberBrain
from src.core.stage import base_clips, clip_files, clip_path, model_id, public_config
from src.modules.avatar import stage_files
from src.utils import aio
from src.web.deps import frontend_path, get_brain
from src.web.security.middleware import still_authorized

router = APIRouter(tags=["stage"])

KEEPALIVE_S = 15.0
# the page names the model by `model_id`, which changes with the file: that url never goes stale
IMMUTABLE = "private, max-age=31536000, immutable"


def _avatar_files(config) -> Dict[str, Path]:
    """Every image the avatar map names, keyed `mood/state`.

    The allow-list for the preview: an endpoint that served any path the query
    string asked for would read any file on the machine.
    """
    out: Dict[str, Path] = {}
    for mood, slots in (config.avatar_map or {}).items():
        for state, raw in (slots or {}).items():
            if raw:
                out[f"{mood}/{state}"] = Path(raw).resolve()
    return out


@router.get("/stage/config")
def stage_config(brain: AIVtuberBrain = Depends(get_brain)):
    """What the browser source needs to draw her. Never a secret."""
    return public_config(brain.config)


@router.get("/stage/model")
def stage_model(v: str = "", brain: AIVtuberBrain = Depends(get_brain)):
    """The .vrm the browser source draws.

    Served by the engine rather than by a path in the page, so the model can
    live anywhere on the machine without the browser needing file access.
    Asked for under its current `model_id`, the browser may keep it.
    """
    raw = (getattr(brain.config, "stage", {}) or {}).get("model_path")
    if not raw:
        raise HTTPException(status_code=404, detail="No model is configured")
    path = Path(raw).resolve()
    if not stage_files.is_model(path):
        raise HTTPException(status_code=404, detail="Configured, but not a .vrm on disk")
    # any other `v` is a page that has not caught up yet: what it gets must not outlive the answer
    headers = {"Cache-Control": IMMUTABLE} if v and v == model_id(raw) else None
    return FileResponse(path, media_type="model/gltf-binary", headers=headers)


@router.get("/stage/clips")
def stage_clips(brain: AIVtuberBrain = Depends(get_brain)):
    """The clips installed, by name, and whether each carries her or is a gesture."""
    bases = base_clips(brain.config)
    return [{"name": p.stem, "role": "base" if p.stem in bases else "gesture"}
            for p in clip_files(brain.config)]


@router.get("/stage/clips/{name}")
def stage_clip(name: str, brain: AIVtuberBrain = Depends(get_brain)):
    """One clip, .vrma or Mixamo .fbx, by the name `/stage/clips` listed."""
    # the name comes from a page: `clip_path` never walks out of the folder
    path = clip_path(brain.config, name)
    if path is None:
        raise HTTPException(status_code=404, detail=f"No behaviour called {name!r}")
    media = "model/gltf-binary" if path.suffix == ".vrma" else "application/octet-stream"
    return FileResponse(path, media_type=media)


@router.get("/stage/stream")
async def stage_stream(request: Request, brain: AIVtuberBrain = Depends(get_brain)):
    """Server-sent events for the browser source.

    A snapshot first, then patches. No backlog on purpose: OBS reloads a browser
    source whenever it is toggled, and replaying what already happened would
    have her act out the last minute of the stream a second time.
    """
    queue = brain.stage.subscribe()

    async def pump():
        yield f"data: {json.dumps({'type': 'snapshot', **brain.stage.snapshot()})}\n\n"
        try:
            while True:
                if await request.is_disconnected() or not still_authorized(request):
                    break
                try:
                    patch = await aio.wait_for(queue.get(), timeout=KEEPALIVE_S)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if patch.get("closed") or not still_authorized(request):
                    break
                yield f"data: {json.dumps({'type': 'patch', **patch})}\n\n"
        finally:
            brain.stage.unsubscribe(queue)

    return StreamingResponse(pump(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })


@router.get("/stage")
def stage_page():
    """The page you point an OBS Browser Source at."""
    page = frontend_path / "stage.html"
    if not page.is_file():
        raise HTTPException(
            status_code=404,
            detail="The stage page is not built. Run `uv run bea --install-node`.",
        )
    return FileResponse(page)


@router.get("/stage/preview")
def stage_preview(mood: str, state: str = "idle", brain: AIVtuberBrain = Depends(get_brain)):
    """One avatar image, for the preview in the dashboard."""
    path = _avatar_files(brain.config).get(f"{mood}/{state}")
    if path is None:
        raise HTTPException(status_code=404, detail="No image is mapped for that mood and state")
    if not stage_files.is_picture(path):
        raise HTTPException(status_code=404, detail="Mapped, but not an image or a clip on disk")
    return FileResponse(path)
