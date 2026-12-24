"""What she writes down on purpose, who it comes back in front of, and finding what was said."""

import time
from types import SimpleNamespace

import pytest

from src.core.config import BrainConfig
from src.core.memory.store import MemoryStore
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.memory.memory import MemorySkill
from src.core.skills.social.social import SocialMemory
from tests.test_rag import WordEmbedder


def said(text, platform="discord", who="1", dm=False, owner=False) -> Perception:
    return Perception(PerceptionKind.CHAT, "chat:ui" if owner else f"chat:{platform}", text,
                      meta={"is_dm": dm},
                      author=Author(platform="ui" if owner else platform, native_id=who,
                                    display_name=f"user{who}", is_owner=owner))


@pytest.fixture
def memory():
    store = MemoryStore(":memory:", embedder=WordEmbedder())
    yield store
    store.close()


@pytest.fixture
def skill(memory):
    s = MemorySkill(BrainConfig(), bus=None, expression=None, context=SimpleNamespace(
        memory=memory, consciousness=SimpleNamespace(turn_batch=[])))
    s.initialize()
    s.active = True
    return s


def asked(skill, *batch):
    skill.context.consciousness.turn_batch = list(batch)
    return skill


async def use(skill, name, **kwargs):
    return await next(t for t in skill.tools() if t.name == name).handler(**kwargs)


async def test_a_note_comes_back_when_it_matters(skill):
    await use(skill, "keep_note", note="la pizza si ordina sempre da Gino")
    told = skill.context_for([said("che pizza prendiamo stasera, idee?")])
    assert "NOTES YOU KEPT" in told and "da Gino" in told
    assert skill.context_for([said("parliamo di musica stasera")]) is None


async def test_the_same_note_twice_is_one_note(skill, memory):
    await use(skill, "keep_note", note="la pizza si ordina da Gino")
    assert "already" in await use(skill, "keep_note", note="la pizza si ordina da Gino")
    assert memory.rag.count("note") == 1


async def test_a_secret_only_comes_back_to_the_one_who_told_it(skill):
    luca = said("la pizza la odio, non dirlo", who="1", dm=True)
    asked(skill, luca)
    assert "Written down" in await use(skill, "keep_note", note="odia la pizza in segreto", secret=True)

    assert "segreto" in skill.context_for([said("pizza?", who="1", dm=True)])
    assert skill.context_for([said("pizza?", who="1")]) is None
    assert skill.context_for([said("pizza?", who="2", dm=True)]) is None
    assert skill.context_for([said("pizza?", who="1", dm=True), said("pizza?", who="2", dm=True)]) is None
    assert "segreto" not in await use(asked(skill, said("pizza?", who="2")), "search_memory", query="pizza")


async def test_a_secret_told_in_company_is_not_kept_as_one(skill, memory):
    asked(skill, said("pizza", who="1"))
    assert (await use(skill, "keep_note", note="odia la pizza in segreto", secret=True)).startswith("FAILED")
    assert memory.rag.count("note") == 0


async def test_nobody_can_have_somebody_elses_secret_thrown_away(skill, memory):
    asked(skill, said("x", who="1", dm=True))
    await use(skill, "keep_note", note="odia la pizza in segreto", secret=True)
    number = memory.db.scalar("SELECT id FROM memories")

    asked(skill, said("x", who="2", dm=True))
    assert (await use(skill, "drop_note", note=number)).startswith("FAILED")
    asked(skill, said("x", who="1", dm=True))
    assert "Thrown away" in await use(skill, "drop_note", note=number)
    assert memory.rag.count("note") == 0


async def test_dropping_a_note_never_takes_a_diary_page(skill, memory):
    page = memory.rag.remember(scope="diary", scope_key="s1", text="oggi pizza", source="bea")
    assert (await use(skill, "drop_note", note=page)).startswith("FAILED")
    assert memory.rag.count("diary") == 1


async def test_how_much_comes_back_is_the_owners_to_set(skill):
    for i in range(5):
        await use(skill, "keep_note", note=f"la pizza numero {i}")
    assert skill.context_for([said("pizza?")]).count("la pizza numero") == 3
    skill.config.skills["memory"]["notes_shown"] = 1
    assert skill.context_for([said("pizza?")]).count("la pizza numero") == 1


# --- looking for it ----------------------------------------------------------


@pytest.fixture
def talked(memory):
    memory.roster.record(identity="discord:1", display_name="Marco", platform="discord")
    memory.roster.record(identity="discord:2", display_name="Luca", platform="discord")
    for identity, name, text in (("discord:1", "Marco", "il gatto dorme"),
                                 ("discord:2", "Luca", "il gatto mangia")):
        memory.conversations.add(conversation_key="discord:9", role="user", content=text,
                                 platform="discord", author_identity=identity, display_name=name)
    memory.db.execute("INSERT INTO messages (conversation_key, author_identity, display_name, role, "
                      "content, ts) VALUES ('discord:9', 'discord:1', 'Marco', 'user', 'il gatto era cucciolo', ?)",
                      (time.time() - 30 * 86400,))


def test_she_can_look_for_what_one_person_said(skill, talked):
    found = skill.search("gatto", said_by="marco")
    assert "dorme" in found and "cucciolo" in found and "mangia" not in found


def test_she_can_look_at_the_last_few_days_without_a_word_to_look_for(skill, talked):
    found = skill.search("", said_by="Marco", days=7)
    assert "dorme" in found and "cucciolo" not in found
    assert "few words" in skill.search("")


def test_looking_for_what_a_stranger_said_says_so(skill, talked):
    assert "don't know anyone" in skill.search("gatto", said_by="nessuno")


def test_narrowing_a_search_never_opens_a_private_room(skill, memory, talked):
    memory.conversations.add(conversation_key="discord:dm", role="user", content="il gatto segreto",
                             platform="discord", author_identity="discord:1", display_name="Marco")
    assert "segreto" not in skill.search("gatto", said_by="Marco", readers={"discord:2"})
    assert "segreto" in skill.search("gatto", said_by="Marco", readers={"discord:1"})


# --- who it was --------------------------------------------------------------


def test_she_can_find_who_it_was_from_what_she_knows(memory):
    s = SocialMemory(BrainConfig(), bus=None, expression=None, context=SimpleNamespace(memory=memory))
    s.initialize()
    s.active = True
    s._tool_remember_person("Marco", "suona il basso in una band")
    s._tool_remember_person("Luca", "ha un gatto rosso")
    find = next(t for t in s.tools() if t.name == "find_people").handler
    assert "Marco" in find(about="chi suona il basso") and "Luca" not in find(about="basso")
    assert "Nobody" in find(about="astronave")
    assert find(about="?").startswith("FAILED")
