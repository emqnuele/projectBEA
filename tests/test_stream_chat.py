"""The people in a stream chat are watching her: her voice is an answer to them.

A question asked in the chat and answered out loud used to stay open, so she
was called back to answer it again; and a chat she could only read was described
to her as one she could write in.
"""

import pytest

from src.core.agent.types import AssistantMessage, ToolCall
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.platform import PlatformSkill, Sent
from src.core.skills.twitch.surface import TwitchSkill
from src.core.skills.youtube.surface import YouTubeSkill
from tests.fakes import speaks
from tests.test_acting_in_the_background import DONE, mind, turn


class Elsewhere(PlatformSkill):
    name = "chat:elsewhere"
    platform = "elsewhere"

    async def send_text(self, channel_id, text, reply_to=None):
        return True


@pytest.fixture(autouse=True)
def no_accounts(monkeypatch):
    for name in ("TWITCH_OAUTH_TOKEN", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"):
        monkeypatch.delenv(name, raising=False)


def watched(kind, *script, writes=False, aloud=True):
    """Her mind with one platform on, and the list of what she wrote there."""
    m, _ = mind(*script)
    m.config.skills["speak"] = {"enabled": True, "aloud": aloud, "calls": False}
    m.config.skills["twitch"] = {"enabled": True, "channel": "ema",
                                 "oauth_token": "t" if writes else ""}
    m.config.skills["youtube"] = {
        "enabled": True, "channel": "@ema",
        **({"client_id": "i", "client_secret": "s", "refresh_token": "r"} if writes else {})}
    if not aloud:
        m.expression.has_voice = False
    skill = kind(m.config, m.bus, m.expression)
    skill.initialize()
    skill.active = True
    wrote = []

    async def deliver(channel, text, reply_to=None):
        wrote.append((channel, text))
        return Sent([text])

    skill.deliver = deliver
    m.surfaces.register(skill)
    return m, skill, wrote


def asks(skill, name="marco", text="bea how old are you?") -> Perception:
    return Perception(
        PerceptionKind.CHAT, skill.name, f"[{name}] {text}",
        meta={"channel_id": "ema", "mentions_self": True, "message_id": f"m-{name}",
              "conversation_key": f"{skill.platform}:ema"},
        author=Author(skill.platform, name, name))


def prompts(m) -> str:
    return "\n".join(str(msg.get("content")) for call in m.llm.calls for msg in call)


STREAMS = pytest.mark.parametrize("kind", [TwitchSkill, YouTubeSkill])


@STREAMS
async def test_an_answer_out_loud_closes_a_question_from_the_chat(kind):
    m, skill, _ = watched(kind, speaks("two!"), DONE)
    await turn(m, asks(skill))
    assert not m._waiting
    assert "STILL WAITING" not in prompts(m)
    assert "answer them out loud with speak" in prompts(m)


async def test_an_answer_out_loud_is_no_answer_to_people_somewhere_else():
    m, skill, _ = watched(Elsewhere, speaks("two!"), DONE, DONE, DONE)
    await turn(m, asks(skill))
    assert "elsewhere:ema" in m._waiting


@STREAMS
async def test_a_chat_she_only_reads_is_never_offered_as_somewhere_to_write(kind):
    m, skill, _ = watched(kind, speaks("two!"), DONE)
    await turn(m, asks(skill))
    assert "send_message" not in prompts(m)
    assert "twitch_say" not in prompts(m)


@STREAMS
async def test_with_an_account_she_may_answer_in_writing(kind):
    writing = AssistantMessage(tool_calls=[ToolCall(id="c", name="send_message", arguments={
        "platform": kind.platform, "channel": "ema", "text": "two!"})])
    m, skill, wrote = watched(kind, writing, DONE, writes=True)
    await turn(m, asks(skill))
    assert wrote == [("ema", "two!")]
    assert not m._waiting


async def test_a_line_from_twitch_say_answers_the_twitch_chat():
    writing = AssistantMessage(tool_calls=[ToolCall(id="c", name="twitch_say", arguments={
        "text": "two!"})])
    m, skill, wrote = watched(TwitchSkill, writing, DONE, writes=True)
    await turn(m, asks(skill))
    assert wrote == [("ema", "two!")]
    assert not m._waiting


@STREAMS
async def test_with_neither_voice_nor_account_nobody_is_left_waiting(kind):
    m, skill, _ = watched(kind, DONE, DONE, aloud=False)
    await turn(m, asks(skill))
    assert not m._waiting
    assert "have no way to answer it" in prompts(m)


@STREAMS
async def test_a_crowd_in_a_chat_is_not_answered_one_by_one(kind):
    m, skill, _ = watched(kind, speaks("hi both"), DONE, writes=True)
    await turn(m, asks(skill, "marco"), asks(skill, "anna"))
    assert "answer each one" not in prompts(m)


def test_what_one_person_keeps_repeating_is_not_what_chat_is_about():
    assert TwitchSkill._top_terms(["pizza pizza pizza", "hello there"]) == []
    assert TwitchSkill._top_terms(["pizza now", "I want pizza!"]) == ["pizza"]
