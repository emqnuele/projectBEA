"""`bea <command>`: the command line, stopped and running.

Stopped, a change is validated by the dashboard's own rules and written to
config.json and `.env`. Running, it goes through the same HTTP API the dashboard
uses, so the engine applies it at once. Both halves are exercised here, the
second against a real server on a real socket, the way a terminal reaches her.
"""

import asyncio
import io
import json
import socket
import threading
import time
from types import SimpleNamespace

import pytest

from src import cli, commands
from src.commands import client as client_module
from src.commands import output, runtime
from src.core.config import BrainConfig


@pytest.fixture(autouse=True)
def cli_state(monkeypatch, tmp_path):
    """No test reads or writes the sessions of whoever runs the suite."""
    monkeypatch.setenv("BEA_CLI_STATE", str(tmp_path / "cli.json"))
    monkeypatch.delenv("BEA_URL", raising=False)
    # nothing here may find a real engine on the developer's machine
    monkeypatch.setattr(runtime, "RUN_FILE", tmp_path / "engine.json")
    monkeypatch.setattr(cli, "bootstrap", lambda: None)
    output.set_json(False)
    yield
    output.set_json(False)


def nowhere() -> str:
    """An address where nothing listens."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"


def bea(*argv, url=None) -> int:
    return commands.main([*argv, "--url", url or nowhere()])


def saved(tmp_path) -> dict:
    return json.loads((tmp_path / "config.json").read_text())


# --- telling commands from flags ----------------------------------------------


def test_a_command_word_is_the_command_lines_and_flags_still_start_her():
    assert commands.first_word(["config", "show"]) == "config"
    assert commands.first_word(["--json", "status"]) == "status"
    assert commands.first_word(["--url", "http://x:1", "status"]) == "status"
    assert commands.first_word(["--web", "--port", "9000"]) is None
    assert commands.first_word([]) is None
    assert commands.first_word(["notacommand"]) is None


def test_global_options_work_anywhere_on_the_line():
    flags, rest = commands._pull_globals(["config", "--json", "get", "x", "--url=http://h:1"])
    assert rest == ["config", "get", "x"]
    assert flags["json"] and flags["url"] == "http://h:1"


def test_bea_web_is_bea_dash_dash_web(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "run", lambda argv=None: seen.append(argv))
    assert commands.main(["web", "--port", "9001"]) == 0
    assert seen == [["--web", "--port", "9001"]]


# --- stopped: the files ---------------------------------------------------------


def test_set_validates_writes_and_reads_back(tmp_path, capsys):
    assert bea("config", "set", "llm_provider", "groq", "consciousness.idle_after", "300",
               "telegram.enabled", "true") == 0
    data = saved(tmp_path)
    assert data["llm_provider"] == "groq"
    assert data["consciousness"]["idle_after"] == 300.0
    # `skills.` may be left out, and it lands where the dashboard puts it
    assert data["skills"]["telegram"]["enabled"] is True

    capsys.readouterr()
    assert bea("config", "get", "telegram.enabled") == 0
    assert capsys.readouterr().out.strip() == "true"


def test_a_bad_value_writes_nothing(tmp_path):
    assert bea("config", "set", "llm_provider", "groq", "attention.cooldown_seconds", "banana") == 1
    assert not (tmp_path / "config.json").exists()


def test_an_unknown_key_is_refused(tmp_path):
    assert bea("config", "set", "no_such_thing", "1") == 1


def test_a_secret_is_never_a_setting(tmp_path):
    assert bea("config", "set", "groq_key", "sk-1") == 1
    assert not (tmp_path / "config.json").exists()


def test_unset_goes_back_to_the_default(tmp_path):
    bea("config", "set", "consciousness.idle_after", "300")
    assert bea("config", "unset", "consciousness.idle_after") == 0
    assert saved(tmp_path)["consciousness"]["idle_after"] == BrainConfig().consciousness["idle_after"]


def test_secrets_go_to_env_and_are_never_printed(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("sk-secret\n"))
    assert bea("secrets", "set", "GROQ_API_KEY", "--stdin") == 0
    assert "GROQ_API_KEY=sk-secret" in (tmp_path / ".env").read_text()

    capsys.readouterr()
    assert bea("--json", "secrets", "list") == 0
    out = capsys.readouterr().out
    assert "sk-secret" not in out
    assert {"name": "groq_key", "env": "GROQ_API_KEY", "set": True,
            "from_environment": False} in json.loads(out)

    assert bea("secrets", "unset", "groq_key") == 0
    assert "sk-secret" not in (tmp_path / ".env").read_text()


def test_skills_switch_in_the_file(tmp_path):
    assert bea("skills", "enable", "minecraft", "web") == 0
    assert saved(tmp_path)["skills"]["minecraft"]["enabled"] is True
    assert bea("skills", "off", "minecraft") == 0
    assert saved(tmp_path)["skills"]["minecraft"]["enabled"] is False
    assert bea("skills", "enable", "nope") == 1


def test_persona_preset_and_model(tmp_path):
    assert bea("persona", "set", "--name", "Mela", "--trigger-words", "mela,mel") == 0
    assert bea("presets", "apply", "streamer") == 0
    assert bea("models", "use", "groq", "llama-3.3-70b") == 0
    assert bea("models", "pool", "mind", "--add", "groq:llama-3.3-70b") == 0
    data = saved(tmp_path)
    assert data["persona"]["name"] == "Mela"
    assert data["attention"]["trigger_words"] == ["mela", "mel"]
    assert data["skills"]["twitch"]["enabled"] is True
    assert data["llm_provider"] == "groq" and data["groq_model"] == "llama-3.3-70b"
    assert "groq:llama-3.3-70b" in data["models"]["mind"]


def test_who_may_reach_her_is_checked_before_it_is_saved(tmp_path):
    assert bea("config", "set", "server.auth", "sometimes") == 1
    assert bea("config", "set", "server.auth", "on") == 0
    assert saved(tmp_path)["server"]["auth"] == "on"


def test_a_live_only_command_says_she_is_not_running(capsys):
    assert bea("chat", "hello") == commands.EXIT_NOT_RUNNING
    assert "bea web" in capsys.readouterr().err


# --- running: through her API ---------------------------------------------------------


class Skill:
    def __init__(self, name, enabled=False):
        self.skill_name, self.enabled, self.active = name, enabled, enabled


class Brain:
    """Enough of the engine for the endpoints the commands call."""

    def __init__(self, tmp_path):
        from src.core.memory.store import MemoryStore

        self.config = BrainConfig()
        self.memory = MemoryStore(str(tmp_path / "bea.db"))
        self.memory.sessions.set_title("s1", "Tonight")
        self.plan = self.memory.plan
        self.skills = {"telegram": Skill("telegram"), "minecraft": Skill("minecraft")}
        self.skill_registry = SimpleNamespace(
            toggleable=lambda: list(self.skills.values()),
            get_by_key=self.skills.get, get=lambda key: None)
        self.toggled = []
        self.said = []
        self.reloads = 0
        self.is_speaking = self.is_sleeping = False
        self.history_manager = SimpleNamespace(session_id="s1", title="Tonight", history=[])
        self.dream_skill = None
        self.consciousness = None
        self.obs = SimpleNamespace(client=None)
        self.stt = None
        from src.core.events import EventManager

        self.event_manager = EventManager()

    async def set_skill_enabled(self, name, state):
        self.toggled.append((name, state))
        self.config.skills.setdefault(name, {})["enabled"] = state
        self.skills[name].enabled = state
        return True

    def reload_configuration(self):
        self.reloads += 1

    async def apply_outlets(self):
        pass

    async def generate_response(self, message, client_id=None):
        self.said.append(message)
        return "happy", f"you said {message}", {}


@pytest.fixture
def engine(tmp_path):
    import uvicorn

    from src.web.app import app
    from src.web.deps import set_brain

    brain = Brain(tmp_path)
    set_brain(brain)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error",
                                           lifespan="off"))
    thread = threading.Thread(target=lambda: asyncio.run(server.serve()), daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    brain.url = f"http://127.0.0.1:{port}"
    yield brain
    server.should_exit = True
    thread.join(timeout=10)
    set_brain(None)
    brain.memory.close()


def test_a_setting_changed_while_she_runs_is_applied_by_her(engine, tmp_path):
    assert bea("config", "set", "consciousness.idle_after", "300", url=engine.url) == 0
    assert engine.config.consciousness["idle_after"] == 300.0
    assert engine.reloads >= 1


def test_a_platform_switched_on_live_is_armed_live(engine):
    assert bea("config", "set", "telegram.enabled", "on", url=engine.url) == 0
    assert ("telegram", True) in engine.toggled
    assert bea("skills", "disable", "minecraft", url=engine.url) == 0
    assert ("minecraft", False) in engine.toggled


def test_a_bad_value_is_refused_by_her_too(engine):
    assert bea("config", "set", "attention.cooldown_seconds", "banana", url=engine.url) == 1
    assert engine.reloads == 0


def test_talking_and_the_plan(engine, capsys):
    assert bea("chat", "ciao", "bea", url=engine.url) == 0
    assert engine.said == ["ciao bea"]
    assert "you said ciao bea" in capsys.readouterr().out

    assert bea("plan", "directive", "build", "a", "castle", url=engine.url) == 0
    assert bea("plan", "add", "find", "stone", url=engine.url) == 0
    assert engine.plan.directive == "build a castle"
    objective = engine.plan.all()[0]
    assert bea("plan", "done", str(objective.id), url=engine.url) == 0
    assert engine.plan.all()[0].status == "done"


def test_status_and_memory_as_json(engine, capsys):
    capsys.readouterr()
    assert bea("--json", "status", url=engine.url) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["running"] is True and status["day"]["title"] == "Tonight"

    assert bea("--json", "memory", "people", url=engine.url) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_offline_forces_the_files_even_while_she_runs(engine, tmp_path):
    assert bea("--offline", "config", "set", "llm_provider", "groq", url=engine.url) == 0
    assert saved(tmp_path)["llm_provider"] == "groq"
    assert engine.reloads == 0


# --- signing in -------------------------------------------------------------------------


@pytest.fixture
def signed_engine(engine, tmp_path):
    from src.web import security

    gate = security.Gate(security.ServerPolicy(auth_required=True, local_only=True),
                         directory=tmp_path / "auth")
    gate.set_password("a long enough password 42", "owner")
    security.configure(gate)
    return engine


def test_a_command_behind_sign_in_asks_for_it(signed_engine, capsys):
    assert bea("skills", "list", url=signed_engine.url) == commands.EXIT_NEEDS_LOGIN
    assert "bea login" in capsys.readouterr().err


def test_login_keeps_the_session_like_a_browser(signed_engine, monkeypatch, tmp_path):
    monkeypatch.setattr("sys.stdin", io.StringIO("a long enough password 42\n"))
    assert bea("login", "-u", "owner", "--password-stdin", url=signed_engine.url) == 0
    stored = json.loads((tmp_path / "cli.json").read_text())
    assert "a long enough password" not in json.dumps(stored)
    assert stored["sessions"][signed_engine.url]["cookies"]

    assert bea("skills", "enable", "telegram", url=signed_engine.url) == 0
    assert ("telegram", True) in signed_engine.toggled

    assert bea("logout", url=signed_engine.url) == 0
    assert bea("skills", "list", url=signed_engine.url) == commands.EXIT_NEEDS_LOGIN


def test_a_wrong_password_is_refused(signed_engine, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("not it at all\n"))
    assert bea("login", "-u", "owner", "--password-stdin", url=signed_engine.url) == 1


# --- finding her -------------------------------------------------------------------------


def test_the_server_says_where_it_is_and_takes_it_back(tmp_path, monkeypatch):
    path = tmp_path / "run" / "engine.json"
    runtime.announce("0.0.0.0", 9123, path)
    record = runtime.read(path)
    assert record["url"] == "http://127.0.0.1:9123"
    monkeypatch.setattr(runtime, "RUN_FILE", path)
    assert client_module.resolve_url() == "http://127.0.0.1:9123"
    runtime.withdraw(path)
    assert runtime.read(path) is None


def test_a_dead_engines_file_is_ignored(tmp_path):
    path = tmp_path / "engine.json"
    path.write_text(json.dumps({"pid": 2 ** 22 + 12345, "url": "http://127.0.0.1:1"}))
    assert runtime.read(path) is None
