"""Her voice, whichever engine makes it.

The engine turns words into samples; everything that makes them *hers* is
here, once, so it survives changing engine: how she says the names it gets
wrong, her pace and pitch, the treatment of the sound, and who speaks when the
engine cannot. It is also what lets the engine be swapped while she is live:
the one she has keeps talking until the new one is loaded.

With nothing configured it hands over exactly what the engine made.
"""

import asyncio
import contextlib
import dataclasses
import threading
import time
from typing import Any, AsyncGenerator, AsyncIterator, Callable, Dict, Optional, Tuple

import numpy as np

from src.core.expression.prosody import NEUTRAL
from src.interfaces.base_interfaces import TTSInterface
from src.modules.tts import effects
from src.modules.tts.pronounce import Pronunciations
from src.utils.logger import get_logger

logger = get_logger("bea.tts.voice")

# after a failure the backup keeps the floor this long: an engine that is down
# costs its whole timeout at every sentence it is given another chance
BENCH_S = 30.0

# how close two paces are the same one
SAME = 1e-3

Engine = Tuple[str, TTSInterface]
Audio = Tuple[Any, int]


class StyledVoice(TTSInterface):
    """An engine, dressed. `build(config, name)` makes the engine of that name."""

    def __init__(self, config: Any, name: str, engine: TTSInterface,
                 build: Callable[[Any, str], TTSInterface],
                 clock: Callable[[], float] = time.monotonic):
        self._config = config
        self._build = build
        self._clock = clock
        self.name = name
        self.engine = engine
        self.backup: Optional[Engine] = None
        self.mix = effects.Mix()
        self.words = Pronunciations()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._lock = threading.Lock()
        self._loading = ""
        self._loading_backup = ""
        self._error = ""
        self._benched_until = 0.0
        self._closed = False
        self._read_style()

    # --- what the sink asks an engine for ------------------------------------

    @property
    def pieces_in_flight(self) -> int:  # type: ignore[override]
        return int(getattr(self.engine, "pieces_in_flight", 1) or 1)

    @property
    def rates(self) -> Optional[Tuple[float, float]]:  # type: ignore[override]
        return self.engine.rates

    @property
    def has_pitch(self) -> bool:  # type: ignore[override]
        return self.engine.has_pitch

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        _tell(self.engine, "bind_loop", loop)

    def warm(self) -> None:
        _tell(self.engine, "warm")

    def close(self) -> None:
        self._closed = True
        _tell(self.engine, "close")
        if self.backup is not None:
            _tell(self.backup[1], "close")

    def status(self) -> Dict[str, Any]:
        """Who is speaking, who is being loaded, and what last went wrong."""
        return {
            "engine": self.name,
            "loading": self._loading,
            "error": self._error,
            "backup": self.backup[0] if self.backup else "",
            "on_backup": bool(self.backup) and self._clock() < self._benched_until,
        }

    # --- configuration --------------------------------------------------------

    def reload_config(self, config: Any) -> None:
        from src.modules.tts.factory import backend_name

        self._config = config
        self._read_style()
        wanted = backend_name(config)
        if wanted == self.name:
            self._loading = ""
            self.engine.reload_config(config)
            return
        if wanted == self._loading:
            return
        self._loading, self._error = wanted, ""
        # weights to download, a graph to load: seconds to minutes, and she
        # goes on with the voice she has
        threading.Thread(target=self._change_engine, args=(wanted,), daemon=True,
                         name="voice-engine").start()

    def _change_engine(self, wanted: str) -> None:
        try:
            engine = self._build(self._config, wanted)
        except Exception as e:
            logger.error(f"could not switch her voice to {wanted}, keeping {self.name}: {e}")
            if self._loading == wanted:
                self._loading, self._error = "", f"{wanted}: {e}"
            return
        with self._lock:
            # the mind was changed again while this one loaded
            if self._closed or self._loading != wanted:
                _tell(engine, "close")
                return
            before, self.engine, self.name = self.engine, engine, wanted
            self._loading, self._benched_until = "", 0.0
        # what was saved while it was loading
        engine.reload_config(self._config)
        if self._loop is not None:
            _tell(engine, "bind_loop", self._loop)
        _tell(before, "close")
        logger.info(f"she now speaks through {wanted}.")

    def _read_style(self) -> None:
        style = getattr(self._config, "voice", None) or {}
        self.mix = effects.mix_from(style)
        self.words = Pronunciations(style.get("pronunciations") or ())
        self._prepare_backup(str(style.get("backup") or ""))

    def _prepare_backup(self, wanted: str) -> None:
        """Loads the engine that speaks when hers cannot, before it is needed."""
        have = self.backup[0] if self.backup else ""
        if wanted in ("", "off"):
            if self.backup is not None:
                _tell(self.backup[1], "close")
            self.backup, self._loading_backup = None, ""
        elif wanted == have:
            assert self.backup is not None
            self.backup[1].reload_config(AsEngine(self._config, wanted))
        elif wanted != self._loading_backup:
            self._loading_backup = wanted
            threading.Thread(target=self._load_backup, args=(wanted,), daemon=True,
                             name="voice-backup").start()

    def _load_backup(self, wanted: str) -> None:
        try:
            engine = self._build(AsEngine(self._config, wanted), wanted)
        except Exception as e:
            logger.error(f"the backup voice {wanted} could not be loaded: {e}")
            if self._loading_backup == wanted:
                self._loading_backup = ""
            return
        with self._lock:
            if self._closed or self._loading_backup != wanted:
                _tell(engine, "close")
                return
            before, self.backup, self._loading_backup = self.backup, (wanted, engine), ""
        if before is not None:
            _tell(before[1], "close")
        logger.info(f"{wanted} will speak if her own voice fails.")

    # --- saying something -----------------------------------------------------

    def _ask(self, engine: TTSInterface, prosody: Any) -> Tuple[Any, float, float]:
        """(what to ask of the engine, how much faster to play it, what is left to shift).

        Only `None` and the caller's own prosody go through untouched, which is
        what keeps an unconfigured voice identical to the engine's.
        """
        mix = self.mix
        raised = effects.ratio_of(mix.pitch)
        if mix.mood_pitch and not engine.has_pitch and prosody is not None:
            raised *= effects.ratio_for_hz(prosody.pitch_hz)
        if abs(raised - 1.0) < SAME and abs(mix.speed - 1.0) < SAME:
            return prosody, 1.0, 1.0

        asked = prosody if prosody is not None else NEUTRAL
        pace = asked.rate * mix.speed
        if engine.rates is None:
            # nothing to slow down: the shifter does it all, and the pace stays
            return prosody, 1.0, raised
        low, high = engine.rates
        slower = min(high, max(low, pace / raised))
        # what it could not slow down by is left for the shifter
        speedup = min(max(raised, 1.0), max(1.0, pace / slower)) if raised >= 1.0 \
            else max(min(raised, 1.0), min(1.0, pace / slower))
        return dataclasses.replace(asked, rate=pace / speedup), speedup, raised / speedup

    def _lineup(self) -> Tuple[TTSInterface, Optional[TTSInterface]]:
        """Who tries first, and who if that fails."""
        backup = self.backup[1] if self.backup else None
        if backup is not None and self._clock() < self._benched_until:
            return backup, self.engine
        return self.engine, backup

    def _failed(self, engine: TTSInterface, why: str) -> None:
        if engine is self.engine and self.backup is not None:
            self._benched_until = self._clock() + BENCH_S
            logger.warning(f"{self.name} said nothing ({why}); {self.backup[0]} speaks for it.")

    async def generate_audio(self, text: str, prosody=None) -> Audio:
        parts = [part async for part in self._speak(text, prosody, whole=True)]
        if not parts:
            return np.zeros(0, dtype=np.float32), 24000
        if len(parts) == 1:
            return parts[0]
        return np.concatenate([effects.as_mono(audio) for audio, _ in parts]), parts[0][1]

    async def generate_stream(self, text: str, prosody=None) -> AsyncIterator[Audio]:
        # closed by hand: a line cut short has to reach the engine's own
        # clean-up now, and not whenever the garbage is next collected
        async with contextlib.aclosing(self._speak(text, prosody, whole=False)) as parts:
            async for part in parts:
                yield part

    async def _speak(self, text: str, prosody: Any, whole: bool) -> AsyncGenerator[Audio, None]:
        said = self.words.apply(text)
        first, second = self._lineup()
        for engine in (first, second):
            if engine is None:
                return
            heard = False
            try:
                async with contextlib.aclosing(
                        self._through(engine, said, prosody, whole)) as parts:
                    async for part in parts:
                        if getattr(part[0], "size", 0):
                            heard = True
                            yield part
            except Exception as e:
                if heard or second is None:
                    # half a sentence said twice is worse than half a sentence
                    raise
                self._failed(engine, str(e))
                continue
            if heard or not any(c.isalnum() for c in said or ""):
                return
            self._failed(engine, "no sound")

    async def _through(self, engine: TTSInterface, text: str, prosody: Any,
                       whole: bool) -> AsyncGenerator[Audio, None]:
        asked, speedup, shift = self._ask(engine, prosody)
        untouched = self.mix.dry and abs(speedup - 1.0) < SAME and abs(shift - 1.0) < SAME
        if whole or abs(shift - 1.0) >= SAME:
            # the shifter wants the whole piece, and so does whoever asked for it
            audio, rate = await engine.generate_audio(text, asked)
            if untouched or not getattr(audio, "size", 0):
                yield audio, rate
                return
            treatment = effects.Treatment(self.mix, rate, speedup, shift)
            yield await asyncio.to_thread(treatment.push, audio, True), rate
            return

        piece: Optional[effects.Treatment] = None
        async with _closing(engine.generate_stream(text, asked)) as made:
            async for audio, rate in made:
                if untouched:
                    yield audio, rate
                    continue
                if piece is None:
                    piece = effects.Treatment(self.mix, rate, speedup, shift)
                yield await asyncio.to_thread(piece.push, audio), rate
        if piece is not None:
            yield await asyncio.to_thread(piece.push, np.zeros(0, dtype=np.float32), True), piece.rate


class AsEngine:
    """The same config, read as if another engine were the chosen one.

    That engine's own voice may be one nobody ever looked at, set to a
    language she does not speak: it is moved to hers, here only.
    """

    def __init__(self, config: Any, name: str):
        from src.modules.tts.providers import plan_for_language

        self._config = config
        self.tts_provider = name
        for key, value in plan_for_language(self, getattr(config, "language", "")).items():
            setattr(self, key, value)

    def __getattr__(self, key: str) -> Any:
        return getattr(self._config, key)


def _closing(made: Any) -> Any:
    return contextlib.aclosing(made) if hasattr(made, "aclose") \
        else contextlib.nullcontext(made)


def _tell(engine: Any, what: str, *args: Any) -> None:
    """Calls an optional method of an engine. A voice is never lost to one of these."""
    method = getattr(engine, what, None)
    if method is None:
        return
    try:
        method(*args)
    except Exception as e:
        logger.debug(f"{what} failed on a voice engine: {e}")
