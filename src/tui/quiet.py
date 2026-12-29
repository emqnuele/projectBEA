"""The window that opens with her icon.

It belongs to somebody who never asked for a console: it says that she is on,
where, and how to turn her off. Everything she logs goes to a file instead,
which is where the person helping them will want it.
"""

import asyncio
import logging
import logging.handlers
import os
from pathlib import Path
from typing import Any, Callable, Optional

from src.core import lifecycle
from src.utils.logger import route_to

LOG_FILE = Path(os.getenv("BEA_LOG_FILE") or "data/run/bea.log")
_LIMIT = 5 * 1024 * 1024


def _to_a_file() -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    # utf-8 whatever the console is on, and never more than a few megabytes of it
    handler = logging.handlers.RotatingFileHandler(
        LOG_FILE, maxBytes=_LIMIT, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    route_to(handler)
    manager = logging.Logger.manager
    for logger in list(manager.loggerDict.values()):
        if isinstance(logger, logging.Logger) and logger.handlers:
            logger.handlers = [handler]
    logging.getLogger().handlers = [handler]


def _say(text: str = "") -> None:
    try:
        print(text, flush=True)
    except (OSError, ValueError, UnicodeEncodeError):
        pass  # started from a desktop with no console at all


def serve(args: Any, engine_main: Callable[[Any], Any]) -> Optional[str]:
    """Runs her with the log in its file. Returns why she stopped, if it was not on purpose."""
    progress = lifecycle.current
    try:
        _to_a_file()
    except OSError:
        pass
    progress.quiet = True
    try:
        asyncio.run(engine_main(args))
    except KeyboardInterrupt:
        pass
    except SystemExit as e:
        if e.code not in (0, None):
            progress.fail(progress.error or "She could not start.")
    except Exception as e:  # noqa: BLE001 - whoever is reading has nothing else to go by
        logging.getLogger("bea").exception("The engine stopped")
        progress.fail(f"{type(e).__name__}: {e}")
    return progress.error


def run_quietly(args: Any, engine_main: Callable[[Any], Any]) -> int:
    progress = lifecycle.current
    log = LOG_FILE.resolve()

    def awake(url) -> None:
        _say(f"  She is on:  {url}")
        _say()
        _say("  Keep this window open while you use her.")
        _say("  To turn her off, close it, or press “Turn her off” in her page.")
        _say()

    _say()
    _say("  Waking Bea up… the page opens by itself.")
    _say()
    progress.on_ready(awake)
    error = serve(args, engine_main)
    if error:
        _say(f"  She stopped: {error}")
        _say(f"  The whole story is in {log}")
        return 1
    if progress.restarting:
        _say("  Starting her again…")
    return 0


__all__ = ["run_quietly", "serve", "LOG_FILE"]
