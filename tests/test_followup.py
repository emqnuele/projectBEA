"""Answering her without naming her: "you talked to me and I wrote back"."""

from types import SimpleNamespace

from src.core.attention import Attention
from src.core.mind.single_context import SingleContext
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.telegram.handlers import said_to_another

ROOM = "discord:1"


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def room(*, spoke_to="discord:ema"):
    clock = Clock()
    window = SingleContext()
    attention = Attention(SimpleNamespace(attention={}, persona={}), clock=clock, window=window)
    if spoke_to:
        window.append("assistant", "e tu che fai?", ts=clock.now, key=ROOM, addressee=spoke_to)
    clock.now += 10
    return attention, window, clock


def line(who="ema", **meta):
    return Perception(kind=PerceptionKind.CHAT, surface="voice:discord", content=f"[{who}] niente",
                      meta={"conversation_key": ROOM, **meta},
                      author=Author(platform="discord", native_id=who, display_name=who))


def test_the_person_she_wrote_to_is_answering_her():
    attention, _, _ = room()
    p = line()

    assert attention.annotate([p]) == [(p, 1.0)]
    assert attention.why(p) == ["followup"]


def test_somebody_else_is_not():
    attention, _, _ = room()

    assert not attention.follows("discord:marco", ROOM)


def test_a_line_pointed_at_somebody_else_is_not_for_her():
    attention, _, _ = room()
    p = line(to_someone_else=True)

    attention.annotate([p])

    assert attention.why(p) != ["followup"]


def test_too_late_is_a_new_conversation():
    attention, _, clock = room()
    clock.now += 600

    assert not attention.follows("discord:ema", ROOM)


def test_lines_she_was_not_handed_still_count_as_the_room_moving_on():
    attention, _, _ = room()
    for _ in range(20):
        attention.overheard(ROOM)

    assert not attention.follows("discord:ema", ROOM)


def test_an_answer_that_beats_the_end_of_her_turn_still_counts():
    attention, _, clock = room(spoke_to="")
    attention.mark_spoke(ROOM, to="discord:ema")
    clock.now += 3

    assert attention.follows("discord:ema", ROOM)


def test_a_line_already_in_the_window_is_not_counted_twice():
    attention, _, clock = room(spoke_to="")
    attention.mark_spoke(ROOM, to="discord:ema")
    attention.window.append("assistant", "ciao", ts=clock.now, key=ROOM, addressee="discord:ema")
    attention._cfg["followup_max_turns"] = 2

    assert attention.follows("discord:ema", ROOM)


def test_it_can_be_switched_off():
    attention, _, _ = room()
    attention.config.attention["followup_enabled"] = False

    assert not attention.follows("discord:ema", ROOM)


def test_a_forum_topic_is_not_a_reply_to_somebody():
    topic = SimpleNamespace(forum_topic_created=object())
    person = SimpleNamespace(forum_topic_created=None)

    assert not said_to_another(SimpleNamespace(reply_to_message=topic))
    assert said_to_another(SimpleNamespace(reply_to_message=person))
    assert said_to_another(SimpleNamespace(entities=[SimpleNamespace(type="mention")]))
