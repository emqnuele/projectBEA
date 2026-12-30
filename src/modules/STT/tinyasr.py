"""TinyASR, Telegram's transcriber: her ears unless somebody picks others.

A pack of thirty megabytes knows one to four languages, and four more megabytes
tell which language is being spoken. The engine is a library in Rust with no
dependencies, called through its C API. It comes with her, built for each
system by `tools/build_tinyasr.sh`.
"""

import ctypes as c
import gzip
import json
import platform
import sys
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Tuple

import numpy as np

from src.core import perf
from src.modules.STT.audio import SAMPLE_RATE
from src.utils.logger import get_logger
from src.utils.onnx_model import MODELS_DIR, ModelFiles

logger = get_logger("bea.stt.tinyasr")

# language -> (the pack that knows it, what the pack calls it)
PACKS: Dict[str, Tuple[str, str]] = {
    "en": ("en-es-it-pt", "en"), "it": ("en-es-it-pt", "it"),
    "es": ("en-es-it-pt", "es"), "pt": ("en-es-it-pt", "pt"),
    "fr": ("fr-de", "fr"), "de": ("fr-de", "de"),
    "ja": ("ja", "ja"), "ko": ("ko", "ko"), "zh": ("zh", "zh-Hans"),
}
LANGUAGES = tuple(PACKS)

VAD, WHICH = "models/silero_vad.onnx.gz", "models/tinylid.bin.gz"
MEGABYTES = 38

LIBRARIES = Path(__file__).with_name("tinyasr_lib")
# of the C API: another one takes other arguments
API = 10

# paths tried side by side while it writes. One is no quicker and hears worse
BEAM, GREEDY = 4, 1
# how much likelier a known word is, for each of its pieces. Under this most names
# are still missed; at 6 `Bea` is written twice, at 8 everywhere
FAVOUR = 4.0
# in German that already puts names where nobody said one, and in a script that is
# not theirs it does at any strength
FAVOUR_IN = {"de": 2.5, "ja": 0.0, "ko": 0.0, "zh": 0.0}

# a microphone this quiet loses words, and is brought up to this
QUIET, RAISED = 0.05, 0.2

# this much of a turn says its language, and reading more of it only takes longer
TELLING_S = 6.0


def sure_enough(seconds: float) -> float:
    """How sure it has to be to leave the language of the last turns.

    On speech in nine languages, a guess over this was right 99 times in 100. A
    guess at one second of it is a coin toss, and one at four seconds is not.
    """
    return min(0.8, max(0.4, 1.1 - 0.2 * seconds))


def files_for(language: Optional[str]) -> ModelFiles:
    """What it needs on disk to hear a language. English's pack when there is none."""
    pack, _ = PACKS.get(language or "", PACKS["en"])
    return ModelFiles(
        repo="TelegramMessenger/TinyASR", revision="0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239",
        files=(f"models/{pack}.tzf.gz", VAD, WHICH),
        folder=f"{MODELS_DIR}/tinyasr", megabytes=MEGABYTES)


def library_path() -> Optional[Path]:
    """The build for this machine, or None when there is none."""
    system = {"linux": "linux", "darwin": "macos", "win32": "windows"}.get(sys.platform, "")
    machine = {"amd64": "x86_64", "aarch64": "arm64"}.get(platform.machine().lower(),
                                                       platform.machine().lower())
    suffix = {"linux": "so", "macos": "dylib", "windows": "dll"}.get(system, "")
    path = LIBRARIES / f"{system}-{machine}.{suffix}"
    return path if path.is_file() else None


