"""Thinking about a turn before the bot is sure it is over.

The hangover is half a second of silence at every turn, and her thinking takes
longer than that. So she is handed the words as soon as they exist, as a guess:
nothing of it is said, done or written down until it turns out to be right, and
nothing is left of it when it turns out to be wrong.
"""

import asyncio
from types import SimpleNamespace

from src.core.agent.tools import Tool
from src.core.agent.types import AssistantMessage, ToolCall
from src.core.perception.types import Author, Guess, Perception, PerceptionKind
from src.core.skills.voice.early import TurnPieces
from tests.fakes import FakeLLMClient, speaks
from tests.test_voice_hearing import (
    HeldLLM,
    _call_surface,
    hearing,
    mind_in_a_call,
    running,
    said_in_the_call,
    stopped,
    until,
)


def line(text, guess=None, user="u"):
    return Perception(PerceptionKind.VOICE, "voice:discord", f"[ema] (voice): {text}", salience=0.85,
                      meta={"user": "ema", "user_id": user, "window": 0.0}, guess=guess,
                      author=Author(platform="discord", native_id=user, display_name="ema"))


def mind(llm):
    """A mind in a call that is not held up by the hangover of the person it is guessing about."""
    c, ch = mind_in_a_call(llm)
    c.bus.holds.clear()
    return c, ch


# --- right --------------------------------------------------------------------------


async def test_she_thinks_during_the_silence_and_speaks_once_it_is_the_end():
    c, ch = mind(FakeLLMClient([speaks("eccomi")]))
    ch.on_message(hearing("start"))
    loop = await running(c)
    p = line("ci sei?", Guess())
    c.bus.put(p)
    await until(lambda: c.llm.call_count == 1)
    await asyncio.sleep(0.05)
    assert said_in_the_call(c) == [], "she talked before they were known to be done"

    c.confirm(p)
    ch.on_message(hearing("end"))
    await until(lambda: said_in_the_call(c))
    await stopped(c, loop)
    assert said_in_the_call(c) == ["eccomi"]


async def test_a_line_waits_for_the_guess_even_with_the_floor_free():
    c, _ = mind(FakeLLMClient([speaks("eccomi")]))
    loop = await running(c)
    p = line("ci sei?", Guess())
    c.bus.put(p)
    await until(lambda: c.llm.call_count == 1)
    await asyncio.sleep(0.05)
    assert said_in_the_call(c) == [] and c.history.messages == []
    c.confirm(p)
    await until(lambda: said_in_the_call(c))
    await stopped(c, loop)


async def test_a_guess_is_written_down_only_once_it_is_right():
    c, _ = mind(FakeLLMClient([speaks("eccomi")]))
    written = []
    c.memory.conversations.add_many = lambda rows: written.extend(r["content"] for r in rows)
    loop = await running(c)
    p = line("ci sei?", Guess())
    c.bus.put(p)
    await until(lambda: c.llm.call_count == 1)
    assert written == []
    c.confirm(p)
    await until(lambda: said_in_the_call(c))
    await stopped(c, loop)
    assert written.count("[ema] (voice): ci sei?") == 1


# --- wrong --------------------------------------------------------------------------


async def test_a_wrong_guess_leaves_nothing_behind():
    c, _ = mind(HeldLLM([speaks("rispondo a metà"), speaks("rispondo a tutto")]))
    loop = await running(c)
    p = line("allora ascolta", Guess())
    c.bus.put(p)
    await until(lambda: c.llm.call_count == 1)
    assert c.withdraw(p)

    c.bus.put(line("allora ascolta, ieri è esploso il server"))
    await until(lambda: said_in_the_call(c))
    await stopped(c, loop)
    assert said_in_the_call(c) == ["rispondo a tutto"]
    frame = c.llm.calls[1][-1]["content"]
    assert frame.count("allora ascolta") == 1, "she read the half she had been told to forget"


async def test_a_guess_withdrawn_before_she_got_to_it_is_never_thought_about():
    c, _ = mind(FakeLLMClient([speaks("eccomi")]))
    p = line("allora", Guess())
    c.bus.put(p)
    assert c.withdraw(p)
    loop = await running(c)
    await asyncio.sleep(0.1)
    await stopped(c, loop)
    assert c.llm.call_count == 0


