"""The endpoints the Discord bot posts into.

These carry audio and text from a call into the mind. What they must not do is
answer a failure by handing the caller the engine's internals: the bot writes
whatever it gets back into its own log, and a stack of absolute paths and
driver internals is neither useful there nor something to hand out.
"""

import io
from types import SimpleNamespace

import pytest


@pytest.fixture
def client(tmp_path, monkeypatch):
    from src.core import config as config_module
    from src.core.config import BrainConfig
    from src.web import deps
    from src.web.app import app
    from tests.web import BOT, BOT_TOKEN, local_client

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config_module, "CONFIG_FILE", "config.json")

    class BrainStub:
        def __init__(self):
            self.config = BrainConfig()
            self.stt = None
            transport = SimpleNamespace(api_token=BOT_TOKEN)
            self.skill_registry = {"voice:discord": SimpleNamespace(transport=transport)}
            self.perceived = []
            self.overheard = []

        async def process_discord_interaction(self, path, username, **kw):
            raise RuntimeError(f"/Users/someone/secret/path/{username}.wav is unreadable")

        def perceive_discord_text(self, message, username, channel_id, **kw):
            self.perceived.append((username, message))
            self.pictures = kw.get("pictures")

        def discord_calls(self, text):
            return "bea" in text.lower().split()

        def discord_follows(self, user_id, channel_id):
            return user_id == "7"

        def discord_overheard(self, channel_id):
            self.overheard.append(channel_id)

        def discord_sees(self):
            return True

    stub = BrainStub()
    previous = deps.brain_instance
    deps.brain_instance = stub
    try:
        yield local_client(app, headers=BOT, raise_server_exceptions=False), stub
    finally:
        deps.brain_instance = previous


def upload():
    return {"file": ("clip.wav", io.BytesIO(b"RIFF....WAVE"), "audio/wav")}


# --- what comes back when transcription fails -------------------------------


def test_a_failed_transcription_is_a_500(client):
    api, _ = client

    answer = api.post("/discord/audio", files=upload(), data={"username": "ema"})

    assert answer.status_code == 500


def test_a_failed_transcription_does_not_hand_back_the_internals(client):
    api, _ = client

    answer = api.post("/discord/audio", files=upload(), data={"username": "ema"})

    detail = answer.json()["detail"]
    assert "/Users/someone/secret/path" not in detail
    assert "RuntimeError" not in detail
    assert "Check the engine log" in detail


def test_the_temp_file_is_cleaned_up_even_when_it_fails(client, tmp_path):
    api, _ = client

    api.post("/discord/audio", files=upload(), data={"username": "ema"})

    leftovers = list((tmp_path / "temp_discord").glob("*.wav"))
    assert leftovers == []


def test_a_username_is_never_part_of_the_temp_path(client, tmp_path):
    """The name comes from the client: a separator in it used to be a path."""
    api, _ = client

    api.post("/discord/audio", files=upload(), data={"username": "../../escaped"})

    assert not (tmp_path.parent / "escaped").exists()
    assert list(tmp_path.glob("**/*escaped*")) == []


# --- the text side still works ----------------------------------------------


def test_a_chat_message_becomes_a_perception(client):
    api, stub = client

    answer = api.post("/discord/chat", json={"username": "ema", "message": "ciao", "isDm": True})

    assert answer.status_code == 200
    assert answer.json() == {"status": "perceived"}
    assert stub.perceived == [("ema", "ciao")]


def test_an_empty_message_is_refused_before_it_reaches_her(client):
    api, stub = client

    answer = api.post("/discord/chat", json={"username": "ema", "message": "   "})

    assert answer.status_code == 422
    assert stub.perceived == []


# --- overheard speech reports its own failure rather than raising ------------


def test_an_overheard_clip_with_no_stt_is_not_an_error(client):
    # the engine may be running without speech-to-text at all; the bot keeps
    # sending, and a 500 per clip would fill its log with nothing
    api, _ = client

    answer = api.post("/voice/transcript", files=upload(), data={"username": "ema"})

    assert answer.status_code == 200
    assert answer.json() == {"status": "perceived", "transcript": ""}


def test_a_transcription_that_throws_is_reported_not_raised(client):
    api, stub = client
    stub.stt = SimpleNamespace(transcribe=lambda path: (_ for _ in ()).throw(OSError("boom")))

    answer = api.post("/voice/transcript", files=upload(), data={"username": "ema"})

    assert answer.status_code == 200
    assert answer.json()["status"] == "error"


def test_a_picture_on_discord_is_fetched_and_handed_to_her(client, monkeypatch):
    from src.core.skills import pictures
    api, stub = client
    asked = []

    async def fetch(url, **kw):
        asked.append(url)
        return "data:image/png;base64,AAAA"

    monkeypatch.setattr(pictures, "fetch", fetch)
    answer = api.post("/discord/chat", json={
        "username": "ema", "message": "[image] guarda", "isDm": True,
        "images": [{"url": "https://media.discordapp.net/attachments/1/2/a.png", "name": "a.png"}]})

    assert answer.status_code == 200
    assert asked == ["https://media.discordapp.net/attachments/1/2/a.png"]
    assert stub.pictures[0]["url"] == "data:image/png;base64,AAAA"
    assert "ema" in stub.pictures[0]["caption"]


def test_a_message_without_pictures_carries_none(client):
    api, stub = client
    api.post("/discord/chat", json={"username": "ema", "message": "ciao", "isDm": True})
    assert not stub.pictures


def test_a_line_saying_her_name_reaches_her_without_a_mention(client):
    api, stub = client

    answer = api.post("/discord/chat", json={"username": "ema", "message": "il ritorno di bea"})

    assert answer.json()["status"] == "perceived"
    assert stub.perceived == [("ema", "il ritorno di bea")]


def test_server_chat_that_is_not_for_her_goes_no_further(client):
    api, stub = client

    answer = api.post("/discord/chat", json={"username": "ema", "message": "ciao a tutti"})

    assert answer.json()["status"] == "ignored"
    assert stub.perceived == []
    assert stub.overheard == ["unknown"]


@pytest.mark.parametrize("someone_else, status", [(False, "perceived"), (True, "ignored")])
def test_an_unnamed_answer_to_her_reaches_her_unless_it_points_elsewhere(client, someone_else, status):
    api, _ = client

    answer = api.post("/discord/chat", json={
        "username": "ema", "userId": "7", "message": "e perche", "toSomeoneElse": someone_else})

    assert answer.json()["status"] == status
