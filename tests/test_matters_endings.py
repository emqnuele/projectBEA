"""How a matter ended comes back later, in front of whoever could have heard it end."""

from types import SimpleNamespace

import pytest

from src.core.config import BrainConfig
from src.core.memory import curation
from src.core.memory.matters import OUTCOME_SCOPE, outcome_key
from src.core.memory.store import MemoryStore
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.memory.memory import OUTCOME_HEADER, MemorySkill
from tests.test_rag import WordEmbedder

ENDING = "she owed you a song about trains: she sent it on friday"


@pytest.fixture
def memory():
    store = MemoryStore(":memory:", embedder=WordEmbedder())
    yield store
    store.close()


@pytest.fixture
def nina(memory):
    entry = memory.roster.record(identity="telegram:1", display_name="Nina", platform="telegram")
    return memory.people.create_from_entry(entry).person_id


@pytest.fixture
def skill(memory):
    s = MemorySkill(BrainConfig(), bus=None, expression=None, context=SimpleNamespace(
        memory=memory, consciousness=SimpleNamespace(turn_batch=[])))
    s.initialize()
    s.active = True
    return s


def said(text="remember that song about trains", who="1", surface="chat:telegram", **meta):
    return Perception(PerceptionKind.CHAT, surface, text,
                      meta={"conversation_key": "telegram:1" if meta.get("is_dm") else "telegram:-9",
                            **meta},
                      author=Author("telegram", who, "Nina" if who == "1" else "Teo"))


def end(memory, person, private):
    memory.rag.remember(scope=OUTCOME_SCOPE, scope_key=outcome_key(person, private),
                        text=ENDING, who="Nina")


def told(skill, *batch):
    return OUTCOME_HEADER in (skill.context_for(list(batch)) or "")


def test_a_private_ending_comes_back_only_alone_with_them(memory, skill, nina):
    end(memory, nina, private=True)
    dashboard = Perception(PerceptionKind.CHAT, "chat:ui", "that song of nina about trains",
                           author=Author("ui", "user", "Ada", is_owner=True))
    call = Perception(PerceptionKind.VOICE, "voice:discord", "that song about trains",
                      meta={"alone_with_speaker": True}, author=Author("telegram", "1", "Nina"))
    assert told(skill, said(is_dm=True))
    for batch in ([said()], [said(who="2", is_dm=True)], [dashboard], [call],
                  [said(is_dm=True), said(who="2")]):
        assert not told(skill, *batch), batch


def test_a_public_ending_comes_back_when_they_are_there_or_named(memory, skill, nina):
    end(memory, nina, private=False)
    assert told(skill, said())
    assert told(skill, said("did Nina ever send that song about trains", who="2"))
    assert not told(skill, said(who="2"))


async def test_searching_her_memory_keeps_the_same_secrets(memory, skill, nina):
    end(memory, nina, private=True)
    search = next(t for t in skill.tools() if t.name == "search_memory").handler
    skill.context.consciousness.turn_batch = [said()]
    assert ENDING not in await search(query="nina song trains")
    skill.context.consciousness.turn_batch = [said(is_dm=True)]
    assert ENDING in await search(query="nina song trains")


def test_nobody_files_an_ending_by_hand(memory):
    with pytest.raises(ValueError):
        curation.add_memory(memory, scope=OUTCOME_SCOPE, text=ENDING)
    assert curation.list_memories(memory, scope=OUTCOME_SCOPE)["total"] == 0
