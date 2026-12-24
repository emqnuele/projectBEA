"""The voices you rent: ElevenLabs, Cartesia, Deepgram and Gemini.

They all take a line and a voice and give samples back; what differs is how the
request is spelled. So each is a `Service`, a handful of small functions, and
the wrapper below is one for all of them.

OpenAI is missing on purpose: its speech models are switched off on 6 January
2027 and nothing on that endpoint replaces them. A server of your own that
speaks the same protocol is `openai_compat`.
"""

import base64
import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Tuple
from urllib.parse import quote

import numpy as np

from src.core import language as language_module
from src.core.expression.prosody import NEUTRAL, Prosody
from src.modules.tts.http_voice import CONNECT_TIMEOUT_S, TIMEOUT, HttpVoice
from src.utils.logger import get_logger

logger = get_logger("bea.tts.hosted")

# counted in speech: enough for a part to be worth sending on
BLOCK_SECONDS = 0.15


@dataclass(frozen=True)
class Asked:
    """One line, with everything a service may want to know about it."""

    text: str
    voice: str
    model: str
    prosody: Prosody
    language: str                 # a code, or `auto` when the line does not say
    options: Mapping[str, Any]

    def number(self, name: str, default: float, low: float, high: float) -> float:
        try:
            return min(high, max(low, float(self.options.get(name, default))))
        except (TypeError, ValueError):
            return default


@dataclass(frozen=True)
class Service:
    """How one provider is spoken to."""

    id: str
    host: str
    rate: int
    # the paces it accepts; None when it has no field for one
    rates: Optional[Tuple[float, float]]
    headers: Callable[[str], Dict[str, str]]
    request: Callable[[Asked], Tuple[str, Dict[str, Any]]]
    # config fields, beyond the voice and the model, that `request` reads
    options: Tuple[str, ...] = ()
    # the samples out of an answer that is json rather than bytes
    unwrap: Optional[Callable[[Any], bytes]] = None
    # where the account's own voices are listed, and how to read the page
    catalogue: str = ""
    listed: Optional[Callable[[Any], List[Dict[str, str]]]] = None


# --- ElevenLabs --------------------------------------------------------------


def _elevenlabs(asked: Asked) -> Tuple[str, Dict[str, Any]]:
    settings: Dict[str, Any] = {
        "stability": asked.number("elevenlabs_stability", 0.5, 0.0, 1.0),
        "similarity_boost": asked.number("elevenlabs_similarity", 0.75, 0.0, 1.0),
        "style": asked.number("elevenlabs_style", 0.0, 0.0, 1.0),
    }
    if abs(asked.prosody.rate - 1.0) > 1e-3:
        settings["speed"] = round(min(1.2, max(0.7, asked.prosody.rate)), 3)
    return (f"/v1/text-to-speech/{quote(asked.voice, safe='')}/stream?output_format=pcm_24000",
            {"text": asked.text, "model_id": asked.model, "voice_settings": settings})


def _elevenlabs_voices(page: Any) -> List[Dict[str, str]]:
    out = []
    for voice in page.get("voices") or []:
        labels = voice.get("labels") or {}
        about = ", ".join(str(labels[k]) for k in ("gender", "accent", "descriptive") if labels.get(k))
        out.append({"id": voice["voice_id"], "label": voice.get("name") or voice["voice_id"],
                    "about": about, "language": language_module.resolve(labels.get("language"))})
    return out


# --- Cartesia ----------------------------------------------------------------

# its own words for the seven feelings she has
CARTESIA_EMOTIONS: Mapping[str, str] = {
    "neutral": "neutral", "happy": "happy", "sad": "sad", "angry": "angry",
}


