"""She sees the owner's screen, and says something when it is worth it.

Three things matter more than the pictures: she speaks up because something
changed and not because time passed, she never talks over anybody, and what is
on the screen is only ever shown for people who are in the room with it.
"""

import asyncio
import time
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from src.core import presets
from src.core.config import BrainConfig
from src.core.mind.routing import purpose_of
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.settings_schema import SCREEN
from src.core.skills.screen import surface
from src.core.skills.screen.surface import ScreenSkill
from src.core.vision import Eyes, Look, NoPicture, source_for
from src.core.vision.sources import Desktop, FirstThatWorks, ObsScreen, Source
from src.interfaces.base_interfaces import OBSUnavailable
from src.modules.obs.obs_websocket import OBSController
from tests import obs_server
from tests.fakes import FakeExpression, speaks
from tests.test_acting_in_the_background import DONE, chat, mind, turn


def page(color="white", *boxes) -> Image.Image:
    image = Image.new("RGB", (1280, 720), color)
    for box in boxes:
        ImageDraw.Draw(image).rectangle(box, fill="black")
    return image


class Shows(Source):
    """A source that shows what it is told, or fails the way it is told."""

    def __init__(self, *frames, on_stream=False):
        self.frames, self.on_stream, self.looks = list(frames), on_stream, 0

    async def grab(self):
        self.looks += 1
        frame = self.frames[0] if len(self.frames) == 1 else self.frames.pop(0)
        if isinstance(frame, Exception):
            raise frame
        return frame


# --- a look ---------------------------------------------------------------------


async def test_a_look_is_handed_over_with_its_age():
    eyes = Eyes(Shows(page()), clock=lambda: 100.0)
    await eyes.look()
    eyes._clock = lambda: 104.0
    seen = eyes.picture("what you saw {age}s ago", max_age=15)
    assert seen.caption == "what you saw 4s ago"
    assert seen.url.startswith("data:image/jpeg;base64,/9j/")


async def test_a_look_of_a_moment_long_gone_is_not():
    eyes = Eyes(Shows(page()), clock=lambda: 100.0)
    await eyes.look()
    eyes._clock = lambda: 116.0
    assert eyes.picture("", max_age=15) is None


async def test_when_there_is_nothing_to_see_the_old_look_goes_too():
    eyes = Eyes(Shows(page(), NoPicture("locked")))
    await eyes.look()
    assert await eyes.look() is None
    assert eyes.picture("", max_age=99) is None


def test_a_clock_ticking_is_not_a_new_screen_and_a_window_opening_is():
    before = Look.of(page(), 0)
    assert Look.of(page(), 1).differs_from(before) == 0
    assert Look.of(page("white", (1230, 700, 1270, 715)), 1).differs_from(before) < surface.CHANGED
    assert Look.of(page("white", (300, 200, 800, 500)), 1).differs_from(before) > surface.CHANGED


# --- where it is taken ------------------------------------------------------------


@pytest.fixture
def obs():
    with obs_server.running() as server:
        controller = OBSController("127.0.0.1", server.port, "", "avatar", timeout=0.5)
        controller.connect()
        end = time.monotonic() + 5
        while not controller.connected:
            assert time.monotonic() < end
            time.sleep(0.005)
        server.controller = controller
        try:
            yield server
        finally:
            controller.disconnect()


async def test_obs_shows_the_scene_that_is_on_air(obs):
    obs.current = "BRB"
    image = await ObsScreen(obs.controller).grab()
    assert image.size == (1280, 720)
    kind, asked = obs.asked[-1]
    assert (kind, asked["sourceName"]) == ("GetSourceScreenshot", "BRB")


async def test_a_source_obs_does_not_have_is_no_picture(obs):
    with pytest.raises(NoPicture, match="refused"):
        await ObsScreen(obs.controller, "Nope").grab()
    # and the connection is still good
    assert (await ObsScreen(obs.controller, "Game").grab()).size


async def test_an_obs_that_hangs_holds_nothing_up(obs):
    obs.silent.set()
    with pytest.raises(OBSUnavailable):
        await obs.controller.ask(lambda c: c.send("GetSceneList", raw=True))
    obs.silent.clear()
    async with asyncio.timeout(5):
        while True:
            try:
                await obs.controller.ask(lambda c: c.send("GetSceneList", raw=True))
                break
            except OBSUnavailable:
                await asyncio.sleep(0.05)


async def test_an_obs_that_is_closed_says_so_at_once():
    controller = OBSController("127.0.0.1", 1, "", "avatar")
    with pytest.raises(NoPicture, match="not connected"):
        await ObsScreen(controller).grab()


async def test_auto_falls_back_to_obs_where_the_screen_cannot_be_read():
    source = FirstThatWorks([Shows(NoPicture("no display")), Shows(page(), on_stream=True)])
    assert await source.grab()
    assert source.on_stream


