"""The dashboard console, relayed to the mod by the server."""

import json
import socket
import threading

import pytest
from starlette.websockets import WebSocketDisconnect
from websockets.sync.server import serve

from src.web import app as web
from src.web import deps
from tests.web import local_client


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Mod:
    """A mod that says where she is, and answers every action it is sent."""

    def __init__(self):
        self.received = []
        self.closed = threading.Event()
        self.port = free_port()
        self.server = serve(self.handle, "127.0.0.1", self.port)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def handle(self, connection):
        connection.send(json.dumps({"player": {"position": {"x": 1, "y": 64, "z": 2}}}))
        try:
            for message in connection:
                self.received.append(json.loads(message))
                connection.send(json.dumps({"status": "stop_moving", "result": "SUCCESS"}))
        finally:
            self.closed.set()

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()


def brain_at(url: str):
    class Config:
        skills = {"minecraft": {"enabled": True, "server_url": url}}

    class BrainStub:
        config = Config()

    return BrainStub()


@pytest.fixture
def at():
    previous = deps.brain_instance

    def point(url: str):
        deps.brain_instance = brain_at(url)
        return local_client(web.app)

    yield point
    deps.brain_instance = previous


def test_the_console_reaches_the_mod_through_the_server(at):
    with Mod() as mod, at(f"ws://127.0.0.1:{mod.port}") as api:
        with api.websocket_connect("/minecraft/console") as ws:
            assert ws.receive_json()["player"]["position"]["y"] == 64
            ws.send_text(json.dumps({"action": "stop_moving", "parameters": {}}))
            assert ws.receive_json() == {"status": "stop_moving", "result": "SUCCESS"}
            # the test client cancels the endpoint as soon as it leaves: let it hang up first
            ws.close()
            assert mod.closed.wait(2.0), "the relay left the mod's connection open"
    assert mod.received == [{"action": "stop_moving", "parameters": {}}]


def test_a_mod_nobody_can_reach_closes_the_console_and_says_so(at):
    with at(f"ws://127.0.0.1:{free_port()}") as api:
        with pytest.raises(WebSocketDisconnect) as closed:
            with api.websocket_connect("/minecraft/console") as ws:
                ws.receive_text()
    assert closed.value.code == 1011


def test_another_site_cannot_drive_her_body(at):
    with Mod() as mod, at(f"ws://127.0.0.1:{mod.port}") as api:
        with pytest.raises(WebSocketDisconnect) as refused:
            with api.websocket_connect("/minecraft/console",
                                       headers={"Origin": "http://evil.example"}) as ws:
                ws.receive_text()
    assert refused.value.code == 1008
    assert mod.received == []