def _cartesia(asked: Asked) -> Tuple[str, Dict[str, Any]]:
    how: Dict[str, Any] = {}
    if abs(asked.prosody.rate - 1.0) > 1e-3:
        how["speed"] = round(min(1.5, max(0.6, asked.prosody.rate)), 3)
    emotion = CARTESIA_EMOTIONS.get(asked.prosody.mood)
    if emotion:
        how["emotion"] = emotion
    body: Dict[str, Any] = {
        "model_id": asked.model, "transcript": asked.text, "voice": {"id": asked.voice},
        "output_format": {"container": "raw", "encoding": "pcm_s16le", "sample_rate": 44100},
    }
    if how:
        body["generation_config"] = how
    if asked.language != language_module.AUTO:
        body["language"] = asked.language
    return "/tts/bytes", body


def _cartesia_voices(page: Any) -> List[Dict[str, str]]:
    out = []
    for voice in page.get("data") or []:
        spoken = [accent.get("locale") or "" for accent in voice.get("accents") or []
                  if accent.get("is_native")]
        about = voice.get("tagline") or voice.get("description") or ""
        out.append({"id": voice["id"], "label": voice.get("name") or voice["id"],
                    "about": str(about)[:80],
                    "language": language_module.resolve((spoken or [voice.get("language")])[0])})
    return out


# --- Deepgram ----------------------------------------------------------------


def _deepgram(asked: Asked) -> Tuple[str, Dict[str, Any]]:
    # the voice is the model, and it carries its own language
    query = f"model={quote(asked.voice, safe='')}&encoding=linear16&container=none&sample_rate=24000"
    if abs(asked.prosody.rate - 1.0) > 1e-3:
        query += f"&speed={min(1.5, max(0.7, asked.prosody.rate)):.3f}"
    return f"/v1/speak?{query}", {"text": asked.text}


# --- Gemini ------------------------------------------------------------------

# it has no knobs at all: it is directed, like an actor
GEMINI_DIRECTIONS: Mapping[str, str] = {
    "happy": "bright and delighted", "sad": "low, wounded and slow",
    "angry": "sharp, clipped and angry", "surprised": "startled, caught off guard",
    "disgusted": "repelled, with contempt", "bored": "flat, tired and unimpressed",
}


def _gemini(asked: Asked) -> Tuple[str, Dict[str, Any]]:
    directions = [str(asked.options.get("gemini_tts_style") or "").strip(),
                  GEMINI_DIRECTIONS.get(asked.prosody.mood, "")]
    if asked.prosody.rate >= 1.12:
        directions.append("speaking quickly")
    elif asked.prosody.rate <= 0.9:
        directions.append("speaking slowly")
    line: Dict[str, Any] = {"type": "text", "text": asked.text}
    style = ", ".join(d for d in directions if d)
    if style:
        line["annotations"] = [{"type": "speech_metadata", "style": style}]
    return "/v1beta/interactions", {
        "model": asked.model,
        "input": [{"type": "user_input", "content": [line]}],
        "response_format": {"type": "audio", "mime_type": "audio/l16", "sample_rate": 24000},
        "generation_config": {"speech_config": [{"voice": asked.voice}]},
    }


def _gemini_samples(answer: Any) -> bytes:
    found = [part["data"] for step in answer.get("steps") or []
             for part in step.get("content") or [] if part.get("data")]
    if not found:
        raise RuntimeError(f"no audio in the answer: {str(answer)[:200]}")
    return b"".join(base64.b64decode(data) for data in found)


SERVICES: Dict[str, Service] = {service.id: service for service in (
    Service("elevenlabs", "https://api.elevenlabs.io", 24000, (0.7, 1.2),
            lambda key: {"xi-api-key": key}, _elevenlabs,
            options=("elevenlabs_stability", "elevenlabs_similarity", "elevenlabs_style"),
            catalogue="/v2/voices?page_size=100", listed=_elevenlabs_voices),
    Service("cartesia", "https://api.cartesia.ai", 44100, (0.6, 1.5),
            lambda key: {"Authorization": f"Bearer {key}", "Cartesia-Version": "2026-08-14"},
            _cartesia, catalogue="/voices?limit=100", listed=_cartesia_voices),
    Service("deepgram", "https://api.deepgram.com", 24000, (0.7, 1.5),
            lambda key: {"Authorization": f"Token {key}"}, _deepgram),
    Service("gemini", "https://generativelanguage.googleapis.com", 24000, None,
            lambda key: {"x-goog-api-key": key}, _gemini,
            options=("gemini_tts_style",), unwrap=_gemini_samples),
)}


