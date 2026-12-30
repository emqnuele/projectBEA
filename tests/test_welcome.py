"""The first run in the browser: a name, a key that works, and nothing else asked."""

import asyncio
from pathlib import Path

import pytest

from src.core import secrets
from src.core.agent.registry import MIND, LiveRole, ModelPoolError, ModelRegistry, NoMind, mind_of
from src.core.config import BrainConfig
from src.modules.avatar import catalog, library
from src.modules.llm import keycheck
from src.web.app import app
from src.web.deps import set_brain
from src.web.routers import welcome
from tests.web import local_client


class Brain:
    """What a save touches, with the real registry deciding whether she can think."""

    def __init__(self, config):
        self.config = config
        self.registry = ModelRegistry(config)
        self.llm = mind_of(self.registry)
        self.stages = 0

    def reload_configuration(self):
        self.registry.reload_config(self.config)
        self.llm = mind_of(self.registry)

    def reload_stage(self):
        self.stages += 1


@pytest.fixture
def config(tmp_path, monkeypatch):
    cfg = BrainConfig()
    for field in ("openrouter_key", "google_key", "groq_key", "openai_key", "claude_key"):
        setattr(cfg, field, None)
    cfg.stage = {**cfg.stage, "models_dir": str(tmp_path / "models"), "clips_dir": str(tmp_path / "clips")}
    cfg.saved = 0
    monkeypatch.setattr(BrainConfig, "save_to_file", lambda self: setattr(self, "saved", self.saved + 1))
    return cfg


@pytest.fixture
def kept(monkeypatch):
    kept = {}
    monkeypatch.setattr(secrets, "persist", lambda values: kept.update(values) or list(values))
    return kept


@pytest.fixture
def brain(config, monkeypatch):
    monkeypatch.setattr(welcome, "_dress", lambda brain: None)
    monkeypatch.setattr(welcome, "_ollama_models", lambda: None)
    brain = Brain(config)
    set_brain(brain)
    yield brain
    set_brain(None)


@pytest.fixture
def client(brain):
    return local_client(app)


def answers(monkeypatch, verdict=None):
    asked = []

    async def check(config, provider, key="", model="", base_url=""):
        asked.append((provider, key, model, base_url))
        return verdict or keycheck.Verdict(keycheck.OK)

    monkeypatch.setattr(keycheck, "check", check)
    return asked


def test_without_a_key_she_starts_and_says_what_is_missing(client, brain):
    assert isinstance(brain.llm, NoMind)
    state = client.get("/first-run").json()
    assert state["needed"] and "it" in [entry["code"] for entry in state["languages"]]


def test_a_mind_that_is_not_there_says_so_when_it_is_asked(brain):
    with pytest.raises(ModelPoolError):
        asyncio.run(brain.llm.complete([]))


def test_a_role_kept_from_the_start_finds_the_model_that_came_later(brain, kept):
    role = LiveRole(lambda: mind_of(brain.registry))
    assert role.model_name == ""
    brain.config.openrouter_key = "sk-or-v1-good"
    brain.reload_configuration()
    assert role.model_name == brain.registry.get(MIND).model_name


def test_a_good_key_is_kept_and_she_can_think_without_a_restart(client, brain, kept, monkeypatch):
    asked = answers(monkeypatch)
    said = client.post("/first-run/mind", json={"provider": "openrouter", "key": " sk-or-v1-good "}).json()
    assert said["ok"] and said["ready"]
    assert asked[0][:2] == ("openrouter", "sk-or-v1-good")
    assert kept == {"openrouter_key": "sk-or-v1-good"}
    assert not client.get("/first-run").json()["needed"]


def test_a_refused_key_is_not_kept(client, brain, kept, monkeypatch):
    answers(monkeypatch, keycheck.Verdict(keycheck.WRONG_KEY, "Copy it again."))
    said = client.post("/first-run/mind", json={"provider": "openrouter", "key": "sk-or-v1-bad"}).json()
    assert not said["ok"] and said["message"] == "Copy it again."
    assert not kept and not brain.config.saved and brain.config.openrouter_key is None


def test_a_key_pasted_under_the_wrong_service_goes_to_its_own(client, brain, kept, monkeypatch):
    asked = answers(monkeypatch)
    said = client.post("/first-run/mind", json={"provider": "google", "key": "sk-or-v1-x"}).json()
    assert said["provider"] == "openrouter" and asked[0][0] == "openrouter"
    assert brain.config.llm_provider == "openrouter"


def test_the_same_key_gives_her_ears_where_it_can(client, brain, kept, monkeypatch):
    answers(monkeypatch)
    brain.config.stt_provider = ""
    client.post("/first-run/mind", json={"provider": "groq", "key": "gsk_x"})
    assert brain.config.stt_provider == "groq"


