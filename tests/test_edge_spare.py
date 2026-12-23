"""The socket to Edge opened ahead of the line that needs it."""

import asyncio

import aiohttp
import pytest

from src.modules.tts import edge_spare, edge_tts_wrapper
from src.modules.tts.edge_spare import SpareSocket, can_open_like, hand_over


class FakeWS:
    def __init__(self, name: str = "ws"):
        self.name = name
        self.closed = False

    async def close(self):
        self.closed = True


class FakeSession:
    def __init__(self):
        self.closed = False

    async def close(self):
        self.closed = True


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def opener(log: list, delay: float = 0.0):
    async def open_socket():
        await asyncio.sleep(delay)
        socket = (FakeSession(), FakeWS(f"ws{len(log)}"))
        log.append(socket)
        return socket
    return open_socket


async def test_a_warmed_spare_is_taken_once():
    opened: list = []
    spare = SpareSocket(opener(opened))
    spare.bind(asyncio.get_running_loop())
    spare.fill()

    first = await spare.take()
    second = await spare.take()

    assert first is opened[0]
    assert second is None, "a socket serves one request, as edge-tts uses it"


async def test_a_spare_still_opening_is_waited_for_rather_than_skipped():
    opened: list = []
    spare = SpareSocket(opener(opened, delay=0.05))
    spare.bind(asyncio.get_running_loop())
    spare.fill()

    assert await spare.take() is opened[0]


async def test_a_spare_older_than_edge_keeps_it_is_thrown_away():
    opened: list = []
    clock = Clock()
    spare = SpareSocket(opener(opened), clock=clock, max_age_s=20.0)
    spare.bind(asyncio.get_running_loop())
    spare.fill()
    await asyncio.sleep(0)
    await asyncio.sleep(0)

    clock.now += 21.0
    assert await spare.take() is None
    await asyncio.sleep(0)
    assert opened[0][1].closed, "a stale socket is closed, not left for edge to drop"


async def test_a_spare_nobody_asked_for_is_closed_once_it_would_be_stale():
    opened: list = []
    spare = SpareSocket(opener(opened), max_age_s=0.05)
    spare.bind(asyncio.get_running_loop())
    spare.fill()
    await asyncio.sleep(0.1)

    assert opened[0][1].closed and opened[0][0].closed


async def test_a_socket_edge_already_closed_is_not_handed_over():
    opened: list = []
    spare = SpareSocket(opener(opened))
    spare.bind(asyncio.get_running_loop())
    spare.fill()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    opened[0][1].closed = True

    assert await spare.take() is None


async def test_warm_from_another_thread_opens_on_the_bound_loop():
    opened: list = []
    spare = SpareSocket(opener(opened))
    spare.bind(asyncio.get_running_loop())

    await asyncio.to_thread(spare.warm)
    # since 3.13 a thread that is already done is awaited without a turn of the
    # loop, and the spare it asked for starts on that turn
    await asyncio.sleep(0)

    assert await spare.take() is opened[0]


async def test_nothing_is_opened_before_a_loop_is_known_or_after_close():
    opened: list = []
    spare = SpareSocket(opener(opened))
    spare.warm()
    spare.fill()
    assert await spare.take() is None

    spare.bind(asyncio.get_running_loop())
    spare.close()
    spare.fill()
    await asyncio.sleep(0)
    assert opened == []


async def test_a_failed_opening_leaves_the_request_to_open_its_own():
    async def refused():
        raise aiohttp.ClientError("refused")

    spare = SpareSocket(refused)
    spare.bind(asyncio.get_running_loop())
    spare.fill()

    assert await spare.take() is None


# --- handing the socket to edge-tts ------------------------------------------------


class Communicate:
    """The shape of edge-tts's request: a session, a socket, messages."""

    connected_to: list = []

    async def stream(self):
        async for message in self.__stream():
            yield message

    async def __stream(self):
        async with aiohttp.ClientSession(trust_env=True) as session, session.ws_connect(
                "wss://example.invalid/") as websocket:
            Communicate.connected_to.append(websocket)
            yield {"type": "audio", "data": b"x"}


