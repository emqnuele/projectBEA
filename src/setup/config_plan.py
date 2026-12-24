"""Turning wizard answers into the two files the engine actually reads.

Pure on purpose: the interactive half in `wizard.py` only collects a dict, and
everything that decides what lands in config.json or `.env` lives here, where a
test can reach it without a terminal.
"""

from typing import Any, Dict

from src.core import presets
from src.core.config import SECRET_ENV_VARS
from src.core.expression import outlets
from src.modules.STT.factory import OWN_ENDPOINT as STT_OWN_ENDPOINT
from src.modules.STT.providers import PROVIDERS as TRANSCRIBERS
from src.modules.tts.providers import PROVIDERS, for_config, plan_for_language

# provider -> (config field for the key, env var the engine reads it from)
PROVIDER_KEYS = {
    "openrouter": ("openrouter_key", "OPENROUTER_API_KEY"),
    "openai": ("openai_key", "OPENAI_API_KEY"),
    "groq": ("groq_key", "GROQ_API_KEY"),
    "google": ("google_key", "GOOGLE_API_KEY"),
    "claude": ("claude_key", "ANTHROPIC_API_KEY"),
    "openai_compat": ("openai_compat_key", "OPENAI_COMPAT_API_KEY"),
    "anthropic_compat": ("anthropic_compat_key", "ANTHROPIC_COMPAT_API_KEY"),
    "local": ("local_key", "LOCAL_API_KEY"),
}

# provider -> (config field for the model, a default that exists today).
# brought-your-own endpoints have no default: the owner names the model.
PROVIDER_MODELS = {
    "openrouter": ("openrouter_model", "deepseek/deepseek-v4-flash"),
    "openai": ("openai_model", "gpt-5"),
    "groq": ("groq_model", "openai/gpt-oss-120b"),
    "google": ("google_model", "gemini-3.8-flash"),
    "claude": ("claude_model", "claude-sonnet-5"),
    "openai_compat": ("openai_compat_model", ""),
    "anthropic_compat": ("anthropic_compat_model", ""),
    "local": ("local_model", "qwen3:8b"),
}

# providers whose endpoint the owner brings: config field for its url
PROVIDER_URLS = {
    "openai_compat": "openai_compat_base_url",
    "anthropic_compat": "anthropic_compat_base_url",
    "local": "local_base_url",
}

# default urls worth offering blind; the local one is ollama's, lm studio's
# is one paste away
PROVIDER_URL_DEFAULTS = {
    "openai_compat": "",
    "anthropic_compat": "",
    "local": "http://localhost:11434/v1",
}

LOCAL_URLS = {
    "ollama": "http://localhost:11434/v1",
    "lm studio": "http://localhost:1234/v1",
}

# secrets that belong to a skill rather than to a provider
SKILL_SECRETS = {
    "discord": "DISCORD_TOKEN",
    "telegram": "TELEGRAM_TOKEN",
    "twitch": "TWITCH_OAUTH_TOKEN",
    "donations": "DONATION_SECRET",
}

# every capability the wizard can arm, in the order it asks about them
PLATFORM_SKILLS = ("discord", "telegram", "twitch", "youtube", "minecraft", "donations")


