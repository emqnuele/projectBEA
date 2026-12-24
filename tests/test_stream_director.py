"""She runs the stream: scenes, polls, predictions, clips.

What matters is that she is only ever offered what can be done right now, that
somebody else's points are never paid out by accident, and that a moment worth
keeping is kept without waiting for her to think about it.
"""

import asyncio
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from aiohttp import web

from src.core import presets
from src.core.config import BrainConfig
from src.core.mind.operating import unarmed
from src.core.mind.routing import purpose_of
from src.core.perception.bus import PerceptionBus
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.settings_schema import DIRECTOR
from src.core.skills.director import DirectorSkill, surface
from src.core.skills.director.helix import CLIPS, POLLS, PREDICTIONS, Helix, HelixError
from src.core.skills.director.moments import Crowd, moment
from src.modules.obs.obs_websocket import OBSController
from tests import obs_server

EVERYTHING = [CLIPS, POLLS, PREDICTIONS]
TWITCH_TOOLS = {"make_clip", "start_poll", "start_prediction"}


class Twitch:
    """The parts of Helix she uses, with Twitch's own rules and shapes."""

    def __init__(self):
        self.scopes, self.kind, self.token_ok = list(EVERYTHING), "affiliate", True
        self.live, self.clip_after = True, 0
        self.answering = asyncio.Event()     # cleared: reading polls and predictions hangs
        self.answering.set()
        self.polls, self.predictions, self.clips, self.calls = [], [], {}, []

    def _no(self, status, message):
        return web.json_response({"status": status, "message": message}, status=status)

    async def validate(self, request):
        assert request.headers["Authorization"] == "OAuth tok"
        if not self.token_ok:
            return self._no(401, "invalid access token")
        return web.json_response({"client_id": "app", "login": "owner", "user_id": "7",
                                  "scopes": self.scopes, "expires_in": 5_000_000})

    async def helix(self, request):
        assert request.headers["Authorization"] == "Bearer tok"
        assert request.headers["Client-Id"] == "app"
        what, how = request.match_info["what"], request.method
        body = await request.json() if request.can_read_body else dict(request.query)
        self.calls.append((how, what, body))
        if not self.token_ok:
            return self._no(401, "Invalid OAuth token")
        if what == "users":
            return web.json_response({"data": [{"id": "7", "broadcaster_type": self.kind}]})
        if what == "clips":
            return self._clip(how, body)
        kept = self.polls if what == "polls" else self.predictions
        if how == "GET":
            await self.answering.wait()
            found = [q for q in kept if body.get("id") in (None, q["id"])]
            return web.json_response({"data": found[-1:]})
        if how == "POST":
            if kept and kept[-1]["status"] in ("ACTIVE", "LOCKED"):
                return self._no(400, "there is one running already")
            options = "choices" if what == "polls" else "outcomes"
            kept.append({"id": f"q{len(kept)}", "title": body["title"], "status": "ACTIVE",
                         options: [{"id": f"o{i}", "title": o["title"], "votes": 0,
                                    "channel_points": 0, "users": 0}
                                   for i, o in enumerate(body[options])]})
        else:
            kept[-1]["status"] = body["status"]
            kept[-1]["winning_outcome_id"] = body.get("winning_outcome_id")
        return web.json_response({"data": kept[-1:]})

    def _clip(self, how, body):
        if how == "POST":
            if not self.live:
                return self._no(404, "Clipping is not possible for an offline channel.")
            self.clips[f"C{len(self.clips)}"] = self.clip_after
            clip = list(self.clips)[-1]
            return web.json_response({"data": [{"id": clip, "edit_url": "https://x/edit"}]},
                                     status=202)
        left = self.clips[body["id"]]
        self.clips[body["id"]] -= 1
        ready = [{"id": body["id"], "url": f"https://clips.twitch.tv/{body['id']}"}]
        return web.json_response({"data": ready if left <= 0 else []})

    def asked(self, how, what):
        return [body for h, w, body in self.calls if (h, w) == (how, what)]


