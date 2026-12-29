"""Ears that run here on onnxruntime: Parakeet and SenseVoice, one class for both."""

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


def _parakeet(threads: int) -> Any:
    from src.modules.STT.parakeet import Parakeet
    return Parakeet(threads)


def _sense_voice(threads: int) -> Any:
    from src.modules.STT.sense_voice import SenseVoice
    return SenseVoice(threads)


# id -> (how to load it, the languages it can be told)
MODELS: Dict[str, Tuple[Callable[[int], Any], bool]] = {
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
                self.model = load(threads)
                logger.info(f"{name} ready in {time.monotonic() - started:.1f}s, {threads} threads")
            except Exception as e:
                # she is still perfectly usable typed at
                self.last_error = str(e)
                logger.error(f"could not load {name}: {e}")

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
        if self.model is None:
            logger.error(f"{self.name} is not loaded.")
            return ""
        if not os.path.exists(audio_path):
            logger.error(f"Audio file not found at {audio_path}")
            return ""
        try:
            started = time.perf_counter()
            text, seconds = self._hear(audio_path, language)
            self.last_error = None
        except Exception as e:
            self.last_error = str(e)
            logger.error(f"{self.name} failed: {e}")
            return ""
        logger.info(f"{seconds:.1f}s heard in {(time.perf_counter() - started) * 1000:.0f} ms: "
                    f"'{text}'")
        return text

    def _hear(self, path: str, language: Optional[str]) -> Tuple[str, float]:
        audio = sound.read(path)
        seconds = audio.size / sound.SAMPLE_RATE
        if not sound.has_speech(audio):
            return "", seconds
        pin = None
        if self._takes_language:
            pin = self.heard.pin_for(whisper_code(language or self.config.stt_language), seconds)
        said = []
        for part in sound.windows(audio):
            text, spoken = self.model.hear(part, pin)
            said.append(text)
            if pin is None:
                self.heard.remember(spoken, part.size / sound.SAMPLE_RATE)
        return " ".join(text for text in said if text), seconds

    def status(self) -> dict:
        return {"provider": self.name, "model": self.name, "device": "cpu",
                "loaded": self.model is not None, "degraded": self.last_error is not None,
                "last_error": self.last_error}

    def reload_config(self, config: Any) -> None:
        self.config = config
