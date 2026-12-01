"""Serving her: what stops a start, what the bot is given, and what outlives a sign-in."""

import os
import types

import pytest
import uvicorn
from starlette.websockets import WebSocket, WebSocketDisconnect

from src import cli
from src.core.config import SECRET_ENV_VARS, BrainConfig
from src.core.events import EventManager
from src.core.skills.voice import transport as transport_module
from src.core.skills.voice.transport import DiscordTransport, calls_back_here
from src.core.stage import StageChannel
from src.web import security
from src.web import server as web_server
from src.web.app import app
from src.web.security import middleware
from src.web.security.gate import Gate
from src.web.security.policy import ServerPolicy, resolve
from tests.web import local_client

PASSWORD = "a long enough passphrase"
PUBLIC_URL = "https://bea.example.com"


@pytest.fixture(autouse=True)
def no_exposure_from_this_shell(monkeypatch):
    for name in [name for name in os.environ if name.startswith("BEA_")]:
        monkeypatch.delenv(name)


# --- starting ----------------------------------------------------------------


async def test_the_command_line_refuses_an_unsafe_start_before_loading_a_model(
        monkeypatch, tmp_path, caplog):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BEA_AUTH", "off")

    def never(*args, **kwargs):
        raise AssertionError("a model was being loaded")

    monkeypatch.setattr("src.modules.STT.factory.build_stt", never)

    with pytest.raises(SystemExit) as stopped:
        await cli.main(cli.parse_args(["--web", "--host", "0.0.0.0"]))

    assert stopped.value.code == 1
    assert "Sign-in is off" in caplog.text


def test_a_server_that_is_not_text_in_config_stops_the_start(tmp_path):
    config = types.SimpleNamespace(server="on", persona={}, load_error=None)
    with pytest.raises(security.StartupRefused):
        security.prepare(config, "127.0.0.1", 8000, env={}, directory=tmp_path)


def test_the_server_block_is_read_from_config_json(tmp_path, monkeypatch):
    from src.core import config as config_module

    path = tmp_path / "config.json"
    path.write_text('{"server": {"auth": "on"}}')
    monkeypatch.setattr(config_module, "CONFIG_FILE", str(path))

    gate = security.prepare(BrainConfig(), "127.0.0.1", 8000, env={}, directory=tmp_path / "auth")

    assert gate.policy.auth_required is True


def test_a_config_that_cannot_be_read_asks_for_sign_in(tmp_path, monkeypatch):
    from src.core import config as config_module

    path = tmp_path / "config.json"
    path.write_text('{"server": {"auth": "on"')
    monkeypatch.setattr(config_module, "CONFIG_FILE", str(path))

    gate = security.prepare(BrainConfig(), "127.0.0.1", 8000, env={}, directory=tmp_path / "auth")

    assert gate.policy.auth_required is True


def test_facts_about_a_run_are_never_saved(tmp_path, monkeypatch):
    from src.core import config as config_module

    path = tmp_path / "config.json"
    monkeypatch.setattr(config_module, "CONFIG_FILE", str(path))
    config = BrainConfig()
    config.guarded_bind = "127.0.0.1"
    config.save_to_file()

    saved = path.read_text()
    assert "guarded_bind" not in saved and "load_error" not in saved


