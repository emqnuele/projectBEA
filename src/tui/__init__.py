"""The console screen `bea` opens in a terminal: status, the dashboard link, the feed and the log.

`wanted` decides whether there is a person at a terminal to show it to; when
there is not (a container, a pipe, a service, `--no-tui`, `BEA_NO_TUI=1`) the
start is the plain one with log lines, unchanged.
"""

import os
import sys
from typing import Any, Callable

_OFF = ("1", "true", "yes", "on")


def wanted(args: Any, stdin: Any = None, stdout: Any = None) -> bool:
    if getattr(args, "no_tui", False):
        return False
    if os.getenv("BEA_NO_TUI", "").strip().lower() in _OFF:
        return False
    if os.getenv("TERM", "") == "dumb":
        return False
    stdin = sys.stdin if stdin is None else stdin
    stdout = sys.stdout if stdout is None else stdout
    try:
        if not (stdin.isatty() and stdout.isatty()):
            return False
    except (AttributeError, ValueError):
        return False
    try:
        import textual  # noqa: F401
    except ImportError:
        return False
    return True


def run_tui(args: Any, engine_main: Callable[[Any], Any]) -> int:
    from src.tui.runner import run
    return run(args, engine_main)
