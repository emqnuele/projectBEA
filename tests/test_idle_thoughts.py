"""Filling a silence: how long, how many times, and what about."""

import asyncio
import random
from types import SimpleNamespace

import pytest

from src.core.config import BrainConfig
from src.core.memory.store import MemoryStore
from src.core.perception.types import Perception, PerceptionKind
from src.core.skills.idle import IdleSurface
from tests.test_broken_context import _mind

SILENCE = Perception(PerceptionKind.IDLE, "idle", "(nothing is happening)")
HELLO = Perception(PerceptionKind.CHAT, "chat:ui", "ciao")
HEARTBEAT = Perception(PerceptionKind.GAME, "game:mc", "", meta={"noise": True})


@pytest.fixture
def memory():
    store = MemoryStore(":memory:")
    yield store
    store.close()


def idle(memory=None, **block) -> IdleSurface:
    config = BrainConfig()
    config.skills["monologue"].update(enabled=True, **block)
    s = IdleSurface(config, bus=None, expression=None, context=SimpleNamespace(memory=memory),
                    rng=random.Random(1))
    s.initialize()
    s.active = True
    return s


def test_the_wait_set_for_it_is_the_wait_she_keeps():
    assert idle().patience(240.0) == 240.0
    assert idle(interval_seconds=30).patience(240.0) == 30.0


def test_she_stops_talking_to_an_empty_room_until_something_happens():
    s = idle(in_a_row=2)
    for _ in range(2):
        assert s.patience(60.0) == 60.0
        s.filling()
    assert s.patience(60.0) is None
    s.noticed([HEARTBEAT])
    assert s.patience(60.0) is None
    s.noticed([HELLO])
    assert s.patience(60.0) == 60.0


def test_she_goes_on_about_what_her_owner_picked():
    assert "le ferrari" in idle(topics=["le ferrari"]).context_for([SILENCE])


def test_she_is_not_handed_the_same_thing_twice_running():
    s = idle(topics=["a", "b", "c"])
    assert len({s.context_for([SILENCE]) for _ in range(3)}) == 3
    assert s.context_for([SILENCE]) is None


def test_somebody_talking_is_not_a_moment_to_change_subject():
    s = idle(topics=["le ferrari"])
    assert s.context_for([SILENCE, HELLO]) is None
    assert s.context_for([]) is None


def test_a_secret_note_is_never_something_to_say_out_loud(memory):
    for key, text in (("shared", "la pizza si ordina da Gino"), ("secret:discord:1", "odia la pizza")):
        memory.db.execute("INSERT INTO memories (scope, scope_key, text, source, created_at) "
                          "VALUES ('note', ?, ?, 'bea', 0)", (key, text))
    memory.selflore.append_fact("ha paura dei piccioni")
    s = idle(memory)
    told = "\n".join(filter(None, (s.context_for([SILENCE]) for _ in range(5))))
    assert "Gino" in told and "piccioni" in told and "odia" not in told
    assert idle(memory, sparks=False).context_for([SILENCE]) is None


async def test_the_loop_stops_paying_for_thoughts_nobody_hears():
    s = idle(interval_seconds=0.01, in_a_row=2)
    mind = _mind(s)
    turns = []

    async def turn(batch):
        turns.append(batch)
        return False

    mind._run_turn = turn
    await mind.start()
    s.active = True
    try:
        for _ in range(20):
            await asyncio.sleep(0.01)
        assert len(turns) == 2
        mind.bus.put(HELLO)
        for _ in range(20):
            await asyncio.sleep(0.01)
        assert len(turns) == 5  # what was said, and two more silences
    finally:
        await mind.stop()
