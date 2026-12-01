"""Signed-in browsers, and the key that lets the OBS source draw her.

Only the hash of a session id is kept, so the file is not a way in. The file is
re-read when it changes underneath us, which is how `bea --reset-password` ends
the sessions of a server that is already running.
"""

import hashlib
import hmac
import json
import secrets
import threading
import time
from pathlib import Path
from typing import Callable, Dict

from src.web.security.storage import Signature, read_json, signature, write_private

IDLE_S = 12 * 3600
LIFETIME_S = 7 * 24 * 3600
# nothing but this machine can present the cookie, so it may sit unused for weeks
LOCAL_S = 30 * 24 * 3600
# last-seen reaches the disk at most this often, not on every request
PERSIST_EVERY_S = 60
MAX_SESSIONS = 64


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class SessionStore:
    def __init__(self, directory: Path, clock: Callable[[], float] = time.time,
                 idle_s: int = IDLE_S, lifetime_s: int = LIFETIME_S):
        self.idle_s = idle_s
        self.lifetime_s = lifetime_s
        self.path = Path(directory) / "sessions.json"
        self._clock = clock
        self._lock = threading.RLock()
        self._sessions: Dict[str, Dict[str, float]] = {}
        self._persisted: Dict[str, float] = {}
        self._signature: Signature = None
        self.dirty = False

    def _sync(self) -> None:
        current = signature(self.path)
        if current == self._signature:
            return
        stored = read_json(self.path) if current else None
        self._sessions = stored if isinstance(stored, dict) else {}
        self._persisted = {key: entry["seen"] for key, entry in self._sessions.items()}
        self._signature = current

    def _write(self) -> None:
        write_private(self.path, json.dumps(self._sessions))
        self._persisted = {key: entry["seen"] for key, entry in self._sessions.items()}
        self._signature = signature(self.path)
        self.dirty = False

    def _alive(self, entry: Dict[str, float]) -> bool:
        now = self._clock()
        return (now - entry["seen"] < self.idle_s
                and now - entry["created"] < self.lifetime_s)

    def create(self) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._sync()
            now = self._clock()
            live = {k: v for k, v in self._sessions.items() if self._alive(v)}
            newest = sorted(live.items(), key=lambda kv: kv[1]["seen"])[-(MAX_SESSIONS - 1):]
            self._sessions = dict(newest)
            self._sessions[_digest(token)] = {"created": now, "seen": now}
            self._write()
        return token

    def peek(self, token: str) -> bool:
        """Whether it is still signed in, without counting as use."""
        if not token:
            return False
        with self._lock:
            self._sync()
            entry = self._sessions.get(_digest(token))
            return entry is not None and self._alive(entry)

    def use(self, token: str) -> bool:
        """`peek` for a request somebody made: it pushes the idle deadline out."""
        with self._lock:
            if not self.peek(token):
                return False
            key = _digest(token)
            now = self._clock()
            self._sessions[key]["seen"] = now
            if now - self._persisted.get(key, 0.0) >= PERSIST_EVERY_S:
                self.dirty = True
            return True

    def flush(self) -> None:
        with self._lock:
            if not self.dirty:
                return
            # a file replaced meanwhile wins: never write revoked sessions back
            if signature(self.path) == self._signature:
                self._write()
            else:
                self.dirty = False

    def revoke(self, token: str) -> None:
        with self._lock:
            self._sync()
            if self._sessions.pop(_digest(token), None) is not None:
                self._write()

    def revoke_all(self) -> None:
        with self._lock:
            self._sessions = {}
            self._write()


class StageKey:
    """Shown again on demand, so unlike a session it is stored as it is."""

    def __init__(self, directory: Path):
        self.path = Path(directory) / "stage_key"
        self._lock = threading.RLock()

    def _read(self) -> str:
        try:
            return self.path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return ""

    def get(self) -> str:
        with self._lock:
            return self._read() or self.rotate()

    def rotate(self) -> str:
        key = secrets.token_urlsafe(32)
        with self._lock:
            write_private(self.path, key)
        return key

    def matches(self, key: str) -> bool:
        stored = self._read()
        return bool(stored) and hmac.compare_digest(stored.encode(), key.encode())

    def cookie_value(self) -> str:
        # derived from the key, so rotating it ends every stage cookie at once
        return hmac.new(self.get().encode(), b"bea-stage-session", hashlib.sha256).hexdigest()

    def cookie_matches(self, value: str) -> bool:
        if not value or not self._read():
            return False
        return hmac.compare_digest(self.cookie_value().encode(), value.encode())

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)
