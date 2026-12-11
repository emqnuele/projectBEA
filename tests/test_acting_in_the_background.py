"""Actions that take time run beside her, and come back to her as what happened.

She is the one playing: a game action is something she does with her own hands,
not an errand handed to someone else. It runs in the background so she can keep
talking, and its outcome reaches her as a perception. Two things she asks for in
the same breath happen one after the other, the way a person does them, and a
turn that only set her hands moving costs one call, not two.
"""

import asyncio

from src.core.agent.tools import Tool
from src.core.agent.types import AssistantMessage, ToolCall
from src.core.attention.gate import Attention
from src.core.consciousness import Consciousness
from src.core.memory.store import MemoryStore
from src.core.perception.bus import PerceptionBus
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.base import Skill, SkillRegistry
from tests.fakes import FakeExpression, FakeHistory, FakeLLMClient, RecordingEvents, settle


class Config:
    def __init__(self):
        self.consciousness = {"enabled": True, "idle_after": 3600.0, "window": 0.0,
                              "burst_steps": 3, "correlation_timeout": 5.0,
                              "stream_speech": False, "turn_log": False,
                              "window_persist_after_turn": False}
        self.attention = {"enabled": True, "trigger_words": ["bea"]}
        self.skills = {}
        self.language = ""


class Hands(Skill):
    """A skill whose actions take a while, and a record of what they did."""

    name = "game:test"

    def __init__(self, config, bus, expression, answers=None, delay=0.05):
        super().__init__(config, bus, expression)
        self.active = True
        self.done: list = []
        self.answers = answers or {}
        self.delay = delay

    def tools(self):
        def action(name):
            async def handler(**kwargs):
                await asyncio.sleep(self.delay)
                self.done.append(name)
                return self.answers.get(name, f"SUCCESS: {name} done")
            return Tool(name, name, {"type": "object", "properties": {}}, handler,
                        long_running=True, surface=self.name)
        return [action("chop"), action("craft"), action("walk")]


def mind(*script, hands=None):
    config = Config()
    surfaces = SkillRegistry()
    bus = PerceptionBus(window=0.0)
    hands = hands or Hands(config, bus, None)
    hands.bus = bus
    surfaces.register(hands)
    m = Consciousness(
        config=config, llm=FakeLLMClient(script=list(script)), bus=bus,
        expression=FakeExpression(), surfaces=surfaces, history_manager=FakeHistory(),
        event_manager=RecordingEvents(), soul_getter=lambda: "soul",
        operating_getter=lambda: "rules", memory=MemoryStore(":memory:"),
        profiler=None, attention=Attention(config),
    )
    return m, hands


# a step in which she calls nothing: she is done
DONE = AssistantMessage(content="")


def calls(*names) -> AssistantMessage:
    return AssistantMessage(tool_calls=[
        ToolCall(id=f"c{i}", name=n, arguments={}) for i, n in enumerate(names)])


def says(message: str, *also) -> AssistantMessage:
    return AssistantMessage(tool_calls=[
        *(ToolCall(id=f"a{i}", name=n, arguments={}) for i, n in enumerate(also)),
        ToolCall(id="s", name="speak", arguments={"mood": "neutral", "message": message})])


def game(text: str = "You are standing in a forest.") -> Perception:
    return Perception(PerceptionKind.GAME, "game:test", text, salience=0.8,
                      meta={"addressed": "test"})


def chat(text: str = "bea come stai") -> Perception:
    return Perception(PerceptionKind.CHAT, "chat:mc", f"[marco] (in game): {text}",
                      salience=0.9, meta={"conversation_key": "stage", "mentions_self": True},
                      author=Author(platform="minecraft", native_id="u1", display_name="marco"))


async def turn(m: Consciousness, *batch: Perception) -> None:
    await m._run_turn(list(batch))


async def until(check, timeout: float = 2.0) -> None:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not check():
        assert loop.time() < end, "timed out"
        await asyncio.sleep(0.01)