@pytest.fixture
async def twitch(monkeypatch):
    fake = Twitch()
    app = web.Application()
    app.router.add_get("/validate", fake.validate)
    app.router.add_route("*", "/helix/{what}", fake.helix)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    base = f"http://127.0.0.1:{runner.addresses[0][1]}"
    monkeypatch.setenv("TWITCH_BROADCASTER_TOKEN", "oauth:tok")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(surface, "Helix", lambda token: Helix(
        token, api_url=f"{base}/helix", validate_url=f"{base}/validate"))
    monkeypatch.setattr(surface, "TEND_SECONDS", 0.02)
    monkeypatch.setattr(surface, "CLIP_DELAY", 0.02)
    monkeypatch.setattr(surface, "CLIP_CHECKS", (0.01, 0.01, 0.01))
    yield fake
    await runner.cleanup()


@pytest.fixture
def obs():
    with obs_server.running() as server:
        server.controller = OBSController("127.0.0.1", server.port, "", "avatar", timeout=0.5)
        server.controller.connect()
        end = time.monotonic() + 5
        while not server.controller.connected:
            assert time.monotonic() < end
            time.sleep(0.005)
        try:
            yield server
        finally:
            server.controller.disconnect()


@asynccontextmanager
async def director(obs=None, **config):
    chat = SimpleNamespace(audience=True)
    context = SimpleNamespace(
        obs=obs.controller if obs else None, event_manager=None,
        skill_registry={"twitch": chat, "youtube": chat},
        consciousness=SimpleNamespace(sleeping=False))
    skill = DirectorSkill(SimpleNamespace(skills={"director": {"enabled": True, **config}}),
                          PerceptionBus(), None, context)
    skill.initialize()
    skill.landed = []
    skill.bus.onlookers.append(skill.landed.append)
    await skill.start()
    try:
        yield skill
    finally:
        await skill.stop()


async def until(true, seconds=5.0):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it never happened"
        await asyncio.sleep(0.005)


def armed(skill):
    return {t.name for t in skill.tools()}


async def do(skill, name, **arguments):
    return await next(t for t in skill.tools() if t.name == name).handler(**arguments)


def heard(skill):
    """What the director has put in front of her."""
    return [p for p in skill.landed if p.surface == "director"]


def raid():
    return Perception(PerceptionKind.SYSTEM, "twitch", "a raid", meta={"event": "raid"},
                      author=Author("twitch", "1", "Pippo"))


def line(text="LOL"):
    return Perception(PerceptionKind.CHAT, "twitch", text, author=Author("twitch", "2", "a"))


# --- only what can be done now ------------------------------------------------------


async def test_with_nothing_connected_she_is_told_of_nothing(monkeypatch):
    monkeypatch.delenv("TWITCH_BROADCASTER_TOKEN", raising=False)
    async with director() as skill:
        await asyncio.sleep(0.05)
        assert not skill.tools() and skill.context_section is None and skill.live_state() is None


async def test_a_token_opens_only_what_it_was_made_for(twitch):
    twitch.scopes = [POLLS]
    async with director() as skill:
        await until(lambda: armed(skill))
        assert armed(skill) == {"start_poll"}


async def test_a_channel_that_is_not_an_affiliate_only_gets_clips(twitch):
    twitch.kind = ""
    async with director() as skill:
        await until(lambda: armed(skill))
        assert armed(skill) == {"make_clip"}


async def test_the_owner_can_take_each_of_them_away(twitch, obs):
    async with director(obs, polls=False, clips=False, switch_scenes=False) as skill:
        await until(lambda: armed(skill))
        assert armed(skill) == {"start_prediction"}


async def test_a_token_that_stops_working_takes_its_tools_with_it(twitch):
    async with director() as skill:
        await until(lambda: armed(skill) == TWITCH_TOOLS)
        await do(skill, "start_poll", question="Next?", choices=["a", "b"])
        twitch.token_ok = False
        await until(lambda: not armed(skill))


async def test_the_prompt_never_names_a_tool_she_does_not_have(twitch, obs):
    async with director(obs) as skill:
        assert skill.context_section is None
        await until(lambda: armed(skill) == TWITCH_TOOLS | {"switch_scene"})
        assert not unarmed(skill.context_section, armed(skill))
        await do(skill, "start_poll", question="Next?", choices=["a", "b"])
        await do(skill, "start_prediction", question="Will I live?", outcomes=["yes", "no"])
        assert armed(skill) == {"switch_scene", "make_clip", "end_poll", "settle_prediction",
                                "cancel_prediction"}
        assert not unarmed(skill.context_section, armed(skill))


# --- scenes ---------------------------------------------------------------------------


