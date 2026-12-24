
from __future__ import annotations

import os
import threading
from typing import TYPE_CHECKING, Any, Optional

from src.core.config import BrainConfig
from src.core.language import whisper_code
from src.interfaces.base_interfaces import STTInterface
from src.modules.STT.heard import HeardLanguage, clip_seconds
from src.modules.STT.providers import PROVIDERS, model_for
from src.utils.late import late
from src.utils.logger import get_logger
from src.utils.warm import Warmer

if TYPE_CHECKING:
    import groq
    import httpx
else:
    groq, httpx = late("groq"), late("httpx")

logger = get_logger("bea.stt.groq")

# how long the connection waits for the next turn. The sdk's own five seconds is
# shorter than most pauses in a call, so nearly every turn paid a new handshake:
# ~200ms in front of the transcription, measured with eight seconds between turns
KEEPALIVE_SECONDS = 90.0


class _Client:
    """The sdk's client, made the first time it is asked for anything: a start with a key in
    `.env` does not mean somebody is about to speak."""

    def __init__(self, key: str):
        self.api_key = key
        self._making = threading.Lock()
        self._sdk: Optional[groq.Groq] = None

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        with self._making:
            if self._sdk is None:
                self._sdk = groq.Groq(api_key=self.api_key, http_client=groq.DefaultHttpxClient(
                    limits=httpx.Limits(max_connections=100, max_keepalive_connections=20,
                                        keepalive_expiry=KEEPALIVE_SECONDS)))
        return getattr(self._sdk, name)

    def __del__(self) -> None:
        # the sdk only closes clients it made itself, so a new key would strand the old sockets
        if self._sdk is not None:
            try:
                self._sdk.close()
            except Exception:
                pass


class GroqSTT(STTInterface):
    def __init__(self, config: BrainConfig):
        self.config = config

        # get key priority: config > env
        key = self.config.groq_key
        if not key:
            key = os.getenv("GROQ_API_KEY")

        if not key:
            logger.error("No API Key found.")
            self.client: Optional[_Client] = None
        else:
            self.client = _Client(key)

        self.model = model_for(PROVIDERS["groq"], self.config.stt_model)
        self.last_error: Optional[str] = None
        # a turn too short to place borrows the last one that was not. Same
        # problem here as on the local engine: it is the audio, not the api
        self.heard = HeardLanguage()
        self.warm = Warmer(self._open_connection)

    def _open_connection(self) -> None:
        # the smallest real request the sdk has, on the same pooled client the turn uses
        if self.client:
            self.client.models.list()

    def transcribe(self, audio_path: str, language: Optional[str] = None) -> str:
        # resolved rather than passed through: the api rejects `jp` and `it-IT`,
        # and an unset language has to become "detect it" rather than the word
        lang = whisper_code(language if language else self.config.stt_language)

        if not self.client:
            self.last_error = "no API key"
            logger.error("Client not initialized.")
            return ""

        if not os.path.exists(audio_path):
            logger.error(f"Audio file not found at {audio_path}")
            return ""

        seconds = clip_seconds(audio_path)
        pin = self.heard.pin_for(lang, seconds)

        try:
            with open(audio_path, "rb") as file:
                transcription = self.client.audio.transcriptions.create(
                    file=(os.path.basename(audio_path), file.read()),
                    model=self.model,
                    # zero here means the opposite of what it means to the local
                    # library: this api raises the temperature itself until the
                    # decode clears its thresholds, which is the fallback the
                    # local one had to be given back by hand
                    temperature=0.0,
                    # the sdk's own sentinel rather than None: "detect it" is an
                    # omitted field here, and null is not a value it declares
                    language=pin if pin else groq.omit,
                    response_format="verbose_json",
                )
                # verbose_json answers with what it heard, as a name rather than
                # a code — `src.core.language` knows both
                if pin is None:
                    self.heard.remember(getattr(transcription, "language", None), seconds)
                self.last_error = None
                logger.info(f"Transcription result: '{transcription.text}'")
                return transcription.text
        except Exception as e:
            self.last_error = str(e)
            logger.error(f"Transcription failed: {e}")
            return ""

    def reload_config(self, config) -> None:
        """Updates model and re-initializes client if the API key changed."""
        model = model_for(PROVIDERS["groq"], config.stt_model)
        if model != self.model:
            self.model = model
            logger.info(f"Model updated to {self.model}")

        new_key = config.groq_key or os.getenv("GROQ_API_KEY")
        if new_key:
            current_key = getattr(self.client, 'api_key', None) if self.client else None
            if current_key != new_key:
                self.client = _Client(new_key)
                logger.info("API client re-initialized with updated key.")
        elif not self.client:
            logger.warning("No API key available for reload.")
