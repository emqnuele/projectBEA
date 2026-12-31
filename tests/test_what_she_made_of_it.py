"""What became of everything that reached her, told to the dashboard turn by turn.

The attention chart listened for verdicts nobody published any more: it was
empty however much she read. These hold the two ends together.
"""

import asyncio

from src.core.agent.types import AssistantMessage, ToolCall
from src.core.attention.gate import Attention
from src.core.events import EventCategory, EventManager, during_turn
from src.core.mind.verdicts import DROP, NOTE, REACT, Did, judge, shown
from src.core.perception.types import Author, Perception, PerceptionKind
from tests.fakes import FakeLLMClient, speaks, stays_silent
from tests.test_perception_log import Config, build, died, marco, one_turn, only_drain


def line(who: str, text: str, room: str = "stage", surface: str = "voice:discord",
         **meta) -> Perception:
    return Perception(PerceptionKind.CHAT, surface, f"[{who}] {text}",
                      meta={"room": room, **meta},
                      author=Author(platform="telegram", native_id=who, display_name=who))


def room(p: Perception) -> str:
    return p.meta["room"]


def told(mind, phase: str = "over"):
    return [e[3] for e in mind.events.events
            if e[1] == "attention" and e[3]["phase"] == phase]


# --- the verdicts --------------------------------------------------------------


def test_the_one_who_spoke_to_her_got_the_answer_and_the_rest_was_overheard():
    ada, ugo = line("ada", "bea?"), line("ugo", "boh")
    assert judge([(ada, 1.0), (ugo, 0.3)], Did(rooms={"stage"}), room) == [
        (REACT, "answered"), (NOTE, "overheard")]


def test_with_nobody_speaking_to_her_an_answer_is_for_the_whole_room():
    both = [(line("ada", "ciao"), 0.4), (line("ugo", "ciao"), 0.3)]
    assert judge(both, Did(rooms={"stage"}), room) == [(REACT, "answered")] * 2


def test_an_answer_somewhere_else_is_not_an_answer_here():
    here = line("ada", "ciao", room="telegram:1")
    assert judge([(here, 0.4)], Did(rooms={"stage"}, acted=True), room) == [(NOTE, "passed")]


def test_doing_something_about_it_is_a_reaction():
    assert judge([(line("ada", "ciao"), 0.4)], Did(acted=True), room) == [(REACT, "acted")]


def test_a_turn_that_broke_lost_what_it_had_not_answered():
    assert judge([(line("ada", "ciao"), 1.0)], Did(failed=True), room) == [(DROP, "failed")]


def test_a_long_line_is_cut_and_an_event_has_nobody_behind_it():
    seen = shown(Perception(PerceptionKind.GAME, "game:mc", "a " * 400), 0.256, ["silence"])
    assert seen["text"].endswith("…") and len(seen["text"]) == 201
    assert (seen["who"], seen["priority"], seen["why"]) == ("", 0.26, ["silence"])


# --- why it pulled ---------------------------------------------------------------


def test_the_gate_can_say_what_gave_a_line_its_priority():
    gate = Attention(Config(), clock=lambda: 1_700_000_000.0)
    gate._cfg["quiet_hours"] = [0, 0]
    named, asked = line("ada", "bea ci sei"), line("ugo", "che ore sono?")
    gate.annotate([named, asked])
    assert gate.why(named) and gate.why(named)[0].startswith("addressed:")
    assert set(gate.why(asked)) == {"room", "question", "silence"}

    gate.mark_spoke()
    again = line("ugo", "e domani?")
    gate.annotate([again])
    assert gate.why(again) == ["cooldown"]


# --- through the loop ------------------------------------------------------------


async def test_what_she_answered_is_told_with_who_and_how_hard_it_pulled():
    mind, bus, _ = build(FakeLLMClient([speaks("eccomi"), stays_silent()]))
    p = died()
    bus.put(p)
    await one_turn(mind)

    reading, over = told(mind, "reading"), told(mind)
    assert [r["perception"] for r in reading[0]["read"]] == [p.id]
    assert over[0]["outcome"] == "answered"
    assert over[0]["steps"] >= 1 and over[0]["ms"] >= 0
    verdict = over[0]["verdicts"][0]
    assert (verdict["perception"], verdict["reaction"]) == (p.id, REACT)
    fed = [e[3]["perception"] for e in mind.events.of_category(EventCategory.INPUT)]
    assert fed == [p.id], "the feed's line and its verdict carry the same id"


async def test_silence_chosen_is_a_line_let_pass_with_her_reason():
    mind, bus, _ = build(FakeLLMClient([stays_silent()]))
    bus.put(marco())
    await one_turn(mind)

    over = told(mind)[0]
    assert (over["outcome"], over["reason"]) == ("silent", "nothing to say")
    assert [(v["who"], v["reaction"], v["how"]) for v in over["verdicts"]] == [
        ("marco", NOTE, "passed")]


async def test_doing_a_thing_that_does_not_exist_is_not_a_reaction():
    mind, bus, _ = build(FakeLLMClient([AssistantMessage(tool_calls=[
        ToolCall(id="c1", name="made_up", arguments={})]), stays_silent()]))
    bus.put(marco())
    await one_turn(mind)
    assert told(mind)[0]["verdicts"][0]["reaction"] == NOTE


async def test_what_arrives_while_she_sleeps_is_told_as_missed():
    mind, bus, _ = build()
    mind.sleeping = True
    bus.put(marco())
    await only_drain(mind)

    over = told(mind)
    assert over[0]["outcome"] == "asleep"
    assert (over[0]["verdicts"][0]["reaction"], over[0]["verdicts"][0]["how"]) == (DROP, "asleep")


async def test_a_turn_that_fails_says_what_was_lost_with_it():
    llm = FakeLLMClient()
    llm.fail_with = RuntimeError("no quota")
    mind, bus, _ = build(llm)
    bus.put(marco())
    await one_turn(mind)

    over = told(mind)[0]
    assert (over["outcome"], over["verdicts"][0]["reaction"]) == ("failed", DROP)


# --- which turn an event belongs to ------------------------------------------------


async def test_an_event_knows_its_turn_and_so_does_what_the_turn_started():
    events = EventManager()
    go = asyncio.Event()

    async def later():
        await go.wait()
        events.publish(EventCategory.SKILL, "web", "from a task of the turn")

    events.publish(EventCategory.INPUT, "voice", "before")
    with during_turn("t1"):
        events.publish(EventCategory.TOOL, "consciousness", "inside")
        task = asyncio.create_task(later())
    events.publish(EventCategory.INPUT, "voice", "after")
    go.set()
    await task
    assert [e["turn"] for e in events.get_events()] == ["", "t1", "", "t1"]


async def test_everything_she_does_in_a_turn_is_published_as_part_of_it():
    mind, bus, _ = build(FakeLLMClient([speaks("eccomi"), stays_silent()]))
    mind.events = EventManager()
    bus.put(marco())
    await one_turn(mind)

    kept = mind.events.get_events(100)
    turns = {e["turn"] for e in kept if e["category"] in ("tool", "output")
             or e["source"] in ("cost", "attention")}
    assert len(turns) == 1 and "" not in turns
