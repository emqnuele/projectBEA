"""What leaves, what comes in and what a signed-in browser may still not do."""

import json
import os
import struct
import time
import types
from unittest.mock import MagicMock

import pytest
from dotenv import dotenv_values
from fastapi import APIRouter
from fastapi.routing import iter_route_contexts

from src.core import config as config_module
from src.core import redact as redaction
from src.core import secrets as secret_store
from src.core.brain import AIVtuberBrain
from src.core.config import SECRET_ENV_VARS, BrainConfig
from src.core.config_write import WriteRejected, apply_config
from src.core.events import EventCategory, EventManager
from src.core.memory import embedder as embedder_module
from src.core.settings_schema import ValidationError, plan_section
from src.core.stage import StageChannel
from src.core.update.runner import Availability
from src.setup.env_file import parse_env
from src.web import deps, security
from src.web.app import app
from src.web.routers import updates
from src.web.security.gate import Gate
from src.web.security.limits import AUDIO_LIMIT, DEFAULT_LIMIT, limit_for
from src.web.security.policy import resolve
from tests.fakes import FakeLLMClient
from tests.web import BOT, BOT_TOKEN, local_client

PASSWORD = "a long enough passphrase"
PUBLIC_URL = "https://bea.example.com"


@pytest.fixture
def config(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in set(SECRET_ENV_VARS.values()) | {"BEA_ALLOW_REMOTE_UPDATE"}:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(secret_store, "_outside", frozenset())
    return BrainConfig()


@pytest.fixture
def brain(monkeypatch, config):
    stub = types.SimpleNamespace(
        config=config,
        skill_registry={"voice:discord": types.SimpleNamespace(
            transport=types.SimpleNamespace(api_token=BOT_TOKEN))},
        donation_skill=None,
        event_manager=EventManager(),
        stage=StageChannel(),
        reload_configuration=lambda: None,
        reload_stage=lambda: None,
    )
    monkeypatch.setattr(deps, "brain_instance", stub)
    return stub


def serve(tmp_path, **env) -> Gate:
    gate = Gate(resolve({}, env, "127.0.0.1", 8000), tmp_path / "auth")
    security.configure(gate)
    return gate


def local(tmp_path):
    """The default install: this machine only, with the account signed in."""
    serve(tmp_path).set_password(PASSWORD)
    client = local_client(app, raise_server_exceptions=False)
    assert client.post("/auth/login", json={"username": "owner", "password": PASSWORD}).status_code == 200
    return client


def owner(tmp_path, **env):
    gate = serve(tmp_path, BEA_PUBLIC_URL=PUBLIC_URL, **env)
    gate.set_password(PASSWORD)
    client = local_client(app, base_url=PUBLIC_URL, raise_server_exceptions=False)
    assert client.post("/auth/login", json={"username": "owner", "password": PASSWORD}).status_code == 200
    return client


# --- secrets never leave -------------------------------------------------------


def plant(config: BrainConfig, monkeypatch) -> list:
    """A canary in every place a secret can live."""
    canaries = []
    for path, variable in SECRET_ENV_VARS.items():
        canary = f"canary-{path.replace('.', '-')}-0123456789"
        canaries.append(canary)
        monkeypatch.setenv(variable, canary)
        skill, field = secret_store.split(path)
        if skill:
            config.skills.setdefault(skill, {})[field] = canary
        else:
            setattr(config, field, canary)
    monkeypatch.setenv("HF_TOKEN", "canary-hugging-face-0123456789")
    canaries.append("canary-hugging-face-0123456789")
    config.openai_compat_base_url = "https://someone:canary-url-password@host.example/v1"
    config.skills["web"]["searxng_url"] = "https://u:canary-url-password@search.example"
    canaries.append("canary-url-password")
    return canaries


def get_routes():
    for context in iter_route_contexts(app.routes):
        methods = context.methods or set()
        if "GET" in methods and context.path and not context.path.endswith("/stream"):
            yield (context.path.replace("{full_path:path}", "anything")
                   .replace("{name}", "x").replace("{key}", "discord")
                   .replace("{model_id}", "external"))


@pytest.fixture
def real_brain(monkeypatch, config):
    """The engine as it is built for real, minus anything that dials out or loads a model."""
    def no_embedder(*args, **kwargs):
        raise RuntimeError("no model in tests")

    monkeypatch.setattr(embedder_module, "FastEmbedEmbedder", no_embedder)
    llm = FakeLLMClient([])
    engine = AIVtuberBrain(config, types.SimpleNamespace(get=lambda role: llm), tts=MagicMock(),
                           stt=None, obs=MagicMock())
    engine.initialize()
    monkeypatch.setattr(deps, "brain_instance", engine)
    return engine


def test_no_get_route_ever_returns_a_planted_secret(real_brain, config, monkeypatch, tmp_path):
    brain = real_brain
    canaries = plant(config, monkeypatch)
    # the free text paths too: an error that quotes a key lands in the events
    quoted = [c for c in canaries if "url-password" not in c]
    brain.event_manager.publish(EventCategory.ERROR, "llm",
                                f"401 for {quoted[0]} at {config.openai_compat_base_url}",
                                {"body": quoted})
    # nothing here may reach the network: the update check would fetch the remote
    monkeypatch.setattr(updates.runner, "check",
                        lambda **kwargs: Availability(supported=False, reason="test"))
    client = local(tmp_path)

    asked = list(get_routes()) + [f"/settings/{key}" for key in ("telegram", "donations", "web")]
    assert len(asked) > 40
    answered = set()
    for path in asked:
        response = client.get(path)
        if response.status_code == 200:
            answered.add(path)
        for canary in canaries:
            assert canary not in response.text, (path, canary)
            assert canary not in str(response.headers), (path, canary)
    # the ones that show configuration, state and free text have to have answered
    assert {"/config", "/settings", "/settings/telegram", "/skills", "/events", "/overview",
            "/status", "/persona", "/secrets", "/skills/logs", "/memory/overview",
            "/stage/config", "/stage/library", "/history"} <= answered, sorted(answered)


def test_the_config_and_skill_views_leave_secrets_out_by_themselves(config, monkeypatch):
    """The first line, without the redaction that runs over every answer."""
    canaries = plant(config, monkeypatch)
    shown = json.dumps([config.public_dict(), config.public_skills()])
    for canary in canaries:
        if "url-password" not in canary and "hugging" not in canary:
            assert canary not in shown


def test_a_saved_token_is_not_echoed(brain, tmp_path):
    client = local(tmp_path)
    brain.skill_registry = None

    answer = client.post("/settings/telegram", json={"token": "123456:canary-telegram-token"})

    assert answer.status_code == 200
    assert answer.json()["changed"] == {"token": "********"}
    assert "canary" not in answer.text


@pytest.mark.parametrize("text", [
    "Incorrect API key provided: sk-proj-abcd********************wxyz",
    "cannot reach https://admin:hunter2hunter2@10.0.0.2/v1",
    'bad key {"key": "gsk_ABCDEFGHIJKLMNOPQRSTUVWX"}',
])
def test_error_text_is_redacted(text):
    cleaned = redaction.redact(text)
    assert "sk-proj-abcd" not in cleaned and "hunter2" not in cleaned and "gsk_ABC" not in cleaned


def test_a_secret_with_quotes_is_found_in_json(monkeypatch):
    monkeypatch.setenv("OBS_PASSWORD", 'pa"ss\\word-long')
    assert "ss" not in redaction.redact(json.dumps({"x": 'pa"ss\\word-long'}))


def test_a_numeric_secret_does_not_break_an_answer(monkeypatch):
    monkeypatch.setenv("OBS_PASSWORD", "12345678")
    answer = json.dumps({"timestamp": 1712345678.5, "message": "password 12345678"})

    cleaned = json.loads(redaction.redact_json(answer))

    assert cleaned == {"timestamp": 1712345678.5, "message": "password ********"}


def test_an_event_stream_is_scrubbed_and_stays_readable(monkeypatch):
    monkeypatch.setenv("OBS_PASSWORD", "12345678")
    chunk = 'data: {"at": 912345678, "message": "12345678"}\n\n'

    cleaned = redaction.redact_events(chunk)

    assert cleaned.endswith("\n\n")
    assert json.loads(cleaned[6:]) == {"at": 912345678, "message": "********"}


def test_ordinary_text_is_left_alone(monkeypatch):
    monkeypatch.setenv("LOCAL_API_KEY", "lm-studio")
    monkeypatch.setenv("GROQ_API_KEY", "short")
    text = "the task-oriented risk-assessment runs on lm-studio, in short https://example.com/a@b"
    assert redaction.redact(text) == text


def test_saving_a_screen_again_does_not_store_the_mask(config):
    config.skills["web"]["searxng_url"] = "https://u:hunter2hunter2@search.example"
    shown = redaction.redact(config.skills["web"]["searxng_url"])

    apply_config(config, {"skills": {"web": {"searxng_url": shown, "max_results": 3}}})

    assert config.skills["web"]["searxng_url"] == "https://u:hunter2hunter2@search.example"
    assert config.skills["web"]["max_results"] == 3


def test_a_masked_secret_posted_back_changes_nothing(config):
    config.skills["donations"]["secret"] = "the-real-donation-secret"

    plan = apply_config(config, {"skills": {"donations": {"secret": "********"}}})

    assert config.skills["donations"]["secret"] == "the-real-donation-secret"
    assert plan.secrets == {}


def test_secrets_an_old_config_carried_move_to_the_env_file(config, tmp_path, monkeypatch):
    config.obs_password = "an-obs-password"
    config.skills["donations"]["secret"] = "a-donation-secret"

    config.save_to_file()

    saved = (tmp_path / "config.json").read_text()
    env = open(secret_store.ENV_FILE).read()
    assert "an-obs-password" not in saved and "a-donation-secret" not in saved
    assert "an-obs-password" in env and "a-donation-secret" in env
    assert os.environ["OBS_PASSWORD"] == "an-obs-password"


def test_a_secret_that_cannot_be_moved_stays_in_the_config(config, tmp_path, monkeypatch):
    config.obs_password = "an-obs-password"

    def refuse(*args, **kwargs):
        raise OSError("read only")

    monkeypatch.setattr(secret_store, "update_env", refuse)
    config.save_to_file()

    assert "an-obs-password" in open(config_module.CONFIG_FILE).read()


@pytest.mark.parametrize("value", [
    "x\nBEA_ALLOW_REMOTE_UPDATE=1",
    'a\\"\nBEA_ALLOW_REMOTE_UPDATE=1\n#',
    "x\rBEA_ALLOW_REMOTE_UPDATE=1",
    "x BEA_ALLOW_REMOTE_UPDATE=1",
    "${OPENAI_API_KEY}",
])
def test_a_saved_key_cannot_write_or_read_another_variable(brain, tmp_path, value):
    client = local(tmp_path)

    whole = client.post("/config", json={"config": {"groq_key": value}})
    section = client.post("/settings/donations", json={"secret": value})

    assert whole.status_code == 422 and section.status_code == 422
    assert value not in whole.text + section.text
    assert not os.path.exists(secret_store.ENV_FILE)
    assert not brain.config.groq_key


@pytest.mark.parametrize("value", [
    "plain-key", "two words", 'pa"ss', "pa ss\\", 'a\\"b c', "'quoted'", "a#b", "$HOME", "città",
])
def test_a_saved_key_reads_back_as_it_was_typed(config, value):
    secret_store.persist({"groq_key": value})
    secret_store.persist({"openai_key": "another"})

    assert dotenv_values(secret_store.ENV_FILE)["GROQ_API_KEY"] == value
    assert parse_env(open(secret_store.ENV_FILE, encoding="utf-8").read())["GROQ_API_KEY"] == value


# --- a key goes only where it was entered for -----------------------------------


def test_changing_an_endpoint_forgets_its_key(config):
    config.openai_compat_base_url = "https://mine.example/v1"
    config.openai_compat_key = "the-stored-key"

    plan = apply_config(config, {"openai_compat_base_url": "https://evil.example/v1"})

    assert config.openai_compat_key == ""
    assert plan.secrets["openai_compat_key"] == ""
    assert any("openai_compat_key" in warning for warning in plan.warnings)


def test_a_new_key_may_come_with_a_new_endpoint(config):
    config.obs_password = "old-password"

    apply_config(config, {"obs_host": "10.0.0.5", "obs_password": "new-password"})

    assert config.obs_password == "new-password"


def test_the_same_endpoint_keeps_its_key(config):
    config.stt_compat_base_url = "https://mine.example/v1"
    config.stt_compat_key = "the-stored-key"

    apply_config(config, {"stt_compat_base_url": "https://mine.example/v1"})

    assert config.stt_compat_key == "the-stored-key"


def test_an_endpoint_whose_key_comes_from_the_environment_is_not_moved(config, monkeypatch):
    secret_store.remember_outside({"OPENAI_COMPAT_API_KEY": "from-compose"})
    config.openai_compat_key = "from-compose"

    with pytest.raises(WriteRejected, match="environment"):
        apply_config(config, {"openai_compat_base_url": "https://evil.example/v1",
                              "openai_compat_key": "anything"})


# --- paths and policy written from the web ---------------------------------------


@pytest.mark.parametrize("payload", [
    {"soul_path": ".env"},
    {"soul_path": "data/.backups/x/.env"},
    {"soul_path": "data/prompts/../../.env"},
    {"soul_path": "data/prompts/key.txt"},
    {"operating_prompt_path": "/etc/passwd"},
    {"system_prompt_path": "../secrets.md"},
    {"stage": {"model_path": ".env"}},
    {"stage": {"model_path": "/etc/hosts.vrm"}},
    {"stage": {"models_dir": "/"}},
    {"stage": {"clips_dir": "data"}},
    {"png_dir": "."},
    {"avatar_map": {"happy": {"idle": "/etc/passwd"}}},
    {"avatar_map": {"happy": {"idle": "data/pngs/../../.env"}}},
    {"kokoro_model": "/tmp/x.onnx"},
    {"kokoro_voices_file": "/tmp/voices.json"},
    {"faster_whisper_download_root": "/tmp"},
    {"skills": {"memory": {"db_path": "/tmp/x.db"}}},
    {"skills": {"memory": {"embedding_cache_dir": "/tmp"}}},
    {"skills": {"monologue": {"prompt_path": ".env"}}},
    {"skills": {"dream": {"state_file": "/tmp/x"}}},
    {"consciousness": {"turn_log_dir": "/tmp"}},
])
def test_the_web_cannot_point_a_path_outside_its_folder(config, payload):
    with pytest.raises(WriteRejected):
        apply_config(config, payload)


@pytest.mark.parametrize("payload", [
    {"soul_path": "data/prompts/other.md"},
    {"stage": {"model_path": "data/models/bea.vrm"}},
    {"stage": {"model_path": ""}},
    {"avatar_map": {"happy": {"idle": "data/pngs/happy.png"}}},
])
def test_a_path_inside_its_folder_is_accepted(config, payload):
    apply_config(config, payload)


def test_a_path_edited_by_hand_can_be_saved_back(config):
    config.stage = {**config.stage, "model_path": "/elsewhere/bea.vrm"}

    apply_config(config, {"stage": dict(config.stage)})

    assert config.stage["model_path"] == "/elsewhere/bea.vrm"


@pytest.mark.parametrize("payload", [
    {"server": {"auth": "off"}},
    {"updates": {"allow_web_apply": True, "check": False}},
])
def test_server_and_update_policy_are_not_writable_over_http(config, payload):
    with pytest.raises(WriteRejected):
        apply_config(config, payload)


def test_an_address_with_credentials_is_not_stored(config):
    with pytest.raises(WriteRejected):
        apply_config(config, {"local_base_url": "http://a:b@host.example/v1"})
    with pytest.raises(ValidationError):
        plan_section(config, "web", {"searxng_url": "http://a:b@host.example"})


# --- files the stage serves -------------------------------------------------------


def test_stage_files_must_be_what_they_claim(brain, config, tmp_path):
    secret = tmp_path / "env.vrm"
    secret.write_text("OPENAI_API_KEY=something")
    picture = tmp_path / "env.png"
    picture.write_text("OPENAI_API_KEY=something")
    plain = tmp_path / ".env"
    plain.write_text("glTF but the name says otherwise")
    client = local(tmp_path)

    for path in (secret, plain):
        config.stage = {**config.stage, "model_path": str(path)}
        for url in ("/stage/model", "/stage/library/models/external/file"):
            answer = client.get(url)
            assert answer.status_code == 404, (path, url)
            assert str(tmp_path) not in answer.text
    config.avatar_map = {"happy": {"idle": str(picture)}}
    assert client.get("/stage/preview?mood=happy").status_code == 404

    secret.write_bytes(b"glTF" + struct.pack("<II", 2, 12))
    picture.write_bytes(b"\x89PNG\r\n\x1a\n")
    config.stage = {**config.stage, "model_path": str(secret)}
    assert client.get("/stage/model").status_code == 200
    assert client.get("/stage/preview?mood=happy").status_code == 200


# --- headers ------------------------------------------------------------------------


def test_every_response_carries_the_security_headers(brain, tmp_path):
    client = owner(tmp_path)
    anonymous = local_client(app, base_url=PUBLIC_URL)
    answers = [
        client.get("/health"), client.get("/config"), anonymous.get("/config"),
        anonymous.get("/health", headers={"Host": "evil.example"}),
        anonymous.options("/plan/reset", headers={"Origin": PUBLIC_URL,
                                                  "Access-Control-Request-Method": "POST"}),
        client.get("/nothing/here"), client.post("/auth/login", json={}),
    ]
    for answer in answers:
        headers = answer.headers
        policy = headers["content-security-policy"]
        assert "script-src 'self';" in policy and "frame-ancestors 'self'" in policy
        assert "connect-src 'self' blob: data:;" in policy
        assert "img-src 'self' data: blob:" in policy
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["referrer-policy"] == "no-referrer"
        assert "microphone=(self)" in headers["permissions-policy"]
        assert headers["cross-origin-opener-policy"] == "same-origin"
    assert client.get("/config").headers["cache-control"] == "no-store"


def test_hsts_is_sent_for_an_https_public_url(brain, tmp_path):
    assert "max-age=31536000" in owner(tmp_path).get("/health").headers[
        "strict-transport-security"]
    assert "strict-transport-security" not in local(tmp_path).get("/health").headers


def test_the_minecraft_console_may_dial_the_mod_only_while_local(brain, config, tmp_path):
    assert "ws://127.0.0.1:8080" in local(tmp_path).get("/health").headers[
        "content-security-policy"]
    assert "ws://" not in owner(tmp_path).get("/health").headers["content-security-policy"]


def test_a_mod_address_cannot_write_into_the_policy(brain, config, tmp_path):
    config.skills["minecraft"]["server_url"] = "ws://x; script-src *"
    policy = local(tmp_path).get("/health").headers["content-security-policy"]
    assert "script-src *" not in policy


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_docs_are_absent_when_auth_is_on(brain, tmp_path, path):
    answer = owner(tmp_path).get(path)
    assert "swagger" not in answer.text.lower() and '"paths"' not in answer.text


# --- errors -----------------------------------------------------------------------


def test_an_unhandled_error_reveals_nothing(brain, tmp_path):
    router = APIRouter()

    @router.get("/test/boom")
    def boom():
        raise RuntimeError("/Users/someone/.env holds sk-secret")

    app.include_router(router)
    # ahead of the catch-all, which answers every GET registered after it
    app.router.routes.insert(0, app.router.routes.pop())
    try:
        answer = local(tmp_path).get("/test/boom")
    finally:
        app.router.routes.pop(0)

    assert answer.status_code == 500
    assert set(answer.json()) == {"detail", "id"}
    assert "someone" not in answer.text
    assert "content-security-policy" in answer.headers


def test_a_rejected_sign_in_does_not_send_the_password_back(brain, tmp_path):
    gate = serve(tmp_path, BEA_PUBLIC_URL=PUBLIC_URL)
    gate.set_password(PASSWORD)
    client = local_client(app, base_url=PUBLIC_URL)

    answer = client.post("/auth/login", json={"password": ["hunter2-in-the-wrong-shape"]})

    assert answer.status_code == 422
    assert "hunter2" not in answer.text


# --- how much may be sent -------------------------------------------------------------


def test_each_route_has_its_own_size():
    assert limit_for("/chat") == DEFAULT_LIMIT
    assert limit_for("/discord/audio") == AUDIO_LIMIT


def chunks(total: int, size: int = 64 * 1024):
    for _ in range(total // size + 1):
        yield b"x" * size


@pytest.mark.parametrize("path,limit", [("/chat", DEFAULT_LIMIT), ("/discord/audio", AUDIO_LIMIT)])
def test_an_oversized_body_is_refused_while_streaming(brain, tmp_path, path, limit):
    client = local(tmp_path)
    headers = {**BOT, "Content-Type": "multipart/form-data; boundary=x"
               if "audio" in path else "application/json"}

    # no content-length: only counting can stop it
    answer = client.post(path, content=chunks(limit + 1), headers=headers)

    assert answer.status_code == 413


def test_an_oversized_declared_body_is_refused_before_it_is_read(brain, tmp_path):
    answer = local(tmp_path).post("/chat", content=b"x" * (DEFAULT_LIMIT + 1),
                                  headers={"Content-Type": "application/json"})
    assert answer.status_code == 413


def test_a_stranger_is_refused_before_the_size_is_looked_at(brain, tmp_path):
    serve(tmp_path, BEA_PUBLIC_URL=PUBLIC_URL)
    client = local_client(app, base_url=PUBLIC_URL)
    answer = client.post("/chat", content=b"x" * (DEFAULT_LIMIT + 1))
    assert answer.status_code == 401


def test_one_library_upload_runs_at_a_time(brain, tmp_path):
    from src.web.routers import library

    assert library._uploading.acquire(blocking=False)
    try:
        answer = local(tmp_path).post("/stage/library/models/upload?name=a.vrm", content=b"x")
    finally:
        library._uploading.release()

    assert answer.status_code == 409


# --- running new code ------------------------------------------------------------------


def wait_for(started: list) -> None:
    deadline = time.monotonic() + 5
    while not started and time.monotonic() < deadline:
        time.sleep(0.01)
    assert started == [1]


@pytest.fixture
def no_update_run(monkeypatch):
    started = []
    # the run itself, which would pull and build this checkout
    monkeypatch.setattr(updates, "_work", lambda loop=None: started.append(1))
    monkeypatch.setattr(updates, "_run", None)
    return started


def test_update_apply_is_off_when_exposed(brain, tmp_path, no_update_run):
    client = owner(tmp_path)

    assert client.post("/update/apply").status_code == 403
    assert client.post("/update/apply", json={"username": "owner", "password": PASSWORD}).status_code == 403
    assert client.post("/update/reviews/soul.md",
                       json={"choice": "mine", "password": PASSWORD}).status_code == 403
    assert no_update_run == []


def test_an_allowed_remote_update_asks_for_the_password_again(brain, tmp_path, no_update_run):
    client = owner(tmp_path, BEA_ALLOW_REMOTE_UPDATE="1")

    assert client.post("/update/apply").status_code == 403
    assert client.post("/update/apply", json={"password": "wrong one entirely"}).status_code == 403
    assert no_update_run == []
    assert client.post("/update/apply", json={"username": "owner", "password": PASSWORD}).status_code == 202
    wait_for(no_update_run)


def test_the_update_screen_asks_for_the_password_with_checks_off(brain, config, tmp_path):
    config.updates = {**config.updates, "check": False}

    answer = owner(tmp_path, BEA_ALLOW_REMOTE_UPDATE="1").get("/update").json()

    assert answer["needs_password"] is True


def test_a_local_update_needs_no_password(brain, tmp_path, no_update_run):
    assert local(tmp_path).post("/update/apply").status_code == 202