async def test_she_puts_another_scene_on_air(obs, monkeypatch):
    monkeypatch.delenv("TWITCH_BROADCASTER_TOKEN", raising=False)
    async with director(obs, clips=False) as skill:
        await until(lambda: armed(skill))
        assert skill.live_state().endswith("on air: Game (you can switch to: Just Chatting, BRB)")
        assert await do(skill, "switch_scene", scene="just chatting") == "Just Chatting is on air."
        assert obs.current == "Just Chatting"
        assert "on air: Just Chatting" in skill.live_state()


async def test_a_scene_the_owner_did_not_list_is_neither_named_nor_reachable(obs, monkeypatch):
    monkeypatch.delenv("TWITCH_BROADCASTER_TOKEN", raising=False)
    async with director(obs, clips=False, scenes=["Game", "brb"]) as skill:
        await until(lambda: armed(skill))
        assert "Just Chatting" not in skill.live_state() + str(skill.tools()[0].schema())
        assert (await do(skill, "switch_scene", scene="Just Chatting")).startswith("FAILED")
        assert obs.current == "Game"


async def test_a_scene_the_owner_switches_by_hand_is_noticed(obs, twitch):
    async with director(obs) as skill:
        await until(lambda: armed(skill))
        obs.current = "BRB"
        await until(lambda: "on air: BRB" in skill.live_state())


# --- polls ------------------------------------------------------------------------------


async def test_a_poll_runs_and_its_result_comes_back_to_her(twitch):
    async with director() as skill:
        await until(lambda: "start_poll" in armed(skill))
        said = await do(skill, "start_poll", question="Which boss?", choices=["Dragon", "Wither"],
                        seconds=5)
        assert "15s" in said
        assert twitch.asked("POST", "polls")[0]["duration"] == 15
        twitch.polls[-1]["choices"][1]["votes"] = 12
        await until(lambda: "Wither 12 votes, Dragon 0 votes" in (skill.live_state() or ""))
        twitch.polls[-1]["status"] = "COMPLETED"
        await until(lambda: skill.poll is None)
        [over] = heard(skill)
        assert "Wither 12 votes" in over.content and over.meta["addressed"]
        assert purpose_of(over) == "director"
        assert "start_poll" in armed(skill)


async def test_a_poll_she_ends_herself_is_not_reported_a_second_time(twitch):
    async with director() as skill:
        await until(lambda: "start_poll" in armed(skill))
        await do(skill, "start_poll", question="Which boss?", choices=["Dragon", "Wither"])
        assert "The poll is over" in await do(skill, "end_poll")
        await asyncio.sleep(0.1)
        assert not heard(skill)


@pytest.mark.parametrize("question, choices, why", [
    ("x" * 61, ["a", "b"], "60 characters"),
    ("Which?", ["a"], "from 2 to 5"),
    ("Which?", list("abcdef"), "from 2 to 5"),
    ("Which?", ["a", "b" * 26], "25 characters"),
    ("Which?", ["Yes", "yes "], "the same"),
])
async def test_what_twitch_would_refuse_never_leaves(twitch, question, choices, why):
    async with director() as skill:
        await until(lambda: "start_poll" in armed(skill))
        said = await do(skill, "start_poll", question=question, choices=choices)
        assert said.startswith("FAILED") and why in said
        assert not twitch.asked("POST", "polls")


async def test_a_poll_started_by_hand_or_before_a_restart_is_picked_up(twitch):
    twitch.polls = [{"id": "p", "title": "Old one", "status": "ACTIVE", "choices": []}]
    async with director() as skill:
        await until(lambda: "end_poll" in armed(skill))
        assert "Old one" in skill.live_state()


async def test_she_cannot_start_one_before_knowing_whether_one_is_running(twitch):
    twitch.answering.clear()
    async with director() as skill:
        await until(lambda: twitch.asked("GET", "polls"))
        assert armed(skill) == {"make_clip"}
        twitch.answering.set()
        await until(lambda: armed(skill) == TWITCH_TOOLS)


async def test_twitch_saying_no_reaches_her_with_its_reason(twitch):
    async with director() as skill:
        await until(lambda: "start_poll" in armed(skill))
        twitch.polls = [{"id": "p", "title": "By hand", "status": "ACTIVE", "choices": []}]
        said = await do(skill, "start_poll", question="Which?", choices=["a", "b"])
        assert said == "FAILED: there is one running already"
        assert skill.poll is None


# --- predictions --------------------------------------------------------------------------


