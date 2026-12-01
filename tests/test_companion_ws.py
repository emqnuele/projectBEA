"""The socket a dashboard page takes her voice through."""

import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from src.core.expression.browser import BrowserVoice
from src.web import app as web
from src.web import deps
from src.web.server import begin_shutdown


@pytest.fixture
def client():
    voice = BrowserVoice()

    class ExpressionStub:
        browser = voice

    class BrainStub:
        expression = ExpressionStub()

    previous = deps.brain_instance
    deps.brain_instance = BrainStub()
    try:
        with TestClient(web.app) as api:
            yield api, voice, deps.brain_instance
    finally:
        deps.brain_instance = previous


def settled(predicate, tries: int = 300) -> None:
    """The endpoint runs on its own thread; give it a moment to catch up."""
    for _ in range(tries):
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("the page voice never reached the expected state")


def connect(api, origin=None, host=None):
    headers = {name: value for name, value in (("Origin", origin), ("Host", host)) if value}
    return api.websocket_connect("/companion/voice", headers=headers)


@pytest.mark.parametrize("origin, host", [
    ("http://evil.example", None),
    ("null", None),
    ("http://localhost:9999", None),
    ("http://192.168.1.50:8000", "192.168.1.20:8000"),
    # a name pointed at this machine: both headers agree and it is still not ours
    ("http://evil.example:8000", "evil.example:8000"),
    ("http://testserver", None),
])
def test_another_origin_cannot_take_her_voice(client, origin, host):
    api, voice, _ = client
    with pytest.raises(WebSocketDisconnect) as refused:
        with connect(api, origin, host) as ws:
            ws.receive_json()
    assert refused.value.code == 1008
    assert not voice.listening


@pytest.mark.parametrize("origin, host", [
    (None, None),
    ("http://localhost:5173", None),
    ("https://dash.example", None),
    ("http://192.168.1.20:8000", "192.168.1.20:8000"),
    ("http://localhost:8123", "localhost:8123"),
    ("http://[::1]:8000", "[::1]:8000"),
])
def test_her_own_dashboard_can_take_her_voice(client, monkeypatch, origin, host):
    monkeypatch.setenv("BEA_ALLOWED_ORIGINS", "https://dash.example")
    api, voice, _ = client
    with connect(api, origin, host) as ws:
        assert not voice.listening
        ws.send_json({"type": "claim"})
        assert ws.receive_json() == {"type": "claimed"}
        assert voice.listening


def test_closing_the_socket_gives_her_voice_back_to_the_speakers(client):
    api, voice, _ = client
    with connect(api) as ws:
        ws.send_json({"type": "claim"})
        ws.receive_json()
    settled(lambda: not voice.listening)


def test_a_garbled_report_never_breaks_the_socket(client):
    api, voice, _ = client
    with connect(api) as ws:
        ws.send_text("not json {")
        ws.send_bytes(b"\x00\x01")
        ws.send_text("[1, 2]")
        ws.send_json({"type": "playback", "utterance_id": "nope", "played_ms": "x"})
        ws.send_json({"type": "claim"})
        assert ws.receive_json() == {"type": "claimed"}
        assert voice.listening


def test_shutdown_closes_the_voice_socket(client):
    api, voice, brain = client
    with connect(api) as ws:
        ws.send_json({"type": "claim"})
        ws.receive_json()

        # on the app's loop, where the signal handler runs
        api.portal.call(begin_shutdown, brain)

        assert ws.receive()["type"] == "websocket.close"
    settled(lambda: not voice.listening)


def test_a_page_is_turned_away_before_the_brain_is_up():
    previous, deps.brain_instance = deps.brain_instance, None
    try:
        with TestClient(web.app) as api, pytest.raises(WebSocketDisconnect) as refused:
            with connect(api) as ws:
                ws.receive_json()
        assert refused.value.code == 1011
    finally:
        deps.brain_instance = previous