def test_resetting_the_password_from_the_command_line(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    Gate(ServerPolicy()).set_password(PASSWORD)
    monkeypatch.setattr(cli, "bootstrap", lambda: None)
    monkeypatch.setattr("sys.argv", ["bea", "--reset-password"])

    with pytest.raises(SystemExit) as stopped:
        cli.run()

    assert stopped.value.code == 0
    assert not (tmp_path / "data" / "auth" / "owner.json").exists()
    assert "signed out" in capsys.readouterr().out


async def test_uvicorn_never_reads_proxy_headers_itself(monkeypatch):
    configs = []

    class Server:
        def __init__(self, config):
            configs.append(config)

        async def serve(self):
            pass

    monkeypatch.setattr(uvicorn, "Server", Server)
    brain = types.SimpleNamespace(skill_registry=None, stage=StageChannel(),
                                  event_manager=EventManager())

    await web_server.run_server(brain)

    assert configs[0].proxy_headers is False
    assert configs[0].server_header is False


# --- a password owned by the environment ------------------------------------------


def test_a_password_set_by_the_environment_is_not_changed_from_the_dashboard(tmp_path):
    gate = security.prepare(None, "127.0.0.1", 8000, directory=tmp_path / "auth",
                            env={"BEA_PUBLIC_URL": PUBLIC_URL, "BEA_OWNER_PASSWORD": PASSWORD})
    security.configure(gate)
    client = local_client(app, base_url=PUBLIC_URL)
    assert client.post("/auth/login", json={"username": "owner", "password": PASSWORD}).status_code == 200

    answer = client.post("/auth/password",
                         json={"current": PASSWORD, "new": "another long passphrase"})

    assert answer.status_code == 409
    assert gate.owner.verify(PASSWORD)


# --- what the bot is given --------------------------------------------------------


class Config:
    def __init__(self, bind=None, **discord):
        self.skills = {"discord": {"enabled": True, **discord}}
        self.guarded_bind = bind


def test_the_bot_environment_carries_no_provider_keys(monkeypatch):
    for variable in SECRET_ENV_VARS.values():
        monkeypatch.setenv(variable, "canary-provider-key")
    for variable in ("DONATION_SECRET", "OBS_PASSWORD", "BEA_OWNER_PASSWORD", "SOMETHING_ELSE"):
        monkeypatch.setenv(variable, "canary-provider-key")
    monkeypatch.setenv("PATH", "/usr/bin")

    env = DiscordTransport(Config()).subprocess_env("the-discord-token")

    assert "canary-provider-key" not in env.values()
    assert env["DISCORD_TOKEN"] == "the-discord-token"
    assert env["PATH"] == "/usr/bin"


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8000", "http://localhost:8000/", "http://[::1]:8000", "http://127.8.8.8",
])
def test_a_loopback_engine_url_is_this_machine(url):
    assert calls_back_here(url, "0.0.0.0")


@pytest.mark.parametrize("url", [
    "http://evil.example:8000", "http://10.0.0.9:8000", "https://127.0.0.1:8000",
    "http://127.0.0.1@evil.example", "http://evil.example\\@127.0.0.1",
    "http://127.0.0.1.evil.example", "http://127.0.0.1:8000/path", "http://0.0.0.0:8000",
    "http://127.0.0.1#@evil.example", "",
])
def test_any_other_engine_url_is_not(url):
    assert not calls_back_here(url, "0.0.0.0")


def test_the_address_she_is_bound_to_counts_as_this_machine():
    assert calls_back_here("http://192.168.1.5:8000", "192.168.1.5")


def test_brain_url_must_be_loopback_when_auth_is_on(monkeypatch, caplog):
    started = []
    monkeypatch.setattr(transport_module.subprocess, "Popen",
                        lambda *a, **k: started.append(a))
    config = Config(bind="0.0.0.0", token="t", brain_api_url="http://evil.example")

    assert DiscordTransport(config).start() is False
    assert started == []
    assert "loopback" in caplog.text


# --- sockets that outlive their sign-in -------------------------------------------


@pytest.fixture
def owner_socket():
    async def handler(websocket: WebSocket):
        await websocket.accept()
        while True:
            await websocket.send_text(await websocket.receive_text())

    app.add_api_websocket_route("/test/owner-socket", handler)
    yield "/test/owner-socket"
    app.router.routes.pop()


def test_a_revoked_session_closes_its_websocket(tmp_path, monkeypatch, owner_socket):
    monkeypatch.setattr(middleware, "RECHECK_EVERY_S", 0.05)
    gate = Gate(resolve({}, {"BEA_PUBLIC_URL": PUBLIC_URL}, "127.0.0.1", 8000), tmp_path / "auth")
    gate.set_password(PASSWORD)
    security.configure(gate)
    client = local_client(app, base_url=PUBLIC_URL)
    assert client.post("/auth/login", json={"username": "owner", "password": PASSWORD}).status_code == 200

    with client.websocket_connect(owner_socket, headers={"origin": PUBLIC_URL}) as socket:
        socket.send_text("still here")
        assert socket.receive_text() == "still here"
        gate.sessions.revoke_all()
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_text()

    assert closed.value.code == 1008
