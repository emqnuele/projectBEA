"""Hearing a voice before it is hers.

What the dashboard's studio renders is what she would sound like with the
settings on the screen, saved or not. It has an engine of its own: the one she
speaks with may be in the middle of a sentence.
"""

import asyncio
import copy
import io
import threading
import time
import wave
from dataclasses import dataclass
from typing import Any, Callable, Dict, FrozenSet, Optional

import numpy as np

from src.core.config_write import plan_config
from src.core.expression.prosody import for_mood
from src.interfaces.base_interfaces import TTSInterface
from src.modules.tts import providers
from src.modules.tts.effects import as_mono
from src.modules.tts.factory import backend_name, build_tts
from src.utils.logger import get_logger

logger = get_logger("bea.tts.audition")

# longer than somebody thinks between two takes, shorter than they stay away:
# an engine nobody is trying is memory she could use
IDLE_S = 180.0


# long enough to tell two voices apart: a question, a name, something to feel
STUDIO_LINES = {
    "en": "Hey, you came back! I was starting to think you had forgotten about me.",
    "it": "Ehi, sei tornato! Cominciavo a pensare che ti fossi dimenticato di me.",
    "ja": "おかえり！わたしのこと、忘れちゃったのかと思ったよ。",
    "es": "¡Eh, has vuelto! Empezaba a pensar que te habías olvidado de mí.",
    "fr": "Hé, te revoilà ! Je commençais à croire que tu m'avais oubliée.",
    "de": "Hey, du bist wieder da! Ich dachte schon, du hättest mich vergessen.",
    "pt": "Ei, você voltou! Eu já estava achando que você tinha me esquecido.",
    "zh": "嘿，你回来啦！我还以为你把我忘了呢。",
    "ko": "어, 돌아왔네! 나를 잊어버린 줄 알았잖아.",
}


@dataclass(frozen=True)
class Take:
    wav: bytes
    seconds: float
    # how long the voice took, and how long it took to load before that
    ms: int
    loaded_ms: int


def fields() -> FrozenSet[str]:
    """Every setting that changes how she sounds, and no other."""
    names = {"tts_provider", "language", "voice"}
    for row in providers.PROVIDERS.values():
        names |= {row.voice_field, row.key_field, row.url_field}
        names |= {knob.field for knob in row.knobs}
    return frozenset(names - {""})


def tried(config: Any, settings: Dict[str, Any]) -> Any:
    """Her config as it would be with these settings saved. Raises WriteRejected.

    The rules are those of a save, so a stored key is not sent to an address
    it was not entered for.
    """
    known = fields()
    plan = plan_config(config, {key: value for key, value in settings.items() if key in known})
    after = copy.copy(config)
    plan.apply(after)
    # a failure is what somebody is here to find out about, and the voice on the
    # page is the one to be heard, whatever language the line is in
    after.voice = {**(after.voice or {}), "backup": "off", "languages": []}
    return after


def wav(audio: np.ndarray, rate: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes((np.clip(as_mono(audio), -1.0, 1.0) * 32767).astype("<i2").tobytes())
    return out.getvalue()


class Audition:
    """One engine, kept while somebody is trying voices."""

    def __init__(self, build: Callable[[Any], TTSInterface] = build_tts, idle: float = IDLE_S):
        self._build = build
        self._idle = idle
        self._name = ""
        self._voice: Optional[TTSInterface] = None
        self._turn = asyncio.Lock()
        # the timer runs on its own thread: it closes nothing once a take began
        self._lock = threading.Lock()
        self._takes = 0

    async def take(self, config: Any, text: str, mood: str = "") -> Take:
        async with self._turn:
            with self._lock:
                self._takes += 1
            try:
                started = time.perf_counter()
                voice = await asyncio.to_thread(self._ready, config)
                loaded = time.perf_counter()
                audio, rate = await voice.generate_audio(text, for_mood(mood) if mood else None)
                made = time.perf_counter()
            finally:
                timer = threading.Timer(self._idle, self._forget, args=(self._takes,))
                timer.daemon = True
                timer.start()
        size = int(getattr(audio, "size", 0))
        if not size:
            why = getattr(getattr(voice, "engine", voice), "last_error", "")
            raise RuntimeError(str(why or "It made no sound. The log says why."))
        sound = as_mono(audio)
        return Take(await asyncio.to_thread(wav, sound, rate), sound.size / rate,
                    round((made - loaded) * 1000), round((loaded - started) * 1000))

    def _ready(self, config: Any) -> TTSInterface:
        name = backend_name(config)
        if self._voice is None or name != self._name:
            self.close()
            self._voice, self._name = self._build(config), name
        else:
            self._voice.reload_config(config)
        return self._voice

    def _forget(self, takes: int) -> None:
        with self._lock:
            if takes == self._takes:
                self.close()

    def close(self) -> None:
        """Gives the memory back. The next take loads it again."""
        voice, self._voice, self._name = self._voice, None, ""
        close = getattr(voice, "close", None)
        if close is not None:
            close()
