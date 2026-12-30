"""Waking her up ends the dream, instead of only opening her eyes.

The button used to leave the dream running behind her back: it finished
minutes later and emptied the window of whatever conversation she was in.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest

from src.core.brain import AIVtuberBrain
from src.core.memory.store import MemoryStore
from src.core.skills.dream.dreamer import Dreamer
from src.core.skills.dream.surface import PAGES_OWED_KEY, DreamSkill
from src.core.skills.memory.memory import MemorySkill


class Config:
    timezone = ""
    language = ""
    skills = {"memory": {"enabled": True}, "dream": {"enabled": True}}


class Model:
    """Answers at once, except for the call it is told to get stuck on."""

    def __init__(self, stuck_on=0):
        self.calls = 0
        self.stuck_on = stuck_on
        self.stuck = asyncio.Event()

    async def _answer(self, reply):
        self.calls += 1
        if self.calls == self.stuck_on:
            self.stuck.set()
            await asyncio.sleep(3600)
        return reply

    async def complete_json(self, user_input, system_prompt=None, history=None):
        return await self._answer({"title": "una sera", "self_facts": [f"fact {self.calls}"]})

    async def generate_diary(self, transcript, **about):
        return await self._answer({"diary_content": transcript, "tags": []})


class Deaf(Model):
    """A provider that swallows being cancelled."""

    async def complete_json(self, user_input, system_prompt=None, history=None):
        self.stuck.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            pass
        return {"title": "una sera"}


class Pages:
    def __init__(self):
        self.keys = []

    def written_at(self, scope, key):
        return float("inf") if key in self.keys else None

    def remember(self, *, scope_key, **_):
        self.keys.append(scope_key)


class Mind:
    def __init__(self):
        self.sleeping = False
        self.forgotten = []

    def sleep(self, reason=""):
        self.sleeping = True

    def wake(self):
        self.sleeping = False

    def forget_window(self, bridge=""):
        self.forgotten.append(bridge)


@pytest.fixture
def memory():
    store = MemoryStore(":memory:")
    store.rag = Pages()
    yield store
    store.close()


def talk(memory, session):
    for role, text in (("user", "[marco] ciao bea"), ("bea", "ciao marco")):
        memory.conversations.add(conversation_key="discord:1", role=role, content=text,
                                 display_name="marco" if role == "user" else "bea",
                                 author_identity="discord:7" if role == "user" else None,
                                 session_id=session)


def world(memory, dreams, diary):
    """The brain as far as a dream reaches: s1 is the sitting she is in."""
    history = SimpleNamespace(session_id="s1", set_session_title=lambda *a: True)
    history.create_session = lambda: setattr(history, "session_id", "s2")
    pages = MemorySkill(Config(), bus=None, expression=None, context=None)
    brain = SimpleNamespace(moving_memory=False, memory=memory, history_manager=history, consciousness=Mind(),
                            memory_skill=pages,
                            skill_registry={"memory": pages, "dream": None})
    brain.create_new_session = lambda: AIVtuberBrain.create_new_session(brain)
    brain.wake_up = lambda: AIVtuberBrain.wake_up(brain)
    pages.context = brain
    pages.initialize()
    pages.generator, pages.active = diary, True
    skill = DreamSkill(Config(), bus=None, expression=None, context=brain)
    skill.initialize()
    skill.active = True
    skill.dreamer = Dreamer(llm=dreams, history_manager=history, roster=memory.roster,
                            people=memory.people, selflore=memory.selflore,
                            recent=memory.hot, sessions=memory.sessions,
                            conversations=memory.conversations)
    brain.dream_skill = skill
    return brain


async def woken_while(brain, model):
    """Puts her to sleep, and wakes her the moment `model` gets stuck."""
    dream = asyncio.create_task(brain.dream_skill.run_dream())
    await asyncio.wait_for(model.stuck.wait(), 2)
    brain.wake_up()
    return await asyncio.wait_for(dream, 2)


def newest(memory):
    return memory.dreams.get(memory.dreams.latest(1)[0]["id"])


async def test_waking_her_ends_the_dream_and_leaves_the_conversation_alone(memory):
    talk(memory, "s1")
    model = Model(stuck_on=1)
    brain = world(memory, model, Model())

    result = await woken_while(brain, model)

    assert result == {"ok": True, "woken": True}
    assert not brain.consciousness.sleeping and brain.consciousness.forgotten == []
    assert brain.history_manager.session_id == "s1"
    assert newest(memory)["status"] == "woken"
    assert "s1" not in memory.sessions.dreamed()


async def test_what_she_had_already_concluded_is_kept(memory):
    talk(memory, "s0")
    talk(memory, "s1")
    model = Model(stuck_on=2)

    await woken_while(world(memory, model, Model()), model)

    assert memory.sessions.dreamed() == {"s0"}
    assert memory.selflore.facts() == ["fact 0"]


async def test_a_sitting_already_dreamed_is_not_gone_on_in(memory):
    """It is never read again: what is said next has to land in a new one."""
    talk(memory, "s1")
    diary = Model(stuck_on=1)
    brain = world(memory, Model(), diary)

    await woken_while(brain, diary)
    await asyncio.gather(*brain.memory_skill._writing)

    assert brain.history_manager.session_id == "s2"
    assert brain.consciousness.forgotten == []


async def test_a_page_she_was_woken_before_writing_is_written_by_the_next_dream(memory):
    talk(memory, "s0")
    talk(memory, "s1")
    diary = Model(stuck_on=1)
    brain = world(memory, Model(), diary)

    await woken_while(brain, diary)
    await asyncio.gather(*brain.memory_skill._writing)
    assert memory.rag.keys == ["s1"]

    await brain.dream_skill.run_dream()

    assert sorted(memory.rag.keys) == ["s0", "s1"]
    assert json.loads(memory.db.get_setting(PAGES_OWED_KEY)) == []


async def test_a_model_that_ignores_being_cancelled_cannot_empty_her_window(memory):
    talk(memory, "s1")
    model = Deaf()
    brain = world(memory, model, Model())

    await woken_while(brain, model)

    assert brain.consciousness.forgotten == []
    assert newest(memory)["status"] == "woken"


async def test_she_can_go_back_to_sleep_after_being_woken(memory):
    talk(memory, "s1")
    model = Model(stuck_on=1)
    brain = world(memory, model, Model())
    await woken_while(brain, model)

    result = await brain.dream_skill.run_dream()

    assert result["sessions"] == 1 and newest(memory)["status"] == "done"


async def test_waking_her_when_she_is_awake_does_nothing(memory):
    brain = world(memory, Model(), Model())
    brain.wake_up()

    await brain.dream_skill.run_dream()
    brain.wake_up()

    assert newest(memory)["status"] == "done"


async def test_a_dream_the_dashboard_asked_for_stops_with_the_skill(memory):
    talk(memory, "s1")
    model = Model(stuck_on=1)
    brain = world(memory, model, Model())
    dream = asyncio.create_task(brain.dream_skill.run_dream())
    await model.stuck.wait()

    await brain.dream_skill.stop()

    assert (await asyncio.wait_for(dream, 2))["ok"] is False
    assert newest(memory)["status"] == "interrupted"
