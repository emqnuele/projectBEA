"""A turn is a loop: she keeps going, and nobody talking to her is left behind.

Two things this loop must never become. A call in which somebody's answer
waits behind a step that was only deciding she was done. And a mind so busy
doing things that the people speaking to her get nothing back.
"""

import asyncio

from src.core.agent.types import AssistantMessage
from src.core.perception.types import Author, Perception, PerceptionKind
from tests.fakes import FakeLLMClient, speaks
from tests.test_acting_in_the_background import calls, game, mind, turn
from tests.test_voice_hearing import mind_in_a_call, running, said_in_the_call, stopped, until, voice_line

DONE = AssistantMessage(content="")


class Paced(FakeLLMClient):
    """A scripted model whose calls each take as long as the test says."""

    def __init__(self, script, delays):
        super().__init__(script)
        self.delays = list(delays)
        self.finished = 0

    async def complete(self, messages, tools=None, response_format=None):
        index = len(self.calls)
        delay = self.delays[index] if index < len(self.delays) else 0.0
        message = await super().complete(messages, tools, response_format)
        await asyncio.sleep(delay)
        self.finished += 1
        return message


# --- in a call, nobody waits behind a step that was only thinking -------------


async def test_a_line_heard_while_she_decides_she_is_done_is_answered_at_once():
    llm = Paced([speaks("ciao ema"), DONE, speaks("tutto bene, e tu?"), DONE],
                delays=[0.0, 2.0, 0.0, 0.0])
    c, _ = mind_in_a_call(llm)
    loop = await running(c)
    started = asyncio.get_running_loop().time()

    c.bus.put(voice_line("[ema] (voice): bea ci sei?"))
    await until(lambda: llm.call_count == 2)
    c.bus.put(voice_line("[ema] (voice): come stai?"))
    await until(lambda: len(said_in_the_call(c)) == 2)
    elapsed = asyncio.get_running_loop().time() - started
    await stopped(c, loop)

    assert said_in_the_call(c) == ["ciao ema", "tutto bene, e tu?"]
    assert elapsed < 1.5, f"her answer waited {elapsed:.2f}s behind a closing step"
    # the third call is the one that heard them
    assert "come stai?" in str(llm.calls[2][-1]["content"])


async def test_a_step_is_never_cut_before_she_has_said_anything():
    """Before her first word, the call's own start-over owns a half sentence."""
    c, _ = mind_in_a_call(FakeLLMClient())
    assert not c._cuttable()
    c._said = {"mood": "neutral", "message": "ciao"}
    assert c._cuttable()


async def test_outside_a_call_nothing_is_cut():
    m, _ = mind()
    m._said = {"mood": "neutral", "message": "ciao"}
    assert not m._cuttable()


async def test_the_bus_tells_who_waits_without_taking_anything():
    m, _ = mind()
    heard = m.bus.arrival(lambda p: p.kind is PerceptionKind.VOICE)
    m.bus.put(Perception(PerceptionKind.CHAT, "chat:telegram", "testo"))
    await asyncio.sleep(0)
    assert not heard.done(), "text is not a voice line"
    m.bus.put(voice_line("[ema] (voice): ehi"))
    assert (await asyncio.wait_for(heard, 0.5)).content == "[ema] (voice): ehi"
    assert len(m.bus.drain_nowait()) == 2


# --- a busy loop never leaves people hanging -----------------------------------


def addressed(text: str = "bea mi rispondi?") -> Perception:
    return Perception(PerceptionKind.CHAT, "chat:mc", f"[marco] (in game): {text}",
                      salience=0.9, meta={"conversation_key": "stage", "mentions_self": True},
                      author=Author(platform="minecraft", native_id="u1", display_name="marco"))


async def test_while_she_keeps_busy_she_is_reminded_of_who_is_waiting():
    m, _ = mind(calls("chop"), calls("craft"), calls("walk"), calls("chop"), DONE)
    m.burst_steps = 6
    m._turn_is_over = lambda a: a.is_final
    m.bus.put(addressed())
    await turn(m, game())

    reminded = [i for i, call in enumerate(m.llm.calls)
                if any("STILL WAITING ON YOU" in str(msg.get("content")) for msg in call)]
    assert reminded, "she was kept busy and never told somebody was waiting"
    assert "marco" in str(m.llm.calls[reminded[0]][-1]["content"])


async def test_once_she_answers_nobody_is_reminded():
    m, _ = mind(calls("chop"), speaks("arrivo marco"), calls("craft"), calls("walk"), DONE)
    m.burst_steps = 6
    m._turn_is_over = lambda a: a.is_final
    m.bus.put(addressed())
    await turn(m, game())

    assert not any("STILL WAITING" in str(msg.get("content"))
                   for call in m.llm.calls for msg in call)


async def test_a_turn_that_only_acted_over_somebody_gets_one_reminder_at_the_end():
    """Side effects are her right when nobody spoke to her; when somebody did,
    doing things instead of answering is not an answer."""
    m, _ = mind(calls("chop"), DONE, speaks("eccomi marco"))
    await turn(m, addressed())

    assert m.expression.spoken[-1][1] == "eccomi marco"
    assert "STILL WAITING ON YOU" in str(m.llm.calls[-1][-1]["content"])
