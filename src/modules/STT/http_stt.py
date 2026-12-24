"""What every transcriber that lives behind one http request has in common.

A kept connection, opened again when it had gone; the language question; and an
honest account of the last thing that went wrong. What an engine adds is its
request and how to read the answer.
"""

import mimetypes
import os
from typing import Any, Optional, Tuple

import requests

from src.core.language import whisper_code
from src.interfaces.base_interfaces import STTInterface
from src.modules.STT.heard import HeardLanguage, clip_seconds
from src.utils.connections import stale
from src.utils.logger import get_logger
from src.utils.warm import Warmer

logger = get_logger("bea.stt.http")

TIMEOUT_S = 30


class HttpSTT(STTInterface):
    provider = ""

    def __init__(self, config: Any):
        self.config = config
        self.model = ""
        self.heard = HeardLanguage()
        self._http = requests.Session()
        # honest state for /status and the dashboard, as the local engines keep
        self.last_error: Optional[str] = None
        self.warm = Warmer(self._open_connection)

    @property
    def ready(self) -> bool:
        """Whether there is anybody to ask."""
        return True

    def _open_connection(self) -> None:
        raise NotImplementedError

    def _ask(self, name: str, mime: str, audio: bytes, pin: Optional[str]) -> requests.Response:
        raise NotImplementedError

    def _read(self, result: Any) -> Tuple[str, Optional[str]]:
        """(the text, the language it says it heard)."""
        return result.get("text", ""), result.get("language")

    def transcribe(self, audio_path: str, language: Optional[str] = None) -> str:
        lang = whisper_code(language if language else self.config.stt_language)
        if not self.ready:
            self.last_error = f"{self.provider} is not configured"
            logger.error(f"{self.last_error}; she did not hear that.")
            return ""
        if not os.path.exists(audio_path):
            logger.error(f"Audio file not found at {audio_path}")
            return ""

        seconds = clip_seconds(audio_path)
        pin = self.heard.pin_for(lang, seconds)
        try:
            with open(audio_path, "rb") as file:
                audio = file.read()
            mime = mimetypes.guess_type(audio_path)[0] or "application/octet-stream"
            response = self._ask(os.path.basename(audio_path), mime, audio, pin)
            if response.status_code != 200:
                self.last_error = f"{response.status_code}: {response.text[:300]}"
                logger.error(f"{self.provider} STT error {self.last_error}")
                return ""
            text, spoken = self._read(response.json())
            if pin is None:
                self.heard.remember(spoken, seconds)
            self.last_error = None
            logger.info(f"Transcription result: '{text}'")
            return text
        except Exception as e:
            self.last_error = str(e)
            logger.error(f"Transcription failed: {e}")
            return ""

    def _post(self, url: str, **request: Any) -> requests.Response:
        """One request, sent again once if the kept connection had gone."""
        try:
            return self._http.post(url, timeout=TIMEOUT_S, **request)
        except requests.ConnectionError as e:
            if not stale(e):
                raise
            logger.debug(f"the kept connection had gone ({e}); sending again")
            return self._http.post(url, timeout=TIMEOUT_S, **request)

    def status(self) -> dict:
        return {"provider": self.provider, "model": self.model, "loaded": self.ready,
                "degraded": self.last_error is not None, "last_error": self.last_error}
