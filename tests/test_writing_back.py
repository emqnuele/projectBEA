"""Writing back happens at a human pace, and not on the mind's clock.

Every line goes out with a typing pause in front of it — up to four seconds
each, on purpose. Waiting for that inside the tool call held the whole loop for
as long as the answer was long, and everything arriving meanwhile piled up
behind it and came back as a second reply.
"""

import asyncio

from src.core.agent.types import AssistantMessage, ToolCall
from src.core.attention.gate import Attention
from src.core.consciousness import Consciousness
from src.core.events import EventCategory
from src.core.expression.humanizer import TextHumanizer
from src.core.memory.store import MemoryStore
from src.core.mind.tools import MindTools
from src.core.perception.bus import PerceptionBus
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.base import SkillRegistry
from src.core.skills.platform import PlatformSkill
from src.core.skills.telegram.surface import TelegramSkill
from src.core.skills.voice.surface import VoiceSurface
from tests.fakes import FakeExpression, FakeHistory, FakeLLMClient, RecordingEvents


class Config:
    consciousness = {"enabled": True, "idle_after": 3600.0, "burst_steps": 3,
                     "correlation_timeout": 5.0, "turn_log": False,
                     "window_persist_after_turn": False}
    attention: dict = {}
    skills: dict = {}
    language = ""


class Slow(PlatformSkill):
    """A platform that types like a person: one beat per message."""

    name = "chat:telegram"
    skill_name = "telegram"
    platform = "telegram"

    def __init__(self, beat: float = 0.15):
        super().__init__(Config(), bus=None, expression=None)
        self.initialize()
        self.humanizer = TextHumanizer(sleep=self._beat)
        self.active = True
        self.sent: list = []
        self.beat = beat

    async def _beat(self, _seconds: float) -> None:
        await asyncio.sleep(self.beat)

    async def send_text(self, channel_id, text, reply_to=None):
        self.sent.append(text)
        return True


class Mute(Slow):
    """Everything it is handed is lost."""

    async def send_text(self, channel_id, text, reply_to=None):
        return False


def mind(platform) -> Consciousness:
    surfaces = SkillRegistry()
    surfaces.register(platform)
    config = Config()
    return Consciousness(
        config=config, llm=FakeLLMClient(), bus=PerceptionBus(window=0.0),
        expression=FakeExpression(), surfaces=surfaces,
        history_manager=FakeHistory(), event_manager=RecordingEvents(),
        soul_getter=lambda: "soul", operating_getter=lambda: "rules",
        memory=MemoryStore(":memory:"), profiler=None, attention=Attention(config),
    )


# --- the mind is not held --------------------------------------------------


async def test_the_turn_does_not_wait_for_three_typing_pauses():
    typed = asyncio.Event()

    class StillTyping(Slow):
        async def _beat(self, _seconds):
            await typed.wait()

    platform = StillTyping()
    m = mind(platform)
    # the typing ends only after this: a mind that waited for it would never answer
    answer = await asyncio.wait_for(m._send_text("telegram", "99", "hey\nallora\ntutto bene?"), 5)

    assert answer.startswith("Sending (3 message(s)).")
    assert platform.sent == []
    typed.set()
    await m._drain_deliveries()
    assert platform.sent == ["hey", "allora", "tutto bene?"]


async def test_every_line_still_goes_out():
    platform = Slow(beat=0.01)
    m = mind(platform)
    await m._send_text("telegram", "99", "hey\nallora\ntutto bene?")
    await asyncio.sleep(0.2)
    assert platform.sent == ["hey", "allora", "tutto bene?"]


async def test_the_turn_records_what_she_wrote_before_it_lands():
    """The window, the follow-up gate and `_answered` all read this."""
    m = mind(Slow())
    m._sent = []
    await m._send_text("telegram", "99", "ciao")
    assert m._sent == [{"platform": "telegram", "channel": "99", "text": "ciao"}]


# --- and a message that is lost is not quietly lost ------------------------


async def test_a_delivery_that_failed_reaches_the_log():
    m = mind(Mute(beat=0.01))
    await m._send_text("telegram", "99", "ciao")
    await asyncio.sleep(0.1)
    errors = [e for e in m.events.events if e[0] is EventCategory.ERROR]
    assert errors and "telegram:99" in errors[0][2]


async def test_an_empty_answer_is_refused_outright():
    assert (await mind(Slow())._send_text("telegram", "99", "   ")).startswith("FAILED")


# --- a message held on purpose is not an error ------------------------------


