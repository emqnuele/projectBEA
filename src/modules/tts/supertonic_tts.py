"""Supertonic 3: one local voice that speaks every language, at 44.1 kHz.

A flow-matching model in four small onnx graphs, run directly rather than
through its own package: the package pins a download folder and a progress bar,
and what is left is the loop below.

It reads letters, not phonemes, and is told the language per line. That is what
sets it apart here: her answer changes language with whoever is talking to her,
and she stays the same person.
"""

import asyncio
import json
import os
import re
import threading
import unicodedata
from typing import Dict, Optional, Tuple

import numpy as np

from src.core import language as language_module
from src.core.perf import physical_cores
from src.interfaces.base_interfaces import TTSInterface
from src.modules.tts import blend
from src.modules.tts.styles import STYLES_DIR
from src.utils.logger import get_logger
from src.utils.onnx_graph import in_whole_numbers
from src.utils.onnx_model import MODELS_DIR, ModelFiles, session

logger = get_logger("bea.tts.supertonic")

GRAPHS = ("duration_predictor", "text_encoder", "vector_estimator", "vocoder")
# the two that spend their time in convolutions with whole-number weights
REWRITTEN = ("vector_estimator", "vocoder")

MODEL = ModelFiles(
    repo="csukuangfj2/sherpa-onnx-supertonic-3-tts-int8-2026-05-11",
    revision="cca5a0e6c96e1d2c720986bf7e75fcc81dee3ae4",
    files=(*(f"{name}.int8.onnx" for name in GRAPHS),
           "tts.json", "unicode_indexer.bin", "voice.bin", "LICENSE"),
    folder=f"{MODELS_DIR}/supertonic-3",
    megabytes=145,
)

# the ten styles in voice.bin, in the order they are stored
VOICES = ("F1", "F2", "F3", "F4", "F5", "M1", "M2", "M3", "M4", "M5")

# the languages it was trained on that she can be spoken to in
LANGUAGES = frozenset({"en", "it", "ja", "es", "fr", "de", "pt", "ko"})
# its own word for "work it out from the letters"
ANY_LANGUAGE = "na"

DEFAULT_STEPS = 5
MIN_SPEED, MAX_SPEED = 0.7, 2.0
# the pace its authors ship: at 1.0 it drawls
NATURAL_SPEED = 1.05

# measured on 4 cores: 1 thread 1.8s, 2 threads 1.0s, 4 threads 1.2s for the same line
MAX_THREADS = 2

SAMPLE_RATE = 44100

_SPOKEN_TAGS = re.compile(r"</?(laugh|breath|sigh)>", re.IGNORECASE)
_SPACES = re.compile(r"\s+")
_LOOSE_PUNCTUATION = re.compile(r"\s+([,.!?;:])")
_ENDS_WELL = re.compile(r"[.!?;:,'\")\]}…。」』】〉》›»]$")
_REPLACED = str.maketrans({
    "–": "-", "‑": "-", "—": "-", "¯": " ", "_": " ", "“": '"', "”": '"',
    "‘": "'", "’": "'", "´": "'", "`": "'", "[": " ", "]": " ", "|": " ",
    "/": " ", "#": " ", "→": " ", "←": " ", "*": " ", "~": " ", "\\": " ", "©": " ",
})


