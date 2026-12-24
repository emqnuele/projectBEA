"""How opening her from her own icon signs a browser in, once.

An account with a twelve character password was the first thing she asked of
people who had just installed her on their own computer, for their own use. What
that password proved is only that whoever is at the browser may use this
machine's account, and being able to read and write her folder proves the same:
it already allows forgetting the password altogether.

So whatever starts her writes a ticket here and opens the browser on it. It
works once and for a few minutes, and only while there is no account: somebody
who chose a password meant for it to be asked.
"""

import hashlib
import json
import secrets
import threading
import time
from pathlib import Path
from typing import Callable, Dict

from src.web.security.storage import AUTH_DIR, read_json, write_private

# time enough for a slow machine to open its browser
LIFETIME_S = 10 * 60
# the one printed in a console, copied by hand into a browser somewhere else
PRINTED_S = 24 * 3600
MAX_TICKETS = 8


def _digest(ticket: str) -> str:
    return hashlib.sha256(ticket.encode("utf-8")).hexdigest()


class Tickets:
    def __init__(self, directory: Path = AUTH_DIR, clock: Callable[[], float] = time.time):
        self.path = Path(directory) / "tickets.json"
        self._used = Path(directory) / "opened.json"
        self._clock = clock
        self._lock = threading.Lock()

    def _live(self) -> Dict[str, float]:
        stored = read_json(self.path) if self.path.exists() else None
        if not isinstance(stored, dict):
            return {}
        now = self._clock()
        # one expiring further away than any we write was not written by us
        return {k: v for k, v in stored.items()
                if isinstance(v, (int, float)) and now < v <= now + PRINTED_S}

    def issue(self, lifetime_s: float = LIFETIME_S) -> str:
        ticket = secrets.token_urlsafe(32)
        with self._lock:
            live = sorted(self._live().items(), key=lambda kv: kv[1])[-(MAX_TICKETS - 1):]
            write_private(self.path, json.dumps(
                {**dict(live), _digest(ticket): self._clock() + lifetime_s}))
        return ticket

    def redeem(self, ticket: str) -> bool:
        """True once per ticket."""
        with self._lock:
            live = self._live()
            if live.pop(_digest(ticket), None) is None:
                return False
            write_private(self.path, json.dumps(live))
            write_private(self._used, json.dumps({"at": self._clock()}))
        return True

    @property
    def claimed(self) -> bool:
        """Whether somebody has come in this way: from then on she is theirs, and
        nobody else on the machine may make themselves an account."""
        return self._used.exists()

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)
        self._used.unlink(missing_ok=True)


def link(url: str, ticket: str) -> str:
    # a fragment is never sent to a server, so the ticket stays out of every log
    return f"{url.rstrip('/')}/#open={ticket}"
