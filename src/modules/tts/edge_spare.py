"""A socket to Edge, opened before the line that needs it.

Most of Edge's first sound is not speech being made. Measured on 2026-12-05,
12 short lines: opening the websocket took 784 ms (p50) and the synthesis
after it 202 ms. Opened ahead, the same request's first audio came back in
188-269 ms. So the socket is opened while the mind is still thinking, and the
line takes it when it is ready.

Two facts decide how. Edge closes a socket nobody has asked anything of
between 30 and 45 s after it opened, websocket pings or not; and every
request edge-tts makes is the only one on its socket. So a spare is used for
one request and then closed, as edge-tts would, and one older than `MAX_AGE_S`
is thrown away rather than tried.

The request itself stays edge-tts's own. Only where its socket comes from
changes: its `__stream` is given an `aiohttp` that hands over the spare at the
one place it would have opened a connection. Should a release stop opening its
connection that way, no spare is ever handed and edge is used as it comes.
"""

from __future__ import annotations

import asyncio
import time
import types
from typing import TYPE_CHECKING, Any, Awaitable, Callable, List, Optional, Tuple

from src.utils.late import late
from src.utils.logger import get_logger

if TYPE_CHECKING:
    import aiohttp

    Socket = Tuple[aiohttp.ClientSession, aiohttp.ClientWebSocketResponse]
else:
    aiohttp = late("aiohttp")

logger = get_logger("bea.tts.edge")

# under the shortest close measured (30-45 s), with room for a request to finish
MAX_AGE_S = 20.0


async def close_socket(socket: Optional[Socket]) -> None:
    if socket is None:
        return
    session, ws = socket
    try:
        await ws.close()
    except Exception as e:
        logger.debug(f"closing a spare edge socket: {e}")
    try:
        await session.close()
    except Exception as e:
        logger.debug(f"closing a spare edge session: {e}")


class SpareSocket:
    """At most one socket to Edge, open and waiting for the next request.

    Lives on one event loop, the one the voice synthesises on: aiohttp objects
    belong to the loop that made them. `warm` may be called from any thread.
    """

    def __init__(self, open_socket: Callable[[], Awaitable[Socket]],
                 clock: Callable[[], float] = time.monotonic, max_age_s: float = MAX_AGE_S):
        self._open_socket = open_socket
        self._clock = clock
        self._max_age = max_age_s
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._spare: Optional[Socket] = None
        self._opened_at = 0.0
        self._opening: Optional[asyncio.Task] = None
        self._expiry: Optional[asyncio.TimerHandle] = None
        self._closed = False

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        """The loop requests are made on; nothing is opened before it is known."""
        self._loop = loop

    def warm(self) -> None:
        """Starts opening a spare, from any thread. Never raises."""
        loop = self._loop
        if loop is None or loop.is_closed() or self._closed:
            return
        try:
            loop.call_soon_threadsafe(self.fill)
        except RuntimeError:
            # the loop is shutting down
            pass

    def fill(self) -> None:
        """Starts opening a spare unless one is open or on its way. On the loop."""
        if self._closed or self._loop is None:
            return
        if self._opening is not None and not self._opening.done():
            return
        if self._spare is not None and not self._stale():
            return
        self._discard()
        self._opening = self._loop.create_task(self._open())

    async def take(self) -> Optional[Socket]:
        """The spare for one request, or None when there is no usable one.

        A spare still opening is waited for: it started before the request
        did, so it is ready sooner than a new connection would be.
        """
        opening = self._opening
        if opening is not None and not opening.done():
            try:
                await asyncio.shield(opening)
            except Exception:
                pass
        if self._spare is None:
            return None
        if self._stale() or self._spare[1].closed:
            self._discard()
            return None
        spare, self._spare = self._spare, None
        self._cancel_expiry()
        return spare

    def close(self) -> None:
        """No more spares; the one open, if any, is closed on its loop."""
        self._closed = True
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._discard)
        except RuntimeError:
            pass

    async def _open(self) -> None:
        try:
            socket = await self._open_socket()
        except Exception as e:
            # the request it was for opens its own, and says why if that fails too
            logger.debug(f"opening an edge socket ahead failed: {e}")
            return
        if self._closed:
            await close_socket(socket)
            return
        self._spare, self._opened_at = socket, self._clock()
        self._cancel_expiry()
        assert self._loop is not None
        # nobody asked in time: closed here rather than left for edge to drop
        self._expiry = self._loop.call_later(self._max_age, self._discard)

    def _stale(self) -> bool:
        return self._clock() - self._opened_at > self._max_age

    def _discard(self) -> None:
        self._cancel_expiry()
        spare, self._spare = self._spare, None
        if spare is not None and self._loop is not None and not self._loop.is_closed():
            self._loop.create_task(close_socket(spare))

    def _cancel_expiry(self) -> None:
        if self._expiry is not None:
            self._expiry.cancel()
            self._expiry = None


