"""Somebody who never wants her to talk out loud never hears her, and is still answered.

The voice is a skill with two doors, this machine and a Discord call. Closing
one has to hold in the sink itself, whatever asked her to speak; and every place
she is written to has to keep an answer that fits it.
"""

import asyncio
import contextlib
import types

import pytest

from src.core.agent.tools import Tool
from src.core.agent.types import AssistantMessage, ToolCall
from src.core.attention.gate import Attention
from src.core.config import BrainConfig
from src.core.consciousness import Consciousness
from src.core.expression import outlets
from src.core.expression.voice import Expression
from src.core.memory.store import MemoryStore
from src.core.perception.bus import PerceptionBus
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.base import Skill, SkillRegistry
from src.core.skills.chat import ChatSurface
from src.core.skills.speak.surface import SpeakSkill
from tests.fakes import FakeExpression, FakeHistory, FakeLLMClient, RecordingEvents

OFF = {"enabled": False}
CALLS_ONLY = {"enabled": True, "aloud": False, "calls": True}
EVERYWHERE = {"enabled": True, "aloud": True, "calls": True}


def config(speak=None) -> BrainConfig:
    c = BrainConfig()
    c.skills["speak"] = dict(speak if speak is not None else EVERYWHERE)
    c.consciousness = {**c.consciousness, "enabled": True, "idle_after": 3600.0,
                       "window": 0.0, "burst_steps": 3, "stream_speech": False,
                       "turn_log": False, "window_persist_after_turn": False}
    c.attention = {"enabled": True, "trigger_words": ["bea"]}
    return c


# --- the switches --------------------------------------------------------------


def test_an_install_from_before_the_switch_keeps_its_voice():
    c = types.SimpleNamespace(skills={})
    assert outlets.aloud(c) and outlets.in_calls(c)


@pytest.mark.parametrize("speak,aloud,calls", [
    (EVERYWHERE, True, True), (CALLS_ONLY, False, True), (OFF, False, False),
    ({"enabled": False, "aloud": True, "calls": True}, False, False),
])
def test_the_switch_closes_both_doors(speak, aloud, calls):
    c = config(speak)
    assert (outlets.aloud(c), outlets.in_calls(c)) == (aloud, calls)


# --- the sink: nothing gets out, whoever asks ------------------------------------


class Speech:
    """A voice engine that counts how often it was asked for sound."""

    def __init__(self):
        self.asked = 0

    async def generate_audio(self, *a, **k):
        self.asked += 1
        raise AssertionError("she was asked to make a sound")

    stream_audio = generate_audio

    def bind_loop(self, loop):
        self.asked += 1

    def warm_up(self):
        self.asked += 1


def sink(speak) -> Expression:
    avatar = types.SimpleNamespace(show=lambda *a, **k: None)
    e = Expression(config(speak), Speech(), avatar, types.SimpleNamespace(), RecordingEvents())
    e.player._sd = None
    return e


async def test_with_no_voice_not_a_sound_leaves_whatever_asks_for_it():
    e = sink(OFF)
    e.call = types.SimpleNamespace(live=True)

    for route in ("local", "call"):
        assert e.open_line("neutral", route=route) is None
        await e.speak("neutral", "ciao", route=route)
    e.warm_up()

    assert e.tts.asked == 0
    assert (e.voice_route, e.output_name) == (None, "none")


async def test_a_call_that_drops_does_not_come_out_of_the_speakers():
    """Only calls were allowed: losing one is no reason to talk in the room."""
    e = sink(CALLS_ONLY)
    e.call = types.SimpleNamespace(live=True)
    assert e.voice_route == "call"

    e.call.live = False
    assert e.voice_route is None
    assert e.open_line("neutral", route="local") is None


async def test_closing_the_door_mid_sentence_cuts_the_sentence():
    e = sink(EVERYWHERE)
    cut = []

    async def interrupt(*a, **k):
        cut.append(True)

    e.interrupt = interrupt
    e._line = types.SimpleNamespace(route="local")
    await e.silence_unwanted()
    assert cut == []

    e.config.skills["speak"] = dict(CALLS_ONLY)
    await e.silence_unwanted()
    assert cut == [True]


# --- the mind: the answer that fits the place --------------------------------------


class Game(Skill):
    """A body in a game, which types in its chat."""

    name = "game:mc"
    skill_name = "minecraft"
    said: list

    def tools(self):
        async def mc_chat(message: str) -> str:
            self.said.append(message)
            return "SUCCESS"

        return [Tool(name="mc_chat", description="types", handler=mc_chat, reaches=True,
                     parameters={"type": "object", "properties": {"message": {"type": "string"}}},
                     says="message", room="minecraft:chat")]


