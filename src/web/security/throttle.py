"""Slowing down guesses: lockouts that double, per client and for everyone together."""

import ipaddress
import math
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterator, List, Optional

WINDOW_S = 900.0
CAP_S = 3600.0
MAX_CLIENTS = 10_000


class Locked(Exception):
    def __init__(self, retry_after: float):
        super().__init__("locked")
        self.retry_after = max(1, math.ceil(retry_after))


def client_key(address: str) -> str:
    """One bucket per ipv4 address, one per ipv6 /64: a host owns a whole /64."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return address
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        return str(mapped)
    if ip.version == 6:
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


@dataclass
class _Bucket:
    failures: List[float] = field(default_factory=list)
    strikes: int = 0
    locked_until: float = 0.0
    pending: int = 0

    def settle(self, now: float) -> None:
        self.failures = [at for at in self.failures if now - at < WINDOW_S]
        if self.strikes and now - self.locked_until >= WINDOW_S:
            self.strikes = 0

    def idle(self) -> bool:
        return not (self.failures or self.strikes or self.pending)


class Attempt:
    def __init__(self) -> None:
        self.outcome: Optional[bool] = None

    def failed(self) -> None:
        self.outcome = False

    def succeeded(self) -> None:
        self.outcome = True


class Throttle:
    def __init__(self, client_limit: int = 5, client_lock: float = 60.0,
                 global_limit: Optional[int] = 30, global_lock: float = 300.0,
                 clock: Callable[[], float] = time.monotonic):
        self.client_limit = client_limit
        self.client_lock = client_lock
        self.global_limit = global_limit
        self.global_lock = global_lock
        self._clock = clock
        self._lock = threading.Lock()
        self._clients: Dict[str, _Bucket] = {}
        self._everyone = _Bucket()

    def _bucket(self, key: str, now: float) -> _Bucket:
        bucket = self._clients.get(key)
        if bucket is None:
            if len(self._clients) >= MAX_CLIENTS:
                oldest = min(self._clients, key=lambda k: self._clients[k].locked_until)
                del self._clients[oldest]
            bucket = self._clients[key] = _Bucket()
        bucket.settle(now)
        return bucket

    @staticmethod
    def _admit(bucket: _Bucket, allowed: int, now: float) -> None:
        if now < bucket.locked_until:
            raise Locked(bucket.locked_until - now)
        # attempts still being checked count too, or a burst walks past the limit
        if bucket.pending >= allowed:
            raise Locked(1)

    @contextmanager
    def attempt(self, address: str) -> Iterator[Attempt]:
        """One guess. Raises Locked before any work is done for a caller who must wait."""
        key = client_key(address)
        with self._lock:
            now = self._clock()
            bucket = self._bucket(key, now)
            self._everyone.settle(now)
            # once locked out, one guess at a time until a quiet window passes
            self._admit(bucket, 1 if bucket.strikes else self.client_limit - len(bucket.failures), now)
            if self.global_limit is not None:
                self._admit(self._everyone, self.global_limit - len(self._everyone.failures), now)
            bucket.pending += 1
            self._everyone.pending += 1
        current = Attempt()
        try:
            yield current
        finally:
            with self._lock:
                now = self._clock()
                bucket.pending -= 1
                self._everyone.pending -= 1
                if current.outcome is False:
                    self._count_client(bucket, now)
                    self._count_everyone(now)
                elif current.outcome is True:
                    bucket.failures, bucket.strikes, bucket.locked_until = [], 0, 0.0
                if bucket.idle():
                    self._clients.pop(key, None)

    def _count_client(self, bucket: _Bucket, now: float) -> None:
        bucket.failures.append(now)
        if bucket.strikes or len(bucket.failures) >= self.client_limit:
            bucket.strikes += 1
            bucket.locked_until = now + min(self.client_lock * 2 ** (bucket.strikes - 1), CAP_S)
            bucket.failures = []

    def _count_everyone(self, now: float) -> None:
        if self.global_limit is None:
            return
        everyone = self._everyone
        everyone.failures.append(now)
        if len(everyone.failures) >= self.global_limit:
            everyone.strikes += 1
            everyone.locked_until = now + min(self.global_lock * 2 ** (everyone.strikes - 1), CAP_S)
            everyone.failures = []