class HostedTTSWrapper(HttpVoice):
    def __init__(self, service: Service, config: Any):
        super().__init__()
        self.service = service
        self.rates = service.rates
        self._last_language = language_module.AUTO
        self._read(config)
        if not self.key:
            logger.error(f"{service.id} has no api key; she will be silent.")

    def _read(self, config: Any) -> None:
        from src.modules.tts import providers

        row = providers.PROVIDERS[self.service.id]
        self.key = str(getattr(config, row.key_field, "") or "").strip()
        self.voice = providers.voice_for_provider(config, row).id
        self.model = str(getattr(config, row.model_field, "") or "").strip() if row.model_field else ""
        self.options = {name: getattr(config, name, None) for name in self.service.options}
        self._pinned = language_module.resolve(getattr(config, "language", ""))

    def reload_config(self, config: Any) -> None:
        self._read(config)

    @property
    def ready(self) -> bool:
        return bool(self.key)

    def _open_connection(self) -> None:
        if self.key:
            # any answer will do: what is kept is the socket
            self.client.head(self.service.host, timeout=(CONNECT_TIMEOUT_S, 5.0)).close()

    def catalogue(self) -> List[Dict[str, str]]:
        """The voices this account can use, or none for a service that has no list."""
        service = self.service
        if not service.catalogue or service.listed is None or not self.key:
            return []
        answer = self.client.get(service.host + service.catalogue,
                                 headers=service.headers(self.key), timeout=TIMEOUT)
        if answer.status_code != 200:
            raise RuntimeError(f"{answer.status_code}: {answer.text[:300]}")
        return service.listed(answer.json())

    def _voice(self) -> str:
        """The chosen voice, or the account's first when nobody chose one."""
        if not self.voice:
            listed = self.catalogue()
            if not listed:
                raise RuntimeError(f"no voice is chosen for {self.service.id}")
            self.voice = listed[0]["id"]
            logger.info(f"no {self.service.id} voice chosen; using {listed[0]['label']}.")
        return self.voice

    def _asked(self, text: str, prosody: Any) -> Asked:
        spoken = language_module.detect(text, self._last_language if
                                        self._last_language != language_module.AUTO else self._pinned)
        self._last_language = spoken
        return Asked(text=text, voice=self._voice(), model=self.model,
                     prosody=prosody or NEUTRAL, language=spoken, options=self.options)

    def _stream_sync(self, text: str, prosody=None, stop: Optional[threading.Event] = None,
                     opened: Optional[list] = None) -> Iterator[Tuple[np.ndarray, int]]:
        if not self.ready:
            raise RuntimeError(f"{self.service.id} has no api key")
        service = self.service
        path, body = service.request(self._asked(text, prosody))
        with self.send(service.host + path, service.headers(self.key), body, stream=True) as resp:
            if opened is not None:
                opened.append(resp)
            if resp.status_code != 200:
                raise RuntimeError(f"{resp.status_code}: {resp.text[:300]}")
            if service.unwrap is not None:
                yield _samples(service.unwrap(resp.json())), service.rate
                return
            pending = b""
            block = int(service.rate * BLOCK_SECONDS) * 2
            for chunk in resp.iter_content(chunk_size=4096):
                if stop is not None and stop.is_set():
                    return
                pending += chunk
                if len(pending) >= block:
                    # never on half a sample
                    cut = len(pending) - len(pending) % 2
                    yield _samples(pending[:cut]), service.rate
                    pending = pending[cut:]
            if len(pending) >= 2:
                yield _samples(pending), service.rate


def _samples(raw: bytes) -> np.ndarray:
    raw = raw[: len(raw) - len(raw) % 2]
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


__all__ = ["SERVICES", "Asked", "HostedTTSWrapper", "Service"]