# --- handing a socket to edge-tts ------------------------------------------------


class _HandedSocket:
    """`session.ws_connect(...)` that is already connected."""

    def __init__(self, socket: Socket):
        self._socket = socket

    async def __aenter__(self) -> aiohttp.ClientWebSocketResponse:
        return self._socket[1]

    async def __aexit__(self, *exc) -> None:
        await close_socket(self._socket)


class _Session:
    """`aiohttp.ClientSession` as edge-tts's request sees it."""

    def __init__(self, handed: List[Socket], args: tuple, kwargs: dict):
        self._handed = handed
        self._args, self._kwargs = args, kwargs
        self._real: Optional[aiohttp.ClientSession] = None

    async def __aenter__(self) -> "_Session":
        return self

    async def __aexit__(self, *exc) -> None:
        if self._real is not None:
            await self._real.close()

    def ws_connect(self, *args, **kwargs) -> Any:
        if self._handed:
            return _HandedSocket(self._handed.pop())
        # a second text chunk, or the retry after a refused clock: a new socket
        self._real = aiohttp.ClientSession(*self._args, **self._kwargs)
        return self._real.ws_connect(*args, **kwargs)


class Handover:
    """`aiohttp` for one edge-tts request: the same module, but its first socket is ours."""

    def __init__(self, socket: Socket):
        self._handed: List[Socket] = [socket]

    def ClientSession(self, *args, **kwargs) -> _Session:
        return _Session(self._handed, args, kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(aiohttp, name)

    @property
    def used(self) -> bool:
        return not self._handed

    async def release(self) -> None:
        """Closes the socket if the request never got as far as taking it."""
        while self._handed:
            await close_socket(self._handed.pop())


def opens_its_own_session(stream: types.FunctionType) -> bool:
    """Whether this `__stream` opens its connection through `aiohttp.ClientSession`."""
    names = stream.__code__.co_names
    return "aiohttp" in names and "ClientSession" in names


def hand_over(communicate: Any, stream: types.FunctionType, socket: Socket) -> Optional[Handover]:
    """Makes `communicate`'s one request go out on `socket`. None when it cannot."""
    if not opens_its_own_session(stream):
        return None
    handover = Handover(socket)
    function = types.FunctionType(stream.__code__, {**stream.__globals__, "aiohttp": handover},
                                  stream.__name__, stream.__defaults__, stream.__closure__)
    # an instance attribute wins over the class's method: only this request changes
    communicate._Communicate__stream = types.MethodType(function, communicate)
    return handover


async def open_like(stream: types.FunctionType) -> Socket:
    """A socket opened exactly as this `__stream` would open its own."""
    g = stream.__globals__
    drm = g["DRM"]
    session = aiohttp.ClientSession(
        trust_env=True,
        # edge-tts's own defaults: 10 s to connect, 60 s between messages
        timeout=aiohttp.ClientTimeout(total=None, connect=None, sock_connect=10, sock_read=60))
    try:
        ws = await session.ws_connect(
            f"{g['WSS_URL']}&ConnectionId={g['connect_id']()}"
            f"&Sec-MS-GEC={drm.generate_sec_ms_gec()}"
            f"&Sec-MS-GEC-Version={g['SEC_MS_GEC_VERSION']}",
            compress=15,
            headers=drm.headers_with_muid(g["WSS_HEADERS"]),
            ssl=g[_ssl_name(g)],
        )
    except BaseException:
        await session.close()
        raise
    return session, ws


# what `open_like` reads off edge-tts; a release without one of them gets no spare
OPENING_NAMES = ("DRM", "WSS_URL", "connect_id", "SEC_MS_GEC_VERSION", "WSS_HEADERS")

# its certificate store, by the name it has had: private until 7.4
SSL_NAMES = ("SSL_CTX", "_SSL_CTX")


def _ssl_name(names: dict) -> str:
    return next((n for n in SSL_NAMES if n in names), "")


def can_open_like(stream: types.FunctionType) -> bool:
    g = stream.__globals__
    return (opens_its_own_session(stream) and bool(_ssl_name(g))
            and all(n in g for n in OPENING_NAMES))
