"""Ears that run here on the CPU: TinyASR, Parakeet and SenseVoice, one class for all."""

import os
import time
from typing import Any, Callable, Dict, Iterable, Optional, Tuple

import numpy as np

from src.core import perf
from src.core.language import whisper_code
from src.interfaces.base_interfaces import STTInterface
from src.modules.STT import audio as sound
from src.modules.STT.heard import HeardLanguage
from src.utils.logger import get_logger

logger = get_logger("bea.stt.local")

# more threads than this and the encoder only takes cores from her voice
MOST_THREADS = 4


def _tinyasr(threads: int, language: Optional[str]) -> Any:
    from src.modules.STT.tinyasr import TinyASR
    return TinyASR(threads, language)


def _parakeet(threads: int, _: Optional[str]) -> Any:
    from src.modules.STT.parakeet import Parakeet
    return Parakeet(threads)


def _sense_voice(threads: int, _: Optional[str]) -> Any:
    from src.modules.STT.sense_voice import SenseVoice
    return SenseVoice(threads)


# id -> (how to load it, the languages it can be told)
MODELS: Dict[str, Tuple[Callable[[int, Optional[str]], Any], bool]] = {
    "tinyasr": (_tinyasr, True),
    "parakeet": (_parakeet, False),
    "sensevoice": (_sense_voice, True),
}


class LocalSTT(STTInterface):
    def __init__(self, config: Any, name: str, model: Any = None):
        self.config = config
        self.name = name
        load, self._takes_language = MODELS[name]
        self.heard = HeardLanguage()
        self.last_error: Optional[str] = None
        self.model = model
        self._warmed = False
        if model is None:
            started = time.monotonic()
            threads = min(MOST_THREADS, perf.physical_cores())
            try:
                self.model = load(threads, self._expected())
                if not getattr(self.model, "loading", False):
                    logger.info(f"{name} ready in {time.monotonic() - started:.1f}s, {threads} threads")
            except Exception as e:
                # she is still perfectly usable typed at
                self.last_error = str(e)
                logger.error(f"could not load {name}: {e}")

    def _expected(self) -> Optional[str]:
        """The language most turns are in, before any was heard: the pin, or hers."""
        return (whisper_code(getattr(self.config, "stt_language", ""))
                or whisper_code(getattr(self.config, "language", "")))

    def settle(self) -> None:
        """Waits for a model that gets ready on its own time, and drops one that cannot."""
        settle = getattr(self.model, "settle", None)
        if settle is None:
            return
        try:
            settle()
        except Exception as e:
            self.last_error, self.model = str(e), None

    def know(self, words: Iterable[str]) -> None:
        if self.model is not None:
            self.model.know(words)

    def warm(self) -> None:
        """Reads the model's pages in while the first person to talk is still talking.

        The first turn after a start took a hundred milliseconds more than the
        ones after it. Asked at every voice in the call, done once.
        """
        if self.model is None or self._warmed:
            return
        self._warmed = True
        try:
            self.model.hear(np.zeros(sound.SAMPLE_RATE, dtype=np.float32), None)
        except Exception as e:
            logger.debug(f"{self.name} could not be warmed: {e}")

    def transcribe(self, audio_path: str, language: Optional[str] = None) -> str:
        model = self.model
        if model is None:
            logger.error(f"{self.name} is not loaded.")
            return ""
        if not os.path.exists(audio_path):
            logger.error(f"Audio file not found at {audio_path}")
            return ""
        try:
            started = time.perf_counter()
            text, seconds = self._hear(model, audio_path, language)
            self.last_error = None
        except Exception as e:
            self.last_error = str(e)
            logger.error(f"{self.name} failed: {e}")
            return ""
        logger.info(f"{seconds:.1f}s heard in {(time.perf_counter() - started) * 1000:.0f} ms: "
                    f"'{text}'")
        return text

    def _hear(self, model: Any, path: str, language: Optional[str]) -> Tuple[str, float]:
        audio = sound.read(path)
        seconds = audio.size / sound.SAMPLE_RATE
        lean = getattr(model, "lean", None)
        if lean is not None:
            lean(self.heard.borrowed or self._expected())
        if not getattr(model, "knows_silence", False) and not sound.has_speech(audio):
            return "", seconds
        pin = None
        if self._takes_language:
            pin = self.heard.pin_for(whisper_code(language or self.config.stt_language), seconds)
        said = []
        for part in sound.windows(audio):
            text, spoken = model.hear(part, pin)
            said.append(text)
            if pin is None:
                self.heard.remember(spoken, part.size / sound.SAMPLE_RATE)
        return " ".join(text for text in said if text), seconds

    def status(self) -> dict:
        trouble = self.last_error or getattr(self.model, "trouble", "") or None
        return {"provider": self.name, "model": self.name, "device": "cpu",
                "loaded": self.model is not None,
                "loading": self.name if getattr(self.model, "loading", False) else "",
                "degraded": bool(trouble), "last_error": trouble}

    def reload_config(self, config: Any) -> None:
        self.config = config
        prepare = getattr(self.model, "prepare", None)
        if prepare is not None:
            prepare(self._expected())
