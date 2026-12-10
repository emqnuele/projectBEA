"""Tells whoever is watching what she is doing in her sleep, as she does it."""

from typing import Any, Optional

from src.core.events import EventCategory
from src.core.memory.dreams import DONE, DreamLog
from src.utils.logger import get_logger

logger = get_logger("bea.skills.dream.journal")


def silent(kind: str, line: str, **data: Any) -> None:
    """For a pass nobody is keeping a record of."""


class Journal:
    """One dream on record and on the live feed. Never lets a failed write end the dream."""

    def __init__(self, log: DreamLog, events=None):
        self.log = log
        self.events = events
        self.dream_id: Optional[int] = None

    def open(self, trigger: str, reason: str) -> None:
        try:
            self.dream_id = self.log.begin(trigger, reason)
        except Exception as e:
            logger.error(f"Dream journal: could not open: {e}")

    def note(self, kind: str, line: str, **data: Any) -> None:
        if self.dream_id is None:
            return
        try:
            self.log.add(self.dream_id, kind, line, data)
        except Exception as e:
            logger.error(f"Dream journal: lost a step ({kind}): {e}")
        self._tell(kind, line)

    def close(self, status: str = DONE, error: str = "") -> None:
        if self.dream_id is None:
            return
        try:
            self.log.finish(self.dream_id, status, error)
        except Exception as e:
            logger.error(f"Dream journal: could not close: {e}")
        self._tell(status, f"The dream ended: {error}" if error else "The dream ended.")

    def _tell(self, kind: str, line: str) -> None:
        if self.events is not None:
            self.events.publish(EventCategory.SKILL, "dream", line,
                                {"dream": self.dream_id, "kind": kind})
