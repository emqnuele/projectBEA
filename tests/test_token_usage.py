"""What every model call cost is counted under what it was for."""

import pytest

from src.core import usage
from src.core.agent.types import Usage
from src.core.memory.store import MemoryStore
from src.core.mind.routing import purpose_of
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.usage import spending_on
from tests.test_llm_transports import FakeResponse, chat_reply, wire


@pytest.fixture
def counted():
    seen: list = []
    usage.listen(lambda purpose, model, spent: seen.append((purpose, model, spent.total)))
    yield seen
    usage.listen(None)


def test_a_call_is_counted_under_whatever_it_was_made_for(counted):
    usage.record("m", Usage(1, 1))
    with spending_on("dream"):
        with spending_on("handoff"):
            usage.record("m", Usage(2, 2))
        usage.record("m", Usage(3, 3))
    usage.record("m", Usage(4, 4))

    assert counted == [("other", "m", 2), ("handoff", "m", 4), ("dream", "m", 6), ("other", "m", 8)]


def test_a_count_that_fails_does_not_cost_the_answer():
    def broken(*_args):
        raise RuntimeError("disk full")

    usage.listen(broken)
    try:
        usage.record("m", Usage(1, 1))
    finally:
        usage.listen(None)


async def test_a_whole_reply_and_a_json_one_are_both_counted(counted, monkeypatch):
    from src.modules.llm.chat import ChatCompletionsClient

    spent = {"prompt_tokens": 9, "completion_tokens": 4}
    wire(monkeypatch, FakeResponse(payload=chat_reply(usage=spent)),
         FakeResponse(payload=chat_reply(text="{}", usage=spent)))
    client = ChatCompletionsClient(base_url="https://x.example/v1", model_name="m", api_key="k")

    with spending_on("people"):
        await client.complete([{"role": "user", "content": "hi"}])
        await client.complete_json("hi")

    assert counted == [("people", "m", 13), ("people", "m", 13)]


async def test_a_streamed_reply_is_counted_once(counted, monkeypatch):
    from src.modules.llm.chat import ChatCompletionsClient

    wire(monkeypatch, FakeResponse(lines=[
        'data: {"choices": [{"delta": {"content": "ciao"}}]}',
        'data: {"usage": {"prompt_tokens": 3, "completion_tokens": 1}}',
        "data: [DONE]",
    ]))
    client = ChatCompletionsClient(base_url="https://x.example/v1", model_name="m", api_key="k")
    await client.stream_complete([{"role": "user", "content": "hi"}],
                                 on_tool_delta=lambda *a: None)

    assert counted == [("other", "m", 4)]


def test_calls_in_one_hour_add_up_and_the_next_hour_starts_over():
    memory = MemoryStore(":memory:")
    for at in (7200, 10799, 10800):
        memory.usage.record("discord", "m", Usage(100, 10, 80, 4), at=at)

    rows = memory.usage.since(0)
    assert [(r["hour"], r["calls"], r["prompt_tokens"]) for r in rows] == [
        (7200, 2, 200), (10800, 1, 100)]
    assert rows[0]["cached_tokens"] == 160 and rows[0]["reasoning_tokens"] == 8


def test_the_hour_a_range_starts_inside_is_included():
    memory = MemoryStore(":memory:")
    memory.usage.record("discord", "m", Usage(1, 1), at=7200)
    assert memory.usage.since(9000)
    assert not memory.usage.since(10800)


def _p(kind, surface, platform="", **meta) -> Perception:
    author = Author(platform, "1", "x") if platform else None
    return Perception(kind, surface, "ciao", meta=meta, author=author)


@pytest.mark.parametrize("perception, purpose", [
    (_p(PerceptionKind.VOICE, "voice:discord", "discord"), "call"),
    (_p(PerceptionKind.VOICE, "chat:ui", "ui"), "dashboard"),
    (_p(PerceptionKind.CHAT, "chat:ui", "ui"), "dashboard"),
    (_p(PerceptionKind.CHAT, "voice:discord", "discord", channel_id="9"), "discord"),
    (_p(PerceptionKind.CHAT, "chat:mc", "minecraft", conversation_key="stage"), "minecraft"),
    (_p(PerceptionKind.GAME, "game:mc"), "minecraft"),
    (_p(PerceptionKind.ACTION, "web"), "web"),
    (_p(PerceptionKind.SYSTEM, "spontaneous", conversation_key="telegram:9"), "initiative"),
    (_p(PerceptionKind.IDLE, "idle"), "initiative"),
])
def test_a_turn_is_spent_on_what_it_is_about(perception, purpose):
    assert purpose_of(perception) == purpose