async def test_a_third_message_in_a_row_is_held_once_and_not_logged_as_an_error():
    platform = Slow(beat=0.01)
    m = mind(platform)
    m._batch = [Perception(PerceptionKind.CHAT, "chat:telegram", "[ema] scusa",
                           author=Author("telegram", "1", "ema"),
                           meta={"platform": "telegram", "channel_id": "99"})]

    def write(text):
        return m._dispatch(ToolCall(id="c", name="send_message", arguments={
            "platform": "telegram", "channel": "99", "text": text}))

    await write("di cosa scusa")
    assert (await write("dai, vieni qui")).startswith("Sending")
    held = await write("non hai fatto niente di male")

    assert held.startswith("FAILED: not sent. You already wrote here")
    assert not [e for e in m.events.events if e[0] is EventCategory.ERROR]
    *went, last = [e for e in m.events.events if e[0] is EventCategory.TOOL]
    assert len(went) == 2 and not any("→" in e[2] for e in went)
    assert "→ not sent." in last[2]

    # asked again, it goes
    assert (await write("non hai fatto niente di male")).startswith("Sending")
    await asyncio.sleep(0.1)
    assert platform.sent == ["di cosa scusa", "dai, vieni qui", "non hai fatto niente di male"]


async def test_two_more_messages_are_hers_once_they_have_written_back():
    m = mind(Slow(beat=0.01))
    line = Perception(PerceptionKind.CHAT, "chat:telegram", "[ema] ciao",
                      author=Author("telegram", "1", "ema"),
                      meta={"platform": "telegram", "channel_id": "99"})
    m._batch = [line]
    for text in ("uno", "due"):
        assert (await m._send_text("telegram", "99", text)).startswith("Sending")
    m._batch.append(line)

    for text in ("tre", "quattro"):
        assert (await m._send_text("telegram", "99", text)).startswith("Sending")
    assert (await m._send_text("telegram", "99", "cinque")).startswith("FAILED: not sent")


# --- only somewhere she can actually write ---------------------------------


async def test_a_platform_that_cannot_take_text_is_not_a_destination():
    """Donations have a platform and no channel to answer in."""
    from src.core.skills.base import Skill

    class Donation(Skill):
        name = "donation"
        platform = "donation"

    donation = Donation(Config(), bus=None, expression=None)
    donation.active = True
    surfaces = SkillRegistry()
    surfaces.register(donation)
    m = mind(Slow())
    m.surfaces = surfaces
    assert (await m._send_text("donation", "1", "grazie")).startswith("FAILED")


def test_the_tool_names_the_destinations_that_exist():
    platform = Slow()
    surfaces = SkillRegistry()
    surfaces.register(platform)
    box = MindTools(surfaces, speak=lambda **k: "", stay_silent=lambda **k: "",
                    send_text=lambda **k: "")
    schema = next(s for s in box.schemas() if s["function"]["name"] == "send_message")
    assert schema["function"]["parameters"]["properties"]["platform"]["enum"] == ["telegram"]
    assert "telegram" in schema["function"]["description"]


def test_there_is_no_tool_when_there_is_nowhere_to_write():
    """An absent tool is a stronger guarantee than a rule in the prompt."""
    box = MindTools(SkillRegistry(), speak=lambda **k: "", stay_silent=lambda **k: "",
                    send_text=lambda **k: "")
    assert "send_message" not in box.names()


# --- and shutdown waits for what is still going out ------------------------


async def test_stopping_lets_the_last_lines_land():
    """Handing the delivery over means it can still be mid-sentence when the
    engine is asked to stop; dropping it ends a conversation halfway."""
    platform = Slow(beat=0.05)
    m = mind(platform)
    await m._send_text("telegram", "99", "aspetta\nsto scrivendo\necco")
    assert platform.sent != ["aspetta", "sto scrivendo", "ecco"]

    await m.stop()
    assert platform.sent == ["aspetta", "sto scrivendo", "ecco"]


async def test_a_delivery_that_hangs_does_not_hold_the_shutdown():
    class Hangs(Slow):
        async def send_text(self, channel_id, text, reply_to=None):
            await asyncio.sleep(3600)

    m = mind(Hangs(beat=0.01))
    m._DELIVERY_GRACE = 0.1
    await m._send_text("telegram", "99", "ciao")
    started = asyncio.get_running_loop().time()
    await m.stop()
    assert asyncio.get_running_loop().time() - started < 1.0


# --- and she is the first to know ------------------------------------------


def told(m) -> list:
    return [p for p in m.bus.drain_nowait() if (p.meta or {}).get("undelivered")]


async def test_a_message_that_never_landed_comes_back_to_her():
    m = mind(Mute(beat=0.0))
    assert (await m._send_text("telegram", "99", "ciao\ncome va")).startswith("Sending")
    await m._drain_deliveries()

    [news] = told(m)
    assert "FAILED" in news.content and "telegram:99" in news.content
    assert "ciao / come va" in news.content
    # and it stays with her once the turn is over
    m._record_perception(news, news.ts)
    assert "never reached telegram:99" in str(m.sliding_window.replay())


