"""Memory she is done with, handed back to the machine."""

from __future__ import annotations

import ctypes
import sys


def give_back() -> None:
    """What was freed, to the system: glibc keeps it for a process that may want it again.

    A model being loaded leaves hundreds of megabytes that way, and nothing will ever
    ask for them while a game does.
    """
    if sys.platform.startswith("linux"):
        try:
            ctypes.CDLL(None).malloc_trim(0)
        except (OSError, AttributeError):
            # musl has none, and needs none
            pass
