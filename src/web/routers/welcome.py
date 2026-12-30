"""The first run, in the browser: what she calls you, and a mind to think with.

Everything the terminal wizard asks has a default that works except one thing,
the key of a model. So that is the only question that has to be answered here,
and it is checked by using it before anything is saved: a key found wrong in
the first conversation looks like a broken program.

Nothing here is a second settings screen. What was chosen before is left as it
is, and every field it writes is one the settings show.
"""

import asyncio
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.core import language
from src.core.brain import AIVtuberBrain
from src.core.stage import clips_dir
from src.modules.avatar import catalog, library
from src.modules.llm import keycheck
from src.modules.llm.providers import PROVIDERS, get
from src.modules.STT import tinyasr
from src.modules.STT.providers import PROVIDERS as TRANSCRIBERS
from src.modules.tts.providers import plan_for_language
from src.utils.logger import get_logger
from src.web.deps import get_brain
from src.web.routers.library import DOWNLOADS
from src.web.routers.settings import store_secrets
from src.web.routers.status import can_hear, can_think

logger = get_logger("bea.web.welcome")

router = APIRouter(prefix="/first-run", tags=["welcome"])

# who transcribes with the same key that thinks
SAME_KEY_EARS = {"openrouter": "openrouter", "groq": "groq", "openai": "openai"}

OLLAMA = "http://127.0.0.1:11434"
OLLAMA_TIMEOUT_S = 0.8

_dressing: set = set()


class You(BaseModel):
    language: str = Field("", max_length=40)
    owner: Optional[str] = Field(None, max_length=60)


class Mind(BaseModel):
    provider: str = Field("", max_length=40)
    key: str = Field("", max_length=1000)
    model: str = Field("", max_length=200)
    base_url: str = Field("", max_length=300)


def _ollama_models() -> Optional[List[str]]:
    """What a local Ollama can think with. None when there is no Ollama here."""
    import requests

    with requests.Session() as http:
        http.trust_env = False
        try:
            said = http.get(f"{OLLAMA}/api/tags", timeout=OLLAMA_TIMEOUT_S).json()
        except (requests.RequestException, ValueError):
            return None
    models = said.get("models") if isinstance(said, dict) else None
    names = [str(m.get("name", "")) for m in models or [] if isinstance(m, dict)]
    # an embedding model answers no one
    return [n for n in names if n and "embed" not in n]


