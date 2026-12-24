"""What she promised for later: when it comes back, where, and that it is never lost."""

import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from src.core.memory.db import Database
from src.core.memory.store import MemoryStore
from src.core.perception.bus import PerceptionBus
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.base import SkillRegistry
from src.core.social.agenda import DAILY, WEEKDAYS, WEEKLY, AgendaRunner, next_time
from src.core.social.reach import Reach
from src.core.social.rhythm import RhythmTick
from src.core.timeline import moment
from tests.test_presence_skill import Recorder, _person, call, skill

ROME = ZoneInfo("Europe/Rome")


@pytest.fixture
def memory():
    store = MemoryStore(":memory:")
    yield store
    store.close()


def runner(memory, *platforms):
    registry = SkillRegistry()
    for platform in platforms:
        registry.register(Recorder(platform))
    bus = PerceptionBus(window=0.0)
    return AgendaRunner(agenda=memory.agenda, bus=bus,
                        reach=Reach(memory=memory, surfaces=registry)), bus


class ReadOnlyChat(Recorder):
    audience = True
    can_write = False


def said_on(key: str, name: str = "Ema") -> Perception:
    platform, _, channel = key.partition(":")
    return Perception(PerceptionKind.CHAT, f"chat:{platform}", "ricordamelo",
                      meta={"conversation_key": key, "channel_id": channel},
                      author=Author(platform=platform, native_id="2", display_name=name))


class Mind:
    def __init__(self, *batch):
        self.turn_batch = list(batch)


# --- where it comes back -----------------------------------------------------


async def test_a_note_about_nobody_comes_back_to_her_instead_of_vanishing(memory):
    memory.agenda.add("controllare il forno", due_ts=time.time() - 1)
    run, bus = runner(memory)

    assert await run.run_once() == 1
    [p] = bus.drain_nowait()
    assert "controllare il forno" in p.content
    assert p.meta["conversation_key"] == "stage"
    assert memory.agenda.pending() == []


async def test_a_promise_made_in_a_chat_is_kept_in_that_chat(memory):
    s = skill(memory, "telegram")
    s.context.consciousness = Mind(said_on("telegram:77"))
    await call(s, "remember_to", what="la pasta", in_minutes=10)

    run, bus = runner(memory, "telegram")
    await run.run_once(now=time.time() + 601)
    assert bus.drain_nowait()[0].meta["conversation_key"] == "telegram:77"


async def test_a_promise_made_among_several_chats_picks_none_of_them(memory):
    s = skill(memory, "telegram")
    s.context.consciousness = Mind(said_on("telegram:77"), said_on("telegram:88", "Luca"))
    await call(s, "remember_to", what="la pasta", in_minutes=10)
    assert memory.agenda.pending()[0].conversation_key == "stage"


async def test_somebody_out_of_reach_is_tried_again_rather_than_forgotten(memory):
    pid = _person(memory, "Ema", "telegram:2")
    memory.agenda.add("chiedile dell'esame", due_ts=time.time() - 1, person_id=pid)

    off, bus = runner(memory)
    assert await off.run_once() == 0
    assert bus.drain_nowait() == [] and len(memory.agenda.pending()) == 1

    on, bus = runner(memory, "telegram")
    assert await on.run_once() == 1
    assert bus.drain_nowait()[0].meta["conversation_key"] == "telegram:2"


async def test_a_chat_that_is_off_is_not_written_to(memory):
    memory.agenda.add("la pasta", due_ts=time.time() - 1, conversation_key="telegram:77")
    off, bus = runner(memory)
    assert await off.run_once() == 0
    assert bus.drain_nowait() == [] and len(memory.agenda.pending()) == 1


async def test_a_stream_chat_she_can_only_read_gets_it_out_loud(memory):
    memory.agenda.add("dire chi ha vinto", due_ts=time.time() - 1, conversation_key="youtube:abc")
    run, bus = runner(memory)
    run.reach.surfaces.register(ReadOnlyChat("youtube"))

    assert await run.run_once() == 1
    assert bus.drain_nowait()[0].meta["conversation_key"] == "stage"


async def test_what_came_due_a_week_ago_is_let_go(memory):
    memory.agenda.add("cosa vecchia", due_ts=time.time() - 8 * 86400)
    run, bus = runner(memory)
    assert await run.run_once() == 0
    assert bus.drain_nowait() == [] and memory.agenda.pending() == []


# --- when --------------------------------------------------------------------


async def test_what_repeats_is_still_there_after_it_came_due(memory):
    memory.agenda.add("buongiorno", due_ts=time.time() - 1, repeat=DAILY)
    run, _ = runner(memory)
    assert await run.run_once() == 1
    [item] = memory.agenda.pending()
    assert 86000 < item.due_ts - time.time() <= 86400
    assert await run.run_once() == 0


async def test_what_repeats_survives_two_weeks_switched_off_and_comes_once(memory):
    memory.agenda.add("buongiorno", due_ts=time.time() - 14 * 86400 - 5, repeat=DAILY)
    run, bus = runner(memory)
    assert await run.run_once() == 1
    assert len(bus.drain_nowait()) == 1
    assert memory.agenda.pending()[0].due_ts > time.time()


def test_nine_in_the_morning_is_still_nine_after_the_clocks_change():
    before = datetime(2026, 10, 24, 9, 0, tzinfo=ROME).timestamp()
    after = next_time(before, DAILY, now=before + 1, timezone="Europe/Rome")
    assert datetime.fromtimestamp(after, ROME) == datetime(2026, 10, 25, 9, 0, tzinfo=ROME)


