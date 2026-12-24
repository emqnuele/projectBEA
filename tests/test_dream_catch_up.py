"""A night the computer was off for is made up by day.

A computer at home is off at four in the morning. She dreamt at that hour or
not at all, so whoever talked to her in the evening never got a card, a page of
the diary or a fresh window.
"""

import asyncio
import datetime
from types import SimpleNamespace

import pytest

from src.core.consciousness import Consciousness
from src.core.memory.store import MemoryStore
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.dream import surface as dream_surface
from src.core.skills.dream.surface import DreamSkill

NOW = datetime.datetime.now().astimezone().replace(hour=19, minute=0, second=0, microsecond=0)
HOUR = 3600.0


class Dreamer:
    def __init__(self, hold=False):
        self.runs = 0
        self.llm = None
        self.started = asyncio.Event()
        self.hold = hold

    async def run(self):
        self.runs += 1
        self.started.set()
        if self.hold:
            await asyncio.Event().wait()
        return {"ok": True}


class Mind:
    def __init__(self, missing=False):
        self.sleeping = False
        self.llm = SimpleNamespace(missing=missing)

    def sleep(self, reason=""):
        self.sleeping = True

    def wake(self):
        self.sleeping = False


@pytest.fixture
def memory():
    store = MemoryStore(":memory:")
    yield store
    store.close()


@pytest.fixture(autouse=True)
def seven_in_the_evening(monkeypatch):
    monkeypatch.setattr(dream_surface.time, "time", lambda: NOW.timestamp())


def said(memory, hours_ago, session="s1"):
    memory.conversations.add(conversation_key="stage", role="user", content="ciao",
                             session_id=session, ts=NOW.timestamp() - hours_ago * HOUR)


def skill(memory, dreamer, mind=None, **settings):
    config = SimpleNamespace(skills={"dream": {"enabled": True, **settings}}, language="", timezone="")
    context = SimpleNamespace(brain=None, memory=memory, consciousness=mind or Mind(),
                              skill_registry=None, history_manager=None, model_for=None)
    made = DreamSkill(config, bus=None, expression=None, context=context)
    made.initialize()
    made.active = True
    made.dreamer = dreamer
    return made


async def make_up(dream, up_for=1.0):
    await dream._make_up(NOW, 4, NOW.timestamp() - up_for * HOUR)


async def test_a_night_the_computer_was_off_for_is_made_up_once(memory):
    said(memory, hours_ago=22)
    dreamer = Dreamer()
    dream = skill(memory, dreamer)

    await make_up(dream)
    await make_up(dream)

    assert dreamer.runs == 1
    assert memory.dreams.latest(1)[0]["trigger"] == "late"


async def test_nobody_is_left_talking_to_a_sleeper(memory):
    said(memory, hours_ago=22)
    said(memory, hours_ago=0.1)
    dreamer = Dreamer()

    await make_up(skill(memory, dreamer))

    assert dreamer.runs == 0


async def test_she_does_not_fall_asleep_the_moment_she_is_opened(memory):
    said(memory, hours_ago=22)
    dreamer = Dreamer()

    await make_up(skill(memory, dreamer), up_for=0.1)

    assert dreamer.runs == 0


async def test_what_was_said_after_that_hour_waits_for_tonight(memory):
    said(memory, hours_ago=3)
    dreamer = Dreamer()

    await make_up(skill(memory, dreamer))

    assert dreamer.runs == 0


async def test_with_no_key_yet_the_night_is_not_wasted(memory):
    said(memory, hours_ago=22)
    dreamer = Dreamer()

    await make_up(skill(memory, dreamer, Mind(missing=True)))

    assert dreamer.runs == 0


async def test_speaking_to_her_ends_it_and_the_rest_waits(memory):
    said(memory, hours_ago=22)
    dreamer = Dreamer(hold=True)
    mind = Mind()
    dream = skill(memory, dreamer, mind)
    going = asyncio.create_task(make_up(dream))
    await dreamer.started.wait()
    assert dream.light

    mind.surfaces = SimpleNamespace(get=lambda name: dream)
    Consciousness._end_light_sleep(mind)
    assert mind.sleeping is False
    await going

    assert dream._missed_night(NOW, 4) is not None
    assert dream.light is False


async def test_a_dream_at_her_own_hour_is_not_ended_by_a_word(memory):
    dreamer = Dreamer(hold=True)
    mind = Mind()
    dream = skill(memory, dreamer, mind)
    going = asyncio.create_task(dream.run_dream(trigger="night"))
    await dreamer.started.wait()

    mind.surfaces = SimpleNamespace(get=lambda name: dream)
    Consciousness._end_light_sleep(mind)

    assert mind.sleeping is True
    dream.wake_up()
    await going


@pytest.mark.parametrize("interrupt, trigger, ends", [
    ("never", "late", False), ("never", "night", False),
    ("daytime", "late", True), ("daytime", "night", False), ("daytime", "herself", False),
    ("always", "late", True), ("always", "night", True), ("always", "herself", True),
])
async def test_which_dreams_a_word_ends_is_the_owners_choice(memory, interrupt, trigger, ends):
    dreamer = Dreamer(hold=True)
    mind = Mind()
    dream = skill(memory, dreamer, mind, interrupt=interrupt)
    going = asyncio.create_task(dream.run_dream(trigger=trigger))
    await dreamer.started.wait()

    mind.surfaces = SimpleNamespace(get=lambda name: dream)
    Consciousness._end_light_sleep(mind)

    assert mind.sleeping is not ends
    dream.wake_up()
    assert (await going)["woken"] is True


async def cut_short(dream, dreamer, memory, trigger="night"):
    going = asyncio.create_task(dream.run_dream(trigger=trigger))
    await dreamer.started.wait()
    # everything was read: what is left is what comes after the reading
    memory.sessions.mark_dreamed("s1")
    dream._mark_dreamed_tonight(NOW.date())
    dream.wake_up()
    await going
    dreamer.hold = False


async def test_what_a_dream_left_is_finished_even_with_nothing_left_to_read(memory):
    said(memory, hours_ago=22)
    dreamer = Dreamer(hold=True)
    dream = skill(memory, dreamer)
    await cut_short(dream, dreamer, memory)
    dream._woken_at -= HOUR

    await make_up(dream)
    await make_up(dream)

    assert dreamer.runs == 2


async def test_woken_from_the_dashboard_she_does_not_fall_back_asleep_at_once(memory):
    said(memory, hours_ago=22)
    dreamer = Dreamer(hold=True)
    dream = skill(memory, dreamer)
    await cut_short(dream, dreamer, memory)

    await make_up(dream)

    assert dreamer.runs == 1


async def test_finishing_a_dream_keeps_what_was_said_since_she_was_woken(memory):
    said(memory, hours_ago=22)
    dreamer = Dreamer(hold=True)
    mind = Mind()
    forgotten = []
    mind.forget_window = forgotten.append
    dream = skill(memory, dreamer, mind)
    await cut_short(dream, dreamer, memory)

    await dream.run_dream(trigger="late")
    assert forgotten == []
    await dream.run_dream(trigger="night")
    assert forgotten == [""]


def test_only_a_person_counts_as_speaking():
    someone = Perception(kind=PerceptionKind.CHAT, surface="chat:ui", content="ciao",
                         author=Author(platform="web", native_id="1", display_name="maria"))
    nobody = Perception(kind=PerceptionKind.GAME, surface="minecraft", content="it rains")

    assert Consciousness._spoken_to([nobody, someone])
    assert not Consciousness._spoken_to([nobody])
