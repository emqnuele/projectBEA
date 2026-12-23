"""Parakeet TDT 0.6B v3, straight on onnxruntime.

It costs what the turn lasts. Whisper pays for a thirty second window however
short the turn is, and most turns of a call are two seconds. It also finds
nothing in silence, and works out the language by itself among twenty-five.

What this adds over running it is the vocabulary: while it writes, the words
it was told about are a little more likely than they would have been, which is
the difference between her own name and `bae`.
"""

import threading
from typing import Any, Dict, Iterable, List, Set, Tuple

import numpy as np

from src.modules.STT.audio import SAMPLE_RATE
from src.utils.onnx_model import MODELS_DIR, ModelFiles, session

LANGUAGES = ("en", "it", "es", "fr", "de", "pt")

FILES = ModelFiles(
    repo="csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
    revision="47ae16ffe8296c615b38407145d645adf5f9e8c0",
    files=("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"),
    folder=f"{MODELS_DIR}/parakeet-tdt-0.6b-v3", megabytes=672)

FFT, WINDOW, HOP, BINS = 512, 400, 160, 128
# symbols it may write without moving on in time: past this it is stuck
MAX_PER_FRAME = 10

# how much likelier a known word is, in log-odds: to start one, and to go on
# with one already started. Tried on names said by two voices in two languages:
# at half of this they are still missed, and `beach`, `bee` and `bella` are left
# alone even with `Bea` in the list
BOOST_START, BOOST_GO_ON = 3.0, 4.5

State = Tuple[np.ndarray, np.ndarray]


def mel_bank() -> np.ndarray:
    """Slaney's mel filters, the ones the model was trained on: (fft bins, mel bins)."""
    steepness = np.log(6.4) / 27

    def hertz(mel: np.ndarray) -> np.ndarray:
        return np.where(mel < 15, mel * 200 / 3, 1000 * np.exp((mel - 15) * steepness))

    edges = hertz(np.linspace(0, 15 + np.log(8) / steepness, BINS + 2))
    bins = np.linspace(0, SAMPLE_RATE / 2, FFT // 2 + 1)[:, None]
    width = np.diff(edges)
    rising, falling = (bins - edges[:-2]) / width[:-1], (edges[2:] - bins) / width[1:]
    bank = np.maximum(0, np.minimum(rising, falling)) * 2 / (edges[2:] - edges[:-2])
    return bank.astype(np.float32)


class Vocabulary:
    """The known words, as the tokens that may come next at each point of each one."""

    def __init__(self, words: Iterable[str], tokens: List[str]):
        self._words = [f" {word.strip().lower()}" for word in words if word.strip()]
        self._tokens = tokens
        self._next: List[Dict[int, List[int]]] = []
        for word in self._words:
            at: Dict[int, List[int]] = {}
            for index, token in enumerate(tokens):
                if not token.strip():
                    # a bare space is the start of every word there is
                    continue
                for place in range(len(word)):
                    # one letter is not enough of a word to bet on
                    if word.startswith(token, place) and (place or len(token) > 2):
                        at.setdefault(place, []).append(index)
            self._next.append(at)
        self._begun: Set[Tuple[int, int]] = set()

    def __bool__(self) -> bool:
        return bool(self._words)

    def forget(self) -> None:
        self._begun = set()

    def favour(self, scores: np.ndarray) -> None:
        for at in self._next:
            scores[at.get(0, [])] += BOOST_START
        for word, place in self._begun:
            scores[self._next[word].get(place, [])] += BOOST_GO_ON

    def wrote(self, token: int) -> None:
        text = self._tokens[token]
        starts = {(word, 0) for word in range(len(self._words))}
        self._begun = {
            (word, place + len(text)) for word, place in self._begun | starts
            if text and self._words[word].startswith(text, place)
            and place + len(text) < len(self._words[word])}


class Parakeet:
    """The three graphs, and the loop that reads one with the other two."""

    megabytes = FILES.megabytes

    def __init__(self, threads: int):
        FILES.fetch()
        self._encoder = session(FILES.path("encoder.int8.onnx"), threads)
        self._decoder = session(FILES.path("decoder.int8.onnx"), 1)
        self._joiner = session(FILES.path("joiner.int8.onnx"), 1)
        with open(FILES.path("tokens.txt"), encoding="utf-8") as file:
            pieces = [line.rstrip("\n").rsplit(" ", 1)[0] for line in file]
        self._pieces = [piece.replace("▁", " ") for piece in pieces]
        # what is not text (`<unk>`, `<|nospeech|>`) is never a piece of a word
        self._plain = ["" if piece.startswith("<") else piece.lower() for piece in self._pieces]
        self._blank = len(pieces) - 1
        self._window = np.pad(np.hanning(WINDOW), (FFT - WINDOW) // 2).astype(np.float32)
        self._bank = mel_bank()
        self._vocabulary = Vocabulary((), self._plain)
        self._lock = threading.Lock()

    def know(self, words: Iterable[str]) -> None:
        vocabulary = Vocabulary(words, self._plain)
        with self._lock:
            self._vocabulary = vocabulary

    def features(self, audio: np.ndarray) -> np.ndarray:
        frames = audio.size // HOP
        sharpened = np.append(audio[:1], audio[1:] - 0.97 * audio[:-1])
        padded = np.pad(sharpened, FFT // 2)
        cut = np.lib.stride_tricks.sliding_window_view(padded, FFT)[::HOP][:frames]
        power = np.abs(np.fft.rfft(cut * self._window)).astype(np.float32) ** 2
        mel = np.log(power @ self._bank + 2.0 ** -24)
        level = (mel - mel.mean(axis=0)) / (mel.std(axis=0, ddof=1) + 1e-5)
        return level.T[None].astype(np.float32)

    def _remember(self, token: int, state: State) -> Tuple[np.ndarray, State]:
        out, _, first, second = self._decoder.run(None, {
            "targets": np.array([[token]], dtype=np.int32),
            "target_length": np.array([1], dtype=np.int32),
            "states.1": state[0], "onnx::Slice_3": state[1]})
        return out, (first, second)

    def hear(self, audio: np.ndarray, language: Any = None) -> Tuple[str, str]:
        """(what was said, the language it says it is in: it never says)."""
        if audio.size < 2 * HOP + 1:
            return "", ""
        # the whole turn at a time: two at once would fight over the same cores
        with self._lock:
            return self._write(self.features(audio)), ""

    def _write(self, features: np.ndarray) -> str:
        encoded, lengths = self._encoder.run(None, {
            "audio_signal": features,
            "length": np.array([features.shape[2]], dtype=np.int64)})
        words, blank = self._vocabulary, self._blank
        words.forget()
        nothing = np.zeros((2, 1, 640), dtype=np.float32)
        context, state = self._remember(blank, (nothing, nothing))
        written: List[int] = []
        at = here = 0
        while at < int(lengths[0]):
            scores = self._joiner.run(None, {
                "encoder_outputs": encoded[:, :, at:at + 1],
                "decoder_outputs": context})[0].reshape(-1)
            tokens, step = scores[:blank + 1].copy(), int(scores[blank + 1:].argmax())
            token = int(tokens.argmax())
            if token != blank and words:
                # only where it heard something: a known word is not looked
                # for in the pauses
                words.favour(tokens)
                token = int(tokens[:blank].argmax())
            if token == blank:
                step = max(step, 1)
            else:
                written.append(token)
                words.wrote(token)
                context, state = self._remember(token, state)
                here += 1
                if here >= MAX_PER_FRAME:
                    step = max(step, 1)
            if step:
                here = 0
            at += step
        return "".join(self._pieces[token] for token in written).strip()
