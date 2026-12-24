"""When something open comes back by itself: one message a day, and what a monologue may use."""

import random
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from src.core.config import BrainConfig
from src.core.memory.db import Database
from src.core.memory.store import MemoryStore
from src.core.perception.bus import PerceptionBus
from src.core.perception.types import Perception, PerceptionKind
from src.core.skills.base import SkillRegistry
from src.core.skills.idle import IdleSurface
from src.core.skills.social.social import SocialMemory
from src.core.social.agenda import AgendaRunner
from src.core.social.matters import HEADER, MANNERS
from src.core.social.nudge import NOTE, MatterNudge
from src.core.social.reach import Reach
from src.core.social.rhythm import RhythmTick
from tests.test_presence_skill import Recorder, _person

DAY, HOUR = 86400.0, 3600.0


@pytest.fixture
def memory():
    store = MemoryStore(":memory:")
    yield store
    store.close()


class World:
    """The slow clock over a real store, at a time of day we choose."""

    def __init__(self, memory, *platforms, hour=15, **rhythm):
        self.memory = memory
        today = datetime.now(timezone.utc)
        self.now = max(time.time(), today.replace(hour=hour, minute=0).timestamp()) + 3 * DAY
        self.now = datetime.fromtimestamp(self.now, timezone.utc).replace(hour=hour).timestamp()
        self.config = SimpleNamespace(
            rhythm={"enabled": True, "cross_platform": True, **rhythm},
            attention={"quiet_hours": [3, 9]}, timezone="UTC", language="",
            persona={"name": "Bea", "owner": "Ada"},
            skills={"telegram": {"owner_id": "42"}, "social_memory": {"enabled": True}})
        registry = SkillRegistry()
        for platform in platforms:
            registry.register(Recorder(platform))
        self.bus = PerceptionBus(window=0.0)
        reach = Reach(memory=memory, surfaces=registry)
        self.nudge = MatterNudge(config=self.config, memory=memory, reach=reach,
                                 clock=lambda: self.now)
        self.runner = AgendaRunner(agenda=memory.agenda, bus=self.bus, reach=reach,
                                   config=self.config, nudge=self.nudge)

    async def tick(self, after=0.0):
        self.now += after
        await self.nudge.run_once()
        self.memory.db.execute("UPDATE agenda SET created_at = due_ts WHERE done = 0")
        await self.runner.run_once(now=self.now)
        return self.bus.drain_nowait()


def chat(memory, identity="telegram:nina", key=None, content="[Nina] ciao"):
    memory.conversations.add(
        conversation_key=key or identity, role="user", content=content, author_identity=identity,
        display_name="Nina", platform=identity.split(":")[0], surface="chat:telegram")


def open_with(memory, person, *, private=True, key="telegram:nina", what="the secret song"):
    return memory.matters.keep(person, what=what, settles="she sends it", private=private,
                               conversation_key=key)


@pytest.fixture
def nina(memory):
    person = _person(memory, "Nina", "telegram:nina")
    chat(memory)
    return person


async def test_she_writes_first_where_it_was_born_and_the_line_says_nothing_of_it(memory, nina):
    open_with(memory, nina)
    world = World(memory, "telegram")
    [p] = await world.tick()
    assert p.meta["conversation_key"] == "telegram:nina" and p.meta["with_person"] == nina
    assert HEADER in p.content and "secret" not in p.content and "Nina" not in p.content


async def test_the_turn_it_opens_has_the_matter_in_front_of_her_and_only_in_private(memory, nina):
    open_with(memory, nina)
    world = World(memory, "telegram")
    [p] = await world.tick()
    social = SocialMemory(world.config, bus=None, expression=None, context=SimpleNamespace(
        memory=memory, history_manager=None, consciousness=None))
    social.initialize()
    social.active = True
    shown = social.context_for([p])
    assert "secret song" in shown and MANNERS not in shown
    on_stage = Perception(PerceptionKind.VOICE, "voice:discord", "ciao")
    assert "secret" not in (social.context_for([p, on_stage]) or "")


async def test_one_message_a_day_in_all_and_never_twice_on_the_same_one(memory, nina):
    open_with(memory, nina)
    teo = _person(memory, "Teo", "telegram:teo")
    chat(memory, "telegram:teo")
    open_with(memory, teo, key="telegram:teo")
    world = World(memory, "telegram")
    assert len(await world.tick()) == 1
    assert await world.tick(HOUR) == []
    assert len(await world.tick(DAY)) == 1      # the other one
    assert await world.tick(DAY) == []          # nobody answered: she does not insist
    assert await world.tick(3 * DAY) == []

    first, = [m for m in memory.matters.open(world.now) if m.person_id == nina]
    memory.matters.move(first.id, what="she says sunday", said_at=world.now, now=world.now)
    assert await world.tick(HOUR) == []         # too fresh
    assert len(await world.tick(DAY)) == 1


@pytest.mark.parametrize("over", [
    {"hour": 4}, {"enabled": False}])
async def test_quiet_hours_and_a_rhythm_that_is_off_hold_it_back(memory, nina, over):
    open_with(memory, nina)
    assert await World(memory, "telegram", **over).tick() == []
    assert memory.matters.open()[0].asked_at == 0


async def test_somebody_who_was_just_here_is_left_alone(memory, nina):
    open_with(memory, nina)
    world = World(memory, "telegram")
    memory.db.execute("UPDATE identities SET last_seen = ?", (world.now - HOUR,))
    assert await world.tick() == []


