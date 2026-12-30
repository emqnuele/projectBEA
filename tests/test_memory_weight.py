"""Not every memory counts the same, and what matters comes to mind by itself."""

import random
import time
from types import SimpleNamespace

import pytest

from src.core.config import BrainConfig
from src.core.memory import curation
from src.core.memory.store import MemoryStore
from src.core.memory.weight import ORDINARY, STARRED, lasts, strength, weighed
from src.core.perception.types import Perception, PerceptionKind
from src.core.skills.idle import IdleSurface
from src.core.skills.memory.memory import MemorySkill
from tests.test_rag import WordEmbedder

DAY = 86400.0
SILENCE = Perception(PerceptionKind.IDLE, "idle", "(nothing is happening)")


@pytest.fixture
def memory():
    m = MemoryStore(":memory:", embedder=WordEmbedder())
    yield m
    m.close()


@pytest.fixture
def skill(memory):
    s = MemorySkill(BrainConfig(), bus=None, expression=None,
                    context=SimpleNamespace(memory=memory))
    s.initialize()
    s.active = True
    return s


def page(memory, text, days, weight=ORDINARY, scope="diary", key=""):
    return memory.rag.remember(scope=scope, scope_key=key or text, text=text, source="bea",
                               created_at=time.time() - days * DAY, importance=weight)


@pytest.mark.parametrize("said, weight", [
    (1, 0.2), (3, ORDINARY), ("4", 0.75), (5, 0.95), (99, 0.95), (-3, 0.2),
    (0, ORDINARY), (None, ORDINARY), ("molto", ORDINARY), ([], ORDINARY), (float("inf"), ORDINARY),
])
def test_a_model_s_number_is_read_with_care(said, weight):
    assert weighed(said) == weight


def test_what_comes_back_holds_on_longer():
    assert strength(ORDINARY, 0) == ORDINARY < strength(ORDINARY, 5) <= 0.75
    assert lasts(ORDINARY) == 1.0 and lasts(1.0) == 4.0


def test_between_two_like_pages_the_one_that_mattered(memory):
    page(memory, "minecraft con marco, serata qualunque", 20, 0.2)
    page(memory, "minecraft con marco, primo drago ucciso", 30, 0.95)
    assert "drago" in memory.rag.recall_split("minecraft marco", scope="diary")[1][0].text


def test_it_never_beats_the_right_answer(memory):
    page(memory, "minecraft con marco tutta la notte", 200, 0.35)
    page(memory, "la prima donazione della sua vita", 1, 1.0)
    assert "minecraft" in memory.rag.recall_split("minecraft marco notte", scope="diary")[1][0].text


def test_it_is_counted_once_a_day(memory, skill):
    kept = page(memory, "pizza da Gino con nico", 3)
    for _ in range(3):
        assert "Gino" in skill.retrieve_context("pizza Gino")

    def count():
        return memory.db.scalar("SELECT recalled FROM memories WHERE id = ?", (kept,))
    assert count() == 1
    memory.db.execute("UPDATE memories SET recalled_at = recalled_at - 90000")
    skill.retrieve_context("pizza Gino")
    assert count() == 2


def test_a_date_says_how_long_ago(memory, skill):
    page(memory, "pizza da Gino con nico", 3)
    assert ", 3 days ago] pizza" in skill.retrieve_context("pizza Gino")
    assert skill._when(time.time()).endswith("today") and "13 months" in skill._when(time.time() - 395 * DAY)
    assert skill._when(float("nan")) == "unknown"


def test_a_starred_page_stays_starred(memory, skill):
    kept = page(memory, "una serata", 1, key="s1")
    curation.star_memory(memory, kept, True)
    kept = curation.edit_memory(memory, kept, "una serata bellissima")
    skill._save_diary("s1", {"diary_content": "una serata bellissima, riscritta"})
    (row,) = curation.list_memories(memory, scope="diary")["items"]
    assert row["importance"] == STARRED and "riscritta" in row["text"]
    curation.star_memory(memory, row["id"], False)
    assert curation.list_memories(memory, scope="diary")["items"][0]["importance"] == ORDINARY
    with pytest.raises(curation.NotFound):
        curation.star_memory(memory, 999, True)


# --- alone ------------------------------------------------------------------


def alone(memory):
    config = BrainConfig()
    config.skills["monologue"].update(enabled=True)
    s = IdleSurface(config, bus=None, expression=None, context=SimpleNamespace(memory=memory),
                    rng=random.Random(2))
    s.initialize()
    s.active = True
    return s


def test_memories_come_back_to_her_in_a_silence(memory):
    now = time.time()
    page(memory, "la prima donazione, da nico", 40, 0.95)
    page(memory, "nico ha raccontato del cane", 9, scope="moment")
    page(memory, "una cosa di stamattina", 0.1, scope="moment")
    page(memory, "il compleanno sul tetto", 365, scope="event")
    memory.db.execute("INSERT INTO events (what, starts_at, ends_at, created_at, updated_at) "
                      "VALUES ('il concerto', ?, ?, 0, 0)", (now + 2 * DAY, now + 2.2 * DAY))
    s = alone(memory)
    told = "\n".join(filter(None, (s.context_for([SILENCE]) for _ in range(12))))
    for part in ("donazione", "cane", "tetto", "concerto", "Something coming up: in 2 days"):
        assert part in told
    assert "stamattina" not in told
    assert memory.db.scalar("SELECT recalled FROM memories WHERE text LIKE '%donazione%'") == 1


def test_a_drawer_that_breaks_leaves_the_others(memory):
    page(memory, "la prima donazione, da nico", 40)
    memory.db.execute("DROP TABLE event_people")
    memory.db.execute("DROP TABLE events")
    assert "donazione" in alone(memory).context_for([SILENCE])
