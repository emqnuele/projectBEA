"""What she did in her sleep can be read in the morning.

A dream kept nothing of itself but its date: whatever it concluded went into
her memory unannounced, and a dream that failed looked the same as one that
found nothing to do.
"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src.core.events import EventManager
from src.core.memory.store import MemoryStore
from src.core.skills.dream.dreamer import Dreamer
from src.core.skills.dream.surface import DreamSkill
from src.web.routers.dreams import get_dream, list_dreams

EVENING = {
    "title": "La patch di marco",
    "carry_over": "marco is waiting for the patch",
    "self_facts": ["She lost a bet with marco"],
    "people": [{"name": "marco", "facts": ["Waits for the patch"], "attitude": "fond of him"}],
    "conversations": [{"key": "telegram:55", "recap": "They talked about the patch."}],
    "hot_facts": [{"text": "the patch is out tomorrow", "ttl_days": 2}],
    "profile": {"birthday": "03-14"},
}


class Config:
    timezone = ""
    language = ""
    skills = {"dream": {"enabled": True}}


class LLM:
    def __init__(self, reply=EVENING):
        self.reply = reply

    async def complete_json(self, user_input, system_prompt=None, history=None):
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply


class Stuck:
    """Never answers, as a provider sometimes does."""

    async def complete_json(self, *args, **kwargs):
        await asyncio.sleep(3600)


@pytest.fixture
def memory():
    store = MemoryStore(":memory:")
    yield store
    store.close()


def talk(memory, session="s1"):
    memory.roster.record(identity="telegram:7", display_name="marco", platform="telegram",
                         session_id=session, is_1on1=True)
    for role, text in (("user", "[marco] ciao bea"), ("bea", "ciao marco")):
        memory.conversations.add(conversation_key="telegram:55", role=role, content=text,
                                 display_name="marco" if role == "user" else "bea",
                                 author_identity="telegram:7" if role == "user" else None,
                                 session_id=session)


def sleeper(memory, llm):
    """The dream skill over a real store, and the feed it talks to."""
    history = SimpleNamespace(session_id="s1", set_session_title=lambda *a: True)
    context = SimpleNamespace(memory=memory, history_manager=history, consciousness=None,
                              skill_registry=None, event_manager=EventManager())
    skill = DreamSkill(Config(), bus=None, expression=None, context=context)
    skill.initialize()
    skill.active = True
    skill.dreamer = Dreamer(llm=llm, history_manager=history, roster=memory.roster,
                            people=memory.people, selflore=memory.selflore,
                            recent=memory.hot, sessions=memory.sessions,
                            conversations=memory.conversations)
    return skill


def newest(memory):
    return memory.dreams.get(memory.dreams.latest(1)[0]["id"])


def steps(dream, kind):
    return [s["data"] for s in dream["steps"] if s["kind"] == kind]


async def test_a_dream_keeps_what_it_concluded(memory):
    talk(memory)

    await sleeper(memory, LLM()).run_dream()

    dream = newest(memory)
    assert dream["status"] == "done" and dream["ended_at"] >= dream["started_at"]
    assert dream["titles"] == ["La patch di marco"]
    assert dream["counts"]["sittings"] == 1 and dream["counts"]["self_facts"] == 1
    assert steps(dream, "reading")[0]["rooms"] == [
        {"key": "telegram:55", "with": ["marco"], "lines": 2}]
    marco, = steps(dream, "person")
    assert marco["new_card"] and marco["learned"] == ["Waits for the patch"]
    assert marco["attitude"] == "fond of him"
    assert steps(dream, "carry_over")[0]["text"] == "marco is waiting for the patch"
    assert steps(dream, "profile") == [{"session": "s1", "key": "birthday", "value": "03-14"}]
    assert steps(dream, "hot_fact")[0]["text"] == "the patch is out tomorrow"


async def test_a_recap_with_nowhere_to_keep_it_says_so(memory):
    talk(memory)

    await sleeper(memory, LLM()).run_dream()

    assert steps(newest(memory), "recap")[0]["kept"] is False


async def test_what_she_already_knew_is_not_counted_as_new(memory):
    talk(memory)
    memory.selflore.append_fact("She lost a bet with marco")

    await sleeper(memory, LLM()).run_dream()

    dream = newest(memory)
    assert steps(dream, "self_fact")[0]["new"] is False
    assert dream["counts"]["self_facts"] == 0


async def test_a_card_says_what_is_not_true_any_more(memory):
    talk(memory)
    card = memory.people.create_from_entry(memory.roster.get("telegram:7"))
    old = memory.people.add_fact(card.person_id, "Lives in Rome")
    for n in range(20):
        memory.people.add_fact(card.person_id, f"fact {n}")
    reply = {**EVENING, "people": [
        {"name": "marco", "facts": [{"fact": "Moved to Oslo", "instead_of": [old]}]}]}

    await sleeper(memory, LLM(reply)).run_dream()

    marco, = steps(newest(memory), "person")
    assert marco["forgot"] == ["Lives in Rome"] and not marco["new_card"]
    assert len(memory.people.get(card.person_id).facts) == 21


async def test_someone_without_a_card_is_still_mentioned(memory):
    talk(memory)
    reply = {**EVENING, "people": [{"name": "luca", "facts": ["Plays drums"], "attitude": ""}]}

    await sleeper(memory, LLM(reply)).run_dream()

    luca, = steps(newest(memory), "person")
    assert luca["card"] is None and luca["learned"] == ["Plays drums"]


async def test_a_dream_with_nothing_to_read_is_on_record_too(memory):
    await sleeper(memory, LLM()).run_dream()

    dream = newest(memory)
    assert dream["status"] == "done"
    assert not any(dream["counts"].values())


async def test_a_sitting_the_model_failed_on_says_why(memory):
    talk(memory)

    await sleeper(memory, LLM(RuntimeError("no quota left"))).run_dream()

    trouble, = steps(newest(memory), "unusable")
    assert trouble["why"] == "RuntimeError: no quota left" and not trouble["given_up"]


async def test_a_dream_that_could_not_run_says_what_is_missing(memory):
    skill = sleeper(memory, LLM())
    skill.dreamer = None

    await skill.run_dream()

    dream = newest(memory)
    assert dream["status"] == "failed" and "model" in dream["error"]


async def test_a_dream_cut_short_is_not_left_running(memory):
    talk(memory)
    task = asyncio.create_task(sleeper(memory, Stuck()).run_dream())
    await asyncio.sleep(0.01)
    assert newest(memory)["status"] == "running"

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert newest(memory)["status"] == "interrupted"


async def test_a_dream_a_crash_left_open_is_closed_at_the_next_start(memory):
    dream = memory.dreams.begin()
    skill = sleeper(memory, LLM())

    await skill.start()
    await skill.stop()

    assert memory.dreams.get(dream)["status"] == "interrupted"


async def test_the_feed_hears_every_step_as_it_happens(memory):
    talk(memory)
    skill = sleeper(memory, LLM())

    await skill.run_dream()

    heard = [e for e in skill.context.event_manager.get_events(100) if e["source"] == "dream"]
    dream = newest(memory)
    assert [e["message"] for e in heard[:-1]] == [s["line"] for s in dream["steps"]]
    assert {e["metadata"]["dream"] for e in heard} == {dream["id"]}
    assert heard[-1]["metadata"]["kind"] == "done"


async def test_a_record_that_cannot_be_written_does_not_stop_the_dream(memory):
    talk(memory)
    memory.db.execute("DROP TABLE dream_steps")

    result = await sleeper(memory, LLM()).run_dream()

    assert result["ok"] and "She lost a bet with marco" in memory.selflore.facts()


def test_dreams_are_listed_newest_first_and_a_page_at_a_time(memory):
    brain = SimpleNamespace(memory=memory)
    ids = [memory.dreams.begin() for _ in range(3)]

    first = list_dreams(limit=2, before=None, brain=brain)["dreams"]
    rest = list_dreams(limit=2, before=first[-1]["id"], brain=brain)["dreams"]

    assert [d["id"] for d in first + rest] == ids[::-1]
    with pytest.raises(HTTPException):
        get_dream(99, brain=brain)