async def test_the_next_step_of_the_model_reads_the_failure():
    m = mind(Mute(beat=0.0))
    seen = []

    async def step(context, label="", cuttable=False):
        seen.append(str(context))
        if len(seen) == 1:
            await m._send_text("telegram", "99", "ciao")
            await m._drain_deliveries()
            return AssistantMessage(content="", tool_calls=[
                ToolCall(id="c", name="send_message", arguments={})])
        return AssistantMessage(content="")

    m._step = step
    await m._turn([Perception(
        PerceptionKind.CHAT, "chat:telegram", "[ema] ti amo",
        author=Author("telegram", "1", "ema"),
        meta={"channel_id": "99", "conversation_key": "telegram:99"})])
    assert "never reached telegram:99" in seen[1]


async def test_a_message_that_landed_says_nothing_more():
    m = mind(Slow(beat=0.0))
    await m._send_text("telegram", "99", "ciao")
    await m._drain_deliveries()
    assert told(m) == []


async def test_half_a_message_lost_names_the_half_nobody_read():
    class Breaks(Slow):
        async def send_text(self, channel_id, text, reply_to=None):
            return text == "uno" and await super().send_text(channel_id, text)

    platform = Breaks(beat=0.0)
    m = mind(platform)
    await m._send_text("telegram", "99", "uno\ndue\ntre")
    await m._drain_deliveries()

    assert platform.sent == ["uno"]
    [news] = told(m)
    assert '"due / tre"' in news.content and "Only the start" in news.content


async def test_a_chat_that_keeps_losing_messages_is_left_alone_for_a_while():
    """Told of every loss she tries again: with the platform down it never ends."""
    m = mind(Mute(beat=0.0))
    for _ in range(2):
        assert (await m._send_text("telegram", "99", "ciao")).startswith("Sending")
        await m._drain_deliveries()
    assert (await m._send_text("telegram", "99", "ciao")).startswith("FAILED")
    assert (await m._send_text("telegram", "55", "ciao")).startswith("Sending")

    count, last = m._lost_in["telegram:99"]
    m._lost_in["telegram:99"] = (count, last - 61)
    assert (await m._send_text("telegram", "99", "ciao")).startswith("Sending")
    await m._drain_deliveries()


async def test_a_lost_message_is_not_one_they_have_not_answered():
    m = mind(Mute(beat=0.0))
    m._batch = [Perception(PerceptionKind.CHAT, "chat:telegram", "[ema] ciao",
                           author=Author("telegram", "1", "ema"),
                           meta={"channel_id": "99"})]
    await m._send_text("telegram", "99", "ciao")
    await m._drain_deliveries()
    assert m._in_a_row("telegram:99", "") == 0


async def test_the_dashboard_is_not_a_telegram_chat():
    """`send_message(telegram, dashboard)` is refused where she can still fix it."""
    telegram = TelegramSkill(Config(), bus=PerceptionBus(window=0.0), expression=None)
    telegram.initialize()
    telegram.active = True
    m = mind(telegram)

    answer = await m._send_text("telegram", "dashboard", "anche io ti amo")

    assert answer.startswith("FAILED: nothing was sent, 'dashboard' is not a telegram chat")
    assert "speak" in answer
    # it was never said: not in her history, not counted as an answer
    assert m._sent == [] and not m._deliveries
    assert not telegram.not_a_channel("-1001234")


def test_a_discord_channel_is_a_number():
    voice = VoiceSurface.__new__(VoiceSurface)
    assert voice.not_a_channel("dashboard") and not voice.not_a_channel("123456789")


# --- the same for her voice --------------------------------------------------


def unheard(m) -> list:
    return [p for p in m.bus.drain_nowait() if p.surface == "voice"]


async def test_a_line_that_made_no_sound_comes_back_to_her_once():
    """Told at every line, she would speak to say so, and that is not heard either."""
    m = mind(Slow())
    m.expression.on_line_over("ciao a tutti", "local", False)
    m.expression.on_line_over("mi sentite?", "local", False)

    [news] = unheard(m)
    assert "FAILED" in news.content and "ciao a tutti" in news.content
    assert "not working" in await m._speak("happy", "ci siete?")


async def test_a_voice_that_is_back_is_trusted_again():
    m = mind(Slow())
    m.expression.on_line_over("ciao", "local", False)
    m.expression.on_line_over("eccomi", "local", True)
    assert (await m._speak("happy", "bene")).startswith("Spoken")
    unheard(m)
    m.expression.on_line_over("di nuovo", "local", False)
    assert len(unheard(m)) == 1
