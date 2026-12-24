"""SenseVoice Small, straight on onnxruntime: the light one, for East Asia and English.

It reads the whole turn in one pass, so it is the quickest thing here, and it
says which language it heard.
"""

import re
import threading
from typing import Iterable, Optional, Tuple

import numpy as np

from src.modules.STT.audio import SAMPLE_RATE
from src.utils.onnx_model import MODELS_DIR, ModelFiles, session

LANGUAGES = ("en", "ja", "zh", "ko")

FILES = ModelFiles(
    repo="csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17",
    revision="2365baeacb507f821a0c8120fcee3d484dba7a07",
    files=("model.int8.onnx", "tokens.txt"),
    folder=f"{MODELS_DIR}/sense-voice-small", megabytes=240)

FFT, WINDOW, HOP, BINS = 512, 400, 160, 80
# frames are read seven at a time, six apart
STACK, STRIDE = 7, 6

_TAG = re.compile(r"<\|([^|]*)\|>")


def mel_bank() -> np.ndarray:
    """Kaldi's mel filters: (fft bins, mel bins)."""
    def mel(hertz):
        return 1127 * np.log(1 + hertz / 700)

    edges = np.linspace(mel(20), mel(SAMPLE_RATE / 2), BINS + 2)
    bins = mel(np.arange(FFT // 2 + 1) * SAMPLE_RATE / FFT)[:, None]
    step = edges[1] - edges[0]
    bank = np.maximum(0, np.minimum((bins - edges[:-2]) / step, (edges[2:] - bins) / step))
    # kaldi leaves the last bin out
    bank[-1] = 0
    return bank.astype(np.float32)


class SenseVoice:
    megabytes = FILES.megabytes

    def __init__(self, threads: int):
        FILES.fetch()
        self._model = session(FILES.path("model.int8.onnx"), threads)
        facts = self._model.get_modelmeta().custom_metadata_map
        self._mean = np.array(facts["neg_mean"].split(","), dtype=np.float32)
        self._scale = np.array(facts["inv_stddev"].split(","), dtype=np.float32)
        self._languages = {key[5:]: int(value) for key, value in facts.items()
                           if key.startswith("lang_")}
        self._with_punctuation = int(facts["with_itn"])
        with open(FILES.path("tokens.txt"), encoding="utf-8") as file:
            self._pieces = [line.rstrip("\n").rsplit(" ", 1)[0] for line in file]
        self._window = np.hamming(WINDOW).astype(np.float32)
        self._bank = mel_bank()
        self._lock = threading.Lock()

    def know(self, words: Iterable[str]) -> None:
        """It writes a turn in one go: there is no word to lean towards while it does."""

    def features(self, audio: np.ndarray) -> np.ndarray:
        cut = np.lib.stride_tricks.sliding_window_view(audio * 32768.0, WINDOW)[::HOP]
        cut = cut - cut.mean(axis=1, keepdims=True)
        cut = (cut - 0.97 * np.concatenate([cut[:, :1], cut[:, :-1]], axis=1)) * self._window
        power = np.abs(np.fft.rfft(cut, FFT)).astype(np.float32) ** 2
        mel = np.log(np.maximum(power @ self._bank, np.finfo(np.float32).eps))

        padded = np.concatenate([np.repeat(mel[:1], STACK // 2, axis=0), mel])
        count = -(-len(mel) // STRIDE)
        which = np.minimum(np.arange(count)[:, None] * STRIDE + np.arange(STACK), len(padded) - 1)
        stacked = padded[which].reshape(count, STACK * BINS)
        return ((stacked + self._mean) * self._scale)[None].astype(np.float32)

    def hear(self, audio: np.ndarray, language: Optional[str] = None) -> Tuple[str, str]:
        """(what was said, the language it was said in)."""
        if audio.size < WINDOW:
            return "", ""
        features = self.features(audio)
        with self._lock:
            scores = self._model.run(None, {
                "x": features,
                "x_length": np.array([features.shape[1]], dtype=np.int32),
                "language": np.array([self._languages.get(language or "auto", 0)], dtype=np.int32),
                "text_norm": np.array([self._with_punctuation], dtype=np.int32)})[0][0]
        best = scores.argmax(axis=1)
        # a token held over several frames is one token, and zero is none
        kept = best[(best != 0) & (best != np.append(-1, best[:-1]))]
        said = "".join(self._pieces[token] for token in kept)
        tags = _TAG.findall(said)
        return _TAG.sub("", said).replace("▁", " ").strip(), tags[0] if tags else ""
