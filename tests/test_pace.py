"""She writes about as much as the people she is writing with, and is told when she does not."""

import pytest

from src.core.mind.pace import LATELY, note, wants_a_long_one, words, written
from src.core.perception.bus import PerceptionBus
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.base import Skill
from src.core.skills.platform import quote_note
from src.core.skills.voice.surface import VoiceSurface
from tests.test_broken_context import _mind

SHORT = ["ei come va oggi"] * 6
LONG = ["allora guarda ti dico subito che oggi non ho proprio voglia di niente"] * 6


def of(count):
    return ["parola " * count] * LATELY


# --- the note -------------------------------------------------------------------


def test_she_is_told_both_lengths_when_hers_are_much_longer():
    assert note(LONG, SHORT, ["che fai"]) == (
        "[THE PACE HERE]\nTheir last messages are about 4 words long, yours 13. "
        "You are the one who talks too much: come down to their length.")


def test_a_little_longer_than_them_is_fine():
    assert note(of(8), of(5), of(5)[:1]) == "", "1.6 times is the edge, and the edge is fine"
    assert note(of(9), of(5), of(5)[:1])


def test_three_messages_are_not_a_pace():
    assert note(LONG[:3], SHORT, ["ciao"]) == ""
    assert note(LONG, SHORT[:2], ["ciao"]) == ""


def test_only_the_last_messages_count():
    assert note(LONG + SHORT, SHORT, ["ciao"]) == ""


def test_each_line_she_wrote_is_a_message_of_its_own():
    assert note(["ei\ntutto bene\ne tu\ndimmi"], SHORT, ["ciao"]) == ""


@pytest.mark.parametrize("asked", ["raccontami di ieri", "mi spieghi come si fa?", "com'è andata?",
                                   "tell me about it", "how does that thing work", "e poi?"])
def test_a_story_or_an_explanation_may_be_long(asked):
    assert note(LONG, SHORT, [asked]) == ""


@pytest.mark.parametrize("said", ["ei", "che fai", "e poi piove", "tell me your name", "no dai"])
def test_ordinary_chat_is_not_asking_for_a_story(said):
    assert not wants_a_long_one([said])


def test_japanese_is_counted_without_its_spaces():
    assert words("今日は寒いですね。") == 4
    assert words("ok 😂") == 2


# --- the conversation it is about ------------------------------------------------------


def line(text, channel="1", who="marco", **meta):
    return Perception(PerceptionKind.CHAT, "telegram", f"[{who}] {text}",
                      author=Author("telegram", who, who),
                      meta={"channel_id": channel, "message_id": "9",
                            "conversation_key": f"telegram:{channel}", **meta})


def talked(mind, channel, theirs, hers):
    for a, b in zip(theirs, hers, strict=True):
        mind._record_perception(line(a, channel), at=1_000.0)
        mind.sliding_window.append("assistant", b, ts=1_001.0, key=f"telegram:{channel}")


def test_the_note_is_the_last_thing_before_the_messages():
    mind = _mind()
    talked(mind, "1", SHORT, LONG)
    told = mind._briefing([line("che fai")])["content"]
    assert told.index("[STILL YOU") < told.index("[THE PACE HERE]")
    assert told.endswith("come down to their length.")
    assert "about 4 words long" in told, "where a line came from is not something they wrote"


def test_one_chat_says_nothing_about_another():
    mind = _mind()
    talked(mind, "1", SHORT, LONG)
    talked(mind, "2", LONG, LONG)
    assert "THE PACE" not in mind._briefing([line("che fai", "2")])["content"]
    both = mind._briefing([line("che fai", "2"), line("che fai", "1")])["content"]
    assert "[THE PACE IN telegram 1]" in both and "telegram 2]" not in both


def test_a_turn_with_nobody_writing_has_no_pace():
    mind = _mind()
    talked(mind, "1", SHORT, LONG)
    idle = Perception(PerceptionKind.IDLE, "stage", "nothing has happened")
    result = Perception(PerceptionKind.ACTION, "web", "the page is here",
                        meta={"conversation_key": "telegram:1", "channel_id": "1"})
    for batch in ([], [idle], [result]):
        assert "THE PACE" not in mind._briefing(batch)["content"]


def test_a_call_and_a_stream_chat_have_no_pace():
    class Stream(Skill):
        name = "telegram"
        platform = "telegram"
        audience = True

    mind = _mind(Stream(None, bus=None, expression=None, context=None))
    talked(mind, "1", SHORT, LONG)
    assert "THE PACE" not in mind._briefing([line("che fai")])["content"]
    for a, b in zip(SHORT, LONG, strict=True):
        mind.sliding_window.append("user", a, key="stage")
        mind.sliding_window.append("assistant", b, key="stage")
    voice = Perception(PerceptionKind.VOICE, "voice:discord", "[marco] (voice): ei",
                       author=Author("discord", "1", "marco"))
    assert "THE PACE" not in mind._briefing([voice])["content"]


def test_the_system_prompt_is_the_same_with_and_without_the_note():
    mind = _mind()
    before = mind._system_message()
    talked(mind, "1", SHORT, LONG)
    assert "[THE PACE HERE]" in mind._briefing([line("che fai")])["content"]
    assert mind._system_message() == before


# --- what somebody actually typed -----------------------------------------------------


@pytest.mark.parametrize("body", [
    "che fai", "[photo] che fai", f"({quote_note('luca', 'una frase (lunga): sai')}) che fai",
    "[sticker 😂] che fai",
])
def test_only_what_was_typed_is_counted(body):
    mind = _mind()
    mind._record_perception(line(body, who="mar] (co", unsent=["una riga mai partita"]), at=1_000.0)
    [kept] = mind.sliding_window.said_lately("user", 1, key="telegram:1")
    assert written(kept) == "che fai"


def test_a_discord_line_is_counted_without_its_ids():
    surface = VoiceSurface.__new__(VoiceSurface)
    surface.bus, surface._typing = PerceptionBus(window=0.0), {}
    author = Author("discord", "7", "marco")
    for quoted in ("", quote_note("bea", "no (mai): dai", hers=True)):
        p = surface.perceive_text("che fai", author=author, channel_id="55", message_id="66",
                                  meta={"quoted": quoted})
        mind = _mind()
        mind._record_perception(p, at=p.ts)
        [kept] = mind.sliding_window.said_lately("user", 1, key="discord:55")
        assert written(kept) == "che fai"


def test_a_voice_note_is_not_something_they_wrote():
    mind = _mind()
    mind._record_perception(line("[voice note] allora ieri sono andato al mare e poi"), at=1_000.0)
    [kept] = mind.sliding_window.said_lately("user", 1, key="telegram:1")
    assert written(kept) == ""