async def drained_actions(m: Consciousness) -> list:
    return [p for p in m.bus.drain_nowait() if p.kind is PerceptionKind.ACTION]


# --- one after the other --------------------------------------------------------


async def test_two_actions_in_one_breath_both_happen_in_order():
    """The second used to cancel the first before it had even started."""
    m, hands = mind(calls("chop", "craft"))
    await turn(m, game())
    await until(lambda: hands.done == ["chop", "craft"])


async def test_what_they_did_comes_back_as_one_perception_in_order():
    m, hands = mind(calls("chop", "craft"))
    await turn(m, game())
    await until(lambda: len(hands.done) == 2)
    back = await drained_actions(m)
    assert len(back) == 1
    text = back[0].content
    assert text.index("chop") < text.index("craft")
    assert back[0].surface == "game:test"


async def test_a_failure_stops_the_rest_and_says_what_was_not_done():
    """A person whose first step failed does not do the second one blind."""
    config = Config()
    hands = Hands(config, None, None, answers={"chop": "FAILURE_NONE_FOUND: no logs within 48"})
    m, hands = mind(calls("chop", "craft"), hands=hands)
    await turn(m, game())
    await until(lambda: hands.done == ["chop"])
    back = await drained_actions(m)
    assert "FAILURE_NONE_FOUND" in back[0].content
    assert "craft" in back[0].content and "not done" in back[0].content
    await asyncio.sleep(0.1)
    assert hands.done == ["chop"]


async def test_a_new_decision_replaces_what_her_hands_were_still_doing():
    """Across turns the newest decision wins: that is what changing her mind is."""
    config = Config()
    hands = Hands(config, None, None, delay=0.3)
    m, hands = mind(calls("chop"), says("ok"), DONE, calls("walk"), says("scappo"), DONE,
                    hands=hands)
    await turn(m, game())
    await turn(m, game("A zombie is coming."))
    await until(lambda: hands.done == ["walk"])
    await asyncio.sleep(0.4)
    assert hands.done == ["walk"]


async def test_what_she_asks_for_across_one_turn_is_done_in_order():
    """Chopping, a word, then crafting: crafting used to cancel the chopping."""
    m, hands = mind(calls("chop"), says("ora le assi"), calls("craft"), DONE)
    await turn(m, game())
    await until(lambda: hands.done == ["chop", "craft"])


async def test_somebody_speaking_mid_turn_lets_her_drop_what_she_is_doing():
    """An interruption always wins over the queue."""
    hands = Hands(Config(), None, None, delay=0.3)
    m, hands = mind(calls("chop"), calls("walk"), says("arrivo"), DONE, hands=hands)
    first = m.llm.complete

    async def complete(messages, tools=None, response_format=None):
        answer = await first(messages, tools, response_format)
        if m.llm.call_count == 1:
            m.bus.put(chat("bea vieni qui"))
        return answer
    m.llm.complete = complete
    await turn(m, game())
    await until(lambda: hands.done == ["walk"])
    await asyncio.sleep(0.4)
    assert hands.done == ["walk"]


async def test_stopping_and_doing_something_else_in_one_turn_drops_the_rest():
    hands = Hands(Config(), None, None, delay=0.3)
    own = hands.tools
    stop = Tool("stop", "stop", {"type": "object", "properties": {}}, lambda: "SUCCESS",
                frees_hands=True)
    hands.tools = lambda: [*own(), stop]
    m, hands = mind(calls("chop", "craft"), calls("stop", "walk"), says("ok"), DONE, hands=hands)
    await turn(m, game())
    await until(lambda: hands.done == ["walk"])
    await asyncio.sleep(0.7)
    assert hands.done == ["walk"]