@router.get("")
def first_run(brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    config = brain.config
    needed = not can_think(brain)
    return {
        "needed": needed,
        "provider": getattr(config, "llm_provider", ""),
        "language": language.resolve(getattr(config, "language", "")),
        "owner": str((getattr(config, "persona", None) or {}).get("owner") or ""),
        "languages": [{"code": code, "label": label} for code, label in language.options()
                      if code != language.AUTO],
        "providers": {p.id: {"model": getattr(config, p.model_field, "") or p.default_model}
                      for p in PROVIDERS.values()},
        # asked only while it matters: it is a request to another program
        "local_models": _ollama_models() if needed else None,
    }


@router.get("/local")
def on_this_computer() -> Dict[str, Any]:
    return {"models": _ollama_models()}


@router.post("/you")
async def about_you(you: You, brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    """The language and the name. Her body starts travelling here, so it is there by the end."""
    config = brain.config
    code = language.resolve(you.language)
    if code != language.AUTO:
        config.language = config.stt_language = code
        for name, value in plan_for_language(config, code).items():
            setattr(config, name, value)
    if you.owner is not None:
        config.persona = {**(config.persona or {}), "owner": you.owner.strip()}
    await _saved(brain)
    _dress(brain)
    return {"status": "success"}


@router.post("/mind")
async def a_mind(mind: Mind, brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    """Tries the key, and only then keeps it."""
    key = keycheck.clean(mind.key)
    preset = get(mind.provider) or get(keycheck.provider_of(key) or "")
    if preset is None:
        raise HTTPException(status_code=422, detail="Say which service the key is from.")
    belongs_to = keycheck.provider_of(key)
    if belongs_to and preset.needs_key and belongs_to != preset.id:
        # the page of one service, the key of another: it says whose it is by itself
        preset = PROVIDERS[belongs_to]
        mind = Mind(provider=preset.id, key=key, model="", base_url="")

    config = brain.config
    model = mind.model.strip() or getattr(config, preset.model_field, "") or preset.default_model
    if preset.needs_key and not key:
        key = getattr(config, preset.key_field, "") or ""
    verdict = await keycheck.check(config, preset.id, key, model, mind.base_url.strip())
    if not verdict.usable:
        return {"ok": False, "outcome": verdict.outcome, "message": verdict.message,
                "detail": verdict.detail, "provider": preset.id}

    if key:
        await asyncio.to_thread(store_secrets, {preset.key_field: key})
        setattr(config, preset.key_field, key)
    if preset.url_field and mind.base_url.strip():
        setattr(config, preset.url_field, mind.base_url.strip())
    config.llm_provider = preset.id
    setattr(config, preset.model_field, model)
    _forget_unusable_pools(config, preset.id)
    ears = SAME_KEY_EARS.get(preset.id)
    if ears and not can_hear(config):
        config.stt_provider, config.stt_model = ears, ""
    await _saved(brain)
    _dress(brain)
    return {"ok": True, "outcome": verdict.outcome, "message": verdict.message,
            "provider": preset.id, "model": model, "ready": can_think(brain)}


def _forget_unusable_pools(config: Any, provider: str) -> None:
    """A pool that names another service would go on asking the one with no key."""
    models = dict(config.models or {})
    for role in ("mind", "background"):
        named = [spec for spec in models.get(role) or [] if spec]
        if not any(spec.split(":", 1)[0] == provider for spec in named):
            models[role] = []
    config.models = models


# the local ears that know a language best, for its size; whisper knows the rest
LOCAL_EARS = ("tinyasr", "parakeet", "sensevoice", "faster_whisper")
WHISPER_MB = 500


def _local_ears(config: Any) -> Tuple[str, int]:
    """The transcriber for this machine, and what it weighs. No key involved."""
    spoken = language.whisper_code(getattr(config, "stt_language", "")) or "en"
    name = next(name for name in LOCAL_EARS
                if (name != "tinyasr" or tinyasr.supported()) and (
                    not TRANSCRIBERS[name].languages or spoken in TRANSCRIBERS[name].languages))
    return name, TRANSCRIBERS[name].megabytes or WHISPER_MB


@router.get("/ears")
def ears(brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    status = getattr(brain.stt, "status", None)
    _, megabytes = _local_ears(brain.config)
    said = status() if status is not None else {}
    return {"ready": can_hear(brain.config) and not said.get("loading"),
            "loading": bool(said.get("loading")), "error": str(said.get("error") or ""),
            "megabytes": megabytes}


@router.post("/ears", status_code=202)
async def give_her_ears(brain: AIVtuberBrain = Depends(get_brain)) -> Dict[str, Any]:
    """Hearing that asks for no key, downloaded once in the background."""
    config = brain.config
    if can_hear(config):
        return {"provider": config.stt_provider}
    config.stt_provider, config.stt_model = _local_ears(config)[0], ""
    await _saved(brain)
    return {"provider": config.stt_provider}


async def _saved(brain: AIVtuberBrain) -> None:
    await asyncio.to_thread(brain.config.save_to_file)
    brain.reload_configuration()


# --- her body -----------------------------------------------------------------


def _needs_a_body(config: Any) -> bool:
    stage = getattr(config, "stage", None) or {}
    # a model of theirs, vtube studio or pictures on the stage: chosen already
    if stage.get("model_path") or stage.get("avatar_backend") not in (None, "", "png"):
        return False
    if stage.get("png_render") == "stage":
        return False
    folder = library.models_dir(config)
    default = {a.filename for a in catalog.CATALOG if a.default}
    # one that is on disk and not in use was put away by somebody
    return not any(p.name not in default for p in folder.glob("*.vrm")) if folder.is_dir() else True


def _dress(brain: AIVtuberBrain) -> None:
    """The free body, fetched and put on in the background. Failing it costs nothing else."""
    if _dressing or not _needs_a_body(brain.config):
        return
    task = asyncio.get_running_loop().create_task(_fetch_and_wear(brain))
    _dressing.add(task)
    task.add_done_callback(_dressing.discard)


async def _fetch_and_wear(brain: AIVtuberBrain, patience_s: float = 1800.0) -> None:
    config = brain.config
    assets = [a for a in catalog.CATALOG if a.default]
    folders = {a.id: library.models_dir(config) if a.kind == "model" else clips_dir(config)
               for a in assets}
    for asset in assets:
        DOWNLOADS.start(asset, folders[asset.id])
    until = time.monotonic() + patience_s
    while time.monotonic() < until:
        jobs = DOWNLOADS.snapshot()
        states = {a.id: jobs.get(a.id, {}).get("state") for a in assets}
        if "running" not in states.values():
            break
        await asyncio.sleep(0.25)
    else:
        return
    model = next(a for a in assets if a.kind == "model")
    path: Path = folders[model.id] / model.filename
    if states.get(model.id) != "done" or not _needs_a_body(config):
        logger.warning("Her body could not be fetched; the companion screen offers it again.")
        return
    config.stage = {**(config.stage or {}), "model_path": str(path)}
    await asyncio.to_thread(config.save_to_file)
    brain.reload_stage()
