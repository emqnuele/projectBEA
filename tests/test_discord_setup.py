"""Bringing her to Discord: one token to paste, and everything else found out from it."""

import asyncio
import threading

import pytest

from src.core import secrets
from src.core.config import BrainConfig
from src.core.skills.voice import portal, surface, transport
from src.core.skills.voice.surface import VoiceSurface
from src.web.app import app
from src.web.deps import set_brain
from src.web.routers import discord
from tests.web import local_client

TOKEN = "M" * 26 + ".GabcDe." + "x" * 38


def _discord(monkeypatch, app_said, guilds=(), patched=None):
    """Discord's API, answering from memory."""
    async def ask(method, path, token, payload=None):
        if token != TOKEN:
            raise portal.Refused("Discord does not know this token.")
        if method == "PATCH":
            if patched is None:
                raise portal.Refused("no")
            patched.append(payload)
            return {**app_said, "flags": payload["flags"]}
        return list(guilds) if path.endswith("/guilds") else app_said
    monkeypatch.setattr(portal, "_ask", ask)


APP = {"id": "42", "name": "Bea app", "flags": 0, "bot": {"username": "Bea"}, "owner": {"id": "7"}}


@pytest.mark.parametrize("pasted", [TOKEN, f" {TOKEN}\n", f"Bot {TOKEN}", f'"{TOKEN}"', f"Token: {TOKEN}",
                                    TOKEN[:30] + "\n" + TOKEN[30:]])
def test_the_token_is_found_in_whatever_was_copied(pasted):
    assert portal.clean(pasted) == TOKEN


def test_the_permission_to_read_messages_is_switched_on_for_them(monkeypatch):
    patched = []
    _discord(monkeypatch, APP, patched=patched)
    bot = asyncio.run(portal.look(TOKEN))
    assert patched == [{"flags": portal.READS_MESSAGES_LIMITED}]
    assert bot.reads_messages and bot.name == "Bea" and bot.owner_id == "7"
    assert "client_id=42" in bot.invite


def test_a_switch_discord_would_not_flip_is_left_to_the_person(monkeypatch):
    _discord(monkeypatch, APP)
    assert asyncio.run(portal.look(TOKEN)).reads_messages is False


def test_a_bot_of_a_team_answers_to_whoever_owns_the_team(monkeypatch):
    _discord(monkeypatch, {**APP, "flags": 1 << 18, "team": {"owner_user_id": "9"}})
    assert asyncio.run(portal.look(TOKEN)).owner_id == "9"


def test_she_never_asks_to_be_an_administrator():
    assert not portal.PERMISSIONS & (1 << 3)


class Surface:
    standing, trouble = "preparing", ""


class Brain:
    def __init__(self):
        self.config = BrainConfig()
        self.config.skills["discord"] = {"enabled": False}
        self.switched = []
        self.skill_registry = self

    def get(self, name):
        return Surface()

    async def set_skill_enabled(self, name, state):
        self.config.skills[name]["enabled"] = state
        self.switched.append((name, state))
        return True


@pytest.fixture
def brain(monkeypatch):
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    monkeypatch.setattr(discord, "_seen", {})
    brain = Brain()
    set_brain(brain)
    yield brain
    set_brain(None)


@pytest.fixture
def kept(monkeypatch):
    kept = {}
    monkeypatch.setattr(secrets, "persist", lambda values: kept.update(values) or list(values))
    return kept


def test_a_good_token_turns_her_on_and_lets_people_reach_her(brain, kept, monkeypatch):
    _discord(monkeypatch, {**APP, "flags": 1 << 19}, guilds=[{"name": "Casa"}])
    client = local_client(app)
    said = client.post("/discord/setup", json={"token": f"Bot {TOKEN}"}).json()
    assert said["ok"] and said["bot"]["name"] == "Bea"
    assert kept == {"discord.token": TOKEN}
    mine = brain.config.skills["discord"]
    assert (mine["enabled"], mine["admin_id"], mine["access_mode"]) == (True, "7", "boost")
    assert client.get("/discord/setup").json()["servers"] == ["Casa"]


def test_what_was_chosen_before_is_not_changed_by_a_new_token(brain, kept, monkeypatch):
    _discord(monkeypatch, {**APP, "flags": 1 << 19})
    brain.config.skills["discord"].update(enabled=True, admin_id="1", access_mode="strict")
    local_client(app).post("/discord/setup", json={"token": TOKEN})
    mine = brain.config.skills["discord"]
    assert (mine["admin_id"], mine["access_mode"]) == ("1", "strict")
    # the running bot holds the old token
    assert brain.switched == [("discord", False), ("discord", True)]


@pytest.mark.parametrize("wrong", ["hello", "123456789012345678", TOKEN.replace("M", "N")])
def test_a_wrong_token_changes_nothing(brain, kept, monkeypatch, wrong):
    _discord(monkeypatch, APP)
    said = local_client(app).post("/discord/setup", json={"token": wrong}).json()
    assert said["ok"] is False and said["message"]
    assert not kept and not brain.switched


def _a_surface(monkeypatch, tmp_path, installed):
    monkeypatch.setenv("DISCORD_TOKEN", TOKEN)
    config = BrainConfig()
    config.skills["discord"] = {"enabled": True}
    her = VoiceSurface(config, bus=None, expression=None)
    her.initialize()
    her.transport.bot_dir = tmp_path
    monkeypatch.setattr(transport.toolchain, "node", lambda *_: "node")
    if installed:
        (tmp_path / "node_modules").mkdir()
    started = []
    monkeypatch.setattr(her.transport, "start", lambda: started.append(1) or False)
    return her, started


def test_the_first_time_it_fetches_what_it_runs_on_without_holding_anybody(monkeypatch, tmp_path):
    her, started = _a_surface(monkeypatch, tmp_path, installed=False)
    go = threading.Event()
    monkeypatch.setattr(surface.node, "install", lambda *_: (go.wait(5), ""))

    async def scene():
        await her.start()
        assert her.standing == "preparing" and not started
        go.set()
        await her._preparing
        assert started

    asyncio.run(scene())


def test_a_download_that_failed_says_so(monkeypatch, tmp_path):
    her, started = _a_surface(monkeypatch, tmp_path, installed=False)
    monkeypatch.setattr(surface.node, "install", lambda *_: (False, "no internet"))

    async def scene():
        await her.start()
        await her._preparing

    asyncio.run(scene())
    assert not started and her.standing == "failed" and "no internet" in her.trouble


def test_switched_off_during_the_download_it_stays_off(monkeypatch, tmp_path):
    her, started = _a_surface(monkeypatch, tmp_path, installed=False)

    def install(*_):
        her.config.skills["discord"]["enabled"] = False
        return True, ""

    monkeypatch.setattr(surface.node, "install", install)

    async def scene():
        await her.start()
        await her._preparing

    asyncio.run(scene())
    assert not started
