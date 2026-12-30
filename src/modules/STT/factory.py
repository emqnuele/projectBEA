"""The one place that knows how to build her ears.

`None` is a valid answer: she is perfectly usable typed
at, and a transcriber nobody configured should not be a startup error.
"""

from typing import Callable, Dict, Optional

from src.core import language as language_module
from src.interfaces.base_interfaces import STTInterface
from src.modules.STT.ears import Ears
from src.modules.STT.providers import PROVIDERS, warnings
from src.utils.logger import get_logger

logger = get_logger("bea.stt.factory")


def _groq(config) -> STTInterface:
    from src.modules.STT.groq_stt import GroqSTT
    return GroqSTT(config)


def _openrouter(config) -> STTInterface:
    from src.modules.STT.openrouter_stt import OpenRouterSTT
    return OpenRouterSTT(config)


def _faster_whisper(config) -> STTInterface:
    from src.modules.STT.faster_whisper_stt import FasterWhisperSTT
    return FasterWhisperSTT(config)


def _openai_compat(config) -> STTInterface:
    from src.modules.STT.openai_compat_stt import OpenAICompatSTT
    return OpenAICompatSTT(config)


def _local(name: str) -> Callable[..., STTInterface]:
    def build(config) -> STTInterface:
        from src.modules.STT.local_stt import LocalSTT
        return LocalSTT(config, name)
    return build


def _hosted(name: str) -> Callable[..., STTInterface]:
    def build(config) -> STTInterface:
        from src.modules.STT.hosted_stt import HostedSTT
        return HostedSTT(config, name)
    return build


BUILDERS: Dict[str, Callable[..., STTInterface]] = {
    "tinyasr": _local("tinyasr"),
    "parakeet": _local("parakeet"),
    "sensevoice": _local("sensevoice"),
    "openai": _hosted("openai"),
    "deepgram": _hosted("deepgram"),
    "elevenlabs": _hosted("elevenlabs"),
    "mistral": _hosted("mistral"),
    "groq": _groq,
    "openrouter": _openrouter,
    "faster_whisper": _faster_whisper,
    "openai_compat": _openai_compat,
}

# providers that run on this machine, so nothing above should look for a key
LOCAL = frozenset(row.id for row in PROVIDERS.values() if row.local)

# providers whose endpoint and key are the transcriber's own, not the mind's
# provider of the same name
OWN_ENDPOINT = frozenset({"openai_compat"})


def build_engine(config, name: str) -> STTInterface:
    """One transcriber, bare."""
    return BUILDERS[name](config)


def build_stt(config) -> Optional[STTInterface]:
    """Her ears, or None when she is not set up to have any."""
    name = getattr(config, "stt_provider", "") or ""
    if not name:
        return None
    if name not in BUILDERS:
        logger.warning(f"Unknown STT provider {name!r}; she will not hear voice input. "
                       f"Valid: {', '.join(sorted(BUILDERS))}.")
        return None
    stt = Ears(config, name, build_engine(config, name), build_engine)
    # said out loud because it is the setting that decides whether she hears
    # anything usable, and the only one nothing else would ever mention: a
    # transcriber pinned to the wrong language does not fail, it translates
    pinned = language_module.named(getattr(config, "stt_language", ""))
    logger.info(f"STT backend: {name}, listening in "
                + (f"{pinned.english_name} ({pinned.code})" if pinned
                   else "whatever language it hears"))
    for warning in warnings(config):
        logger.warning(warning)
    return stt
