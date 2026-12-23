"""Everything the settings screens read and write.

Two shapes reach the same place: the dashboard's single save posts the whole
config, and each schema-rendered section posts only itself. Both are validated
against declared rules before anything is applied, and both send secrets to
`.env` rather than to config.json, which strips them.
"""

import base64
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.core import language
from src.core import secrets as secret_store
from src.core.agent.registry import BACKGROUND, MIND, ModelRegistry
from src.core.brain import AIVtuberBrain
from src.core.config import MASK, SECRET_ENV_VARS, SECRET_SKILL_FIELDS
from src.core.config_write import WriteRejected, plan_config, section_secrets
from src.core.expression import outlets
from src.core.settings_schema import ValidationError, describe, plan_section, write_section
from src.core.settings_schema import restart_needed as _restart_needed
from src.core.settings_schema import section as _section
from src.modules.STT import vocabulary
from src.modules.STT.providers import PROVIDERS as TRANSCRIBERS
from src.modules.tts import providers as tts_providers
from src.modules.tts.audition import Audition, tried
from src.modules.tts.effects import PRESETS
from src.modules.tts.styles import own_styles
from src.setup.env_file import UnwritableValue
from src.utils.logger import get_logger
from src.web.deps import get_brain

logger = get_logger("bea.web.settings")

router = APIRouter(tags=["settings"])

# long enough to tell two voices apart: a question, a name, something to feel
STUDIO_LINES = {
    "en": "Hey, you came back! I was starting to think you had forgotten about me.",
    "it": "Ehi, sei tornato! Cominciavo a pensare che ti fossi dimenticato di me.",
    "ja": "おかえり！わたしのこと、忘れちゃったのかと思ったよ。",
    "es": "¡Eh, has vuelto! Empezaba a pensar que te habías olvidado de mí.",
    "fr": "Hé, te revoilà ! Je commençais à croire que tu m'avais oubliée.",
    "de": "Hey, du bist wieder da! Ich dachte schon, du hättest mich vergessen.",
    "pt": "Ei, você voltou! Eu já estava achando que você tinha me esquecido.",
    "zh": "嘿，你回来啦！我还以为你把我忘了呢。",
    "ko": "어, 돌아왔네! 나를 잊어버린 줄 알았잖아.",
}


class ConfigUpdateRequest(BaseModel):
    config: Dict[str, Any]


def store_secrets(values: Dict[str, str]) -> List[str]:
    """Secrets to `.env`, the only place they survive a restart.

    Called before anything is applied: an unwritable `.env` has to fail the
    whole save, rather than leave a token live until the next start drops it.
    """
    if not values:
        return []
    try:
        return secret_store.persist(values)
    except UnwritableValue as e:
        raise HTTPException(status_code=422, detail=f"Nothing was saved: {e}.") from e
    except OSError as e:
        raise HTTPException(
            status_code=500,
            detail=f"Nothing was saved: the secrets could not be written to .env ({e.strerror}).",
        ) from e


@router.get("/config")
def get_config(brain: AIVtuberBrain = Depends(get_brain)):
    return brain.config.public_dict()


# async like the section save: the reload rebuilds avatar ports that live on the loop
@router.post("/config")
async def update_config(request: ConfigUpdateRequest, brain: AIVtuberBrain = Depends(get_brain)):
    try:
        plan = plan_config(brain.config, request.config)
    except WriteRejected as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    stored = store_secrets(plan.secrets)
    plan.apply(brain.config)
    brain.config.save_to_file()
    brain.reload_configuration()
    await brain.apply_outlets()

    msg = "Configuration updated."
    if plan.restart_required:
        msg += " RESTART REQUIRED to apply new provider settings."

    return {
        "status": "success",
        "message": msg,
        "restart_required": plan.restart_required,
        "secrets_written_to_env": stored,
        # saved either way: a combination that cannot work is the owner's to
        # make, and `suggested` is what would put it back in step
        "warnings": list(plan.warnings),
        "suggested": plan.suggested,
    }


@router.get("/voices")
def get_voices():
    """The voice engines and the languages they speak, from the one table.

    Served rather than duplicated in the dashboard: the menu, the setup wizard
    and the engine each used to carry their own copy, which is how the language
    picker offered `jp` to a transcriber that has never accepted it.
    """
    return {
        "languages": [{"code": code, "label": label}
                      for code, label in language.options()],
        "providers": [_voice_provider(p) for p in tts_providers.PROVIDERS.values()],
        "presets": PRESETS,
        # what the studio says until something else is written
        "lines": STUDIO_LINES,
    }


class TakeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=400)
    # the ones on the screen, saved or not
    settings: Dict[str, Any] = Field(default_factory=dict)
    mood: str = Field(default="", max_length=40)


_audition = Audition()


@router.post("/voices/take")
async def make_take(request: TakeRequest, brain: AIVtuberBrain = Depends(get_brain)):
    """A line in a voice being tried, for the browser to play. Nothing is saved."""
    try:
        config = tried(brain.config, request.settings)
    except WriteRejected as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    try:
        take = await _audition.take(config, request.text, request.mood)
    except Exception as e:
        logger.warning(f"a take in {config.tts_provider} failed: {e}")
        return {"ok": False, "error": str(e)[:300] or "The voice engine failed."}
    return {"ok": True, "audio": base64.b64encode(take.wav).decode(),
            "seconds": round(take.seconds, 2), "ms": take.ms, "loaded_ms": take.loaded_ms}


