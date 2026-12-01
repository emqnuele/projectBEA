"""The dashboard sees her conversation while it happens, not once it is history."""

import asyncio
from types import SimpleNamespace

from src.core import talk
from src.core.agent.types import AssistantMessage, ToolCall
from src.core.events import QUEUE_LIMIT, EventCategory, EventManager
from src.core.perception.bus import PerceptionBus
from src.core.skills.chat import ChatSurface
from src.utils.aio import wait_for
from src.web.routers.status import stream_events
from tests.fakes import RecordingEvents, StreamingLLMClient, settle, speaks, stays_silent
from tests.test_browser_voice import LINE, Listener, expression, listening, report
from tests.test_speaking_early import build, one_turn, said_to

TEXT = "Ma tu guarda questa cosa. Non ci posso credere davvero."


def talked(events, phase=None):
    sent = [data for name, data in events.live if name == "talk"]
    return [d for d in sent if phase is None or d["phase"] == phase]


async def test_her_words_reach_the_dashboard_while_she_is_still_writing():
    mind, bus = build(StreamingLLMClient([speaks(TEXT)]))
    bus.put(said_to(mind))
    await one_turn(mind, bus)

    writing = talked(mind.events, "writing")
    said = talked(mind.events, "said")

    assert len(writing) > 1
    assert writing[-1]["text"] == TEXT
    assert all(TEXT.startswith(w["text"]) for w in writing)
    assert [s["text"] for s in said] == [TEXT]
    assert {w["line_id"] for w in writing} == {said[0]["line_id"]}
    assert said[0]["route"] == "local" and said[0]["id"]


async def test_streamed_text_never_shows_a_tag_or_half_a_tag():
    line = "<mood:happy> Ma tu guarda questa cosa. <do:wave> Non ci credo."
    mind, bus = build(StreamingLLMClient([speaks(line)], chunk=3))
    bus.put(said_to(mind))
    await one_turn(mind, bus)

    shown = [d["text"] for d in talked(mind.events, "writing") + talked(mind.events, "said")]

    assert shown
    assert not any("<" in text or "mood" in text for text in shown)


def test_a_half_written_tag_or_scaffold_is_held_back():
    assert talk.live_text("hi <mo") == "hi"
    assert talk.live_text("hi <mood:happ") == "hi"
    assert talk.live_text("hi </th") == "hi"
    assert talk.live_text("5 < 6 is true") == "5 < 6 is true"


async def test_a_line_said_without_streaming_keeps_one_id_all_the_way_to_the_voice():
    mind, bus = build(StreamingLLMClient([speaks(TEXT)]), stream_speech=False)
    bus.put(said_to(mind))
    await one_turn(mind, bus)

    (said,) = talked(mind.events, "said")

    assert talked(mind.events, "writing") == []
    assert mind.expression.line_ids == [said["line_id"]]


async def test_a_second_line_in_one_turn_reaches_the_dashboard():
    both = AssistantMessage(tool_calls=[
        ToolCall(id="c1", name="speak", arguments={"mood": "neutral", "message": "Prima cosa."}),
        ToolCall(id="c2", name="speak", arguments={"mood": "neutral", "message": "Seconda cosa."}),
    ])
    mind, bus = build(StreamingLLMClient([both]))
    bus.put(said_to(mind))
    await one_turn(mind, bus)

    said = talked(mind.events, "said")

    assert [s["text"] for s in said] == ["Prima cosa.", "Seconda cosa."]
    assert said[0]["line_id"] != said[1]["line_id"]


async def test_a_line_she_never_said_is_withdrawn():
    changed_mind = AssistantMessage(tool_calls=[
        ToolCall(id="c1", name="speak", arguments={"mood": "neutral", "message": "Quasi detto."}),
    ])
    llm = StreamingLLMClient([changed_mind, stays_silent("c2")])
    mind, bus = build(llm)
    mind.expression.open_line("neutral")
    line = mind.expression.lines[0]
    mind._live = line

    await mind._drop_unspoken()

    assert talked(mind.events, "dropped") == [{"phase": "dropped", "line_id": line.line_id}]


async def test_a_line_partly_heard_stays_on_screen_as_far_as_it_got():
    mind, _ = build(StreamingLLMClient([]))
    line = mind.expression.open_line("neutral")
    line.spoken = "<mood:happy> Prima meta."

    await mind._discard(line)

    assert talked(mind.events) == [{"phase": "cut", "line_id": line.line_id, "heard": "Prima meta."}]


async def test_a_line_already_reported_cut_is_not_withdrawn_afterwards():
    mind, _ = build(StreamingLLMClient([]))
    line = mind.expression.open_line("neutral")
    line.cut_reported = True

    await mind._discard(line)

    assert talked(mind.events) == []