async def test_a_prediction_is_paid_to_the_outcome_she_names(twitch):
    async with director() as skill:
        await until(lambda: "start_prediction" in armed(skill))
        await do(skill, "start_prediction", question="Will I live?", outcomes=["Yes", "No"])
        assert "still open to bets" in skill.live_state()
        twitch.predictions[-1]["status"] = "LOCKED"
        await until(lambda: "waiting for you to say how it went" in skill.live_state())
        assert "Settled" in await do(skill, "settle_prediction", outcome="no")
        [sent] = twitch.asked("PATCH", "predictions")
        assert (sent["status"], sent["winning_outcome_id"]) == ("RESOLVED", "o1")
        assert "start_prediction" in armed(skill)


async def test_an_outcome_that_was_never_offered_pays_nobody(twitch):
    async with director() as skill:
        await until(lambda: "start_prediction" in armed(skill))
        await do(skill, "start_prediction", question="Will I live?", outcomes=["Yes", "No"])
        said = await do(skill, "settle_prediction", outcome="Maybe")
        assert said.startswith("FAILED") and "Yes, No" in said
        assert not twitch.asked("PATCH", "predictions") and skill.prediction


async def test_calling_it_off_gives_the_points_back(twitch):
    async with director() as skill:
        await until(lambda: "start_prediction" in armed(skill))
        await do(skill, "start_prediction", question="Will I live?", outcomes=["Yes", "No"])
        await do(skill, "cancel_prediction")
        assert twitch.asked("PATCH", "predictions")[0]["status"] == "CANCELED"
        assert skill.prediction is None


# --- clips ----------------------------------------------------------------------------------


async def test_a_clip_is_reported_when_twitch_has_finished_it(twitch):
    twitch.clip_after = 1
    async with director() as skill:
        await until(lambda: "make_clip" in armed(skill))
        assert "On its way" in await do(skill, "make_clip", title="She fell")
        await until(lambda: skill._last_clip)
        [ready] = heard(skill)
        assert "https://clips.twitch.tv/C0" in ready.content
        assert twitch.asked("POST", "clips")[0]["title"] == "She fell"
        assert "https://clips.twitch.tv/C0" in skill.live_state()


async def test_a_clip_twitch_gives_up_on_is_said_to_have_failed(twitch):
    twitch.clip_after = 99
    async with director() as skill:
        await until(lambda: "make_clip" in armed(skill))
        await do(skill, "make_clip", title="She fell")
        await until(lambda: heard(skill))
        assert heard(skill)[0].content.startswith("FAILED")


async def test_a_clip_off_air_says_so_in_words(twitch):
    twitch.live = False
    async with director() as skill:
        await until(lambda: "make_clip" in armed(skill))
        await do(skill, "make_clip")
        await until(lambda: heard(skill))
        assert "not live on Twitch" in heard(skill)[0].content


async def test_without_twitch_obs_keeps_the_moment(obs, monkeypatch):
    monkeypatch.delenv("TWITCH_BROADCASTER_TOKEN", raising=False)
    async with director(obs, switch_scenes=False) as skill:
        await until(lambda: armed(skill) == {"make_clip"})
        await do(skill, "make_clip", title="She fell")
        await until(lambda: skill._last_clip)
        assert "SaveReplayBuffer" in obs.kinds()


@pytest.mark.parametrize("replay", [False, None])
async def test_an_obs_that_keeps_no_replay_offers_no_clips(obs, monkeypatch, replay):
    monkeypatch.delenv("TWITCH_BROADCASTER_TOKEN", raising=False)
    obs.replay_buffer = replay
    async with director(obs) as skill:
        await until(lambda: armed(skill))
        assert armed(skill) == {"switch_scene"}


# --- the moments she does not have to ask for ------------------------------------------------


async def test_a_raid_is_clipped_without_a_turn(twitch):
    async with director() as skill:
        await until(lambda: "make_clip" in armed(skill))
        skill.bus.put(raid())
        await until(lambda: skill._last_clip)
        assert twitch.asked("POST", "clips")[0]["title"] == "Pippo raids"
        assert not heard(skill)


async def test_two_moments_in_a_row_are_one_clip(twitch):
    async with director() as skill:
        await until(lambda: "make_clip" in armed(skill))
        skill.bus.put(raid())
        skill.bus.put(raid())
        await until(lambda: skill._last_clip)
        await asyncio.sleep(0.05)
        assert len(twitch.asked("POST", "clips")) == 1