async def test_what_somebody_else_said_survives_a_wrong_guess():
    c, _ = mind(HeldLLM([speaks("a metà"), speaks("a leo")]))
    loop = await running(c)
    p = line("allora", Guess())
    c.bus.put(line("bea come va?", user="leo"))
    c.bus.put(p)
    await until(lambda: c.llm.call_count == 1)
    assert c.withdraw(p)
    await until(lambda: said_in_the_call(c))
    await stopped(c, loop)
    frame = c.llm.calls[1][-1]["content"]
    assert "come va" in frame and "allora" not in frame


async def test_nothing_is_done_on_a_guess():
    ran = []

    async def leave(**kw):
        ran.append(kw)
        return "left"

    act = AssistantMessage(content="", tool_calls=[ToolCall(id="1", name="leave", arguments={})])
    c, _ = mind(FakeLLMClient([act, speaks("fatto")]))
    tool = Tool("leave", "leaves", {"type": "object", "properties": {}, "required": []}, leave)
    registry = c.tools.registry()
    registry.register(tool)
    c.tools.registry = lambda: registry
    loop = await running(c)
    p = line("vattene", Guess())
    c.bus.put(p)
    await until(lambda: c.llm.call_count == 1)
    await asyncio.sleep(0.05)
    assert ran == [], "she acted on half a sentence"
    c.confirm(p)
    await until(lambda: ran)
    await stopped(c, loop)


async def test_a_guess_she_already_acted_on_stays_and_the_rest_follows_it():
    c, _ = mind(FakeLLMClient([]))
    c._turn_task = asyncio.create_task(asyncio.sleep(10))
    p = line("allora", Guess())
    c._batch, c._acted = [p], [{"tool": "play_minecraft"}]
    try:
        assert not c.withdraw(p)
        assert not p.is_withdrawn and not p.is_guess
    finally:
        c._turn_task.cancel()


async def test_she_guesses_only_when_it_can_be_called_off():
    c, _ = mind(FakeLLMClient([]))
    assert c.free_to_guess
    c._turn_task = asyncio.create_task(asyncio.sleep(10))
    c._batch, c._acted = [line("allora")], [{"tool": "play_minecraft"}]
    try:
        assert not c.free_to_guess
    finally:
        c._turn_task.cancel()


# --- the call --------------------------------------------------------------------------


async def test_the_batch_does_not_wait_for_the_hangover_of_the_person_guessed_about():
    s = _call_surface()
    s.channel.on_message(hearing("start"))
    s.channel.on_message(hearing("sent"))
    assert s.holds([line("ci sei?")])
    assert not s.holds([line("ci sei?", Guess())])
    # what they said before belongs to the same turn, and the guess is the end of it
    assert not s.holds([line("allora"), line("ci sei?", Guess())])


async def test_the_batch_still_waits_for_anybody_else_talking():
    s = _call_surface()
    s.channel.on_message(hearing("start"))
    s.channel.on_message(hearing("start", user="leo"))
    assert s.holds([line("ci sei?", Guess())])


async def test_thinking_ahead_can_be_switched_off():
    s = _call_surface()
    s.pieces = TurnPieces()
    s.pieces.begin("a", None)
    s.pieces.heard("a", "ci sei?")
    assert (await s.foresee("a", "ema", "u")).is_guess
    s.config.skills["discord"]["think_ahead"] = False
    try:
        assert await s.foresee("a", "ema", "u") is None
    finally:
        del s.config.skills["discord"]["think_ahead"]


# --- a pause that was not the end --------------------------------------------------------


def answering(c, ch, played_ms):
    """Her line on its way to the room, `played_ms` of it heard, about what `u` said."""
    c._turn_task = asyncio.create_task(asyncio.sleep(10))
    c._batch = [line("hmm")]
    ch.current = SimpleNamespace(id="l", over=False, played_ms=played_ms)
    stops = []

    async def interrupt(ramp_ms=200):
        stops.append(ramp_ms)

    c.expression.interrupt = interrupt
    return stops


