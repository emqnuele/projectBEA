"""Piper: the fastest local voice, for a machine with nothing to spare.

One small VITS graph per voice, which speaks a sentence in tens of
milliseconds on an old cpu. Which voices there are is in `piper_catalogue.py`.
"""

import asyncio
import json
import threading
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from src.interfaces.base_interfaces import TTSInterface
from src.modules.tts.onnx_model import session
from src.modules.tts.phonemes import phonemize
from src.modules.tts.piper_catalogue import PiperVoice, find
from src.utils.logger import get_logger

logger = get_logger("bea.tts.piper")

# a second one is worth ~10 ms on a sentence that takes 60; the rest are the call's
THREADS = 2

SAMPLE_RATE = 22050
MIN_SPEED, MAX_SPEED = 0.5, 2.0


START, END, PAD = "^", "$", "_"


class Piper:
    """One loaded voice: text in, samples out."""

    def __init__(self, voice: PiperVoice, threads: int = THREADS):
        files = voice.files
        settings, model = files.files
        with open(files.path(settings), encoding="utf-8") as f:
            self._config = json.load(f)
        self.voice = voice
        self.sample_rate = int(self._config["audio"]["sample_rate"])
        self._ids: Dict[str, List[int]] = self._config["phoneme_id_map"]
        # some voices were trained with a diphthong as one symbol
        self._longest = max(len(symbol) for symbol in self._ids)
        self._session = session(files.path(model), threads)
        self._many = int(self._config.get("num_speakers") or 1) > 1

    def tokens(self, phonemes: str) -> List[int]:
        """The ids of a phonemised line, longest symbol first, unknown ones dropped."""
        text = unicodedata.normalize("NFD", phonemes)
        pad = self._ids[PAD]
        out = [*self._ids[START], *pad]
        at = 0
        while at < len(text):
            for size in range(min(self._longest, len(text) - at), 0, -1):
                known = self._ids.get(text[at:at + size])
                if known is not None:
                    out += [*known, *pad]
                    at += size
                    break
            else:
                at += 1
        return out + self._ids[END]

    def say(self, text: str, speed: float = 1.0) -> np.ndarray:
        ids = self.tokens(phonemize(text, self._config["espeak"]["voice"]))
        how = self._config["inference"]
        feed: Dict[str, Any] = {
            "input": np.array([ids], dtype=np.int64),
            "input_lengths": np.array([len(ids)], dtype=np.int64),
            "scales": np.array([how["noise_scale"], how["length_scale"] / speed, how["noise_w"]],
                               dtype=np.float32),
        }
        if self._many:
            feed["sid"] = np.array([int(self._config.get("default_speaker_id") or 0)], dtype=np.int64)
        return self._session.run(None, feed)[0].reshape(-1).astype(np.float32)


class PiperTTSWrapper(TTSInterface):
    rates = (MIN_SPEED, MAX_SPEED)

    def __init__(self, voice: str, model: Optional[Any] = None):
        self.voice = voice
        self._lock = threading.Lock()
        self.model = model or self._load(voice)

    @staticmethod
    def _load(voice_id: str) -> Piper:
        voice = find(voice_id)
        voice.files.fetch()
        return Piper(voice)

    def reload_config(self, config) -> None:
        from src.modules.tts.providers import voice_for

        chosen = voice_for(config).id
        if not chosen or chosen == self.voice:
            return
        self.voice = chosen
        if find(chosen).files.here:
            self._swap(chosen)
        else:
            # a download: she keeps the voice she has until the new one is here
            threading.Thread(target=self._swap, args=(chosen,), daemon=True,
                             name="piper-voice").start()

    def _swap(self, chosen: str) -> None:
        try:
            loaded = self._load(chosen)
        except Exception as e:
            logger.error(f"could not load the Piper voice {chosen!r}, keeping the last one: {e}")
            return
        if self.voice == chosen:
            self.model = loaded
            logger.info(f"voice updated to {chosen}")

    def _say(self, text: str, prosody) -> Tuple[np.ndarray, int]:
        rate = prosody.rate if prosody is not None else 1.0
        with self._lock:
            model = self.model
            audio = model.say(text, min(MAX_SPEED, max(MIN_SPEED, rate)))
        if prosody is not None and prosody.volume != 1.0:
            audio = audio * prosody.volume
        return np.clip(audio, -1.0, 1.0).astype(np.float32), model.sample_rate

    async def generate_audio(self, text: str, prosody=None) -> Tuple[np.ndarray, int]:
        if not any(c.isalnum() for c in text or ""):
            return np.zeros(0, dtype=np.float32), SAMPLE_RATE
        return await asyncio.to_thread(self._say, text, prosody)