async def test_she_does_not_clip_what_is_being_clipped_already(twitch):
    async with director() as skill:
        await until(lambda: "make_clip" in armed(skill))
        skill.bus.put(raid())
        assert "already" in await do(skill, "make_clip")


@pytest.mark.parametrize("off", ["auto_clips", "clips"])
async def test_the_owner_can_turn_those_off(twitch, off):
    async with director(**{off: False}) as skill:
        await until(lambda: "start_poll" in armed(skill))
        skill.bus.put(raid())
        await asyncio.sleep(0.1)
        assert not twitch.clips


async def test_asleep_she_keeps_nothing(twitch):
    async with director() as skill:
        await until(lambda: "make_clip" in armed(skill))
        skill.context.consciousness.sleeping = True
        skill.bus.put(raid())
        await asyncio.sleep(0.1)
        assert not twitch.clips


def test_what_makes_a_moment():
    gift = Author("donation", "1", "Pia", extra={"amount": 50.0})
    small = Author("donation", "1", "Pia", extra={"amount": 5.0})
    assert moment(raid()) == "Pippo raids"
    assert moment(Perception(PerceptionKind.CHAT, "donation", "x", author=gift)) == "Pia's gift"
    assert moment(Perception(PerceptionKind.CHAT, "donation", "x", author=small)) is None
    assert moment(Perception(PerceptionKind.GAME, "minecraft", "x",
                             meta={"event": "death", "cause": "lava"})) == "Death by lava"
    assert moment(line()) is None


def test_a_big_gift_is_the_one_the_owner_calls_big():
    config = BrainConfig()
    skill = DirectorSkill(config, PerceptionBus(), None, SimpleNamespace())
    gift = Perception(PerceptionKind.CHAT, "donation", "x",
                      author=Author("donation", "1", "Pia", extra={"amount": 30.0}))
    assert moment(gift, skill._big_gift) == "Pia's gift"
    config.skills["donations"]["big_from"] = 50
    assert moment(gift, skill._big_gift) is None


def test_chat_goes_off_only_against_what_is_usual_for_it():
    def burst(usual_every, burst_every, warm=120.0):
        crowd, now = Crowd(), 0.0
        while now < warm:
            assert not crowd.heard(now)
            now += usual_every
        return any(crowd.heard(now + i * burst_every) for i in range(30))

    assert burst(5.0, 0.2)              # a slow chat that wakes up
    assert not burst(0.25, 0.25)        # a fast chat, being itself
    assert not burst(5.0, 2.0)          # a few more people talking
    assert not burst(5.0, 0.2, warm=20) # the stream has just begun


# --- around it ----------------------------------------------------------------------------------


async def test_an_onlooker_that_breaks_does_not_stop_the_bus():
    bus = PerceptionBus()
    bus.onlookers.append(lambda p: 1 / 0)
    bus.put(line("still here"))
    assert [p.content for p in await bus.drain()] == ["still here"]


async def test_stopping_leaves_nothing_behind(twitch):
    async with director() as skill:
        await until(lambda: "make_clip" in armed(skill))
        skill.bus.put(raid())
    assert skill._notice not in skill.bus.onlookers
    assert not skill._jobs and not skill.tools()


async def test_an_app_token_is_refused_in_words(twitch):
    async def no_user(request):
        return web.json_response({"client_id": "app", "scopes": []})
    app = web.Application()
    app.router.add_get("/validate", no_user)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    helix = Helix("tok", validate_url=f"http://127.0.0.1:{runner.addresses[0][1]}/validate")
    try:
        with pytest.raises(HelixError, match="has to belong to the broadcaster"):
            await helix.sign_in()
    finally:
        await helix.close()
        await runner.cleanup()


def test_the_defaults_match_the_dashboard():
    defaults = BrainConfig().skills["director"]
    assert {s.key: s.default for s in DIRECTOR.settings
            if s.key not in ("broadcaster_token", "instructions")} == defaults


def test_a_director_with_nothing_to_direct_is_pointed_out(monkeypatch):
    monkeypatch.delenv("TWITCH_BROADCASTER_TOKEN", raising=False)
    config = BrainConfig()
    config.skills["director"]["enabled"] = True
    config.obs_enabled = False
    assert "director" in [w["key"] for w in presets.warnings(config)]
    monkeypatch.setenv("TWITCH_BROADCASTER_TOKEN", "tok")
    assert "director" not in [w["key"] for w in presets.warnings(config)]
