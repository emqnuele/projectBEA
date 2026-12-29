"""Where the engine is in its start and its stop, for whoever is showing it.

The console screen (`src/tui`) runs the engine on a thread of its own and
follows it from here: which step of the start it is on, the brain once there
is one, the address of the dashboard once it answers, and the way to ask it to
stop. The engine reports and never imports the screen, so a start without one
(a container, a pipe, `--no-tui`) is the same start with nobody reading.

Everything here is read from another thread: plain values under one lock, and
the stop is handed to the engine's own loop rather than run on the caller's.
"""

import asyncio
import threading
import time
from typing import Any, Callable, List, Optional, Tuple

# the start, in order; the screen ticks them off as they come
STEPS: Tuple[Tuple[str, str], ...] = (
    ("config", "Reading the settings"),
    ("ears", "Loading her ears"),
    ("mind", "Wiring her mind"),
    ("voice", "Loading her voice"),
    ("body", "Waking her up"),
    ("server", "Opening the dashboard"),
)


class Lifecycle:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.step: Optional[str] = None
        self.brain: Any = None
        # the engine's loop: a line typed on the screen is handed to her there
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        # where the dashboard answers, once it does; None without --web
        self.url: Optional[str] = None
        self.online = False
        self.stopping = False
        self.stopped = False
        # stopping in order to come back: whoever started her starts her again
        self.restarting = False
        # the console is not where the log goes: the server must not write its own there
        self.quiet = False
        self.error: Optional[str] = None
        self.started_at = time.time()
        self.online_at: Optional[float] = None
        self._ready: List[Callable[[Optional[str]], None]] = []
        self._steps: List[Callable[[str], None]] = []
        self._stoppers: List[Tuple[Callable[[], None], Optional[asyncio.AbstractEventLoop]]] = []

    # --- reported by the engine ------------------------------------------------

    def reach(self, step: str) -> None:
        with self._lock:
            self.step = step
            tell = list(self._steps)
        for told in tell:
            told(step)

    def attach(self, brain: Any) -> None:
        try:
            loop: Optional[asyncio.AbstractEventLoop] = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        with self._lock:
            self.brain = brain
            self.loop = loop

    def ready(self, url: Optional[str] = None) -> None:
        with self._lock:
            self.online = True
            self.online_at = time.time()
            if url:
                self.url = url
            tell, self._ready = self._ready, []
        for told in tell:
            try:
                told(url)
            except Exception:
                # she is up whether or not a browser could be opened on her
                continue

    def fail(self, error: str) -> None:
        with self._lock:
            self.error = error

    def closing(self) -> None:
        """The engine is on its way down: saving what she was told, stopping the skills."""
        with self._lock:
            self.stopping = True
            self.online = False

    def finish(self) -> None:
        with self._lock:
            self.online = False
            self.stopped = True

    def on_ready(self, tell: Callable[[Optional[str]], None]) -> None:
        """Calls `tell(url)` once, when she answers."""
        with self._lock:
            self._ready.append(tell)

    def on_step(self, tell: Callable[[str], None]) -> None:
        """Calls `tell(step)` at every step of the start. It must not raise."""
        with self._lock:
            self._steps.append(tell)

    # --- stopping ---------------------------------------------------------------

    def on_stop(self, stopper: Callable[[], None]) -> Callable[[], None]:
        """Registers how to stop what is running now; returns the way to take it back.

        The stopper runs on the loop that registered it, whoever asks.
        """
        try:
            loop: Optional[asyncio.AbstractEventLoop] = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        entry = (stopper, loop)
        with self._lock:
            self._stoppers.append(entry)

        def forget() -> None:
            with self._lock:
                if entry in self._stoppers:
                    self._stoppers.remove(entry)
        return forget

    def request_restart(self) -> bool:
        """A stop that asks to be started again. False when nothing could be asked."""
        with self._lock:
            self.restarting = True
        asked = self.request_stop()
        if not asked:
            with self._lock:
                self.restarting = self.stopping = False
        return asked

    def request_stop(self) -> bool:
        """Asks whatever is running to stop. False when nothing could be asked.

        Asking twice is how a stop that hangs is hurried: uvicorn takes a second
        exit as a forced one.
        """
        with self._lock:
            self.stopping = True
            stoppers = list(self._stoppers)
        asked = False
        for stopper, loop in stoppers:
            try:
                if loop is not None and not loop.is_closed():
                    loop.call_soon_threadsafe(stopper)
                else:
                    stopper()
                asked = True
            except Exception:
                continue
        return asked


current = Lifecycle()


def reset() -> Lifecycle:
    """A fresh one, for a new run in the same process (the tests)."""
    global current
    current = Lifecycle()
    return current