async def test_the_same_action_asked_again_a_step_later_is_done_once():
    hands = Hands(Config(), None, None, delay=0.2)
    m, hands = mind(calls("chop"), calls("chop"), says("ok"), DONE, hands=hands)
    await turn(m, game())
    await until(lambda: hands.done == ["chop"])
    await asyncio.sleep(0.4)
    assert hands.done == ["chop"]


async def test_the_same_action_twice_in_one_breath_is_done_twice():
    m, hands = mind(calls("chop", "chop"), says("ok"), DONE)
    await turn(m, game())
    await until(lambda: hands.done == ["chop", "chop"])


# --- act first, then talk --------------------------------------------------------


async def test_after_acting_she_goes_on_and_then_talks():
    """A loop, not a reply: the action starts, she says something about it,
    and the turn ends at the step in which she calls nothing."""
    m, hands = mind(calls("chop"), says("ugh, alberi"), DONE, says("should not be asked"))
    await turn(m, game())
    await settle()
    assert m.llm.call_count == 3
    assert m.expression.spoken[-1][1] == "ugh, alberi"
    await until(lambda: hands.done == ["chop"])


async def test_saying_she_will_do_it_is_followed_by_doing_it():
    """The bug this loop exists for: "ok, I'll chop it" was the last step of
    the turn, and the tool she had just promised was never called."""
    m, hands = mind(says("ok, lo taglio"), calls("chop"), says("should not be asked"))
    await turn(m, game())
    assert m.llm.call_count == 2
    await until(lambda: hands.done == ["chop"])


async def test_she_can_talk_more_than_once_in_a_turn():
    """Every line of a turn is heard, and every line is remembered."""
    m, _ = mind(says("uno"), says("due"), DONE)
    await turn(m, chat())
    assert [line for _, line, _ in m.expression.spoken] == ["uno", "due"]
    said = [e for e in m.sliding_window.messages() if e["role"] == "assistant"]
    assert [e["content"] for e in said] == ["uno", "due"]


async def test_acting_and_speaking_in_one_step_is_one_call():
    m, _ = mind(says("ugh, alberi", "chop"), says("should not be asked"))
    await turn(m, game())
    assert m.llm.call_count == 1


# --- a world that expects her to act -------------------------------------------


