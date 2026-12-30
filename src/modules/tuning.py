"""Which voice and which ears this machine runs best, by trying them.

Tables of other people's timings do not say how long *this* laptop takes with a
game open. So every engine that runs here says two lines in her language, every
transcriber hears one of them back, and what comes out is timed and compared.

One run at a time, on a thread, and one engine in memory at a time.
"""

from __future__ import annotations

import asyncio
import gc
import os
import statistics
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, Iterable, List, Optional, Tuple

from src.core import language as language_module
from src.core import perf
from src.interfaces.base_interfaces import STTInterface, TTSInterface
from src.modules.STT import providers as transcribers
from src.modules.STT.factory import build_engine as build_ears
from src.modules.tts import providers as voices
from src.modules.tts.audition import STUDIO_LINES, wav
from src.modules.tts.effects import as_mono
from src.modules.tts.factory import build_engine as build_voice
from src.modules.tts.styled import AsEngine
from src.utils.late import late
from src.utils.logger import get_logger
from src.utils.text_match import plain

if TYPE_CHECKING:
    import numpy as np
else:
    np = late("numpy")

logger = get_logger("bea.tuning")

VOICE, EARS = "voice", "ears"

# what she says first in an answer is short, and it is what somebody waits for
OPENINGS = {
    "en": "Oh, there you are!", "it": "Oh, eccoti qui!", "ja": "あ、来たね！", "es": "¡Ah, aquí estás!",
    "fr": "Ah, te voilà !", "de": "Ah, da bist du ja!", "pt": "Ah, aí está você!", "zh": "啊，你来了！",
    "ko": "아, 왔구나!",
}

# each thing is timed this many times and the middle one counts
ROUNDS = 3

# slower than this and a sentence is not ready when the one before it ends,
# with a game and a stream taking their share
KEEPS_UP = 2.5
SOON_ENOUGH_MS = 900
# a turn heard later than this is a pause everybody notices
HEARD_MS = 1200
# transcripts this close are the same transcript, with luck of the draw
AS_GOOD = 0.05

_QUALITY = {"great": 2, "good": 1}


@dataclass(frozen=True)
class Candidate:
    kind: str
    id: str
    label: str
    # nothing to download
    here: bool
    megabytes: int
    # by their own names, when it does not know every one she does
    languages: Tuple[str, ...] = ()


@dataclass
class Result:
    kind: str
    id: str
    label: str
    # voice: the opening. Ears: the whole line
    ms: int = 0
    # how much faster than she talks. Voice only
    pace: float = 0.0
    # how much of the line came back, from 0 to 1. Ears only
    right: float = 0.0
    heard: str = ""
    error: str = ""


@dataclass
class Run:
    running: bool = False
    # who is being tried, and how far along that is
    now: str = ""
    done: int = 0
    total: int = 0
    language: str = ""
    results: List[Result] = field(default_factory=list)
    error: str = ""


def spoken(config: Any) -> str:
    """The language to try them in: hers, or English when she follows whoever writes."""
    code = language_module.resolve(getattr(config, "language", ""))
    return code if code in STUDIO_LINES else "en"


def candidates(config: Any) -> List[Candidate]:
    """Every engine that runs here and knows her language."""
    code = spoken(config)
    found = [Candidate(VOICE, row.id, row.label, _voice_here(config, row.id), row.megabytes,
                       _named(voices.languages(row)))
             for row in voices.PROVIDERS.values() if row.local and voices.speaks(row, code)]
    for ears in transcribers.PROVIDERS.values():
        if ears.local and transcribers.hears(ears, code):
            here, megabytes = _ears_here(config, ears)
            found.append(Candidate(EARS, ears.id, ears.label, here, megabytes, _named(ears.languages)))
    return found


def _named(codes: Iterable[str]) -> Tuple[str, ...]:
    known = set(codes) - {language_module.AUTO}
    return () if known >= set(STUDIO_LINES) else tuple(language_module.endonym(c) for c in sorted(known))


def _voice_here(config: Any, name: str) -> bool:
    if name == "kokoro":
        from src.modules.tts.kokoro_tts_wrapper import normalize_model_file, placed
        return os.path.isfile(placed(normalize_model_file(config.kokoro_model)))
    from src.setup.prefetch import voice_files
    files = voice_files(name, voices.voice_for_provider(
        AsEngine(config, name, language=spoken(config)), voices.PROVIDERS[name]).id, config)
    return files is None or files.here


def _ears_here(config: Any, row: transcribers.Transcriber) -> Tuple[bool, int]:
    from src.setup.prefetch import DEFAULT_WHISPER_ROOT, ear_files

    files = ear_files(row.id, spoken(config))
    if files is not None:
        return files.here, files.megabytes
    from src.modules.STT.faster_whisper_stt import (
        WEIGHTS_MB,
        configured_model,
        device_for,
        weights_downloader,
        weights_here,
    )
    model = configured_model(config)
    root = config.faster_whisper_download_root or DEFAULT_WHISPER_ROOT
    return (weights_here(model, root, weights_downloader(device_for(config, model))),
            WEIGHTS_MB.get(model, 0))