def with_manners(c, ch, people=1, **discord):
    """The real surface, and its settings, around the call `c` is in."""
    s = _call_surface()
    s.config.skills = {"discord": {"enabled": True, **discord}}
    s.channel, ch.listeners = ch, people
    ch.group_size = lambda: s.group_size
    c.surfaces.register(s)
    return s


async def test_she_gives_way_when_they_were_only_catching_their_breath():
    c, ch = mind(FakeLLMClient([]))
    with_manners(c, ch)
    stops = answering(c, ch, played_ms=60)
    ch.on_message(hearing("start"))
    ch.on_message(hearing("voiced"))
    await until(lambda: stops)
    c._turn_task.cancel()


async def test_she_gives_way_when_her_line_leaves_just_as_they_go_on():
    c, ch = mind(FakeLLMClient([]))
    with_manners(c, ch)
    stops = answering(c, ch, played_ms=0)
    line_of_hers, ch.current = ch.current, None
    ch.on_message(hearing("start"))
    ch.on_message(hearing("voiced"))
    await asyncio.sleep(0.05)
    assert not stops
    ch.current = line_of_hers
    await until(lambda: stops)
    c._turn_task.cancel()


async def test_well_into_her_line_somebody_talking_is_a_barge_in_and_not_a_pause():
    c, ch = mind(FakeLLMClient([]))
    with_manners(c, ch)
    stops = answering(c, ch, played_ms=2000)
    ch.on_message(hearing("start"))
    ch.on_message(hearing("voiced"))
    await asyncio.sleep(0.05)
    c._turn_task.cancel()
    assert not stops


async def test_somebody_else_talking_does_not_take_her_line_away():
    c, ch = mind(FakeLLMClient([]))
    with_manners(c, ch)
    stops = answering(c, ch, played_ms=60)
    ch.on_message(hearing("start", user="leo"))
    ch.on_message(hearing("voiced", user="leo"))
    await asyncio.sleep(0.05)
    c._turn_task.cancel()
    assert not stops


async def gives_way(played_ms=60, people=1, voiced=True, **discord):
    c, ch = mind(FakeLLMClient([]))
    with_manners(c, ch, people, **discord)
    stops = answering(c, ch, played_ms)
    ch.on_message(hearing("start"))
    if voiced:
        ch.on_message(hearing("voiced"))
    await asyncio.sleep(0.1)
    ch.on_message(hearing("end"))
    c._turn_task.cancel()
    return bool(stops)


async def test_a_cough_does_not_take_her_line_away():
    assert not await gives_way(voiced=False), "she stopped for a noise nobody will answer for"


async def test_how_long_she_gives_way_for_is_a_setting():
    assert await gives_way(played_ms=1500, give_way_ms=2000)
    assert not await gives_way(give_way_ms=0)


async def test_she_does_not_give_way_where_she_finishes_her_lines():
    assert not await gives_way(finish_lines="always")
    assert not await gives_way(people=3)
    assert await gives_way(people=2)
    assert not await gives_way(people=2, group_size=2)


# --- the model, after a silence ------------------------------------------------------------


async def test_the_model_is_warmed_when_somebody_talks_after_a_silence():
    c, ch = mind(FakeLLMClient([]))
    voice = SimpleNamespace(name="voice:discord", thinks_ahead=True, channel=ch, active=False,
                            tools=lambda: [], context_section=None, live_state=lambda: None)
    real = c.surfaces.get
    c.surfaces.get = lambda name: voice if name == "voice:discord" else real(name)
    ch.on_message(hearing("start"))
    await asyncio.sleep(0.02)
    assert c.llm.call_count == 0, "asked again a moment after the last request"

    c._asked_at -= 120
    ch.on_message(hearing("start"))
    ch.on_message(hearing("start"))
    await asyncio.sleep(0.05)
    assert c.llm.call_count == 1
    assert c.llm.calls[0][0]["role"] == "system"
    assert c.sliding_window.replay() == [], "asking for nothing left a trace"
