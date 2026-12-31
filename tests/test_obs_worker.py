"""OBS is talked to on a thread of its own, so a slow OBS never slows her down.

Two kinds of fake: a client object for the queue's own rules, and a real
obs-websocket v5 server on loopback for what the event loop actually feels
while the real client waits on a slow reply.
"""

import asyncio
import json
import socket
import threading
import time

import pytest

from src.modules.avatar.png import PngAvatar
from src.modules.caption.obs_text import ObsTextCaption
from src.modules.obs import obs_websocket
from src.modules.obs.obs_websocket import OBSController
from tests.fakes import Held


def wait_until(predicate, seconds=3.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return False


class SlowClient:
    """Answers every request after `delay`, and remembers what it was asked."""

    def __init__(self, delay=0.0, held=None, **_):
        self.held = held
        self.delay = delay
        self.calls = []
        self.fonts = 0
        self.gate = threading.Event()
        self.gate.set()

    def set_input_settings(self, name, settings, overlay):
        if self.held is not None:
            self.held.wait()
        self.gate.wait()
        time.sleep(self.delay)
        self.calls.append((name, dict(settings)))

    def send(self, request, data=None, raw=False):
        self.fonts += 1
        return {"inputSettings": {"font": {"face": "Arial", "size": 75}}}


def controller(client, **kw):
    obs = OBSController("127.0.0.1", 4455, "", "avatar", client_factory=lambda **_: client, **kw)
    obs.connect()
    assert wait_until(lambda: obs.connected)
    return obs


def test_a_request_returns_before_obs_has_answered():
    answer = Held()
    client = SlowClient(held=answer)
    obs = controller(client)
    try:
        obs.set_image("happy.png")
        assert not answer.waited_out, "the request waited for obs to answer"
        assert client.calls == []
        answer.let_go()
        assert wait_until(lambda: client.calls == [("avatar", {"file": "happy.png"})])
    finally:
        obs.disconnect()


def test_a_caption_typed_faster_than_obs_answers_only_sends_its_newest_text():
    client = SlowClient()
    client.gate.clear()
    obs = controller(client)
    try:
        obs.set_text("c", "caption")
        # the first one is in flight and held; these pile up behind it
        assert wait_until(lambda: client.fonts == 1)
        for text in ("ci", "cia", "ciao"):
            obs.set_text(text, "caption")
        client.gate.set()
        assert wait_until(lambda: len(client.calls) == 2)
        time.sleep(0.05)
        assert [c[1]["text"] for c in client.calls] == ["c", "ciao"]
    finally:
        obs.disconnect()


def test_two_sources_keep_the_order_they_were_asked_in():
    client = SlowClient()
    client.gate.clear()
    obs = controller(client)
    try:
        obs.set_image("first.png")
        time.sleep(0.05)
        obs.set_text("hello", "caption")
        obs.set_image("second.png")
        client.gate.set()
        assert wait_until(lambda: len(client.calls) == 3)
        assert [c[1].get("file") or c[1].get("text") for c in client.calls] == ["first.png", "hello", "second.png"]
    finally:
        obs.disconnect()


def test_the_text_font_is_read_once_per_source_on_the_worker():
    client = SlowClient()
    obs = controller(client)
    try:
        for text in ("a", "b", "c"):
            obs.set_text(text, "caption", font_size=60)
            assert wait_until(lambda t=text: client.calls and client.calls[-1][1]["text"] == t)
        assert client.fonts == 1
        assert client.calls[-1][1]["font"] == {"face": "Arial", "size": 60}
    finally:
        obs.disconnect()


def test_a_failed_request_is_sent_once_more_on_a_new_socket():
    class Flaky(SlowClient):
        def set_input_settings(self, name, settings, overlay):
            raise TimeoutError("obs went quiet")

    opened = []

    def factory(**_):
        client = Flaky() if not opened else SlowClient()
        opened.append(client)
        return client

    import src.modules.obs.obs_websocket as module
    obs = OBSController("127.0.0.1", 4455, "", "avatar", client_factory=factory)
    previous, module.RETRY_SECONDS = module.RETRY_SECONDS, 0.01
    try:
        obs.connect()
        obs.set_image("retried.png")
        assert wait_until(lambda: opened[1:] and opened[1].calls == [("avatar", {"file": "retried.png"})])
        obs.set_image("next.png")
        assert wait_until(lambda: opened[1].calls[-1] == ("avatar", {"file": "next.png"}))
        assert len(opened) == 2
    finally:
        module.RETRY_SECONDS = previous
        obs.disconnect()


def test_a_request_that_fails_twice_is_given_up():
    class Dead(SlowClient):
        def set_input_settings(self, name, settings, overlay):
            raise TimeoutError("obs went quiet")

    opened = []

    def factory(**_):
        opened.append(Dead() if len(opened) < 2 else SlowClient())
        return opened[-1]

    obs = OBSController("127.0.0.1", 4455, "", "avatar", client_factory=factory)
    try:
        obs.connect()
        obs.set_image("doomed.png")
        assert wait_until(lambda: len(opened) == 3 and obs.connected)
        time.sleep(0.05)
        assert opened[2].calls == []
    finally:
        obs.disconnect()


def test_a_newer_request_replaces_a_failed_one_instead_of_a_retry():
    class Held(SlowClient):
        def set_input_settings(self, name, settings, overlay):
            self.gate.wait()
            raise TimeoutError("obs went quiet")

    first = Held()
    first.gate.clear()
    opened = [first]

    def factory(**_):
        if len(opened) == 1 and not getattr(factory, "used", False):
            factory.used = True
            return first
        opened.append(SlowClient())
        return opened[-1]

    obs = OBSController("127.0.0.1", 4455, "", "avatar", client_factory=factory)
    try:
        obs.connect()
        obs.set_image("stale.png")
        time.sleep(0.05)
        obs.set_image("fresh.png")
        first.gate.set()
        assert wait_until(lambda: len(opened) == 2 and opened[1].calls)
        time.sleep(0.05)
        assert opened[1].calls == [("avatar", {"file": "fresh.png"})]
    finally:
        obs.disconnect()


def test_a_source_obs_does_not_have_keeps_the_socket_and_warns_once(caplog):
    from obsws_python.error import OBSSDKRequestError

    class Missing(SlowClient):
        def set_input_settings(self, name, settings, overlay):
            raise OBSSDKRequestError("SetInputSettings", 600, f"No source was found by the name of `{name}`.")

    opened = []

    def factory(**_):
        opened.append(Missing())
        return opened[-1]

    obs = OBSController("127.0.0.1", 4455, "", "avatar", client_factory=factory)
    try:
        obs.connect()
        assert wait_until(lambda: obs.connected)
        asyncio.run(obs.type_text("Ciao a tutti, come va?", "caption", typing_delay=0.002))
        def warned():
            return sum("OBS refused" in r.message for r in caplog.records)

        # the worker says it from its own thread, whenever a busy machine lets it
        assert wait_until(warned)
        time.sleep(0.05)
        assert len(opened) == 1
        assert warned() == 1
    finally:
        obs.disconnect()


def test_a_disconnect_first_sends_what_was_already_asked():
    client = SlowClient(delay=0.01)
    obs = controller(client)
    # what a shutdown asks right before it disconnects
    obs.set_text("", "caption")
    obs.set_image("")
    obs.disconnect()
    assert ("avatar", {"file": ""}) in client.calls
    assert any(name == "caption" and settings["text"] == "" for name, settings in client.calls)


def test_a_disconnect_waits_for_obs_only_while_it_is_connected(monkeypatch):
    # a flush that waited would take all of this, and no busy machine takes half of it
    monkeypatch.setattr(obs_websocket, "FLUSH_CEILING", 10.0)
    obs = OBSController("127.0.0.1", free_port(), "", "avatar", timeout=10.0)
    obs.connect()
    obs.set_image("never.png")
    started = time.monotonic()
    obs.disconnect()
    assert time.monotonic() - started < 5.0


def test_nothing_is_sent_after_a_disconnect_that_obs_held_up():
    answer = Held()
    client = SlowClient(held=answer)
    obs = controller(client, timeout=0.1)
    obs.set_image("in-flight.png")
    # the same field: sent together they would collapse into one request
    assert answer.reached.wait(5)
    obs.set_image("queued.png")
    obs.disconnect()
    assert not answer.waited_out, "the flush waited past the timeout"
    answer.let_go()
    time.sleep(0.1)
    assert ("avatar", {"file": "queued.png"}) not in client.calls


# --- the real client against a real slow server ---------------------------------


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def slow_obs():
    """An obs-websocket v5 server that takes `delay` seconds over every request.

    Clearing `gate` holds every reply until it is set again.
    """
    import websockets.sync.server as wss

    gate = threading.Event()
    gate.set()
    state = {"delay": 0.2, "requests": 0, "received": 0, "gate": gate}

    from websockets.exceptions import ConnectionClosed

    def handler(ws):
        try:
            serve(ws)
        except ConnectionClosed:
            # the client gave up on a reply, which is the point of some of these tests
            pass

    def serve(ws):
        ws.send(json.dumps({"op": 0, "d": {"obsWebSocketVersion": "5.0.0", "rpcVersion": 1}}))
        for raw in ws:
            message = json.loads(raw)
            if message["op"] == 1:
                ws.send(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}))
            elif message["op"] == 6:
                state["received"] += 1
                gate.wait()
                time.sleep(state["delay"])
                state["requests"] += 1
                d = message["d"]
                ws.send(json.dumps({"op": 7, "d": {
                    "requestType": d["requestType"], "requestId": d["requestId"],
                    "requestStatus": {"result": True, "code": 100}, "responseData": {}}}))

    port = free_port()
    server = wss.serve(handler, "127.0.0.1", port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield port, state
    finally:
        # a reply still held would keep its handler thread waiting forever
        gate.set()
        server.shutdown()


# how long obs may sit on a reply before the test lets it answer anyway
HOLD_CEILING = 5.0


class Config:
    obs_source_type = "image"
    obs_text_source = "AIText"
    text_line_width = 30
    text_lines = 3
    text_font_size = 75
    text_min_font_size = 20
    text_font_step = 2
    typing_delay = 0.0
    text_min_duration = 0.0
    avatar_map = {"neutral": {"idle": "n/idle.png", "talking": "n/talk.png"}}


async def test_the_loop_keeps_turning_while_a_slow_obs_answers(slow_obs):
    """What `line_opened` does before her first sound: clear the caption, show her face.

    OBS holds its reply until the loop has done its own work. A loop that waited
    on that reply would hang until the watchdog let OBS answer, so the proof is
    that the reply was still held when the loop finished, not a stopwatch that a
    busy runner can trip.
    """
    port, state = slow_obs
    gate = state["gate"]
    # its own timeout would otherwise end a hang before the watchdog does, and hide it
    obs = OBSController("127.0.0.1", port, "", "avatar", timeout=HOLD_CEILING * 2)
    obs.connect()
    # long enough that no runner hiccup reaches it, short enough that a hang fails rather than stalls ci
    watchdog = threading.Timer(HOLD_CEILING, gate.set)
    try:
        assert await asyncio.to_thread(wait_until, lambda: obs.connected)
        avatar, caption = PngAvatar(Config(), obs), ObsTextCaption(Config(), obs)

        gate.clear()
        watchdog.start()
        caption.clear()
        avatar.show("neutral", "talking")
        assert await asyncio.to_thread(wait_until, lambda: state["received"] >= 1), "obs was never asked"

        # obs is now sitting on its answer: the loop must keep turning and keep taking requests
        for _ in range(20):
            await asyncio.sleep(0.005)
        avatar.show("neutral", "idle")
        await asyncio.sleep(0)
        held = not gate.is_set()
        gate.set()
        # obs answers each request in 200 ms and the caption reads its font first: waited for, not guessed
        told = await asyncio.to_thread(wait_until, lambda: state["requests"] >= 2, 5.0)

        assert held, f"the loop only got through its work once obs answered, {HOLD_CEILING:.0f} s later"
        assert told, "and obs was still told"
    finally:
        watchdog.cancel()
        obs.disconnect()


def test_an_obs_that_hangs_is_given_up_on_after_the_timeout(slow_obs, caplog):
    port, state = slow_obs
    # it never answers: a socket still waited on would never be replaced
    state["gate"].clear()
    obs = OBSController("127.0.0.1", port, "", "avatar", timeout=0.2)
    obs.connect()
    try:
        assert wait_until(lambda: obs.connected)
        first = obs.client
        obs.set_image("x.png")
        # a new socket, opened because the old one was given up on
        assert wait_until(lambda: obs.client is not None and obs.client is not first, seconds=10.0), \
            "the socket was waited on past its timeout"
        assert any("OBS request failed" in r.message for r in caplog.records)
    finally:
        obs.disconnect()


def test_the_dashboard_check_reports_a_closed_obs_without_raising():
    obs = OBSController("127.0.0.1", free_port(), "", "avatar", timeout=0.5)
    assert obs.check() is False