def picks(results: List[Result]) -> Dict[str, Dict[str, Any]]:
    """The one to use of each kind, and whether this machine is up to it."""
    chosen: Dict[str, Dict[str, Any]] = {}
    said = [r for r in results if r.kind == VOICE and not r.error]
    if said:
        easy = [r for r in said if r.pace >= KEEPS_UP and r.ms <= SOON_ENOUGH_MS]
        best = max(easy, key=lambda r: (_QUALITY.get(voices.PROVIDERS[r.id].quality, 0), -r.ms)) \
            if easy else max(said, key=lambda r: r.pace)
        chosen[VOICE] = {"id": best.id, "comfortable": bool(easy)}
    heard = [r for r in results if r.kind == EARS and not r.error and r.right > 0]
    if heard:
        top = max(r.right for r in heard)
        best = min((r for r in heard if r.right >= top - AS_GOOD), key=lambda r: r.ms)
        chosen[EARS] = {"id": best.id, "comfortable": best.ms <= HEARD_MS}
    return chosen


def right(heard: str, line: str) -> float:
    """How much of the line came back, counting what was made up against it."""
    from difflib import SequenceMatcher
    return SequenceMatcher(None, plain(line).replace(" ", ""), plain(heard).replace(" ", ""),
                           autojunk=False).ratio()


class Tuner:
    def __init__(self, voice: Callable[[Any, str], TTSInterface] = build_voice,
                 ears: Callable[[Any, str], STTInterface] = build_ears):
        self._voice, self._ears = voice, ears
        self.run = Run()
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def state(self) -> Dict[str, Any]:
        run = self.run
        return {**asdict(run), "picks": {} if run.running else picks(run.results),
                "cores": perf.physical_cores()}

    def start(self, config: Any, wanted: List[Candidate]) -> bool:
        """Tries them in the background. False when a run is already going."""
        with self._lock:
            if self.run.running:
                return False
            self._stop.clear()
            # the voices first: the ears are given what one of them said
            wanted = sorted(wanted, key=lambda c: c.kind != VOICE)
            self.run = Run(running=True, total=len(wanted), language=spoken(config))
        threading.Thread(target=self._go, args=(config, wanted), daemon=True, name="tuning").start()
        return True

    def stop(self) -> None:
        """After the one being tried: a download or a render is not cut in half."""
        self._stop.set()

    def _go(self, config: Any, wanted: List[Candidate]) -> None:
        run = self.run
        clip: Optional[Tuple[np.ndarray, int]] = None
        path = ""
        try:
            for candidate in wanted:
                if self._stop.is_set():
                    break
                run.now = candidate.label
                result = Result(candidate.kind, candidate.id, candidate.label)
                try:
                    if candidate.kind == VOICE:
                        clip = self._say(config, result, run.language) or clip
                    else:
                        if not path:
                            path = self._recorded(config, clip, run.language)
                        self._hear(config, result, path, run.language)
                except Exception as e:
                    result.error = str(e)[:300] or type(e).__name__
                    logger.warning(f"{candidate.id} could not be tried: {e}")
                run.results.append(result)
                run.done += 1
                # one engine in memory at a time, or the next is timed while it swaps
                gc.collect()
        except Exception as e:
            run.error = str(e)[:300]
        finally:
            if path:
                Path(path).unlink(missing_ok=True)
            run.now, run.running = "", False

    def _say(self, config: Any, result: Result, code: str) -> Tuple[np.ndarray, int]:
        voice = self._voice(AsEngine(config, result.id, language=code), result.id)
        try:
            # the first line of a fresh engine pays for the engine
            asyncio.run(voice.generate_audio(OPENINGS[code]))
            result.ms = round(1000 * statistics.median(
                _timed(lambda: asyncio.run(voice.generate_audio(OPENINGS[code])))[0]
                for _ in range(ROUNDS)))
            took, (audio, rate) = _timed(lambda: asyncio.run(voice.generate_audio(STUDIO_LINES[code])))
        finally:
            close = getattr(voice, "close", None)
            if close is not None:
                close()
        sound = as_mono(audio)
        if not sound.size:
            raise RuntimeError(str(getattr(voice, "last_error", "") or "it made no sound"))
        result.pace = round(sound.size / rate / max(took, 1e-3), 1)
        return sound, rate

    def _recorded(self, config: Any, clip: Optional[Tuple[np.ndarray, int]], code: str) -> str:
        """The line as a file. Her own voice says it when no voice was tried."""
        if clip is None:
            name = config.tts_provider
            voice = self._voice(AsEngine(config, name, language=code), name)
            audio, rate = asyncio.run(voice.generate_audio(STUDIO_LINES[code]))
            clip = as_mono(audio), rate
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
            handle.write(wav(*clip))
        return handle.name

    def _hear(self, config: Any, result: Result, path: str, code: str) -> None:
        ears = self._ears(config, result.id)
        ears.transcribe(path, code)
        times = []
        for _ in range(ROUNDS):
            took, result.heard = _timed(lambda: ears.transcribe(path, code))
            times.append(took)
        if not result.heard:
            raise RuntimeError(str(getattr(ears, "last_error", "") or "it heard nothing"))
        result.ms = round(1000 * statistics.median(times))
        result.right = round(right(result.heard, STUDIO_LINES[code]), 3)


def _timed(run: Callable[[], Any]) -> Tuple[float, Any]:
    started = time.perf_counter()
    out = run()
    return time.perf_counter() - started, out
