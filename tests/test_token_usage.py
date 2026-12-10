"""What every model call cost is counted under what it was for."""

import json

import pytest

from src.core import usage
from src.core.agent.types import Usage
from src.core.memory.store import MemoryStore
from src.core.mind.routing import purpose_of
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.usage import Job, Parts, Spent, job_for, parts_of, spending_on
from tests.test_llm_transports import FakeResponse, chat_reply, wire


@pytest.fixture
def counted():
    seen: list = []
    usage.listen(lambda s: seen.append((s.job.purpose, s.model, s.usage.total)))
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
        memory.usage.record(Spent(Job("discord"), "m", Usage(100, 10, 80, 4)), at=at)

    rows = memory.usage.since(0)
    assert [(r["hour"], r["calls"], r["prompt_tokens"]) for r in rows] == [
        (7200, 2, 200), (10800, 1, 100)]
    assert rows[0]["cached_tokens"] == 160 and rows[0]["reasoning_tokens"] == 8


def test_the_hour_a_range_starts_inside_is_included():
    memory = MemoryStore(":memory:")
    memory.usage.record(Spent(Job("discord"), "m", Usage(1, 1)), at=7200)
    assert memory.usage.since(9000)
    assert not memory.usage.since(10800)


def test_the_calls_of_one_turn_are_one_line_in_the_list():
    memory = MemoryStore(":memory:")
    job = job_for("discord", "[mario]:  ciao\nbea")
    memory.usage.record(Spent(job, "m", Usage(100, 10), Parts(60, 20, 10), ("web_search",)))
    memory.usage.record(Spent(job, "m", Usage(200, 10), Parts(60, 20, 10), ("send_message",)))
    memory.usage.record(Spent(job, "m", Usage(1, 1)))

    [line] = memory.usage.jobs(0)
    assert line["about"] == "[mario]: ciao bea"
    assert line["did"] == ["web_search", "send_message"]
    assert (line["calls"], line["prompt_tokens"], line["instructions_tokens"]) == (3, 301, 120)


def test_the_list_can_be_the_dearest_or_the_latest_and_of_one_thing():
    memory = MemoryStore(":memory:")
    for at, purpose, tokens in ((10, "discord", 5), (20, "dream", 900), (30, "discord", 50)):
        memory.usage.record(Spent(Job(purpose), "m", Usage(tokens, 0)), at=at)

    def asked(**kw):
        return [job["at"] for job in memory.usage.jobs(0, **kw)]

    assert asked() == [20, 30, 10]
    assert asked(order="latest") == [30, 20, 10]
    assert asked(purpose="discord") == [30, 10]
    assert asked(limit=1) == [20]


def test_old_lines_go_but_the_count_stays():
    memory = MemoryStore(":memory:")
    memory.usage.record(Spent(Job("discord"), "m", Usage(1, 1)), at=7200)
    memory.usage.record(Spent(Job("discord"), "m", Usage(1, 1)), at=7200 + 40 * 86400)
    assert len(memory.usage.jobs(0)) == 1
    assert len(memory.usage.since(0)) == 2


def test_a_prompt_is_split_by_what_filled_it():
    parts = parts_of(1000, [
        {"role": "system", "content": "a" * 100},
        {"role": "system", "content": "recap" * 20},
        {"role": "user", "content": "c" * 100},
        {"role": "system", "content": "d" * 100},
        {"role": "user", "content": "e" * 100},
    ])
    assert parts == Parts(instructions=200, tools=0, briefing=200)
    assert parts_of(1000, []) == Parts()
    assert parts_of(1000, [{"role": "user", "content": "x"}]) == Parts()


def test_the_tools_she_is_offered_are_part_of_the_bill():
    parts = parts_of(1000, [{"role": "system", "content": "a" * 50}], [{"name": "x" * 500}])
    assert parts.tools > parts.instructions > 0
    assert parts.tools + parts.instructions <= 1000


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


@pytest.mark.parametrize("base_url, spent, cost", [
    ("https://openrouter.ai/api/v1", {"cost": 0.02}, 0.02),
    ("https://openrouter.ai/api/v1", {"cost": 0}, 0.0),
    ("https://openrouter.ai/api/v1", {}, None),
    ("https://openrouter.ai/api/v1", {"cost": 0.01, "is_byok": True,
                                      "cost_details": {"upstream_inference_cost": 0.2}}, 0.21),
    ("https://x.example/v1", {"cost": {"total": 1}}, None),
    ("https://notopenrouter.ai/v1", {"cost": 0.02}, None),
])
async def test_only_openrouter_says_what_a_call_cost(monkeypatch, base_url, spent, cost):
    from src.modules.llm.responses import ResponsesClient

    done = {"type": "response.completed", "response": {"usage": {"input_tokens": 3, **spent}}}
    wire(monkeypatch, FakeResponse(lines=[
        'data: {"type": "response.output_text.delta", "delta": "ciao"}',
        "",
        "data: " + json.dumps(done),
        "",
    ]))
    client = ResponsesClient(base_url=base_url, model_name="m", api_key="k")
    reply = await client.stream_complete([{"role": "user", "content": "hi"}],
                                         on_tool_delta=lambda *a: None)
    assert reply.usage.cost == (None if cost is None else pytest.approx(cost))


def test_costs_add_up_and_calls_nobody_priced_are_told_apart():
    memory = MemoryStore(":memory:")
    job = Job("discord")
    for cost in (0.25, None, 0.5):
        memory.usage.record(Spent(job, "m", Usage(1, 1, cost=cost)), at=7200)

    for line in (*memory.usage.since(0), *memory.usage.jobs(0)):
        assert (line["cost"], line["priced_calls"], line["calls"]) == (0.75, 2, 3)


def test_the_dearest_is_the_one_that_cost_most():
    memory = MemoryStore(":memory:")
    memory.usage.record(Spent(Job("dream"), "m", Usage(900, 0, cost=0.1)), at=10)
    memory.usage.record(Spent(Job("discord"), "m", Usage(5, 0, cost=0.9)), at=20)
    assert [job["at"] for job in memory.usage.jobs(0)] == [20, 10]


def test_a_count_from_before_prices_is_kept(tmp_path):
    path = str(tmp_path / "bea.db")
    memory = MemoryStore(path)
    memory.usage.record(Spent(Job("discord"), "m", Usage(7, 0)), at=7200)
    with memory.db.cursor() as cur:
        for table in ("token_usage", "token_jobs"):
            for column in ("cost", "priced_calls"):
                cur.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    memory.db.close()

    again = MemoryStore(path)
    again.usage.record(Spent(Job("discord"), "m", Usage(1, 0, cost=0.5)), at=7200)
    [line] = again.usage.since(0)
    assert (line["prompt_tokens"], line["cost"], line["priced_calls"], line["calls"]) == (8, 0.5, 1, 2)
    again.db.close()