class Supertonic:
    """The model itself: text and a style in, samples out."""

    def __init__(self, files: ModelFiles = MODEL, threads: int = MAX_THREADS):
        with open(files.path("tts.json"), encoding="utf-8") as f:
            config = json.load(f)
        self.sample_rate = int(config["ae"]["sample_rate"])
        # samples one latent frame stands for
        self._frame = int(config["ae"]["base_chunk_size"]) * int(config["ttl"]["chunk_compress_factor"])
        self._channels = int(config["ttl"]["latent_dim"]) * int(config["ttl"]["chunk_compress_factor"])
        self._index = np.fromfile(files.path("unicode_indexer.bin"), dtype="<i4")
        self.styles = read_styles(files.path("voice.bin"))
        self._duration, self._text, self._estimator, self._vocoder = (
            session(files.path(f"{name}.int8.onnx"), threads,
                    rewrite=in_whole_numbers if name in REWRITTEN else None) for name in GRAPHS)

    def tokens(self, text: str, language: str) -> np.ndarray:
        """The model's id for every character it knows, wrapped in the language."""
        wrapped = f"<{language}>{text}</{language}>"
        points = np.array([ord(c) for c in wrapped], dtype=np.int64)
        ids = self._index[points[points < self._index.size]]
        return ids[ids >= 0].astype(np.int64)[None, :]

    def say(self, text: str, style: Tuple[np.ndarray, np.ndarray], language: str,
            steps: int = DEFAULT_STEPS, speed: float = NATURAL_SPEED) -> np.ndarray:
        """One line. The noise is fresh each time, so no two takes are identical."""
        for_text, for_duration = style
        ids = self.tokens(text, language)
        mask = np.ones((1, 1, ids.shape[1]), dtype=np.float32)
        seconds = self._duration.run(None, {
            "text_ids": ids, "style_dp": for_duration, "text_mask": mask})[0]
        samples = max(1, int(float(seconds.reshape(-1)[0]) / speed * self.sample_rate))
        embedded = self._text.run(None, {
            "text_ids": ids, "style_ttl": for_text, "text_mask": mask})[0]

        frames = -(-samples // self._frame)
        latent = np.random.default_rng().standard_normal(
            (1, self._channels, frames), dtype=np.float32)
        latent_mask = np.ones((1, 1, frames), dtype=np.float32)
        total = np.array([steps], dtype=np.float32)
        for step in range(steps):
            latent = self._estimator.run(None, {
                "noisy_latent": latent, "text_emb": embedded, "style_ttl": for_text,
                "text_mask": mask, "latent_mask": latent_mask,
                "current_step": np.array([step], dtype=np.float32), "total_step": total})[0]
        audio = self._vocoder.run(None, {"latent": latent})[0].reshape(-1)
        return audio[:samples].astype(np.float32)


def read_styles(path: str) -> Dict[str, Tuple[np.ndarray, np.ndarray]]:
    """Every style in a voice pack, as (for the text, for the duration)."""
    with open(path, "rb") as f:
        shape = np.frombuffer(f.read(48), dtype="<i8")
        data = np.frombuffer(f.read(), dtype="<f4")
    many = int(shape[0])
    cut = int(np.prod(shape[:3]))
    text = data[:cut].reshape(many, 1, *shape[1:3])
    duration = data[cut:].reshape(many, 1, *shape[4:6])
    return {name: (text[i], duration[i]) for i, name in enumerate(VOICES[:many])}


def read_style_file(path: str) -> Tuple[np.ndarray, np.ndarray]:
    """A style exported as json by the voice builder."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    def part(name: str) -> np.ndarray:
        block = data[name]
        return np.array(block["data"], dtype=np.float32).reshape(block["dims"])

    return part("style_ttl"), part("style_dp")


def clean(text: str) -> str:
    """What the model can read, in the form it was trained on, or "" for nothing to say."""
    text = unicodedata.normalize("NFKD", text).translate(_REPLACED)
    text = "".join(c for c in text if unicodedata.category(c) not in ("So", "Cs", "Cn", "Cf"))
    text = _LOOSE_PUNCTUATION.sub(r"\1", _SPACES.sub(" ", text)).strip()
    if not any(c.isalnum() for c in _SPOKEN_TAGS.sub("", text)) and not _SPOKEN_TAGS.search(text):
        return ""
    return text if _ENDS_WELL.search(text) else text + "."


class SupertonicTTSWrapper(TTSInterface):
    rates = (MIN_SPEED / NATURAL_SPEED, MAX_SPEED / NATURAL_SPEED)

    def __init__(self, voice: str = "F1", steps: int = DEFAULT_STEPS, language: str = "auto",
                 model: Optional[Supertonic] = None):
        self.voice = voice
        self.steps = steps
        # what a line is taken to be in when it is too short to tell
        self.language = language_module.resolve(language)
        self._last_language = self.language
        self._style: Optional[Tuple[str, Tuple[np.ndarray, np.ndarray]]] = None
        # one line at a time: two would share the same two threads
        self._lock = threading.Lock()
        if model is None:
            MODEL.fetch()
            model = Supertonic(threads=min(MAX_THREADS, physical_cores()))
        self.model = model

    def reload_config(self, config) -> None:
        from src.modules.tts.providers import voice_for

        self.voice = voice_for(config).id or self.voice
        self.steps = int(config.supertonic_steps)
        pinned = language_module.resolve(config.language)
        if pinned != self.language:
            self.language = self._last_language = pinned

    def _load(self, name: str, part: int) -> np.ndarray:
        if name in self.model.styles:
            return self.model.styles[name][part]
        path = os.path.join(STYLES_DIR, f"{os.path.basename(name)}.json")
        return read_style_file(path)[part]

    def style(self) -> Tuple[np.ndarray, np.ndarray]:
        """The vectors of the configured voice, or of the first one when it is not there."""
        spec = self.voice
        if self._style is not None and self._style[0] == spec:
            return self._style[1]
        try:
            made = (blend.mix(spec, lambda name: self._load(name, 0)).astype(np.float32),
                    blend.mix(spec, lambda name: self._load(name, 1)).astype(np.float32))
        except (KeyError, OSError, ValueError) as e:
            logger.error(f"no Supertonic voice {spec!r} ({e}); using {VOICES[0]}.")
            made = self.model.styles[VOICES[0]]
        self._style = (spec, made)
        return made

    def language_of(self, text: str) -> str:
        """Which language to read a line in: its own, or the last one she spoke."""
        found = language_module.detect(text, self._last_language)
        if found != language_module.AUTO:
            self._last_language = found
        return found if found in LANGUAGES else ANY_LANGUAGE

    def _say(self, text: str, prosody) -> np.ndarray:
        rate = prosody.rate if prosody is not None else 1.0
        speed = min(MAX_SPEED, max(MIN_SPEED, NATURAL_SPEED * rate))
        with self._lock:
            audio = self.model.say(text, self.style(), self.language_of(text),
                                   steps=max(1, self.steps), speed=speed)
        if prosody is not None and prosody.volume != 1.0:
            audio = audio * prosody.volume
        return np.clip(audio, -1.0, 1.0).astype(np.float32)

    async def generate_audio(self, text: str, prosody=None) -> Tuple[np.ndarray, int]:
        written = clean(text or "")
        if not written:
            return np.zeros(0, dtype=np.float32), SAMPLE_RATE
        return await asyncio.to_thread(self._say, written, prosody), self.model.sample_rate
