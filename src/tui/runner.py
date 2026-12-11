"""Runs the engine on a thread of its own and the console screen on this one.

The engine's start is full of work that holds its loop (a whisper model loading,
a voice warming up): on the same loop the screen would freeze for exactly the
seconds someone is watching it to see whether anything is happening. On its own
thread the engine is the same engine; only the stop arrives differently, as a
call onto its loop instead of a signal (see `lifecycle.request_stop`).
"""

import asyncio
import os
import sys
import threading
from typing import Any, Callable

from src.core import lifecycle

# how long a quit waits for the engine after the screen closed, before leaving anyway
JOIN_GRACE = 45.0


class EngineThread(threading.Thread):
    def __init__(self, args: Any, engine_main: Callable[[Any], Any],
                 progress: lifecycle.Lifecycle) -> None:
        # daemon: closing at once (a second Q) must not wait on a model still loading
        super().__init__(name="bea-engine", daemon=True)
        self.args = args
        self.engine_main = engine_main
        self.progress = progress

    def run(self) -> None:
        try:
            asyncio.run(self.engine_main(self.args))
        except SystemExit as e:
            if e.code not in (0, None):
                self.progress.fail("She could not start.")
        except BaseException as e:  # noqa: BLE001 - whatever it was, the screen says so
            self.progress.fail(f"{type(e).__name__}: {e}")
            import logging
            logging.getLogger("bea").exception("The engine stopped")
        finally:
            self.progress.finish()


def run(args: Any, engine_main: Callable[[Any], Any]) -> int:
    from src.tui.app import BeaConsole

    progress = lifecycle.reset()
    # main() hands the keyboard to the screen instead of reading stdin
    args.attended = True
    engine = EngineThread(args, engine_main, progress)
    app = BeaConsole(progress, web=bool(getattr(args, "web", False)), engine=engine)
    try:
        app.run()
    finally:
        app.release_terminal()
        # whatever Textual handed back, the terminal is the terminal again
        sys.stdout, sys.stderr = sys.__stdout__, sys.__stderr__
    code = app.return_code or 0
    if engine.is_alive():
        if code == 0 and progress.stopping and progress.brain is not None:
            print("Saving what she learned before closing…", flush=True)
            engine.join(JOIN_GRACE)
        if engine.is_alive():
            # a second Q, or a stop that hung: the daemon thread goes with the process,
            # without the interpreter waiting at exit on a loop that will not end
            for stream in (sys.stdout, sys.stderr):
                if stream is not None:
                    stream.flush()
            os._exit(code or 130)
    if progress.error:
        print(f"She stopped: {progress.error}", file=sys.stderr)
        return 1
    return code
