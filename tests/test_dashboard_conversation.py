"""What a dashboard conversation leaves behind, and what it refuses to hear."""

import asyncio
from types import MethodType, SimpleNamespace

from src.core.brain import AIVtuberBrain
from src.core.mind.moods import DEFAULT_MOOD
from src.core.perception.bus import PerceptionBus
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.chat import ChatSurface
from src.utils.aio import wait_for
from src.utils.history_manager import HistoryManager
from src.web.routers.chat import ChatRequest, chat
from src.web.routers.status import _status
from tests.fakes import RecordingEvents, StreamingLLMClient, speaks, stays_silent
from tests.test_browser_voice import expression, listening
from tests.test_speaking_early import build, one_turn


class Ears:
    def __init__(self, heard):
        self.heard = heard

    def transcribe(self, path):
        return self.heard


class Mic:
    """Only what `generate_audio_response` reaches for, with a real chat surface."""

    generate_audio_response = AIVtuberBrain.generate_audio_response

    def __init__(self, heard, said=()):
        self.stt = Ears(heard)
        self.consciousness = object()
        self.expression = SimpleNamespace(recent_texts=lambda: list(said))
        self.events = RecordingEvents()
        self.bus = PerceptionBus(window=0.0)
        self.perceived = []
        self.chat = ChatSurface(None, self.bus, None,
                                context=SimpleNamespace(event_manager=self.events))

    def _surface(self, name):
        return self.chat

    async def _perceive_and_wait(self, putter, route):
        self.perceived.append(putter("cid"))
        return None


async def test_a_take_with_no_words_is_not_answered():
    brain = Mic("   ")

    assert await brain.generate_audio_response("cough.wav") == (DEFAULT_MOOD, "", "", {})
    assert brain.perceived == [] and brain.events.live == []


async def test_her_own_voice_through_the_dashboard_mic_is_ignored():
    brain = Mic("could you say that again", said=["Could you say it again?"])

    assert await brain.generate_audio_response("echo.wav") == (DEFAULT_MOOD, "", "", {})
    assert brain.perceived == []


async def test_a_take_of_somebody_else_is_perceived_under_the_pages_name():
    brain = Mic("what are we doing tonight", said=["Could you say it again?"])

    await brain.generate_audio_response("me.wav", client_id="bubble-1")

    (p,) = brain.perceived
    assert p.meta["client_id"] == "bubble-1" and p.meta["correlation_id"] == "cid"
    assert brain.events.live[0][1]["client_id"] == "bubble-1"


async def test_what_she_just_said_through_the_speakers_is_known_to_the_echo_guard(silent_audio):
    e, _ = expression(0.05)

    await wait_for(e.speak("neutral", "<mood:happy> Una frase abbastanza lunga."), 3)

    assert e.recent_texts() == ["Una frase abbastanza lunga."]
    assert e.recent_texts(within=0.0) == []
    e.close()


async def test_the_status_says_where_her_next_line_will_be_heard(silent_audio):
    e, _ = expression()
    brain = SimpleNamespace(
        expression=e, skill_registry=None, is_speaking=False, is_sleeping=False,
        history_manager=SimpleNamespace(session_id="s1"), config=SimpleNamespace())

    assert _status(brain)["voice"] == {"output": "device"}
    await listening(e)
    assert _status(brain)["voice"] == {"output": "browser"}
    e.set_call(SimpleNamespace(live=True))
    assert _status(brain)["voice"] == {"output": "call"}
    e.set_call(None)
    e.close()


async def test_the_chat_route_passes_the_pages_name_along():
    asked = []

    class Brain:
        async def generate_response(self, text, client_id=None):
            asked.append((text, client_id))
            return "neutral", "ei", {"line_id": "l1", "id": 7}

    answer = await chat(ChatRequest(message=" ciao ", client_id="bubble-2"), brain=Brain())

    assert asked == [("ciao", "bubble-2")]
    assert answer["response"] == {
        "role": "assistant", "content": "ei", "mood": "neutral", "line_id": "l1", "id": 7}


async def test_the_answer_names_the_same_line_the_stream_does():
    """`ei`, answered once and then left there: the page gets that line by two roads."""
    mind, bus = build(StreamingLLMClient([speaks("ei."), stays_silent("c2")]))
    brain = SimpleNamespace(
        consciousness=mind,
        _surface=lambda name: ChatSurface(
            None, bus, None, context=SimpleNamespace(event_manager=mind.events, config=None)))
    brain._perceive_and_wait = MethodType(AIVtuberBrain._perceive_and_wait, brain)

    asking = asyncio.create_task(AIVtuberBrain.generate_response(brain, "ei"))
    await one_turn(mind, bus)
    mood, text, line = await wait_for(asking, 2)

    (said,) = [d for name, d in mind.events.live if name == "talk" and d["phase"] == "said"]
    assert (mood, text) == ("neutral", "ei.")
    assert line == {"line_id": said["line_id"], "id": said["id"]} and said["id"]


def typed(text: str) -> Perception:
    return Perception(
        PerceptionKind.CHAT, "chat:ui", f"[user] {text}", salience=0.9,
        author=Author(platform="ui", native_id="user", display_name="user", is_owner=True),
        meta={"user": "user", "text": text},
    )


async def test_the_owners_lines_are_kept_in_the_session_file(tmp_path):
    mind, bus = build(StreamingLLMClient([speaks("Eccomi, dimmi pure.")]))
    mind.history = HistoryManager(storage_dir=str(tmp_path), debounce_seconds=0.0)
    mind.history.create_session()

    bus.put(typed("che fai stasera?"))
    await one_turn(mind, bus)

    (session,) = mind.history.list_sessions()
    assert session["preview"] == "che fai stasera?..."
    assert session["message_count"] == 2
    assert [m["role"] for m in mind.history.history] == ["user", "assistant"]


async def test_a_typed_companion_message_is_remembered_like_any_other():
    mind, bus = build(StreamingLLMClient([speaks("Eccomi, dimmi pure.")]))

    bus.put(typed("che fai stasera?"))
    await one_turn(mind, bus)

    rows = mind.memory.conversations.dashboard_history()
    assert [(r["role"], r["content"]) for r in rows] == [
        ("user", "[user] che fai stasera?"), ("assistant", "Eccomi, dimmi pure."),
    ]
    assert rows[0]["session_id"] == "session_test"


async def test_a_line_from_elsewhere_stays_out_of_the_session_file():
    mind, bus = build(StreamingLLMClient([speaks("Eccomi, dimmi pure.")]))

    bus.put(Perception(
        PerceptionKind.CHAT, "chat:twitch", "[luca] ciao", salience=0.9,
        author=Author(platform="twitch", native_id="1", display_name="luca"),
        meta={"user": "luca", "text": "ciao"},
    ))
    await one_turn(mind, bus)

    assert [m for m in mind.history.messages if m["role"] == "user"] == []
