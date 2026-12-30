"""The owner's chat is one conversation among the others, not a window on all of them."""

import pytest

from src.core.mind.routing import DASHBOARD
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.chat import ChatSurface
from tests.fakes import StreamingLLMClient, speaks, stays_silent
from tests.test_speaking_early import build, one_turn
from tests.test_without_a_voice import call


def typed(text="che fai?"):
    return Perception(PerceptionKind.CHAT, "chat:ui", f"[ema] {text}", salience=0.9,
                      author=Author(platform="ui", native_id="user", display_name="ema", is_owner=True),
                      meta={"user": "user", "text": text, "is_dm": True, "channel_id": "owner",
                            "conversation_key": DASHBOARD})


ELSEWHERE = [
    Perception(PerceptionKind.IDLE, "idle", "nothing has happened for a while", salience=0.5),
    Perception(PerceptionKind.GAME, "game:mc", "a creeper blew up", salience=0.9),
    Perception(PerceptionKind.VOICE, "voice:discord", "[luca] (spoken): bea ci sei?", salience=0.9,
               author=Author(platform="discord", native_id="1", display_name="luca"),
               meta={"mentions_self": True}),
]


async def turn(perception, *script):
    mind, bus = build(StreamingLLMClient(list(script)))
    page = ChatSurface(mind.config, bus, mind.expression)
    page.active = True
    mind.surfaces.register(page)
    bus.put(perception)
    await one_turn(mind, bus)
    return mind


def on_the_page(mind):
    """What of hers is in the chat: after a reload, and live."""
    kept = [r["content"] for r in mind.memory.conversations.dashboard_history()
            if r["role"] == "assistant"]
    live = [d["text"] for name, d in mind.events.live if name == "talk" and d["phase"] == "said"]
    assert kept == live
    return kept


@pytest.mark.parametrize("perception", ELSEWHERE, ids=lambda p: p.surface)
async def test_what_she_says_out_loud_to_somebody_else_never_lands_in_the_chat(perception):
    mind = await turn(perception, speaks("che silenzio stasera"), stays_silent("c2"))

    assert mind.expression.lines or mind.expression.spoken, "she did say it"
    assert on_the_page(mind) == []


@pytest.mark.parametrize("platform, channel", [("dashboard", "owner"), ("telegram", "dashboard")])
async def test_an_answer_to_the_owner_lands_there_however_she_addresses_it(platform, channel):
    """`telegram:dashboard` used to be "nothing reached telegram:dashboard, the message was lost"."""
    mind = await turn(typed(), call("send_message", platform=platform, channel=channel, text="ti leggo"),
                      stays_silent("c2"))

    assert on_the_page(mind) == ["ti leggo"]
    assert not [e for e in mind.events.events if "Nothing reached" in e[2]]


async def test_with_a_voice_that_makes_no_sound_the_owner_still_gets_the_message():
    """It is in their chat: told to write it to them, she would send it twice."""
    mind = await turn(typed(), stays_silent("c1"))
    mind._voice_lost = True

    assert mind._reads_page_aloud()
    assert (await mind._write_page("ti leggo")).startswith("Sent.")
    assert on_the_page(mind) == ["ti leggo"]


async def test_the_owner_is_shown_to_her_like_anybody_who_writes_from_a_chat():
    mind = await turn(typed(), stays_silent("c1"))

    frame = str(mind.llm.calls[0])
    assert "[via dashboard" in frame and "ema" in frame