@lru_cache(maxsize=1)
def library() -> Any:
    """The engine, with its functions described. Raises where it cannot run."""
    path = library_path()
    if path is None:
        raise RuntimeError(f"TinyASR has no build for {platform.system()} on {platform.machine()}: "
                           "pick another transcriber in Settings → Hearing")
    lib = c.CDLL(str(path))
    data, text, size, model = c.c_char_p, c.c_char_p, c.c_size_t, c.c_void_p
    for name, answer, takes in (
            ("tinyasr_version", c.c_uint32, ()),
            ("tinyasr_load", model, (data, size, data, size, text, size)),
            ("tinyasr_set_threads", None, (model, c.c_uint32)),
            ("tinyasr_free", None, (model,)),
            ("tinyasr_file_new", model, (model, text, c.c_uint32, text, size)),
            ("tinyasr_file_set_context", None, (model, text, text, text, c.c_float)),
            ("tinyasr_file_push", None, (model, c.c_void_p, size)),
            ("tinyasr_file_finish", None, (model,)),
            ("tinyasr_file_next", text, (model,)),
            ("tinyasr_file_free", None, (model,)),
            ("tinylid_load", model, (data, size)),
            ("tinylid_free", None, (model,)),
            ("tinylid_set_vad", c.c_int32, (model, data, size)),
            ("tinylid_set_threads", None, (model, c.c_uint32)),
            ("tinylid_detect", c.c_int32,
             (model, c.c_void_p, size, text, text, size, c.POINTER(c.c_float)))):
        function = getattr(lib, name)
        function.restype, function.argtypes = answer, takes
    if lib.tinyasr_version() != API:
        raise RuntimeError(f"the TinyASR library is version {lib.tinyasr_version()}, not {API}")
    return lib


def supported() -> bool:
    """Whether this machine can run it at all."""
    try:
        return library() is not None
    except (OSError, RuntimeError, AttributeError):
        return False


def written(pieces: Iterable[Dict[str, Any]]) -> str:
    """The words as a line. One that says `join` goes against the word before it."""
    line = ""
    for piece in pieces:
        line += piece["text"] if piece.get("join") or not line else f" {piece['text']}"
    return line.strip()


class Pack:
    """One recognizer: a few languages, loaded."""

    def __init__(self, files: ModelFiles, threads: int):
        self._lib = library()
        weights, vad = _read(files, files.files[0]), _read(files, VAD)
        why = c.create_string_buffer(512)
        self._model = self._lib.tinyasr_load(weights, len(weights), vad, len(vad), why, len(why))
        if not self._model:
            raise RuntimeError(f"{files.files[0]} would not load: {_text(why)}")
        self._lib.tinyasr_set_threads(self._model, threads)

    def write(self, audio: np.ndarray, code: str, beam: int, words: str = "",
              favour: float = FAVOUR) -> str:
        why = c.create_string_buffer(512)
        turn = self._lib.tinyasr_file_new(self._model, code.encode(), beam, why, len(why))
        if not turn:
            raise RuntimeError(_text(why))
        try:
            if words and favour > 0:
                self._lib.tinyasr_file_set_context(turn, None, words.encode(), None, favour)
            self._lib.tinyasr_file_push(turn, audio.ctypes.data, audio.size)
            self._lib.tinyasr_file_finish(turn)
            pieces = []
            while (said := self._lib.tinyasr_file_next(turn)) is not None:
                pieces += json.loads(said)
            return written(pieces)
        finally:
            self._lib.tinyasr_file_free(turn)

    def __del__(self) -> None:
        if getattr(self, "_model", None):
            self._lib.tinyasr_free(self._model)


class Which:
    """Which language somebody is speaking."""

    def __init__(self, files: ModelFiles, threads: int):
        self._lib = library()
        weights, vad = _read(files, WHICH), _read(files, VAD)
        self._model = self._lib.tinylid_load(weights, len(weights))
        if not self._model or self._lib.tinylid_set_vad(self._model, vad, len(vad)) != 0:
            raise RuntimeError(f"{WHICH} would not load")
        self._lib.tinylid_set_threads(self._model, threads)

    def tell(self, audio: np.ndarray) -> Tuple[str, float]:
        """(the language, how sure). An empty one when nobody is speaking."""
        code, sure = c.create_string_buffer(32), c.c_float()
        found = self._lib.tinylid_detect(self._model, audio.ctypes.data, audio.size,
                                         ",".join(LANGUAGES).encode(), code, len(code), c.byref(sure))
        return (_text(code), sure.value) if found == 1 else ("", 0.0)

    def __del__(self) -> None:
        if getattr(self, "_model", None):
            self._lib.tinylid_free(self._model)