def _voice_provider(p: tts_providers.VoiceProvider) -> Dict[str, Any]:
    voices = [{"id": v.id, "label": v.label, "language": v.language} for v in p.voices]
    if p.id == "supertonic":
        # the styles somebody dropped in data/voices are voices like the others
        voices += [{"id": name, "label": name, "language": language.AUTO} for name in own_styles()]
    return {
        "id": p.id, "label": p.label, "blurb": p.blurb,
        "voice_field": p.voice_field, "voices": voices,
        "languages": list(tts_providers.languages(p)),
        "open_catalogue": p.open_catalogue, "any_language": p.any_language,
        "multilingual": bool(p.multilingual), "blends": p.blends,
        "has_catalogue": p.has_catalogue,
        "local": p.local, "needs_key": p.needs_key,
        "key_field": p.key_field, "url_field": p.url_field,
        "quality": p.quality, "megabytes": p.megabytes, "licence": p.licence,
        "knobs": [{"field": k.field, "label": k.label, "kind": k.kind, "help": k.help,
                   "min": k.minimum, "max": k.maximum, "step": k.step,
                   "options": list(k.options)} for k in p.knobs],
    }


@router.get("/ears")
def get_ears(brain: AIVtuberBrain = Depends(get_brain)):
    """The transcribers, from the one table, and how hers is doing."""
    status = getattr(brain.stt, "status", None)
    return {
        "providers": [{
            "id": row.id, "label": row.label, "blurb": row.blurb, "local": row.local,
            "languages": list(row.languages), "any_language": not row.languages,
            "needs_key": bool(row.key_field) and not row.key_optional,
            "key_field": row.key_field, "url_field": row.url_field,
            "models": list(row.models), "open_models": row.open_models,
            "vocabulary": row.vocabulary, "megabytes": row.megabytes, "licence": row.licence,
        } for row in TRANSCRIBERS.values()],
        "status": status() if status is not None else None,
        # what she listens for without being told
        "known": vocabulary.of(brain.config),
    }


@router.get("/voices/{provider}/account")
def account_voices(provider: str, brain: AIVtuberBrain = Depends(get_brain)):
    """The voices this account holds, asked of the service itself with the stored key."""
    row = tts_providers.PROVIDERS.get(provider)
    if row is None or not row.has_catalogue:
        raise HTTPException(status_code=404, detail=f"{provider} has no list of voices")
    from src.modules.tts.hosted_tts import SERVICES, HostedTTSWrapper

    if not getattr(brain.config, row.key_field, None):
        return {"voices": [], "error": "Save the API key first."}
    try:
        return {"voices": HostedTTSWrapper(SERVICES[provider], brain.config).catalogue(), "error": ""}
    except Exception as e:
        logger.warning(f"could not list the {provider} voices: {e}")
        return {"voices": [], "error": str(e)[:300]}


@router.get("/settings")
def get_settings(brain: AIVtuberBrain = Depends(get_brain)):
    return describe(brain.config)


@router.get("/settings/{key}")
def get_settings_section(key: str, brain: AIVtuberBrain = Depends(get_brain)):
    data = describe(brain.config)
    for block in data["sections"]:
        if block["key"] == key:
            if key == "models":
                spec = ModelRegistry(brain.config).fallback()
                block["fallbacks"] = {MIND: spec, BACKGROUND: spec}
            return block
    raise HTTPException(status_code=404, detail=f"Unknown settings section: {key}")


@router.post("/settings/{key}")
async def update_settings_section(
    key: str, payload: Dict[str, Any], brain: AIVtuberBrain = Depends(get_brain)
):
    try:
        sec = _section(key)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=f"Unknown settings section: {key}") from e

    try:
        changed = plan_section(brain.config, key, payload)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    stored = store_secrets(section_secrets(key, changed))
    write_section(brain.config, key, changed)
    brain.config.save_to_file()

    # a platform's on/off switch is the skill registry's business: it starts and
    # stops a live connection, which a config reload does not do
    if sec.toggleable and "enabled" in changed:
        try:
            await brain.set_skill_enabled(key, bool(changed["enabled"]))
        except Exception as e:
            logger.error(f"Toggling {key} failed: {e}")

    brain.reload_configuration()
    if key == outlets.KEY:
        await brain.apply_outlets()

    return {
        "status": "success",
        # write only: what was typed is not read back
        "changed": {name: MASK if f"{key}.{name}" in SECRET_ENV_VARS and value else value
                    for name, value in changed.items()},
        "secrets_written_to_env": stored,
        "restart_required": _restart_needed(key, changed),
    }


@router.get("/secrets")
def secrets_state(brain: AIVtuberBrain = Depends(get_brain)):
    """Which secrets are set — never their values.

    `public_dict()` strips them entirely, so the UI could not tell a missing key
    from a stored one and every field looked empty.
    """
    config = brain.config
    state = {key: bool(getattr(config, key, None)) for key in config.SECRET_KEYS}
    for skill_key, field_name in SECRET_SKILL_FIELDS:
        state[f"{skill_key}.{field_name}"] = bool(config.skills.get(skill_key, {}).get(field_name))
    return state


@router.get("/audio/devices")
def audio_devices():
    """Output devices by name, which is what the choice is stored as: positions move when things are plugged in."""
    try:
        from src.core.expression.player import output_devices

        return output_devices()
    except Exception as e:
        logger.warning(f"Could not enumerate audio devices: {e}")
        return []
