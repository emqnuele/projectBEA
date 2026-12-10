"""Somebody writing to her while she is still typing makes her stop.

The mind writes in seconds what takes half a minute to type out. Her answer to
a message that arrived meanwhile queued up behind lines she had written before
reading it — "still waiting?" landing after they had already answered.
"""

import asyncio

from src.core.events import EventCategory
from src.core.expression.humanizer import TextHumanizer
from src.core.perception.types import Perception, PerceptionKind
from tests.test_writing_back import Slow, mind


class Bus:
    def __init__(self):
        self.put_ = []

    def put(self, perception):
        self.put_.append(perception)


class Typing(Slow):
    """Says when a line has gone out, so a test can write right after it."""

    async def send_text(self, channel_id, text, reply_to=None):
        self.sent.append(text)
        self.out.set()
        return True


def platform(beat: float = 0.05) -> Typing:
    p = Typing(beat=beat)
    p.bus = Bus()
    p.out = asyncio.Event()
    return p


def ema(p: Slow, text: str = "tu non ricordi", *, is_dm: bool = True,
        mentions_self: bool = False) -> Perception:
    return p.perceive_text(text, author=p.build_author(1, "ema"), channel_id="99",
                           message_id="147", is_dm=is_dm, mentions_self=mentions_self)


# --- the humanizer can be stopped ------------------------------------------


async def test_the_humanizer_stops_between_lines():
    sent = []
    stop = {"now": False}

    async def send(chunk):
        sent.append(chunk)
        stop["now"] = True

    async def sleep(_):
        pass

    out = await TextHumanizer(sleep=sleep).deliver(
        "uno\ndue\ntre", send_text=send, stopped=lambda: stop["now"])
    assert out == sent == ["uno"]


# --- a message to her stops what she is still typing -----------------------


async def test_a_message_to_her_drops_the_lines_not_yet_sent():
    p = platform(beat=0.05)
    task = asyncio.create_task(p.deliver("99", "ah quindi non ricordi\ncomodo\nsto aspettando eh"))
    await p.out.wait()  # the first line is out, the second is being typed
    perception = ema(p)
    sent = await task

    assert sent == ["ah quindi non ricordi"]
    assert sent.interrupted
    assert perception.meta["unsent"] == ["comodo", "sto aspettando eh"]
    assert p.sent == ["ah quindi non ricordi"]


async def test_answers_waiting_their_turn_are_dropped_too():
    p = platform(beat=0.05)
    first = asyncio.create_task(p.deliver("99", "uno\ndue"))
    second = asyncio.create_task(p.deliver("99", "tre"))
    await p.out.wait()
    perception = ema(p)
    await asyncio.gather(first, second)

    assert p.sent == ["uno"]
    assert perception.meta["unsent"] == ["due", "tre"]


async def test_the_room_talking_among_itself_does_not_stop_her():
    p = platform(beat=0.02)
    task = asyncio.create_task(p.deliver("99", "uno\ndue"))
    await p.out.wait()
    perception = ema(p, "e voi?", is_dm=False)
    await task

    assert p.sent == ["uno", "due"]
    assert "unsent" not in perception.meta


async def test_nothing_being_typed_adds_nothing():
    assert "unsent" not in ema(platform()).meta


async def test_another_channel_is_left_alone():
    p = platform(beat=0.02)
    task = asyncio.create_task(p.deliver("42", "uno\ndue"))
    await p.out.wait()
    ema(p)
    await task
    assert p.sent == ["uno", "due"]


# --- the mind is told -------------------------------------------------------


async def test_stopping_is_not_reported_as_a_lost_message():
    p = platform(beat=0.05)
    m = mind(p)
    await m._send_text("telegram", "99", "uno\ndue\ntre")
    await p.out.wait()
    ema(p)
    await m.stop()
    assert not [e for e in m.events.events if e[0] is EventCategory.ERROR]


async def test_the_frame_says_which_lines_never_went_out():
    p = platform()
    m = mind(p)
    perception = Perception(
        kind=PerceptionKind.CHAT, surface=p.name, content="[ema] tu non ricordi",
        meta={"channel_id": "99", "conversation_key": "telegram:99",
              "unsent": ["sto aspettando eh"]},
        author=p.build_author(1, "ema"))

    body = m._frame([(perception, 1.0)])["content"]
    assert "[YOU STOPPED TYPING]" in body
    assert '"sto aspettando eh"' in body
    assert body.index("[YOU STOPPED TYPING]") < body.index("tu non ricordi")


async def test_the_window_keeps_the_correction_next_to_the_message():
    p = platform()
    m = mind(p)
    perception = Perception(
        kind=PerceptionKind.CHAT, surface=p.name, content="[ema] tu non ricordi",
        meta={"channel_id": "99", "conversation_key": "telegram:99",
              "unsent": ["sto aspettando eh"]},
        author=p.build_author(1, "ema"))
    m._note("shown", [(perception, 1.0)])
    m._record_window()

    users = [e["content"] for e in m.sliding_window.messages() if e["role"] == "user"]
    assert any("sto aspettando eh" in c and "tu non ricordi" in c for c in users)


async def test_she_is_told_when_her_lines_queue_behind_others():
    p = platform(beat=0.05)
    m = mind(p)
    first = await m._send_text("telegram", "99", "uno\ndue\ntre")
    await asyncio.sleep(0)  # the delivery has started typing
    second = await m._send_text("telegram", "99", "sto aspettando eh")

    assert first.startswith("Sending (3 message(s)).")
    assert "behind 3 line(s)" in second
    await m.stop()