class TinyASR:
    """The packs she has needed so far, and the choice between them.

    The first one is fetched and loaded on a thread: a start does not wait for
    it, and a turn that comes before it is there does.
    """

    megabytes = MEGABYTES
    # it drops what is not speech by itself
    knows_silence = True

    def __init__(self, threads: int, language: Optional[str] = None):
        library()
        self._threads = threads
        self._packs: Dict[str, Pack] = {}
        self._which: Optional[Which] = None
        self._words = ""
        # what is spoken when a turn is too short to tell
        self._likely = language
        self._preparing = 0
        # why the last language asked for ahead could not be had
        self.trouble = ""
        self._loading = threading.Lock()
        # turns read at once. The models are only read while they work, and a step
        # that finds the engine's threads busy runs on its own
        self._hearing = threading.BoundedSemaphore(perf.physical_cores())
        self.prepare(language)

    @property
    def loading(self) -> bool:
        return self._preparing > 0

    def know(self, words: Iterable[str]) -> None:
        self._words = " ".join(words)

    def lean(self, language: Optional[str]) -> None:
        self._likely = language

    def prepare(self, language: Optional[str]) -> None:
        """Gets a language ready, before anybody speaks it."""
        if PACKS.get(language or "", PACKS["en"])[0] not in self._packs:
            self._preparing += 1
            threading.Thread(target=self._try, args=(language,), daemon=True,
                             name="tinyasr-pack").start()

    def settle(self) -> None:
        """Waits for the language it will most likely hear. Raises when it cannot be had."""
        self._pack(self._likely)

    def _try(self, language: Optional[str]) -> None:
        try:
            self._pack(language)
            self.trouble = ""
        except Exception as e:
            # the turn that needs it tries again, and says so if it fails there too
            self.trouble = str(e)
            logger.warning(f"TinyASR is not ready for {language or 'English'} yet: {e}")
        finally:
            self._preparing -= 1

    def _pack(self, language: Optional[str]) -> Pack:
        name, _ = PACKS.get(language or "", PACKS["en"])
        pack = self._packs.get(name)
        # a turn in a language she has does not wait for another one to load
        if pack is not None:
            return pack
        with self._loading:
            if name not in self._packs:
                files = files_for(language)
                files.fetch()
                if self._which is None:
                    self._which = Which(files, self._threads)
                started = time.monotonic()
                self._packs[name] = Pack(files, self._threads)
                logger.info(f"TinyASR loaded {name} in {time.monotonic() - started:.1f}s, "
                            f"{self._threads} threads")
            return self._packs[name]

    def _tell(self, audio: np.ndarray) -> Tuple[str, bool]:
        """(the language it sounds like, whether that is worth believing)."""
        if self._which is None:
            self._pack(self._likely)
        assert self._which is not None
        start = audio[:int(TELLING_S * SAMPLE_RATE)]
        code, sure = self._which.tell(start)
        if not code and start.size < audio.size:
            # a long silence before the first word
            start = audio
            code, sure = self._which.tell(audio)
        return code, bool(code) and sure >= sure_enough(start.size / SAMPLE_RATE)

    def _write(self, audio: np.ndarray, code: str) -> str:
        pack, name, favour = self._pack(code), PACKS[code][1], FAVOUR_IN.get(code, FAVOUR)
        # weighing several paths, it sometimes settles on silence for a word alone
        return (pack.write(audio, name, BEAM, self._words, favour)
                or pack.write(audio, name, GREEDY))

    def hear(self, audio: np.ndarray, language: Optional[str] = None) -> Tuple[str, str]:
        """(what was said, the language it was said in, or nothing when that is not certain)."""
        audio = np.ascontiguousarray(audio, dtype=np.float32)
        if not audio.size:
            return "", ""
        # several people at once are read side by side, up to one turn a core
        with self._hearing:
            if language in PACKS:
                return self._write(louder(audio), language), ""
            code, certain = self._tell(audio)
            if not code:
                # nobody is speaking
                return "", ""
            first = code if certain or self._likely not in PACKS else self._likely
            audio = louder(audio)
            said = self._write(audio, first)
            if not said and first != code:
                said = self._write(audio, code)
        return said, code if certain and said else ""


def louder(audio: np.ndarray) -> np.ndarray:
    """A quiet recording brought up to where speech usually is."""
    level = float(np.percentile(np.abs(audio), 99.5))
    return audio * np.float32(RAISED / level) if 1e-4 < level < QUIET else audio


def _read(files: ModelFiles, name: str) -> bytes:
    with gzip.open(files.path(name)) as file:
        return file.read()


def _text(buffer: Any) -> str:
    return buffer.value.decode("utf-8", "replace")