class Game(Hands):
    """A skill that says so when a turn ends with nothing happening in it."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.asked: list = []

    def left_undone(self, batch, acted):
        self.asked.append([c["tool"] for c in acted])
        if any(c["tool"] in ("chop", "craft", "walk") for c in acted):
            return None
        return "[your hands are empty: act now]"


def game_mind(*script):
    config = Config()
    return mind(*script, hands=Game(config, None, None))


async def test_talking_about_it_is_followed_by_doing_it_without_a_push():
    """Measured live: three game turns, each one `speak` alone, and the turn was
    over. Now the turn goes on after the line, and she acts on her own."""
    m, hands = game_mind(says("ok, chopping this birch"), calls("chop"))
    await turn(m, game())
    assert m.llm.call_count == 2
    assert not any("act now" in str(msg.get("content")) for msg in m.llm.calls[1])
    await until(lambda: hands.done == ["chop"])


async def test_she_is_pushed_once_not_forever():
    m, _ = game_mind(says("ok"), DONE, DONE, says("should not be asked"))
    await turn(m, game())
    assert m.llm.call_count == 3
    pushes = [msg for msg in m.llm.calls[-1] if "act now" in str(msg.get("content"))]
    assert len(pushes) == 1


async def test_acting_needs_no_push():
    m, hands = game_mind(calls("chop"), says("ugh, alberi"), DONE, says("should not be asked"))
    await turn(m, game())
    assert m.llm.call_count == 3
    assert not any("act now" in str(msg.get("content")) for msg in m.llm.calls[-1])


async def test_a_world_with_nothing_to_do_changes_nothing():
    """Every other skill answers None: a reply ends where she stops."""
    m, hands = mind(says("ciao"), DONE, says("should not be asked"))
    await turn(m, chat())
    assert m.llm.call_count == 2


# --- not starting over, not waking for nothing ------------------------------------


def with_args(name: str, **arguments) -> AssistantMessage:
    return AssistantMessage(tool_calls=[ToolCall(id=f"w-{name}", name=name, arguments=arguments)])


async def test_the_same_action_asked_again_in_a_later_turn_goes_on():
    """She restarted one build five times in three minutes: each turn's call
    cancelled the one running and began it again from nothing."""
    hands = Hands(Config(), None, None, delay=0.3)
    m, hands = mind(with_args("chop", target="Oak"), says("ok"), DONE,
                    with_args("chop", target=" oak "), says("ancora"), DONE, hands=hands)
    await turn(m, game())
    await turn(m, game("Still chopping."))
    await until(lambda: hands.done == ["chop"])
    await asyncio.sleep(0.4)
    assert hands.done == ["chop"]
    said = [str(msg.get("content")) for msg in m.llm.calls[4] if msg.get("role") == "tool"]
    assert any("already doing that chop" in s for s in said)


async def test_the_same_action_with_other_arguments_still_replaces_it():
    hands = Hands(Config(), None, None, delay=0.3)
    m, hands = mind(with_args("chop", target="oak"), says("ok"), DONE,
                    with_args("chop", target="birch"), says("no, betulla"), DONE, hands=hands)
    await turn(m, game())
    await turn(m, game("A birch."))
    await until(lambda: hands.done == ["chop"])
    await asyncio.sleep(0.4)
    assert hands.done == ["chop"]
    assert len(m.bus.drain_nowait()) == 1


class Furnace(Hands):
    """Smelting leaves the ore in the furnace when it is cut short."""

    def tools(self):
        own = super().tools()

        async def smelt(**kwargs):
            await asyncio.sleep(self.delay)
            self.done.append("smelt")
            return "SUCCESS: smelted 3 iron"
        return [*own, Tool("smelt", "smelt", {"type": "object", "properties": {}}, smelt,
                           long_running=True, surface=self.name, finish_first=True)]


async def test_a_later_decision_waits_for_the_smelting_to_finish():
    hands = Furnace(Config(), None, None, delay=0.2)
    m, hands = mind(calls("smelt"), says("ok"), DONE, calls("craft"), says("e ora"), DONE,
                    hands=hands)
    await turn(m, game())
    await turn(m, game("Waiting."))
    await until(lambda: hands.done == ["smelt", "craft"])
    back = await drained_actions(m)
    assert len(back) == 1 and "smelted" in back[0].content and "craft" in back[0].content


class Follower(Hands):
    def __init__(self, *a, answer="SUCCESS: following Tommy until told to stop", **k):
        super().__init__(*a, **k)
        self.answer = answer

    def tools(self):
        async def follow(**kwargs):
            self.done.append("follow")
            return self.answer
        return [*super().tools(),
                Tool("follow", "follow", {"type": "object", "properties": {}}, follow,
                     long_running=True, surface=self.name, ongoing=True)]


async def test_setting_off_after_somebody_wakes_nobody():
    """The answer came as she set off, woke her as if something had ended, and
    she said a line about it and asked to follow again: every three seconds."""
    m, hands = mind(calls("follow"), DONE, hands=Follower(Config(), None, None))
    await turn(m, game())
    await until(lambda: hands.done == ["follow"])
    await asyncio.sleep(0.05)
    assert await drained_actions(m) == []


async def test_failing_to_follow_still_reaches_her():
    hands = Follower(Config(), None, None, answer="FAILURE_NOT_FOUND: no Tommy in sight")
    m, hands = mind(calls("follow"), DONE, hands=hands)
    await turn(m, game())
    await until(lambda: hands.done == ["follow"])
    await until(lambda: m.bus.has_waiting())
    back = await drained_actions(m)
    assert "FAILURE_NOT_FOUND" in back[0].content
