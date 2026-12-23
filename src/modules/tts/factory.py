"""The one place that knows how to build a voice.

Same shape as `avatar/factory.py` and `llm/factory.py`. It exists because the
engine was not the only thing that needed to build one: the diagnostic has to
build the *same* voice the engine would, or it is testing something else.

Which voice that is comes from `providers.voice_for`, not from each builder
reading its own field: the language policy lives in one place, and a builder is
only the two or three lines that hand an engine what it needs.

Imports live inside the builders, so choosing EdgeTTS never pays for loading
onnxruntime.
"""

from typing import Callable, Dict

from src.interfaces.base_interfaces import TTSInterface
from src.modules.tts import blend, providers
from src.utils.logger import get_logger

logger = get_logger("bea.tts.factory")

DEFAULT_BACKEND = providers.DEFAULT_PROVIDER


def _edge(config, voice: providers.Voice) -> TTSInterface:
    from src.modules.tts.edge_tts_wrapper import EdgeTTSWrapper
    return EdgeTTSWrapper(voice=voice.id, pitch=config.tts_pitch,
                          rate=config.tts_rate, volume=config.tts_volume)


def _kokoro(config, voice: providers.Voice) -> TTSInterface:
    from src.modules.tts.kokoro_tts_wrapper import KokoroTTSWrapper
    return KokoroTTSWrapper(model_path=config.kokoro_model,
                            voices_path=config.kokoro_voices_file,
                            voice=voice.id, speed=config.kokoro_speed,
                            lang=kokoro_language(config))


def _orpheus(config, voice: providers.Voice) -> TTSInterface:
    from src.modules.tts.orpheus_tts_wrapper import OrpheusTTSWrapper
    return OrpheusTTSWrapper(api_key=config.orpheus_key,
                             endpoint_url=config.orpheus_endpoint,
                             voice=voice.id)


def _openai_compat(config, voice: providers.Voice) -> TTSInterface:
    from src.modules.tts.openai_compat_tts import OpenAICompatTTSWrapper
    return OpenAICompatTTSWrapper(base_url=config.tts_compat_base_url,
                                  api_key=config.tts_compat_key,
                                  model=config.tts_compat_model,
                                  voice=voice.id, speed=config.tts_compat_speed)


def _supertonic(config, voice: providers.Voice) -> TTSInterface:
    from src.modules.tts.supertonic_tts import SupertonicTTSWrapper
    return SupertonicTTSWrapper(voice=voice.id, steps=config.supertonic_steps,
                                language=config.language)


def _piper(config, voice: providers.Voice) -> TTSInterface:
    from src.modules.tts.piper_tts import PiperTTSWrapper
    return PiperTTSWrapper(voice=voice.id)


def _hosted(service: str) -> Callable[..., TTSInterface]:
    def build(config, _voice: providers.Voice) -> TTSInterface:
        from src.modules.tts.hosted_tts import SERVICES, HostedTTSWrapper
        return HostedTTSWrapper(SERVICES[service], config)
    return build


BUILDERS: Dict[str, Callable[..., TTSInterface]] = {
    "edge": _edge,
    "kokoro": _kokoro,
    "orpheus": _orpheus,
    "openai_compat": _openai_compat,
    "supertonic": _supertonic,
    "piper": _piper,
    "elevenlabs": _hosted("elevenlabs"),
    "cartesia": _hosted("cartesia"),
    "deepgram": _hosted("deepgram"),
    "gemini": _hosted("gemini"),
}


def kokoro_language(config) -> str:
    """Which language Kokoro phonemises in, derived rather than configured.

    `kokoro_lang` is still read, because a config.json that set it meant it —
    but only as the fallback. The voice is the better answer: `if_sara` is
    Italian whatever the field says, and the two drifting apart is how the
    engine ended up reading Italian with an English phonemiser.
    """
    kokoro = providers.PROVIDERS["kokoro"]
    voice = providers.voice_for_provider(config, kokoro)
    spoken = providers.language_of(kokoro, voice.id)
    if spoken == providers.AUTO:
        spoken = getattr(config, "language", "")
    if spoken == "en" and blend.main_voice(voice.id).startswith("b"):
        # a british voice read with american phonemes loses its accent
        return "en-gb"
    return providers.engine_language(kokoro, spoken) \
        or str(getattr(config, "kokoro_lang", "") or "en-us")


def backend_name(config) -> str:
    """The configured engine, or the default when it is not one we have."""
    name = getattr(config, "tts_provider", DEFAULT_BACKEND)
    if name in BUILDERS:
        return name
    # a typo in config.json must not leave her mute for a whole stream
    logger.warning(
        f"Unknown TTS provider {name!r}; falling back to {DEFAULT_BACKEND!r}. "
        f"Valid: {', '.join(sorted(BUILDERS))}."
    )
    return DEFAULT_BACKEND


def build_engine(config, name: str) -> TTSInterface:
    """The engine of that name, as this config sets it up. Loads its weights."""
    provider = providers.PROVIDERS[name]
    voice = providers.voice_for_provider(config, provider)
    engine = BUILDERS[name](config, voice)
    logger.info(f"TTS backend: {name}, voice {voice.id!r}.")
    return engine


def build_tts(config) -> TTSInterface:
    """Her voice: the configured engine, inside everything that makes it hers."""
    from src.modules.tts.styled import StyledVoice

    name = backend_name(config)
    voice = StyledVoice(config, name, build_engine(config, name), build_engine)
    for warning in providers.warnings(config):
        logger.warning(warning)
    return voice
