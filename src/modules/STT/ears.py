"""Her ears, whichever transcriber they are made of.

What is hers and not the transcriber's: the names she knows, what to do when it
cannot hear, and changing it while she is live. The one she has keeps listening
until the new one is loaded.
"""

import threading
import time
from typing import Any, Callable, Dict, Iterable, Optional

from src.interfaces.base_interfaces import STTInterface
from src.modules.STT import vocabulary
from src.utils.logger import get_logger

logger = get_logger("bea.stt.ears")

# after a failure the backup listens this long: a service that is down costs
# its whole timeout at every turn it is given another chance
BENCH_S = 30.0

Build = Callable[[Any, str], STTInterface]


class Ears(STTInterface):
    """A transcriber, and everything around it. `build(config, name)` makes one."""

    def __init__(self, config: Any, name: str, engine: STTInterface, build: Build,
                 clock: Callable[[], float] = time.monotonic):
        self._build = build
        self._clock = clock
        self._lock = threading.Lock()
        self._config = config
        self.name, self.engine = name, engine
        self.backup_name, self.backup = "", None
        # what is being loaded, "" for nothing
        self._loading = self._loading_backup = ""
        self._error = ""
        self._benched_until = 0.0
        self._words: Iterable[str] = ()
        self._speller = vocabulary.Speller()
        self._read_hearing()

    # --- listening ------------------------------------------------------------

    def warm(self) -> None:
        warm = getattr(self.engine, "warm", None)
        if warm is not None:
            warm()

    def transcribe(self, audio_path: str, language: Optional[str] = None) -> str:
        engine, backup = self.engine, self.backup
        if backup is not None and self._clock() < self._benched_until:
            engine, backup = backup, engine
        heard, failed = self._try(engine, audio_path, language)
        if failed and backup is not None:
            if engine is self.engine:
                self._benched_until = self._clock() + BENCH_S
                logger.warning(f"{self.name} could not hear that ({failed}); "
                               f"{self.backup_name} listens for it.")
            heard, _ = self._try(backup, audio_path, language)
        return self._speller.read(heard)

    @staticmethod
    def _try(engine: STTInterface, path: str, language: Optional[str]) -> tuple:
        """(what it heard, why it could not). Silence is not a failure."""
        try:
            heard = engine.transcribe(path, language) or ""
        except Exception as e:
            return "", str(e) or type(e).__name__
        return heard, "" if heard else str(getattr(engine, "last_error", None) or "")

    def status(self) -> Dict[str, Any]:
        """The transcriber's own account, and what is around it."""
        status = getattr(self.engine, "status", None)
        own = status() if status is not None else {"provider": self.name, "loaded": True}
        return {**own, "loading": self._loading or own.get("loading", ""), "error": self._error,
                "backup": self.backup_name,
                "on_backup": self.backup is not None and self._clock() < self._benched_until}

    # --- configuration ----------------------------------------------------------

    def reload_config(self, config: Any) -> None:
        self._config = config
        wanted = (getattr(config, "stt_provider", "") or "").strip()
        if not wanted or wanted == self.name:
            self._loading = ""
            self.engine.reload_config(config)
        elif wanted != self._loading:
            self._loading, self._error = wanted, ""
            # weights to download, a graph to load: seconds to minutes
            threading.Thread(target=self._change, args=(wanted,), daemon=True,
                             name="ears-engine").start()
        self._read_hearing()

    def _change(self, wanted: str) -> None:
        engine, error = self._make(wanted)
        with self._lock:
            # the mind was changed again while this one loaded
            if self._loading != wanted:
                return
            self._loading, self._error = "", error
            if engine is None:
                logger.error(f"could not switch her ears to {wanted}, keeping {self.name}: {error}")
                return
            self.engine, self.name, self._benched_until = engine, wanted, 0.0
        # what was saved while it was loading
        engine.reload_config(self._config)
        logger.info(f"she now hears through {wanted}.")

    def _make(self, wanted: str) -> tuple:
        try:
            engine = self._build(self._config, wanted)
        except Exception as e:
            return None, str(e)
        settle = getattr(engine, "settle", None)
        if settle is not None:
            settle()
        status = getattr(engine, "status", None)
        state = status() if status is not None else {}
        if not state.get("loaded", True):
            return None, str(state.get("last_error") or "it could not be loaded")
        _know(engine, self._words)
        return engine, ""

    def _read_hearing(self) -> None:
        hearing = getattr(self._config, "hearing", None) or {}
        words = vocabulary.of(self._config)
        self._speller = vocabulary.Speller(words, hearing.get("corrections") or ())
        if words != self._words:
            self._words = words
            for engine in (self.engine, self.backup):
                _know(engine, words)
        self._prepare_backup(str(hearing.get("backup") or ""))

    def _prepare_backup(self, wanted: str) -> None:
        """Loads the one that listens when hers cannot, before it is needed."""
        if wanted in ("", "off", self.name):
            self.backup, self.backup_name, self._loading_backup = None, "", ""
        elif wanted == self.backup_name:
            if self.backup is not None:
                self.backup.reload_config(self._config)
        elif wanted != self._loading_backup:
            self._loading_backup = wanted
            threading.Thread(target=self._load_backup, args=(wanted,), daemon=True,
                             name="ears-backup").start()

    def _load_backup(self, wanted: str) -> None:
        engine, error = self._make(wanted)
        with self._lock:
            if self._loading_backup != wanted:
                return
            self._loading_backup = ""
            if engine is None:
                logger.error(f"the backup ears {wanted} could not be loaded: {error}")
                return
            self.backup, self.backup_name = engine, wanted
        logger.info(f"{wanted} will listen if {self.name} cannot.")


def _know(engine: Optional[STTInterface], words: Iterable[str]) -> None:
    know = getattr(engine, "know", None)
    if know is not None:
        know(words)