def call(name, **arguments) -> AssistantMessage:
    return AssistantMessage(tool_calls=[ToolCall(id="c", name=name, arguments=arguments)])


class World:
    def __init__(self, speak, *script, in_call=False):
        self.config = config(speak)
        self.expression = FakeExpression()
        self.expression.has_voice = outlets.aloud(self.config) or (
            in_call and outlets.in_calls(self.config))
        if in_call:
            self.expression.call = types.SimpleNamespace(live=True)
        self.game = Game(self.config, bus=None, expression=self.expression)
        self.game.active, self.game.said = True, []
        voice = SpeakSkill(self.config, bus=None, expression=self.expression)
        voice.active = outlets.enabled(self.config)
        registry = SkillRegistry()
        registry.register(voice)
        registry.register(self.game)
        page = ChatSurface(self.config, bus=None, expression=self.expression)
        page.active = True
        registry.register(page)
        self.llm = FakeLLMClient(script=list(script))
        self.bus = PerceptionBus(window=0.0)
        self.history = FakeHistory()
        self.mind = Consciousness(
            config=self.config, llm=self.llm, bus=self.bus, expression=self.expression,
            surfaces=registry, history_manager=self.history,
            event_manager=RecordingEvents(), soul_getter=lambda: "soul",
            operating_getter=lambda: "rules", memory=MemoryStore(":memory:"),
            profiler=None, attention=Attention(self.config))

    async def hears(self, perception):
        self.mind.alive = True
        task = asyncio.create_task(self.mind.run())
        self.bus.put(perception)
        await asyncio.sleep(0.2)
        self.mind.alive = False
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    @property
    def on_the_page(self):
        return [r["content"] for r in self.mind.memory.conversations.dashboard_history()
                if r["role"] == "assistant"]

    @property
    def spoken(self):
        return [line[1] for line in self.expression.spoken]


def typed_on_the_dashboard():
    return Perception(kind=PerceptionKind.CHAT, surface="chat:ui", content="ciao bea",
                      salience=0.95, author=Author(platform="ui", native_id="owner",
                                                   display_name="marco", is_owner=True),
                      meta={"mentions_self": True})


def typed_in_the_game():
    return Perception(kind=PerceptionKind.CHAT, surface="game:mc", content="[steve] bea vieni qui",
                      salience=0.95, author=Author(platform="minecraft", native_id="u1",
                                                   display_name="steve"),
                      meta={"mentions_self": True, "room": "minecraft:chat"})


def silence():
    return Perception(kind=PerceptionKind.IDLE, surface="idle", content="nothing has happened",
                      salience=0.3)


async def test_without_a_voice_the_dashboard_is_answered_in_writing():
    w = World(OFF, call("send_message", platform="dashboard", channel="owner", text="eccomi"))
    await w.hears(typed_on_the_dashboard())

    assert "speak" not in w.llm.tools_seen[0]
    assert "send_message" in w.llm.tools_seen[0]
    assert w.on_the_page == ["eccomi"]
    assert "The turn is still yours" in str(w.llm.calls[-1]), "writing is no more the end than talking"
    assert w.spoken == []


async def test_with_a_voice_the_dashboard_is_answered_out_loud_as_ever():
    w = World(EVERYWHERE, call("speak", mood="neutral", message="eccomi"))
    await w.hears(typed_on_the_dashboard())

    assert w.spoken == ["eccomi"] and w.on_the_page == ["eccomi"]


async def test_a_dashboard_set_to_writing_is_written_to_even_with_a_voice():
    w = World({**EVERYWHERE, "dashboard": "written"}, call("send_message", platform="dashboard", channel="owner", text="eccomi"))
    await w.hears(typed_on_the_dashboard())

    assert "send_message" in w.llm.tools_seen[0]
    assert w.on_the_page == ["eccomi"]
    assert w.spoken == []


async def test_without_a_voice_typing_in_the_game_is_the_whole_answer():
    w = World(OFF, call("mc_chat", message="arrivo"))
    await w.hears(typed_in_the_game())

    assert w.game.said == ["arrivo"]
    assert len(w.llm.calls) == 2, "she ends the turn herself: nobody asks her to speak as well"
    assert w.spoken == []


