"""What she is for: presets that set the switches once, and the switches read back.

A preset is a starting point. Nothing remembers which one was picked, so the
page can only say what the switches add up to now.
"""

import pytest

from src.core import presets
from src.core.config import BrainConfig

TOKENS = ("DISCORD_TOKEN", "TELEGRAM_TOKEN", "TWITCH_OAUTH_TOKEN")


@pytest.fixture(autouse=True)
def no_tokens(monkeypatch):
    for name in TOKENS:
        monkeypatch.delenv(name, raising=False)


def set_up_as(key, voice="") -> BrainConfig:
    c = BrainConfig()
    presets.configure(c, presets.find(key), voice)
    return c


def on(c, key) -> bool:
    return bool(c.skills[key].get("enabled"))


# --- applying one ----------------------------------------------------------------


@pytest.mark.parametrize("key,voice,enabled,disabled", [
    ("companion", "aloud", [], ["twitch", "youtube", "donations", "minecraft", "discord"]),
    ("discord", "none", ["discord"], ["twitch", "minecraft", "monologue"]),
    ("player", "none", ["minecraft"], ["discord", "twitch", "monologue"]),
    ("discord_minecraft", "none", ["discord", "minecraft"], ["twitch", "monologue"]),
    ("streamer", "aloud", ["twitch", "donations", "monologue"], []),
])
def test_each_preset_arms_what_it_is_about(key, voice, enabled, disabled):
    c = set_up_as(key)

    assert all(on(c, k) for k in enabled)
    assert not any(on(c, k) for k in disabled)
    assert presets.current(c) == {"key": key, "voice": voice}


def test_only_a_streamer_or_somebody_to_talk_to_comes_with_a_voice():
    from src.core.expression import outlets

    talks = {p.key for p in presets.PRESETS if outlets.aloud(set_up_as(p.key))}
    assert talks == {"streamer", "companion"}


@pytest.mark.parametrize("preset", presets.PRESETS, ids=lambda p: p.key)
def test_every_preset_names_skills_that_exist(preset):
    from src.core.brain import SKILL_CLASSES

    known = {cls.skill_name for cls in SKILL_CLASSES}
    assert set(presets.switches(preset)) <= known


def test_a_preset_leaves_alone_what_it_is_not_about():
    c = BrainConfig()
    c.skills["telegram"]["enabled"] = True
    c.skills["discord"]["admin_id"] = "42"
    presets.configure(c, presets.find("discord"))

    assert on(c, "telegram") and on(c, "memory")
    assert c.skills["discord"]["admin_id"] == "42"


def test_a_voice_the_preset_does_not_offer_is_refused():
    with pytest.raises(ValueError):
        set_up_as("streamer", "none")


def test_the_role_follows_the_preset_until_the_owner_writes_their_own():
    c = set_up_as("streamer")
    presets.configure(c, presets.find("player"))
    assert c.persona["role"] == presets.find("player").role

    c.persona["role"] = "Keep the server alive."
    presets.configure(c, presets.find("discord"))
    assert c.persona["role"] == "Keep the server alive."


def test_a_switch_moved_by_hand_is_no_preset_anymore():
    c = set_up_as("player")
    c.skills["discord"]["enabled"] = True
    c.skills["twitch"]["enabled"] = True
    assert presets.current(c) is None


# --- reading it back --------------------------------------------------------------


def said(c) -> dict:
    return {line["key"]: line["what"] for line in presets.whereabouts(c)}


def warned(c) -> set:
    return {w["key"] for w in presets.warnings(c)}


def test_the_summary_of_somebody_who_only_writes():
    lines = said(set_up_as("discord_minecraft", "none"))

    assert lines["speak"] == "Never talks out loud"
    assert lines["discord"] == "Only writes"
    assert lines["minecraft"] == "Plays, and talks in the game chat"
    assert lines["dashboard"] == "Answers in writing"


def test_the_summary_of_somebody_who_talks_in_calls():
    lines = said(set_up_as("discord", "calls"))

    assert lines["speak"] == "Only talks in Discord calls"
    assert lines["discord"] == "Writes, and joins calls"


def test_the_summary_of_a_streamer_without_a_twitch_token():
    assert said(set_up_as("streamer"))["twitch"] == "Answers out loud"


def test_the_summary_of_somebody_streaming_on_youtube(monkeypatch):
    c = set_up_as("streamer")
    c.skills["youtube"].update(enabled=True, channel="@bea")
    assert said(c)["youtube"] == "Answers out loud"
    assert "youtube" not in warned(c)

    c.skills["speak"]["enabled"] = False
    assert said(c)["youtube"] == "Reads the chat, and cannot answer"
    assert "youtube" in warned(c)

    # all three make an account, not one of them
    c.skills["youtube"]["client_id"] = "id"
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "x")
    assert "youtube" in warned(c)
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "x")
    assert said(c)["youtube"] == "Answers in the chat"
    assert not {"youtube", "donations"} & warned(c)


def test_a_platform_with_no_token_is_pointed_out(monkeypatch):
    c = set_up_as("discord")
    assert "discord" in warned(c)

    monkeypatch.setenv("DISCORD_TOKEN", "x")
    assert "discord" not in warned(c)


def test_donations_nobody_can_be_thanked_for_are_pointed_out():
    c = set_up_as("streamer")
    c.skills["twitch"]["channel"] = "bea"
    assert warned(c) == set()

    c.skills["speak"]["enabled"] = False
    assert {"donations", "twitch", "monologue"} <= warned(c)


def test_a_voice_with_nowhere_to_go_is_pointed_out():
    c = set_up_as("companion", "none")
    assert "speak" not in warned(c)

    c.skills["speak"].update(enabled=True, aloud=False, calls=True)
    assert "speak" in warned(c)


# --- over http --------------------------------------------------------------------


@pytest.fixture
def client(tmp_path, monkeypatch):
    from src.core.brain import AIVtuberBrain
    from src.web import app as web
    from src.web import deps
    from tests.web import local_client

    class Brain:
        def __init__(self):
            self.config = BrainConfig()
            self.toggled = []
            self.config.save_to_file = lambda *a, **k: None

        def reload_configuration(self):
            pass

        async def set_skill_enabled(self, name, enable):
            self.toggled.append((name, enable))

        async def apply_outlets(self):
            pass

        apply_preset = AIVtuberBrain.apply_preset

    monkeypatch.chdir(tmp_path)
    brain = Brain()
    previous, deps.brain_instance = deps.brain_instance, brain
    try:
        yield local_client(web.app), brain
    finally:
        deps.brain_instance = previous


def test_the_page_reads_presets_summary_and_role(client):
    api, _ = client
    body = api.get("/presets").json()

    assert [p["key"] for p in body["presets"]] == [p.key for p in presets.PRESETS]
    assert {"current", "where", "warnings", "role"} <= set(body)


def test_choosing_a_preset_starts_and_stops_the_skills(client):
    api, brain = client
    answer = api.post("/presets/player", json={"voice": "none"})

    assert answer.status_code == 200
    assert answer.json()["current"] == {"key": "player", "voice": "none"}
    # silenced first, so a slow connection cannot leave her talking meanwhile
    assert brain.toggled[0] == ("speak", False)
    assert ("minecraft", True) in brain.toggled and ("discord", False) in brain.toggled


def test_a_preset_nobody_wrote_and_a_voice_it_lacks_are_refused(client):
    api, brain = client
    assert api.post("/presets/ghost", json={}).status_code == 404
    assert api.post("/presets/streamer", json={"voice": "none"}).status_code == 422
    assert brain.toggled == []