def test_a_weekday_thing_skips_the_weekend():
    friday = datetime(2026, 12, 18, 9, 0, tzinfo=ROME).timestamp()
    after = next_time(friday, WEEKDAYS, now=friday, timezone="Europe/Rome")
    assert datetime.fromtimestamp(after, ROME) == datetime(2026, 12, 21, 9, 0, tzinfo=ROME)


def test_a_weekly_thing_keeps_its_day():
    friday = datetime(2026, 12, 18, 9, 0, tzinfo=ROME).timestamp()
    after = next_time(friday, WEEKLY, now=friday + 20 * 86400, timezone="Europe/Rome")
    assert datetime.fromtimestamp(after, ROME) == datetime(2027, 1, 8, 9, 0, tzinfo=ROME)


def test_a_clock_time_is_the_next_one_there_is():
    now = datetime(2026, 12, 23, 22, 0, tzinfo=ROME)
    assert moment("22:30", now) == datetime(2026, 12, 23, 22, 30, tzinfo=ROME)
    assert moment("9:00", now) == datetime(2026, 12, 24, 9, 0, tzinfo=ROME)
    assert moment("2026-12-31 23:59", now) == datetime(2026, 12, 31, 23, 59, tzinfo=ROME)
    assert moment("2026-12-31", now) is None
    assert moment("25:00", now) is None and moment("stasera", now) is None


async def test_she_can_say_when_with_the_clock(memory):
    answer = await call(skill(memory), "remember_to", what="x", at="21:30", repeat="daily")
    assert "FAILED" not in answer and "21:30" in answer
    [item] = memory.agenda.pending()
    assert datetime.fromtimestamp(item.due_ts).strftime("%H:%M") == "21:30"
    assert item.repeat == DAILY


async def test_a_reminder_with_no_time_or_a_wrong_one_is_refused(memory):
    s = skill(memory)
    assert (await call(s, "remember_to", what="x")).startswith("FAILED")
    assert (await call(s, "remember_to", what="x", at="boh")).startswith("FAILED")
    assert (await call(s, "remember_to", what="x", in_minutes=5, repeat="hourly")).startswith("FAILED")
    assert memory.agenda.pending() == []


# --- changing her mind -------------------------------------------------------


async def test_she_can_move_and_drop_what_she_meant_to_do(memory):
    s = skill(memory)
    assert not {"reminder_move", "reminder_drop"} & {t.name for t in s.tools()}
    number = memory.agenda.add("la pasta", due_ts=time.time() + 60)
    assert f"#{number} la pasta" in s.live_state()

    assert "moved" in await call(s, "reminder_move", reminder=number, in_minutes=90)
    assert memory.agenda.pending()[0].due_ts > time.time() + 5000
    assert "la pasta" in await call(s, "reminder_drop", reminder=number)
    assert memory.agenda.pending() == []


async def test_a_number_that_is_not_there_is_refused(memory):
    memory.agenda.add("la pasta", due_ts=time.time() + 60)
    s = skill(memory)
    assert (await call(s, "reminder_drop", reminder=999)).startswith("FAILED")
    assert (await call(s, "reminder_move", reminder="boh", in_minutes=5)).startswith("FAILED")
    assert len(memory.agenda.pending()) == 1


# --- the clock that runs it --------------------------------------------------


async def test_a_reminder_does_not_wait_for_her_to_feel_like_talking():
    ran = []

    class Pass:
        def __init__(self, name):
            self.name = name

        async def run_once(self):
            ran.append(self.name)
            return 1

    tick = RhythmTick(agenda=Pass("agenda"), spontaneous=Pass("spontaneous"))
    assert await tick.run_due() == 1 and ran == ["agenda"]
    assert await tick.run_once() == 2 and ran == ["agenda", "agenda", "spontaneous"]


async def test_what_is_due_is_looked_at_long_before_the_next_tick(monkeypatch):
    import asyncio

    from src.core import brain as brain_module

    slept, ran = [], []

    class Rhythm:
        async def run_due(self):
            ran.append("due")

        async def run_once(self):
            ran.append("whole")
            raise asyncio.CancelledError

    class Brain:
        config = type("C", (), {"rhythm": {"tick_seconds": 50}})()
        is_sleeping = is_speaking = False
        rhythm = Rhythm()

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(brain_module.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await brain_module.AIVtuberBrain._rhythm_loop(Brain())
    assert ran == ["due", "due", "whole"]
    assert sum(slept) == 50


# --- a file from before ------------------------------------------------------


def test_an_agenda_from_before_repeats_opens_with_its_promises(tmp_path):
    path = str(tmp_path / "bea.db")
    old = Database(path)
    old.execute("CREATE TABLE agenda (id INTEGER PRIMARY KEY AUTOINCREMENT, note TEXT NOT NULL, "
                "person_id TEXT NOT NULL DEFAULT '', conversation_key TEXT NOT NULL DEFAULT '', "
                "due_ts REAL NOT NULL, created_at REAL NOT NULL, done INTEGER NOT NULL DEFAULT 0)")
    old.execute("INSERT INTO agenda (note, due_ts, created_at) VALUES ('la pasta', ?, 0)",
                (time.time() + 60,))
    old.close()

    store = MemoryStore(path)
    [item] = store.agenda.pending()
    assert (item.note, item.repeat) == ("la pasta", "")
    store.close()