async def test_whoever_is_kept_waiting_is_named_with_a_way_she_really_has():
    """The reminder must not send her to a voice that was switched off."""
    quiet = AssistantMessage(content="")
    w = World(OFF, quiet, call("mc_chat", message="arrivo"))
    await w.hears(typed_in_the_game())
    assert "steve (in the game: mc_chat)" in str(w.llm.calls[1])
    assert "voice/stage: speak" not in str(w.llm.calls[1])
    assert w.game.said == ["arrivo"]

    w = World(OFF, quiet, call("send_message", platform="dashboard", channel="owner", text="eccomi"))
    await w.hears(typed_on_the_dashboard())
    assert "marco (send_message to dashboard:owner)" in str(w.llm.calls[1])


def test_writing_in_a_channel_leaves_whoever_is_in_the_call_still_waiting():
    w = World(EVERYWHERE)
    w.mind._waiting = {"stage": ("marco", 0), "discord:42": ("anna", 0)}
    tool = Tool(name="discord_send_message", description="", parameters={},
                handler=lambda: "", reaches=True)

    w.mind._answered_by_skill(tool, {"channel_id": "42", "text": "ciao"})
    assert set(w.mind._waiting) == {"stage"}


async def test_a_line_meant_to_be_spoken_without_a_voice_is_never_heard():
    """A model that calls `speak` from memory gets told no, and the room hears nothing."""
    w = World(OFF, call("speak", mood="neutral", message="ciao chat"),
              call("mc_chat", message="ciao"))
    await w.hears(typed_in_the_game())

    assert w.spoken == [] and w.expression.lines == []
    assert w.game.said == ["ciao"]


async def test_without_a_voice_a_silence_costs_nothing():
    w = World(OFF)
    await w.hears(silence())
    assert w.llm.calls == []

    heard = World(EVERYWHERE, call("stay_silent"))
    await heard.hears(silence())
    assert len(heard.llm.calls) == 1, "the same silence is worth a thought when she can be heard"


async def test_the_prompt_says_there_is_no_voice_and_how_to_answer_instead():
    w = World(OFF, call("stay_silent"))
    await w.hears(typed_in_the_game())
    prompt = w.llm.last_system_prompt

    assert "YOU HAVE NO VOICE RIGHT NOW" in prompt
    assert "`mc_chat`" in prompt and "`send_message(" in prompt
    assert "## YOUR VOICE" not in prompt and "`speak`" not in prompt


async def test_the_prompt_with_a_voice_explains_how_to_speak():
    w = World(EVERYWHERE, call("stay_silent"))
    await w.hears(typed_in_the_game())
    prompt = w.llm.last_system_prompt

    assert "## YOUR VOICE" in prompt and "`speak`" in prompt
    assert "YOU HAVE NO VOICE" not in prompt and "WHERE YOU ARE HEARD" not in prompt


async def test_in_a_call_and_nowhere_else_she_is_told_who_hears_her():
    w = World(CALLS_ONLY, call("stay_silent"), in_call=True)
    await w.hears(typed_in_the_game())

    assert "speak" in w.llm.tools_seen[0]
    assert "only reaches the Discord call" in w.llm.last_system_prompt


async def test_what_she_is_for_is_read_every_turn():
    w = World(OFF, call("stay_silent"))
    w.config.persona = {"role": "You keep marco company while they work."}
    await w.hears(typed_in_the_game())

    assert "You keep marco company" in w.llm.last_system_prompt


# --- discord calls -----------------------------------------------------------------


class Bot:
    def __init__(self):
        self.left = 0

    async def leave_voice(self):
        self.left += 1
        return {"ok": True}


def discord(speak):
    from src.core.skills.voice.surface import VoiceSurface

    c = config(speak)
    c.skills["discord"] = {"enabled": True}
    s = VoiceSurface(c, bus=None, expression=None)
    s.initialize()
    s.transport, s.active = Bot(), True
    return s


@pytest.mark.parametrize("speak,joins", [(EVERYWHERE, True), (CALLS_ONLY, True), (OFF, False)])
def test_she_is_only_offered_a_call_she_may_talk_in(speak, joins):
    names = {t.name for t in discord(speak).tools()}
    assert ("discord_join_voice" in names) is joins
    assert "discord_send_message" in names


async def test_closing_calls_walks_her_out_of_the_one_she_is_in():
    s = discord(EVERYWHERE)
    s.voice_channel = "vc1"
    await s.apply_calls()
    assert s.transport.left == 0

    s.config.skills["speak"] = dict(OFF)
    await s.apply_calls()
    assert s.transport.left == 1