async def test_what_the_owner_said_appears_before_she_answers():
    events = RecordingEvents()
    bus = PerceptionBus(window=0.0)
    chat = ChatSurface(None, bus, None, context=SimpleNamespace(event_manager=events))

    typed = chat.perceive("ciao", meta={"client_id": "abc"})
    spoken = chat.perceive_voice("come va")

    first, second = talked(events, "heard")
    assert first == {"phase": "heard", "id": typed.id, "text": "ciao", "spoken": False,
                     "ts": typed.ts, "client_id": "abc"}
    assert second["text"] == "come va" and second["spoken"] and second["id"] == spoken.id
    assert "client_id" not in second


async def test_a_line_cut_short_says_how_much_was_heard(silent_audio):
    e, _ = expression(2.0)
    page = await listening(e, Listener(e.browser, reports=False))
    speaking = asyncio.create_task(e.speak("neutral", "<mood:happy> Una frase abbastanza lunga."))
    while not page.frames:
        await asyncio.sleep(0.01)
    uid = page.frames[0][0]["utterance_id"]
    report(e.browser, page, 1000, utterance_id=uid)

    interrupting = asyncio.create_task(e.interrupt())
    await asyncio.sleep(0.01)
    report(e.browser, page, 1000, "stopped", utterance_id=uid)
    await wait_for(interrupting, 3)
    await asyncio.gather(speaking, return_exceptions=True)

    (cut,) = talked(e.event_manager, "cut")
    assert cut["line_id"] == uid
    assert cut["heard"] and "Una frase abbastanza lunga.".startswith(cut["heard"])
    assert "<" not in cut["heard"]
    assert talked(e.event_manager, "voiced") == []
    e.close()


async def test_a_finished_line_says_whether_any_sound_came_of_it(silent_audio):
    e, _ = expression(0.1)
    await listening(e)
    await wait_for(e.speak("neutral", LINE, line_id="mine"), 3)
    e.tts.seconds = 0.0
    await wait_for(e.speak("neutral", LINE, line_id="mute"), 3)

    assert [(v["line_id"], v["voiced"]) for v in talked(e.event_manager, "voiced")] == [
        ("mine", True), ("mute", False),
    ]
    e.close()


async def test_live_words_are_not_replayed_to_a_late_subscriber():
    events = EventManager()
    events.publish_live("talk", {"phase": "writing", "text": "hi"})

    queue = events.subscribe(backlog=50)

    assert queue.empty()


async def test_live_words_do_not_push_events_out_of_the_log():
    events = EventManager(max_history=3)
    events.publish(EventCategory.SYSTEM, "test", "kept")
    for i in range(20):
        events.publish_live("talk", {"phase": "writing", "text": "x" * i})

    assert [e["message"] for e in events.get_events()] == ["kept"]


async def test_a_page_that_falls_behind_on_live_words_keeps_its_stream():
    events = EventManager()
    queue = events.subscribe(backlog=0)
    for i in range(QUEUE_LIMIT + 20):
        events.publish_live("talk", {"phase": "writing", "text": str(i)})

    assert events.subscriber_count == 1
    assert queue.qsize() == QUEUE_LIMIT


async def test_live_words_arrive_as_a_named_message_on_the_event_stream():
    events = EventManager()

    class Brain:
        event_manager = events

    class Request:
        async def is_disconnected(self):
            return False

    response = await stream_events(Request(), backlog=0, brain=Brain())
    events.publish_live("talk", {"phase": "writing", "text": "ciao"})
    events.publish(EventCategory.SYSTEM, "test", "plain")
    events.close()
    chunks = [chunk async for chunk in response.body_iterator]
    await settle()

    assert chunks[0] == 'event: talk\ndata: {"phase": "writing", "text": "ciao"}\n\n'
    assert chunks[1].startswith("data: {")


async def test_the_dashboard_can_tell_which_tools_answered_it():
    mind, bus = build(StreamingLLMClient([stays_silent("c1")]))
    bus.put(said_to(mind))
    await one_turn(mind, bus)

    (tool,) = mind.events.of_category(EventCategory.TOOL)

    assert tool[3]["tool"] == "stay_silent"
    assert tool[3]["page"] is True


async def test_work_done_for_another_room_is_not_pinned_to_the_dashboard():
    mind, bus = build(StreamingLLMClient([stays_silent("c1")]))
    elsewhere = said_to(mind)
    elsewhere.surface = "chat:telegram"
    bus.put(elsewhere)
    await one_turn(mind, bus)

    (tool,) = mind.events.of_category(EventCategory.TOOL)

    assert tool[3]["page"] is False
