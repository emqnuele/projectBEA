"""Whisper on any server speaking OpenAI's `/audio/transcriptions`.

speaches, LocalAI, a whisper.cpp server, vLLM, OpenAI itself: the owner brings
the url, the model and, when the server wants one, the key. Nothing here knows
which of them it is talking to, so everything a server may not implement is
asked for once and dropped when it is refused.
"""

from typing import Optional

from src.core.config import BrainConfig
from src.modules.STT.http_stt import HttpSTT
from src.utils.logger import get_logger

logger = get_logger("bea.stt.openai_compat")

# the openai name, and the one most self-hosted servers alias to their default
DEFAULT_MODEL = "whisper-1"


def transcriptions_url(base_url: str) -> str:
    return base_url.strip().rstrip("/") + "/audio/transcriptions"


class OpenAICompatSTT(HttpSTT):
    provider = "openai_compat"

    def __init__(self, config: BrainConfig):
        super().__init__(config)
        self.base_url = (config.stt_compat_base_url or "").strip()
        self.key = config.stt_compat_key or ""
        self.model = config.stt_model or DEFAULT_MODEL
        # verbose_json is what says which language it heard; a server that
        # rejects it is asked for plain json from then on
        self.verbose = True
        if not self.base_url:
            logger.error("stt_compat_base_url is not set; she will not hear voice input.")

    @property
    def ready(self) -> bool:
        return bool(self.base_url)

    def status(self) -> dict:
        return {**super().status(), "endpoint": self.base_url}

    def _open_connection(self) -> None:
        if self.base_url:
            self._http.head(transcriptions_url(self.base_url), timeout=(10, 5)).close()

    def _ask(self, name: str, mime: str, audio: bytes, pin: Optional[str]):
        response = self._send(name, mime, audio, pin)
        if response.status_code == 400 and self.verbose:
            logger.info("the endpoint refused verbose_json; asking for json from now on")
            self.verbose = False
            response = self._send(name, mime, audio, pin)
        return response

    def _send(self, name: str, mime: str, audio: bytes, pin: Optional[str]):
        data = {
            "model": self.model,
            "response_format": "verbose_json" if self.verbose else "json",
            "temperature": "0",
        }
        if pin:
            data["language"] = pin
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        return self._post(transcriptions_url(self.base_url), headers=headers, data=data,
                          files={"file": (name, audio, mime)})

    def reload_config(self, config) -> None:
        self.config = config
        model = config.stt_model or DEFAULT_MODEL
        if model != self.model:
            self.model = model
            logger.info(f"Model updated to {self.model}")
        url = (config.stt_compat_base_url or "").strip()
        if url != self.base_url:
            self.base_url = url
            # a different server may well speak verbose_json, and owes no old failure
            self.verbose = True
            self.last_error = None
            logger.info("Endpoint updated.")
        self.key = config.stt_compat_key or ""
