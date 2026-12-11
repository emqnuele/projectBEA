"""Moves everything that writes to the terminal onto the screen, and back.

While the console screen is up it owns the terminal: a log line written there
directly would tear through it. So every handler that writes to the terminal is
swapped for one that queues the record, and stdout and stderr for a writer that
queues the line; the screen drains the queue on a timer. Handlers that write
anywhere else (a file) are left alone.

Records arrive from every thread (the engine runs on its own), so the queue is
the only thing shared, and appending to a deque is atomic.
"""

import logging
import re
import sys
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, List, Optional, Tuple

from rich.logging import RichHandler

# lines kept for the screen between drains; a flood beyond this loses its oldest
QUEUE_LIMIT = 5000


@dataclass
class LogLine:
    created: float
    level: int
    name: str
    message: str


class LineQueue:
    def __init__(self, limit: int = QUEUE_LIMIT) -> None:
        self._lines: Deque[LogLine] = deque(maxlen=limit)

    def put(self, line: LogLine) -> None:
        self._lines.append(line)

    def drain(self) -> List[LogLine]:
        out: List[LogLine] = []
        while True:
            try:
                out.append(self._lines.popleft())
            except IndexError:
                return out


class ScreenHandler(logging.Handler):
    """Hands records to the screen instead of the terminal it took over."""

    def __init__(self, lines: LineQueue) -> None:
        super().__init__(logging.NOTSET)
        self.lines = lines

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
            if record.exc_info and record.exc_info[0] is not None:
                message = f"{message}\n{logging.Formatter().formatException(record.exc_info)}"
            self.lines.put(LogLine(record.created, record.levelno, record.name, message))
        except Exception:
            self.handleError(record)


_LEVELS = {"DEBUG": logging.DEBUG, "INFO": logging.INFO, "WARNING": logging.WARNING,
           "WARN": logging.WARNING, "ERROR": logging.ERROR, "CRITICAL": logging.CRITICAL}
# `INFO:     Uvicorn running…` (uvicorn) and `2026-… | ERROR | where - what` (loguru)
_PREFIXED = re.compile(r"^(DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL):\s+(.*)$")
_PIPED = re.compile(r"^\S+ \S+ \| (DEBUG|INFO|WARNING|ERROR|CRITICAL)\s*\| (.*)$")


def sniff(line: str, default: int) -> Tuple[int, str]:
    """A printed line that says its own level is shown at that level, without the prefix."""
    for pattern in (_PREFIXED, _PIPED):
        match = pattern.match(line)
        if match:
            return _LEVELS[match.group(1)], match.group(2)
    return default, line


class ConsoleCatcher:
    """stdout and stderr while the screen is up: whole lines, as log lines of their own.

    What lands here is what printed rather than logged: a download's progress,
    a library's warning, the setup code.
    """

    def __init__(self, lines: LineQueue, name: str, level: int = logging.INFO) -> None:
        self.lines = lines
        self.name = name
        self.level = level
        self._partial = ""

    def write(self, text: str) -> int:
        if not isinstance(text, str):
            text = str(text)
        self._partial += text
        # a progress bar redraws with \r: only its latest state is worth a line
        while "\n" in self._partial:
            line, self._partial = self._partial.split("\n", 1)
            self._emit(line)
        return len(text)

    def _emit(self, line: str) -> None:
        line = line.rsplit("\r", 1)[-1].rstrip()
        if line.strip():
            level, line = sniff(line, self.level)
            self.lines.put(LogLine(time.time(), level, self.name, line))

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        # what asks is choosing colours or a progress bar: neither reads well here
        return False

    def fileno(self) -> int:
        raise OSError("the console screen has no file descriptor")

    @property
    def encoding(self) -> str:
        return "utf-8"

    def close_out(self) -> None:
        if self._partial:
            self._emit(self._partial)
            self._partial = ""


_TERMINALS = ("<stderr>", "<stdout>")


def _writes_to_terminal(handler: logging.Handler) -> bool:
    if isinstance(handler, ScreenHandler):
        return False
    if isinstance(handler, RichHandler):
        return True
    if isinstance(handler, logging.FileHandler):
        return False
    if isinstance(handler, logging.StreamHandler):
        stream = getattr(handler, "stream", None)
        if stream in (sys.__stdout__, sys.__stderr__) or isinstance(stream, ConsoleCatcher):
            return True
        return getattr(stream, "name", None) in _TERMINALS
    return False


class TakeOver:
    """The swap, and everything needed to undo it."""

    def __init__(self, lines: LineQueue) -> None:
        self.lines = lines
        self.handler = ScreenHandler(lines)
        self._replaced: Dict[str, Tuple[logging.Logger, List[logging.Handler]]] = {}
        self._streams: Optional[Tuple[Any, Any]] = None
        self._catchers: List[ConsoleCatcher] = []

    def _loggers(self) -> List[logging.Logger]:
        found = [logging.getLogger()]
        for logger in list(logging.root.manager.loggerDict.values()):
            if isinstance(logger, logging.Logger):
                found.append(logger)
        return found

    def sweep(self) -> None:
        """Swaps every terminal handler found now. Run again after a library sets up its own."""
        for logger in self._loggers():
            terminal = [h for h in logger.handlers if _writes_to_terminal(h)]
            if not terminal:
                continue
            key = logger.name
            if key not in self._replaced:
                self._replaced[key] = (logger, [])
            self._replaced[key][1].extend(terminal)
            for handler in terminal:
                logger.removeHandler(handler)
            if self.handler not in logger.handlers:
                logger.addHandler(self.handler)

    def start(self) -> None:
        from src.utils import logger as bea_logger

        # a logger made from now on starts on the screen
        bea_logger.route_to(self.handler)
        self.sweep()
        self._streams = (sys.stdout, sys.stderr)
        out = ConsoleCatcher(self.lines, "console")
        err = ConsoleCatcher(self.lines, "console", logging.WARNING)
        self._catchers = [out, err]
        sys.stdout, sys.stderr = out, err  # type: ignore[assignment]

    def stop(self) -> None:
        from src.utils import logger as bea_logger

        bea_logger.route_to(None)
        for catcher in self._catchers:
            catcher.close_out()
        if self._streams is not None:
            sys.stdout, sys.stderr = self._streams
            self._streams = None
        for logger, handlers in self._replaced.values():
            if self.handler in logger.handlers:
                logger.removeHandler(self.handler)
            for handler in handlers:
                # a handler made while the screen was up wrote to the catcher, which is gone
                stream = getattr(handler, "stream", None)
                if isinstance(stream, ConsoleCatcher):
                    handler.setStream(sys.__stderr__)  # type: ignore[attr-defined]
                if handler not in logger.handlers:
                    logger.addHandler(handler)
        self._replaced.clear()
        # what was made while the screen was up knew no terminal: it gets one now
        for logger in self._loggers():
            if self.handler in logger.handlers:
                logger.removeHandler(self.handler)
                if not logger.handlers and not logger.propagate:
                    logger.addHandler(RichHandler(rich_tracebacks=True, markup=False,
                                                  show_path=False))
