"""Several people in one channel: each answer says which of them it is for."""

import asyncio

from src.core.mind.single_context import SingleContext
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.platform import quote_note
from tests.test_writing_back import Slow, mind


class Quoting(Slow):
    def __init__(self, beat: float = 0.0):
        super().__init__(beat)
        self.quotes: list = []

    async def send_text(self, channel_id, text, reply_to=None):
        self.sent.append(text)
        self.quotes.append((text, reply_to))
        return True


def line(who: str, message_id: str, *, is_dm: bool = False) -> Perception:
    return Perception(
        kind=PerceptionKind.CHAT, surface="chat:telegram", content=f"[{who}] ciao",
        meta={"channel_id": "99", "message_id": message_id, "is_dm": is_dm,
              "conversation_key": "telegram:99"},
        author=Author(platform="telegram", native_id=who, display_name=who),
    )


async def _answer(batch, reply_to="", before=()):
    platform = Quoting()
    m = mind(platform)
    for author in before:
        m.sliding_window.append("user", "ciao", key="telegram:99", author=f"telegram:{author}")
    m._batch = batch
    await m._send_text("telegram", "99", "ciao\na te", reply_to=reply_to)
    await m._drain_deliveries()
    return platform, m


# --- two answers never mix ------------------------------------------------------


async def test_two_answers_in_one_channel_come_out_one_after_the_other():
    platform = Slow(beat=0.01)
    m = mind(platform)
    await m._send_text("telegram", "99", "a1\na2\na3")
    await m._send_text("telegram", "99", "b1\nb2\nb3")
    await m._drain_deliveries()

    assert platform.sent == ["a1", "a2", "a3", "b1", "b2", "b3"]


async def test_a_slow_answer_does_not_hold_another_channel():
    platform = Slow(beat=0.0)
    await platform._lanes.setdefault("99", asyncio.Lock()).acquire()
    stuck = asyncio.create_task(platform.deliver("99", "held"))
    await platform.deliver("55", "free")

    assert platform.sent == ["free"]
    stuck.cancel()


# --- which message is quoted ----------------------------------------------------


async def test_the_message_she_names_is_the_one_quoted_and_only_once():
    platform, _ = await _answer([line("marco", "1"), line("luca", "2")], reply_to="1")
    assert platform.quotes == [("ciao", "1"), ("a te", None)]


async def test_one_person_waiting_in_a_busy_channel_is_quoted_unasked():
    platform, _ = await _answer([line("marco", "7")], before=["luca"])
    assert platform.quotes[0] == ("ciao", "7")


async def test_a_one_to_one_chat_is_not_littered_with_quotes():
    platform, _ = await _answer([line("marco", "7")], before=["marco"])
    assert platform.quotes[0] == ("ciao", None)
    platform, _ = await _answer([line("marco", "7", is_dm=True)], before=["luca"])
    assert platform.quotes[0] == ("ciao", None)


async def test_with_several_people_waiting_nobody_is_quoted_by_guess():
    platform, _ = await _answer([line("marco", "1"), line("luca", "2")])
    assert platform.quotes[0] == ("ciao", None)


async def test_a_second_answer_in_the_same_turn_does_not_quote_again():
    platform, m = await _answer([line("marco", "7")], before=["luca"])
    await m._send_text("telegram", "99", "ancora")
    await m._drain_deliveries()
    assert platform.quotes[-1] == ("ancora", None)


async def test_the_answer_is_filed_under_whoever_was_quoted():
    _, m = await _answer([line("marco", "1"), line("luca", "2")], reply_to="2")
    m._record_window([])
    assert m.sliding_window.turns_for("telegram:99")[-1]["addressee"] == "telegram:luca"


# --- what she is told -----------------------------------------------------------


def test_every_line_carries_the_id_a_reply_needs():
    m = mind(Slow())
    assert "(channel=99, message=42)" in m._provenance(line("marco", "42"))


def test_two_people_in_one_channel_are_both_named():
    m = mind(Slow())
    said = m._orientation([(line("marco", "1"), 1.0), (line("luca", "2"), 0.9)])
    assert "2 people wrote here (marco, luca)" in said and "reply_to" in said


def test_one_person_twice_is_not_a_crowd():
    m = mind(Slow())
    said = m._orientation([(line("marco", "1"), 1.0), (line("marco", "2"), 0.9)])
    assert "people wrote here" not in said


def test_her_own_replies_come_back_as_replies():
    ctx = SingleContext()
    ctx.append("assistant", "ciao", key="discord:9", reply_to="42")
    ctx.append("assistant", "a tutti", key="discord:9")
    first, _, second, _ = ctx.replay()
    assert '"reply_to": "42"' in first["tool_calls"][0]["function"]["arguments"]
    assert "reply_to" not in second["tool_calls"][0]["function"]["arguments"]


async def test_what_she_quoted_survives_a_restart(tmp_path):
    from src.core.memory.store import MemoryStore

    memory = MemoryStore(str(tmp_path / "bea.db"))
    try:
        live = SingleContext(store=memory.window)
        live.append("assistant", "ciao", key="discord:9", reply_to="42")
        live.flush()
        after = SingleContext(store=memory.window)
        after.restore()
        assert after.to_rows()[0]["reply_to"] == "42"
    finally:
        memory.close()


def test_a_quote_is_short_and_says_when_the_words_were_hers():
    assert quote_note("marco", "uno\ndue") == 'replying to marco: "uno due"'
    assert quote_note("bea", "ciao", hers=True) == 'replying to you: "ciao"'
    assert quote_note("marco", "") == "replying to marco"
    assert quote_note("", "") == ""
    assert len(quote_note("marco", "x" * 900)) < 200