async def test_auto_says_why_neither_worked():
    source = FirstThatWorks([Shows(NoPicture("no display")), Shows(NoPicture("no OBS"))])
    with pytest.raises(NoPicture, match="no display; no OBS"):
        await source.grab()


def test_only_the_scene_on_air_is_what_the_stream_shows():
    assert source_for("obs").on_stream
    assert not source_for("obs", obs_source="My desktop").on_stream
    assert not source_for("screen").on_stream


class Monitors:
    """Stands in for `mss.MSS`: one monitor, one colour."""

    color = (0, 0, 0)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    monitors = [{"left": 0, "width": 1920}, {"left": 0, "width": 1920}]

    def grab(self, monitor):
        r, g, b = self.color
        return SimpleNamespace(size=(1920, 1080), bgra=bytes((b, g, r, 255)) * (1920 * 1080))


async def test_the_desktop_is_taken_and_made_smaller(monkeypatch):
    monkeypatch.setattr(Monitors, "color", (200, 10, 20))
    monkeypatch.setattr("mss.MSS", Monitors)
    image = await Desktop(1).grab()
    assert image.size == (1280, 720)
    assert image.getpixel((5, 5)) == (200, 10, 20)


async def test_a_black_desktop_is_wayland_and_not_a_screen(monkeypatch):
    monkeypatch.setattr("mss.MSS", Monitors)
    with pytest.raises(NoPicture, match="Wayland"):
        await Desktop(1).grab()


async def test_a_monitor_that_is_not_there_is_named(monkeypatch):
    monkeypatch.setattr("mss.MSS", Monitors)
    with pytest.raises(NoPicture, match="no monitor 3"):
        await Desktop(3).grab()


# --- the skill ----------------------------------------------------------------------


class Attention:
    since = None

    def seconds_since_spoke(self, key):
        return self.since

    def addressed(self, p):
        return bool((p.meta or {}).get("mentions_self"))


class Bus:
    def __init__(self):
        self.items = []

    def put(self, p):
        self.items.append(p)


def watching(*frames, on_stream=False, **settings) -> ScreenSkill:
    config = SimpleNamespace(
        skills={"screen": {"enabled": True, "comment_seconds": 60, **settings}},
        persona={"owner": "Ema"}, attention={})
    registry = {"chat:twitch": SimpleNamespace(audience=True), "chat:telegram": SimpleNamespace()}
    context = SimpleNamespace(consciousness=SimpleNamespace(attention=Attention(), sleeping=False),
                              skill_registry=registry, obs=None)
    s = ScreenSkill(config, Bus(), FakeExpression(), context)
    s.initialize()
    s._open_eyes().source = Shows(*(frames or [page()]), on_stream=on_stream)
    s.active = True
    return s


async def watch_for(s, looks):
    """Runs the loop until it has looked this many times."""
    task = asyncio.create_task(s._watch())
    async with asyncio.timeout(5):
        while s.eyes.source.looks < looks:
            await asyncio.sleep(0)
    await asyncio.sleep(0)
    s.active = False
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


@pytest.fixture
def no_waiting(monkeypatch):
    monkeypatch.setattr(ScreenSkill, "_look_every", 0.0)
    monkeypatch.setattr(surface, "BLIND_SECONDS", 0.0)


async def test_a_screen_that_stands_still_is_remarked_on_once(no_waiting, monkeypatch):
    s = watching(page(), comment_seconds=0.000001)
    await watch_for(s, 20)
    assert len(s.bus.items) == 1


async def test_a_screen_that_changes_is_remarked_on_again(no_waiting):
    s = watching(page("white"), page("white"), page("red"), page("red"), comment_seconds=0.000001)
    await watch_for(s, 6)
    assert len(s.bus.items) == 2
    p = s.bus.items[0]
    assert "Ema's screen" in p.content
    # an instruction for one turn: it never joins what she remembers
    assert p.is_poke and not p.is_memorable
    assert purpose_of(p) == "screen"


async def test_she_waits_her_time_between_two_remarks(no_waiting):
    s = watching(page("white"), page("red"), page("blue"), page("green"))
    await watch_for(s, 10)
    assert len(s.bus.items) == 1


async def test_sitting_down_is_not_the_moment_to_comment(monkeypatch):
    s = watching(page())
    monkeypatch.setattr(surface, "source_for", lambda *a, **k: Shows(page()))
    s._made_of = ()
    await s.start()
    await asyncio.sleep(0.05)
    await s.stop()
    assert s.bus.items == []


@pytest.mark.parametrize("why", ["no voice", "speaking", "just spoke", "turned off"])
async def test_she_does_not_talk_over_anybody(no_waiting, why):
    s = watching(page(), comment_seconds=0 if why == "turned off" else 0.000001)
    s.expression.has_voice = why != "no voice"
    s.expression.is_speaking = why == "speaking"
    s.context.consciousness.attention.since = 3.0 if why == "just spoke" else None
    await watch_for(s, 5)
    assert s.bus.items == []
    # she still sees it, for when somebody talks to her
    assert s.picture([chat_from("chat:ui")]) is None  # the skill stopped with the loop
    s.active = True
    s.eyes._clock = lambda: s.eyes.last.at
    assert s.picture([chat_from("chat:ui")])


