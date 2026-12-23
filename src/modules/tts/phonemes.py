"""espeak-ng, for the engines that read phonemes rather than letters.

The library and its data come with Kokoro's package, so nothing has to be
installed on the system. It keeps its state in globals: two threads inside it
at once hand each other's phonemes back, which is why there is one lock and
why it is the one Kokoro already takes.
"""

import os
import threading
from typing import Any, Dict

from src.utils.logger import get_logger

logger = get_logger("bea.tts.phonemes")

# a voice names its language the way espeak-ng used to
RENAMED = {"fr": "fr-fr", "pt": "pt-br", "en": "en-us"}

_backends: Dict[str, Any] = {}
_ready = False


def _lock() -> threading.Lock:
    try:
        from kokoro_onnx.tokenizer import _espeak_lock

        return _espeak_lock
    except ImportError:
        return _own_lock


_own_lock = threading.Lock()


def _backend(language: str) -> Any:
    global _ready
    from phonemizer.backend import EspeakBackend
    from phonemizer.backend.espeak.wrapper import EspeakWrapper

    if not _ready:
        import espeakng_loader

        EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
        EspeakWrapper.set_library(os.getenv("PHONEMIZER_ESPEAK_LIBRARY")
                                  or espeakng_loader.get_library_path())
        _ready = True
    if language not in _backends:
        _backends[language] = EspeakBackend(
            language, preserve_punctuation=True, with_stress=True,
            language_switch="remove-flags")
    return _backends[language]


def phonemize(text: str, language: str) -> str:
    """The line in IPA, stressed, with its punctuation where it was."""
    with _lock():
        return _backend(RENAMED.get(language, language)).phonemize([text], strip=True)[0]