def apply_answers(config, answers: Dict[str, Any]):
    """Fold the wizard's answers into `config`, leaving everything else alone.

    Secrets are set on the in-memory config so a connection test right after
    setup works; `save_to_file` drops them again on the way to disk.
    """
    provider = answers["llm_provider"]
    key_field, _ = PROVIDER_KEYS[provider]
    model_field, default_model = PROVIDER_MODELS[provider]

    config.llm_provider = provider
    setattr(config, model_field, answers.get("llm_model") or default_model)
    if answers.get("llm_key"):
        setattr(config, key_field, answers["llm_key"])

    url_field = PROVIDER_URLS.get(provider)
    if url_field and answers.get("llm_base_url"):
        setattr(config, url_field, answers["llm_base_url"])

    # an empty pool falls back to llm_provider, which is what a fresh setup wants
    config.models = {**(config.models or {}), "mind": [], "background": []}

    if answers.get("stt_provider"):
        config.stt_provider = answers["stt_provider"]
    if answers.get("stt_model"):
        config.stt_model = answers["stt_model"]
    if answers.get("stt_compat_base_url"):
        config.stt_compat_base_url = answers["stt_compat_base_url"]

    # the language the wizard asked about, which it used to throw away: it was
    # only ever a heading over the voice menu, so every install transcribed and
    # answered in English no matter what was picked
    if answers.get("language"):
        config.language = answers["language"]
        # someone who named the language they speak has answered what to hear too
        config.stt_language = answers["language"]

    # a setup that never asked about a voice has nothing to say about which one
    if answers.get("voice") != "none":
        config.tts_provider = answers.get("tts_provider", "edge")
    if answers.get("tts_voice"):
        config.tts_voice = answers["tts_voice"]
    if answers.get("kokoro_voice"):
        config.kokoro_voice = answers["kokoro_voice"]
    if answers.get("voice_id"):
        setattr(config, for_config(config).voice_field, answers["voice_id"])

    # whatever the chosen engine still needs to be told about the language —
    # kokoro's phonemiser, and a voice for an engine the wizard did not ask one
    # for. Decided in one place for every engine: see modules/tts/providers.py
    for field_name, value in plan_for_language(config, config.language).items():
        setattr(config, field_name, value)

    if answers.get("orpheus_endpoint"):
        config.orpheus_endpoint = answers["orpheus_endpoint"]
    if answers.get("orpheus_voice"):
        config.orpheus_voice = answers["orpheus_voice"]
    for name in ("tts_compat_base_url", "tts_compat_model", "tts_compat_voice"):
        if answers.get(name):
            setattr(config, name, answers[name])
    if answers.get("audio_device") is not None:
        # by name: a monitor or a headset plugged in later moves every position along
        config.audio_device = answers["audio_device"]
        config.audio_device_id = None

    stage = answers.get("stage")
    if stage:
        # merged, not replaced: the wizard asks about the two choices and the one
        # or two knobs they imply, never about every key in the block
        config.stage = {**config.stage, **stage}

    obs = answers.get("obs")
    if obs:
        config.obs_host = obs.get("host", config.obs_host)
        config.obs_port = obs.get("port", config.obs_port)
        config.obs_password = obs.get("password", config.obs_password)
        config.obs_avatar_source = obs.get("avatar_source", config.obs_avatar_source)
        config.obs_text_source = obs.get("text_source", config.obs_text_source)

    # every platform skill is decided here, so an unchecked one is turned off
    # rather than left however a previous run happened to leave it
    chosen = answers.get("skills", {})
    for name in PLATFORM_SKILLS:
        block = config.skills.setdefault(name, {})
        settings = chosen.get(name)
        block["enabled"] = settings is not None
        if settings:
            block.update({k: v for k, v in settings.items() if k != "token"})

    if answers.get("voice") in presets.VOICES:
        config.skills.setdefault(outlets.KEY, {}).update(presets.VOICES[answers["voice"]])
    # last: a preset has its own opinion on the skills above
    preset = presets.find(answers.get("preset", ""))
    if preset is not None:
        presets.configure(config, preset, answers.get("voice", ""))

    return config


def env_updates(answers: Dict[str, Any]) -> Dict[str, str]:
    """The secrets from `answers`, keyed by the env var the engine reads."""
    updates: Dict[str, str] = {}

    _, env_var = PROVIDER_KEYS[answers["llm_provider"]]
    if answers.get("llm_key"):
        updates[env_var] = answers["llm_key"]

    # voice input may use a provider the mind does not, so it carries its own key
    # — a local transcriber has none, and is not in PROVIDER_KEYS at all
    stt = answers.get("stt_provider")
    if stt in STT_OWN_ENDPOINT:
        if answers.get("stt_key"):
            updates["STT_COMPAT_API_KEY"] = answers["stt_key"]
    elif stt in TRANSCRIBERS and answers.get("stt_key"):
        updates[SECRET_ENV_VARS[TRANSCRIBERS[stt].key_field]] = answers["stt_key"]

    if answers.get("orpheus_key"):
        updates["ORPHEUS_API_KEY"] = answers["orpheus_key"]
    if answers.get("orpheus_endpoint"):
        updates["ORPHEUS_ENDPOINT"] = answers["orpheus_endpoint"]
    if answers.get("tts_compat_key"):
        updates["TTS_COMPAT_API_KEY"] = answers["tts_compat_key"]
    if answers.get("voice_key"):
        provider = PROVIDERS[answers["tts_provider"]]
        updates[SECRET_ENV_VARS[provider.key_field]] = answers["voice_key"]

    for name, settings in answers.get("skills", {}).items():
        env_var = SKILL_SECRETS.get(name)
        if env_var and settings.get("token"):
            updates[env_var] = settings["token"]

    return updates