def test_ears_that_already_work_are_left_alone(client, brain, kept, monkeypatch):
    answers(monkeypatch)
    brain.config.stt_provider = "parakeet"
    client.post("/first-run/mind", json={"provider": "groq", "key": "gsk_x"})
    assert brain.config.stt_provider == "parakeet"


def test_pools_of_another_service_do_not_outlive_the_choice(client, brain, kept, monkeypatch):
    answers(monkeypatch)
    brain.config.models = {**brain.config.models, "mind": ["openai:gpt-5"],
                           "background": ["groq:small"], "reasoning": "low"}
    client.post("/first-run/mind", json={"provider": "groq", "key": "gsk_x"})
    assert brain.config.models["mind"] == [] and brain.config.models["background"] == ["groq:small"]
    assert brain.config.models["reasoning"] == "low"


def test_a_model_on_this_computer_needs_no_key(client, brain, kept, monkeypatch):
    asked = answers(monkeypatch)
    said = client.post("/first-run/mind", json={"provider": "local", "model": "qwen3:4b"}).json()
    assert said["ready"] and asked[0] == ("local", "", "qwen3:4b", "")
    assert not kept and brain.config.local_model == "qwen3:4b"


def test_the_language_is_what_she_speaks_and_what_she_hears(client, brain, kept):
    client.post("/first-run/you", json={"language": "it", "owner": " Maria "})
    config = brain.config
    assert config.language == config.stt_language == "it"
    assert config.tts_voice.startswith("it-") and config.persona["owner"] == "Maria"


def test_a_name_left_out_is_not_erased(client, brain, kept):
    brain.config.persona = {**brain.config.persona, "owner": "Robin"}
    client.post("/first-run/you", json={"language": "it"})
    assert brain.config.persona["owner"] == "Robin"


# --- her ears ---


@pytest.mark.parametrize("spoken,engine", [
    ("it", "tinyasr"), ("auto", "tinyasr"), ("ja", "tinyasr"), ("zh", "tinyasr")])
def test_ears_without_a_key_are_the_local_ones_for_the_language(client, brain, kept, spoken, engine):
    brain.stt = None
    brain.config.stt_provider, brain.config.stt_language = "openrouter", spoken
    assert not client.get("/first-run/ears").json()["ready"]
    assert client.post("/first-run/ears").json()["provider"] == engine
    assert brain.config.stt_provider == engine and brain.config.saved


@pytest.mark.parametrize("spoken,engine", [("it", "parakeet"), ("ja", "sensevoice")])
def test_a_machine_tinyasr_was_not_built_for_gets_the_next_ones(client, brain, kept, monkeypatch, spoken, engine):
    monkeypatch.setattr("src.modules.STT.tinyasr.supported", lambda: False)
    brain.stt = None
    brain.config.stt_provider, brain.config.stt_language = "openrouter", spoken
    assert client.post("/first-run/ears").json()["provider"] == engine


def test_ears_with_a_key_are_not_swapped_for_local_ones(client, brain, kept):
    brain.stt = None
    brain.config.stt_provider, brain.config.groq_key = "groq", "gsk_x"
    client.post("/first-run/ears")
    assert brain.config.stt_provider == "groq"


# --- her body -------------------------------------------------------------------------


def arrives(monkeypatch, state="done"):
    class Downloads(library.Downloads):
        def start(self, asset, into, fetch=None):
            if state == "done":
                into.mkdir(parents=True, exist_ok=True)
                (into / asset.filename).write_bytes(b"x")
            self._state[asset.id] = {"state": state}
            return True

    monkeypatch.setattr(welcome, "DOWNLOADS", Downloads())


def test_the_free_body_is_fetched_and_put_on(brain, monkeypatch):
    arrives(monkeypatch)
    asyncio.run(welcome._fetch_and_wear(brain))
    assert Path(brain.config.stage["model_path"]).name == next(
        a.filename for a in catalog.CATALOG if a.default and a.kind == "model")
    assert brain.stages == 1


def test_a_body_that_does_not_arrive_costs_nothing_else(brain, monkeypatch):
    arrives(monkeypatch, "failed")
    asyncio.run(welcome._fetch_and_wear(brain))
    assert not brain.config.stage["model_path"] and brain.stages == 0


@pytest.mark.parametrize("stage", [
    {"model_path": "mine.vrm"}, {"avatar_backend": "vtube_studio"}, {"png_render": "stage"}])
def test_a_body_that_was_chosen_is_not_replaced(config, stage):
    config.stage = {**config.stage, **stage}
    assert not welcome._needs_a_body(config)


def test_a_model_of_theirs_on_disk_is_theirs_to_choose(config, tmp_path):
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "mine.vrm").write_bytes(b"x")
    assert not welcome._needs_a_body(config)