async def test_the_request_goes_out_on_the_handed_socket():
    ws, session = FakeWS(), FakeSession()
    communicate = Communicate()

    handover = hand_over(communicate, Communicate._Communicate__stream, (session, ws))
    assert handover is not None
    [_ async for _ in communicate.stream()]

    assert Communicate.connected_to[-1] is ws
    assert ws.closed and session.closed, "used once and closed, as edge-tts does"
    assert handover.used


async def test_only_the_one_request_is_changed():
    hand_over(Communicate(), Communicate._Communicate__stream, (FakeSession(), FakeWS()))

    assert Communicate._Communicate__stream.__globals__["aiohttp"] is aiohttp


async def test_a_socket_the_request_never_took_is_closed():
    ws, session = FakeWS(), FakeSession()
    handover = hand_over(Communicate(), Communicate._Communicate__stream, (session, ws))
    assert handover is not None

    await handover.release()

    assert ws.closed and session.closed


def test_a_request_that_opens_its_socket_some_other_way_is_left_alone():
    class Elsewhere:
        async def __stream(self):
            yield {"type": "audio", "data": b""}

    assert hand_over(Elsewhere(), Elsewhere._Elsewhere__stream, (FakeSession(), FakeWS())) is None


def test_the_installed_edge_tts_can_still_be_handed_a_socket():
    """An upgrade that moved how edge-tts connects would quietly bring the wait back."""
    stream = edge_tts_wrapper._stream_function()

    assert stream is not None and can_open_like(stream)


# --- the voice --------------------------------------------------------------------


async def test_a_line_on_a_gone_socket_is_asked_again_on_a_new_one(monkeypatch):
    asked = []

    async def ask(text, voice, handed, **prosody):
        asked.append(handed)
        if handed is not None:
            raise aiohttp.ClientConnectionResetError("Cannot write to closing transport")
        yield b"mp3", edge_tts_wrapper.BETTER_BPS

    monkeypatch.setattr(edge_tts_wrapper, "_ask", ask)
    voice = edge_tts_wrapper.EdgeTTSWrapper(voice="v")
    gone = (FakeSession(), FakeWS())

    async def take():
        return gone

    voice.spare = SpareSocket(opener([]))
    monkeypatch.setattr(voice.spare, "take", take)
    parts = [part async for part in voice._mp3("ciao", None)]

    assert asked == [gone, None]
    assert parts == [(b"mp3", edge_tts_wrapper.BETTER_BPS)]


async def test_a_line_cut_after_it_started_sounding_is_not_said_twice(monkeypatch):
    asked = []

    async def ask(text, voice, handed, **prosody):
        asked.append(handed)
        yield b"mp3", edge_tts_wrapper.BETTER_BPS
        raise aiohttp.ClientConnectionResetError("gone mid-line")

    monkeypatch.setattr(edge_tts_wrapper, "_ask", ask)
    voice = edge_tts_wrapper.EdgeTTSWrapper(voice="v")

    async def take():
        return (FakeSession(), FakeWS())

    voice.spare = SpareSocket(opener([]))
    monkeypatch.setattr(voice.spare, "take", take)
    with pytest.raises(aiohttp.ClientConnectionResetError):
        [part async for part in voice._mp3("ciao", None)]

    assert len(asked) == 1


def test_warming_a_voice_that_never_synthesised_does_nothing():
    voice = edge_tts_wrapper.EdgeTTSWrapper(voice="v")
    voice.warm()
    voice.close()


def test_the_spare_waits_less_than_edge_keeps_a_quiet_socket():
    # measured: edge kept an idle socket for 30 s and had closed it by 40-45 s
    assert edge_spare.MAX_AGE_S < 30.0