async def test_following_them_elsewhere_needs_the_switch(memory):
    person = _person(memory, "Nina", "telegram:nina")
    chat(memory)
    open_with(memory, person, key="stage")
    assert await World(memory, "telegram", cross_platform=False).tick() == []
    [p] = await World(memory, "telegram", cross_platform=True).tick()
    assert p.meta["conversation_key"] == "telegram:nina"


async def test_a_discord_channel_is_a_private_chat_only_when_its_lines_say_so(memory):
    person = _person(memory, "Nina", "discord:1")
    open_with(memory, person, key="discord:900")
    chat(memory, "discord:1", "discord:900", "[Nina] (discord text, channel_id=900): (discord dm")
    assert await World(memory, "discord").tick() == []
    chat(memory, "discord:1", "discord:555", "[Nina] (discord dm, channel_id=555): ciao")
    [p] = await World(memory, "discord").tick()
    assert p.meta["conversation_key"] == "discord:555"


async def test_with_no_private_chat_only_a_public_one_reaches_the_stage(memory):
    person = _person(memory, "Nina", "discord:1")
    open_with(memory, person, key="discord:900", private=True)
    assert await World(memory, "discord").tick() == []
    memory.db.execute("UPDATE matters SET private = 0")
    [p] = await World(memory, "discord").tick()
    assert p.meta["conversation_key"] == "stage" and "message_person" in p.content


async def test_an_account_wearing_the_owners_name_is_not_a_way_to_the_owner(memory):
    ada = _person(memory, "Ada", "telegram:42", "telegram:666")
    chat(memory, "telegram:666")
    open_with(memory, ada, key="telegram:666")
    assert await World(memory, "telegram").tick() == []
    chat(memory, "telegram:42")
    [p] = await World(memory, "telegram").tick()
    assert p.meta["conversation_key"] == "telegram:42"


async def test_the_agenda_she_reads_everywhere_never_lists_it(memory, nina):
    item = memory.agenda.add(NOTE, due_ts=time.time(), person_id=nina, matter_id=3)
    assert memory.agenda.render() == "" and memory.agenda.pending() == []
    assert memory.agenda.get(item) is None


async def test_one_settled_or_left_waiting_too_long_does_not_go_out(memory, nina):
    matter = open_with(memory, nina)
    world = World(memory, "telegram")
    await world.nudge.run_once()
    memory.matters.drop(matter.id)
    assert await world.runner.run_once(now=world.now) == 0

    second = open_with(memory, nina)
    memory.agenda.add(NOTE, due_ts=world.now, person_id=nina, conversation_key="telegram:nina",
                      matter_id=second.id)
    memory.db.execute("UPDATE agenda SET created_at = ?", (world.now - 2 * HOUR,))
    assert await world.runner.run_once(now=world.now) == 0
    assert memory.agenda.due(world.now) == []


async def test_the_slow_clock_sends_it_on_the_same_tick(memory, nina):
    open_with(memory, nina)
    world = World(memory, "telegram")
    world.now = time.time()
    world.config.attention["quiet_hours"] = [0, 0]
    memory.db.execute("UPDATE matters SET updated_at = updated_at - ?", (2 * DAY,))
    memory.db.execute("UPDATE identities SET last_seen = last_seen - ?", (DAY,))
    assert await RhythmTick(matters=world.nudge, agenda=world.runner).run_once() == 1


def test_an_agenda_from_before_the_matters_still_opens(tmp_path):
    path = str(tmp_path / "bea.db")
    db = Database(path).init()
    db.execute("DROP TABLE agenda")
    db.execute("CREATE TABLE agenda (id INTEGER PRIMARY KEY AUTOINCREMENT, note TEXT NOT NULL, "
               "person_id TEXT NOT NULL DEFAULT '', conversation_key TEXT NOT NULL DEFAULT '', "
               "due_ts REAL NOT NULL, created_at REAL NOT NULL, done INTEGER NOT NULL DEFAULT 0)")
    db.execute("INSERT INTO agenda (note, due_ts, created_at) VALUES ('water the plants', 1, 1)")
    db.close()
    store = MemoryStore(path)
    try:
        assert [i.note for i in store.agenda.pending()] == ["water the plants"]
    finally:
        store.close()


# --- monologues ---------------------------------------------------------------

SILENCE = Perception(PerceptionKind.IDLE, "idle", "(nothing is happening)")


def idle(memory, **block):
    config = BrainConfig()
    config.skills["monologue"].update(enabled=True, topics=["trains"], **block)
    s = IdleSurface(config, bus=None, expression=None, context=SimpleNamespace(memory=memory),
                    rng=random.Random(1))
    s.initialize()
    s.active = True
    return s


def test_a_public_matter_comes_before_anything_picked_at_random_and_then_rests(memory, nina):
    matter = open_with(memory, nina, private=False, what="she owes you ten euros")
    s = idle(memory)
    assert "ten euros" in s.context_for([SILENCE])
    assert "trains" in s.context_for([SILENCE])
    memory.matters.move(matter.id, what="she owes you twenty euros", said_at=time.time() + 1)
    assert "twenty euros" in s.context_for([SILENCE])


def test_a_private_matter_is_never_something_to_talk_about_alone(memory, nina):
    open_with(memory, nina, private=True)
    s = idle(memory)
    assert not any("song" in (s.context_for([SILENCE]) or "") for _ in range(5))


def test_starting_points_turned_off_turn_this_one_off_too(memory, nina):
    open_with(memory, nina, private=False)
    assert "song" not in idle(memory, sparks=False).context_for([SILENCE])