async def test_asleep_she_does_not_look(monkeypatch):
    s = watching(page(), comment_seconds=0.000001)
    s.context.consciousness.sleeping = True
    task = asyncio.create_task(s._watch())
    await asyncio.sleep(0.05)
    task.cancel()
    assert s.eyes.source.looks == 0 and s.eyes.last is None


async def test_a_look_that_blows_up_does_not_end_the_watching(no_waiting):
    s = watching(RuntimeError("boom"), page(), comment_seconds=0.000001)
    await watch_for(s, 4)
    assert len(s.bus.items) == 1


async def test_a_changed_setting_is_looked_at_next():
    s = watching()
    assert isinstance(s._open_eyes().source, Shows)
    s.skill_config["source"] = "obs"
    assert isinstance(s._open_eyes().source, ObsScreen)


# --- who it is shown for ------------------------------------------------------------


def chat_from(where, **meta) -> Perception:
    stage = {"chat:ui": {}, "chat:mc": {"conversation_key": "stage", "room": "game"}}
    return Perception(PerceptionKind.CHAT, where, "hi bea",
                      meta={**stage.get(where, {"conversation_key": f"{where[5:]}:1"}), **meta},
                      author=Author("x", "1", "marco"))


@pytest.mark.parametrize("p, shown", [
    (chat_from("chat:ui"), True),
    (Perception(PerceptionKind.VOICE, "voice:discord", "look at that"), True),
    (Perception(PerceptionKind.IDLE, "idle", ""), True),
    (Perception(PerceptionKind.SYSTEM, "screen", "changed", meta={"poke": True}), True),
    (chat_from("chat:telegram", mentions_self=True), False),
    (chat_from("chat:twitch", mentions_self=True), False),
    (chat_from("chat:mc"), False),
    (Perception(PerceptionKind.GAME, "game:mc", "you see a tree"), False),
])
async def test_the_screen_is_only_shown_for_people_in_the_room(p, shown):
    s = watching()
    await s.eyes.look()
    assert (s.picture([p]) is not None) is shown


async def test_a_stream_chat_asks_about_what_the_stream_shows_it():
    s = watching(on_stream=True)
    await s.eyes.look()
    assert s.picture([chat_from("chat:twitch", mentions_self=True)])
    assert s.picture([chat_from("chat:twitch")]) is None
    assert s.picture([chat_from("chat:telegram", mentions_self=True)]) is None


async def test_a_model_without_eyes_ends_it_until_it_is_switched_on_again(monkeypatch):
    s = watching()
    await s.eyes.look()
    s.went_blind()
    assert s.context_section is None
    assert s.picture([chat_from("chat:ui")]) is None
    await s.start()
    await s.stop()
    assert not s.eyes.blind


# --- through her mind ------------------------------------------------------------------


async def test_a_remark_is_a_turn_with_the_picture_in_it():
    m, _ = mind(speaks("you are going to fall"), DONE)
    s = watching()
    m.surfaces.register(s)
    await s.eyes.look()
    await turn(m, s._remark())
    assert [line[1] for line in m.expression.spoken] == ["you are going to fall"]
    frame = m.llm.calls[0][-1]["content"]
    assert any(part.get("type") == "image_url" for part in frame)
    # paid for once: the next turn does not carry it
    assert "image_url" not in str(m.sliding_window.replay(armed={"speak"}))


async def test_the_picture_goes_with_a_question_from_the_game_only_if_it_is_hers():
    m, _ = mind(speaks("hi"), DONE)
    s = watching()
    m.surfaces.register(s)
    await s.eyes.look()
    p = chat()
    p.meta["room"] = "game"
    await turn(m, p)
    assert "image_url" not in str(m.llm.calls[0])


# --- the switches -------------------------------------------------------------------------


def test_it_is_off_until_the_owner_says_so():
    defaults = {x.key: x.default for x in SCREEN.settings}
    assert defaults["enabled"] is False
    assert BrainConfig().skills["screen"]["enabled"] is False
    assert {k: defaults[k] for k in ("source", "monitor", "look_seconds", "comment_seconds")} == {
        "source": "auto", "monitor": 1, "look_seconds": 5, "comment_seconds": 60}


def test_comments_nobody_can_hear_are_pointed_out():
    c = BrainConfig()
    c.skills["screen"]["enabled"] = True
    c.skills["speak"].update(enabled=True, aloud=True)
    assert "screen" not in {w["key"] for w in presets.warnings(c)}
    c.skills["speak"]["enabled"] = False
    assert "screen" in {w["key"] for w in presets.warnings(c)}
    c.skills["screen"]["comment_seconds"] = 0
    assert "screen" not in {w["key"] for w in presets.warnings(c)}
