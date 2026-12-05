"""Whisper on the GPU of an Apple Silicon Mac, through MLX.

faster-whisper has no Metal backend, so on a Mac it runs on the CPU. The same
whisper weights on the GPU, measured on an M5 on 2026-12-05 (12 italian
clips, 2 rounds, `tools/stt_latency.py`): `small` took 1567 ms p50 through
faster-whisper and 150 ms through MLX; `large-v3-turbo` 551 ms, with no
mistake a listener would notice in italian or english. MLX has no beam search,
so a small model on it hears a little worse than on the CPU: see `AUTO_MODELS`.

This is a device of local whisper, not another transcriber: the model the
config names, the language memory, the probe at startup and the fall back to
the CPU are all `faster_whisper_stt`'s. What it hands that code is an object
that answers `transcribe` the way faster-whisper's `WhisperModel` does.
"""

import functools
import importlib
import platform
import sys
import threading
from dataclasses import dataclass
from typing import Any, Iterable, List, Optional, Tuple

from src.utils.logger import get_logger

logger = get_logger("bea.stt.mlx")

SAMPLE_RATE = 16000

# the converted weights mlx-community publishes, by the name the config uses
REPOS = {
    "tiny": "mlx-community/whisper-tiny-mlx",
    "base": "mlx-community/whisper-base-mlx",
    "small": "mlx-community/whisper-small-mlx",
    "medium": "mlx-community/whisper-medium-mlx",
    "large-v2": "mlx-community/whisper-large-v2-mlx",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
    "large-v3-turbo": "mlx-community/whisper-large-v3-turbo",
}

# what `auto` moves to the gpu: mlx decodes greedily, where faster-whisper
# searches five beams, and only these were measured to hear at least as well
# there as `small` on the cpu (2026-12-05, 19 clips: cer 0.01 and 0.00 against
# 0.02). `small` on the gpu heard "boh, non lo so" as "buon appetito!" twice
AUTO_MODELS = frozenset({"medium", "large-v3-turbo"})

# under this, what the voice filter left is not speech worth a decode
MIN_SPEECH_SAMPLES = SAMPLE_RATE // 10


def apple_silicon() -> bool:
    return sys.platform == "darwin" and platform.machine() == "arm64"


@functools.lru_cache(maxsize=1)
def available() -> bool:
    """Whether MLX whisper can run here: an Apple Silicon Mac, with it installed."""
    if not apple_silicon():
        return False
    import importlib.util

    # looked up, not imported: importing takes 1.5 s, and a broken install is
    # still caught where the model loads, which falls back to the cpu
    try:
        return all(importlib.util.find_spec(name) is not None for name in ("mlx", "mlx_whisper"))
    except (ImportError, ValueError):
        return False


def repo_for(model: str) -> Optional[str]:
    """The MLX weights for a faster-whisper model name, or None when there are none."""
    return REPOS.get(model)


def download(model: str, root: str, local_files_only: bool = False) -> str:
    """The weights, into the same folder the CPU weights live in."""
    from huggingface_hub import snapshot_download

    repo = repo_for(model)
    if repo is None:
        raise ValueError(f"no MLX weights for whisper {model!r}")
    return snapshot_download(repo, cache_dir=root or None, local_files_only=local_files_only)


@dataclass
class Segment:
    text: str


@dataclass
class Info:
    language: str
    # mlx does not say how sure it is: counted as sure, as the hosted engines are
    language_probability: float = 1.0


class MlxWhisperModel:
    """One whisper model on the GPU, answering like faster-whisper's `WhisperModel`."""

    def __init__(self, model: str, download_root: Optional[str] = None):
        # by name: mlx installs only on apple silicon, where the other platforms' type check cannot see it
        mx = importlib.import_module("mlx.core")
        load_models = importlib.import_module("mlx_whisper.load_models")

        self.path = download(model, download_root or "")
        # loaded now, so the first person to speak does not wait for the gpu
        load_models.load_model(self.path, dtype=mx.float16)
        # one transcription at a time, as the CPU engine runs with one worker
        self._lock = threading.Lock()

    def transcribe(self, audio: Any, language: Optional[str] = None,
                   temperature: Any = 0.0, vad_filter: bool = False,
                   **_: Any) -> Tuple[Iterable[Segment], Info]:
        import numpy as np

        samples = np.asarray(audio, dtype=np.float32)
        if vad_filter:
            samples = _speech_only(samples)
            if len(samples) < MIN_SPEECH_SAMPLES:
                return [], Info(language=language or "")
        mlx_whisper = importlib.import_module("mlx_whisper")

        with self._lock:
            result = mlx_whisper.transcribe(
                samples, path_or_hf_repo=self.path, language=language,
                temperature=temperature, verbose=None)
        found = result.get("segments")
        segments: List[Segment] = [Segment(text=str(s.get("text", "")))
                                   for s in (found if isinstance(found, list) else [])
                                   if isinstance(s, dict)]
        return segments, Info(language=str(result.get("language") or language or ""))


def _speech_only(audio):
    """What faster-whisper's own voice filter keeps, so both devices hear the same."""
    import numpy as np
    from faster_whisper.vad import VadOptions, collect_chunks, get_speech_timestamps

    chunks = get_speech_timestamps(audio, VadOptions())
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    kept, _ = collect_chunks(audio, chunks)
    return np.concatenate(kept, axis=0) if kept else np.zeros(0, dtype=np.float32)
