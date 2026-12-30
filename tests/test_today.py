"""The morning, remembered in the evening."""

from types import SimpleNamespace

import pytest

from src.core.config import BrainConfig
from src.core.memory.store import MemoryStore
from src.core.memory.today import MAX_TRIES, QUIET_SECONDS, REST_SECONDS, DayKeeper
from src.core.skills.memory.memory import MemorySkill
from tests.fakes import FakeLLMClient
from tests.test_rag import WordEmbedder

NOW = 1_800_000_000.0
SAID = {"moments": [{"text": "Marco ti ha raccontato che il gatto Oreo si è perso", "weight": 4}],
        "events": [{"event": 0, "what": "cercare Oreo", "day": "2099-01-01", "who": ["marco"]}]}


class World:
    def __init__(self, *answers, **block):
        self.memory = MemoryStore(":memory:", embedder=WordEmbedder())
        self.config = BrainConfig()
        self.config.skills["memory"].update(block)
        self.now = NOW
        self.llm = FakeLLMClient(json_script=list(answers))
        self.keeper = DayKeeper(llm=self.llm, memory=self.memory, config=self.config,
                                clock=lambda: self.now)
        self.memory.sessions.record("s1", NOW - 9999)

    def talk(self, n, text="parliamo del gatto", session="s1"):
        for i in range(n):
            self.memory.conversations.add(
                conversation_key="telegram:7", role="bea" if i % 2 else "user",
                content=f"{text} {i}", platform="telegram", session_id=session,
                author_identity=None if i % 2 else "telegram:7", display_name="marco")
        self.memory.db.execute("UPDATE messages SET ts = ? WHERE ts > ?", (self.now, NOW + 1e6))
        self.memory.db.execute("UPDATE messages SET ts = ? WHERE ts < ?", (self.now, NOW - 1e6))

    async def later(self, seconds):
        self.now += seconds
        return await self.keeper.run_once()


@pytest.fixture
def world(request):
    made = []

    def build(*answers, **block):
        made.append(World(*answers, **block))
        return made[-1]
    yield build
    for w in made:
        w.memory.close()


async def test_a_conversation_that_ended_is_kept(world):
    w = world(SAID)
    w.talk(10)
    assert await w.later(5) == 0 and not w.llm.json_calls  # still going on
    assert await w.later(QUIET_SECONDS) == 1
    row = w.memory.db.query_one("SELECT * FROM memories WHERE scope = 'moment'")
    assert row["scope_key"] == "s1" and row["importance"] == 0.75 and row["created_at"] == NOW
    (event,) = w.memory.events.open()
    assert event.source == "day" and event.people == ("marco",)
    # nothing new: nothing asked
    assert await w.later(99999) == 0 and len(w.llm.json_calls) == 1


async def test_a_long_one_is_gone_over_while_it_goes_on(world):
    w = world(SAID, {"moments": ["Marco ha ritrovato il gatto Oreo in garage"]})
    w.talk(45)
    assert await w.later(1) == 1
    w.talk(45, "adesso di altro")
    assert await w.later(5) == 0  # it was just looked at
    assert await w.later(REST_SECONDS) == 1
    asked = w.llm.json_calls[1]
    assert "BEFORE:" in asked and asked.count("parliamo del gatto") == 8
    assert "cercare Oreo" in asked


async def test_a_few_words_are_not_worth_a_look(world):
    w = world(SAID)
    w.talk(4)
    assert await w.later(99999) == 0 and not w.llm.json_calls


@pytest.mark.parametrize("off", [{"during_day": False}, {"enabled": False}])
async def test_it_can_be_turned_off(world, off):
    w = world(SAID, **off)
    w.talk(50)
    assert await w.later(99999) == 0 and not w.llm.json_calls


async def test_an_unusable_answer_is_tried_again_and_then_left(world):
    w = world(*[None] * MAX_TRIES, SAID)
    w.talk(50)
    for _ in range(MAX_TRIES):
        assert await w.later(REST_SECONDS) == 0
    assert await w.later(REST_SECONDS) == 0 and len(w.llm.json_calls) == MAX_TRIES


@pytest.mark.parametrize("answer", [
    {"moments": "x"}, {"moments": [None, 3, {"text": ""}, {"weight": 2}], "events": "no"},
    {"moments": [], "events": [None, {"what": ""}, {"event": {}, "what": []}]},
])
async def test_a_poor_answer_keeps_nothing(world, answer):
    w = world(answer)
    w.talk(50)
    assert await w.later(1) == 0
    assert w.memory.rag.count() == 0


async def test_a_moment_comes_back_once_it_left_the_window(world):
    w = world(SAID)
    w.talk(50)
    await w.later(1)
    began = [NOW - 100]
    skill = MemorySkill(w.config, bus=None, expression=None, context=SimpleNamespace(
        memory=w.memory, consciousness=SimpleNamespace(
            sliding_window=SimpleNamespace(began_at=lambda: began[0]))))
    skill.initialize()
    assert "Oreo" not in skill.retrieve_context("il gatto Oreo")
    began[0] = NOW + 100
    assert "Oreo si è perso" in skill.retrieve_context("il gatto Oreo")
