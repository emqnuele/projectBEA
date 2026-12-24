"""The transcribers rented by the minute, one row each.

A row says where the audio goes, what goes with it, and how to read what comes
back. The four of them take a list of words to listen for, each under its own
name and with its own limits.
"""

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import requests

from src.modules.STT.http_stt import HttpSTT
from src.modules.STT.providers import PROVIDERS, model_for
from src.utils.logger import get_logger

logger = get_logger("bea.stt.hosted")


@dataclass(frozen=True)
class Clip:
    name: str
    mime: str
    audio: bytes
    model: str
    # None: work it out
    language: Optional[str]
    words: Sequence[str]


@dataclass(frozen=True)
class Service:
    host: str
    path: str
    headers: Callable[[str], Dict[str, str]]
    # the keyword arguments of the post
    request: Callable[[Clip], Dict[str, Any]]
    read: Callable[[Any], Tuple[str, Optional[str]]] = \
        lambda result: (result.get("text", ""), result.get("language"))


def _bearer(key: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def _form(clip: Clip, fields: List[Tuple[str, str]]) -> Dict[str, Any]:
    return {"files": {"file": (clip.name, clip.audio, clip.mime)}, "data": fields}


def _openai(clip: Clip) -> Dict[str, Any]:
    # `<`, `>` and new lines in a keyword are refused, and the whole clip with it
    words = [word for word in clip.words if not set(word) & set("<>\r\n")]
    fields = [("model", clip.model), *(("keywords[]", word) for word in words)]
    if clip.language:
        fields.append(("languages[]", clip.language))
    return _form(clip, fields)


def _elevenlabs(clip: Clip) -> Dict[str, Any]:
    # at most fifty characters and five words each
    words = [word for word in clip.words if len(word) < 50 and len(word.split()) <= 5]
    fields = [("model_id", clip.model), ("tag_audio_events", "false"),
              *(("keyterms", word) for word in words)]
    if clip.language:
        fields.append(("language_code", clip.language))
    return _form(clip, fields)


def _mistral(clip: Clip) -> Dict[str, Any]:
    fields = [("model", clip.model), *(("context_bias", word) for word in clip.words)]
    if clip.language:
        fields.append(("language", clip.language))
    return _form(clip, fields)


def _deepgram(clip: Clip) -> Dict[str, Any]:
    params = [("model", clip.model), ("smart_format", "true"),
              ("language", clip.language or "multi"),
              *(("keyterm", word) for word in clip.words)]
    return {"params": params, "data": clip.audio, "headers": {"Content-Type": clip.mime}}


def _deepgram_said(result: Any) -> Tuple[str, Optional[str]]:
    best = result["results"]["channels"][0]["alternatives"][0]
    spoken = best.get("languages") or [None]
    return best.get("transcript", ""), spoken[0]


SERVICES: Dict[str, Service] = {
    "openai": Service("https://api.openai.com", "/v1/audio/transcriptions", _bearer, _openai),
    "elevenlabs": Service("https://api.elevenlabs.io", "/v1/speech-to-text",
                          lambda key: {"xi-api-key": key}, _elevenlabs,
                          lambda result: (result.get("text", ""), result.get("language_code"))),
    "mistral": Service("https://api.mistral.ai", "/v1/audio/transcriptions", _bearer, _mistral),
    "deepgram": Service("https://api.deepgram.com", "/v1/listen",
                        lambda key: {"Authorization": f"Token {key}"}, _deepgram, _deepgram_said),
}


class HostedSTT(HttpSTT):
    def __init__(self, config: Any, name: str, service: Optional[Service] = None):
        super().__init__(config)
        self.provider = name
        self._row = PROVIDERS[name]
        self._service = service or SERVICES[name]
        self._words: List[str] = []
        self.reload_config(config)
        if not self.ready:
            logger.error(f"{self._row.key_field} is not set; she will not hear voice input.")

    @property
    def ready(self) -> bool:
        return bool(self.key)

    def know(self, words) -> None:
        self._words = list(words)

    def reload_config(self, config: Any) -> None:
        self.config = config
        self.key = getattr(config, self._row.key_field, None) or ""
        self.model = model_for(self._row, config.stt_model)

    def _open_connection(self) -> None:
        if self.ready:
            self._http.head(self._service.host, timeout=(10, 5)).close()

    def _ask(self, name: str, mime: str, audio: bytes, pin: Optional[str]) -> requests.Response:
        request = self._service.request(Clip(name, mime, audio, self.model, pin, self._words))
        headers = {**self._service.headers(self.key), **request.pop("headers", {})}
        return self._post(self._service.host + self._service.path, headers=headers, **request)

    def _read(self, result: Any) -> Tuple[str, Optional[str]]:
        return self._service.read(result)
