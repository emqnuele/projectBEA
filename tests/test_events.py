"""What is going to happen: a day, the people in it, and how it went."""

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from src.core.memory import curation
from src.core.memory.db import Database
from src.core.memory.events import (
    CALLED_OFF,
    DONE,
    LAPSED,
    PLANNED,
    WONDERS_FOR,
    keep_event,
    when,
)
from src.core.memory.known import before_the_day
from src.core.memory.store import MemoryStore
from src.core.skills.presence.surface import PresenceSkill
from src.core.skills.social.people import merge_cards
from src.core.social.nudge import EventNudge
from src.core.timeline import DAY, HOUR
from tests.test_rag import WordEmbedder

ROME = "Europe/Rome"


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo(ROME)).timestamp()


# a wednesday, at noon
NOW = at("2026-12-30 12:00")


@pytest.fixture
def memory():
    m = MemoryStore(":memory:", embedder=WordEmbedder())
    yield m
    m.close()


@pytest.fixture
def events(memory):
    return memory.events


def note(events, what, day="", people=(), **more):
    event, change = events.note(what, when(day, ROME, now=NOW), people=people, now=NOW, **more)
    return event, change


def person(memory, name="marco", identity="telegram:7"):
    entry = memory.roster.record(identity=identity, display_name=name,
                                 platform=identity.split(":")[0])
    return memory.people.create_from_entry(entry).person_id


# --- a day ------------------------------------------------------------------


def test_a_day_is_read_the_way_it_was_written():
    whole = when("2027-01-03", ROME, now=NOW)
    assert whole.all_day and whole.starts_at == at("2027-01-03 00:00")
    assert whole.ends_at == at("2027-01-04 00:00")
    hour = when("2027-01-03 15:00", ROME, now=NOW)
    assert not hour.all_day and hour.ends_at == at("2027-01-03 18:00")
    trip = when("2027-01-03", ROME, until="2027-01-06", now=NOW)
    assert trip.ends_at == at("2027-01-07 00:00")


@pytest.mark.parametrize("text", ["", "dopo gli esami", "2027-13-45", "domenica", "x" * 300])
def test_what_is_not_a_day_stays_in_words(text):
    said = when(text, ROME, now=NOW)
    assert not said.starts_at and said.text == text[:80]


def test_an_end_before_the_beginning_is_no_end():
    assert when("2027-01-03", ROME, until="2026-01-01", now=NOW).ends_at == at("2027-01-04 00:00")


# --- which one it is ----------------------------------------------------------


def test_the_same_plan_said_again_is_one_event(events):
    first, change = note(events, "andare al parco con nico", "2027-01-03", ["nico"])
    assert change == "new"
    again, change = note(events, "il parco", "2027-01-03 15:00", ["Nico", "marco"], place="Villa Ada")
    assert (again.id, change) == (first.id, "changed")
    assert again.what == "andare al parco con nico" and again.people == ("nico", "marco")
    assert not again.all_day and again.place == "Villa Ada"
    # the day alone does not undo the hour
    same, change = note(events, "parco", "2027-01-03")
    assert change == "same" and same.starts_at == at("2027-01-03 15:00")


def test_two_things_on_one_day_are_two(events):
    note(events, "cena con nico", "2027-01-03", ["nico"])
    note(events, "festa di nico", "2027-01-03", ["nico"])
    note(events, "cena con nico", "2027-01-20", ["nico"])
    assert len(events.open()) == 3


def test_a_day_that_was_missing_is_filled_in(events):
    first, _ = note(events, "concerto dei Verdena", "appena escono i biglietti")
    known, change = note(events, "concerto dei Verdena", "2027-02-10 21:00")
    assert (known.id, change) == (first.id, "changed") and known.starts_at


def test_it_is_moved_by_its_number(events):
    first, _ = note(events, "esame di storia", "2027-01-08")
    moved, change = note(events, "", "2027-02-01", event_id=first.id)
    assert change == "changed" and moved.starts_at == at("2027-02-01 00:00")
    assert events.note("x", event_id=99) == (None, "same")


# --- in front of her ------------------------------------------------------------


def test_before_on_the_day_and_after(events):
    event, _ = note(events, "andare al parco", "2027-01-03 15:00", ["nico"])
    assert events.render(ROME, NOW) == (
        "[WHAT IS COMING UP]\n"
        f"- #{event.id} in 4 days, Sunday 3 January 2027 at 15:00: andare al parco, with nico")
    assert "tomorrow, Sunday" in events.render(ROME, at("2027-01-02 09:00"))
    assert "today, Sunday 3 January at 15:00" in events.render(ROME, at("2027-01-03 09:00"))
    after = events.render(ROME, at("2027-01-04 10:00"))
    assert "HOW DID IT GO?" in after and "yesterday, Sunday" in after and "COMING UP" not in after
    assert not events.render(ROME, at("2027-01-03 18:00") + WONDERS_FOR)


def test_a_trip_is_going_on_until_its_last_day(events):
    events.note("Lisbona", when("2027-01-03", ROME, until="2027-01-06", now=NOW), now=NOW)
    told = events.render(ROME, at("2027-01-05 12:00"))
    assert "going on now, Sunday 3 January to 6 January: Lisbona" in told
    assert "HOW DID IT GO" not in told


def test_what_is_far_off_waits_its_turn(events):
    note(events, "matrimonio", "2027-06-20")
    assert events.render(ROME, NOW) == ""
    assert "matrimonio" in events.render(ROME, at("2027-06-10 12:00"))


def test_a_plan_is_never_pushed_out_by_the_morning(memory):
    memory.hot.add("aspetta un pacco", DAY)
    for i in range(12):
        memory.hot.add(f"rumore del mattino {i}", DAY, "morning_pass")
    told = memory.hot.render()
    assert "aspetta un pacco" in told and told.count("rumore") == 4


# --- the end of it ---------------------------------------------------------------


def test_nobody_ever_said(events):
    note(events, "aperitivo", "2027-01-03")
    note(events, "vedersi un giorno", "prima o poi")
    assert events.lapse(ROME, at("2027-01-05 00:00")) == 0
    assert events.lapse(ROME, NOW + 90 * DAY) == 2
    assert {e.status for e in events.all()} == {LAPSED}


def test_a_birthday_comes_round_again(events):
    first, _ = note(events, "compleanno di nico", "2027-01-03", ["nico"], repeat="yearly")
    events.close(first.id, "torta e karaoke", timezone=ROME, now=at("2027-01-04 10:00"))
    (coming,) = events.open()
    assert coming.starts_at == at("2028-01-03 00:00") and coming.people == ("nico",)
    # one nobody told her about comes round just the same, once
    events.lapse(ROME, at("2028-02-01 00:00"))
    assert [e.starts_at for e in events.open()] == [at("2029-01-03 00:00")]


def test_the_29th_of_february(events):
    first, _ = note(events, "compleanno di leo", "2028-02-29", repeat="yearly")
    events.close(first.id, timezone=ROME, now=at("2028-03-02 10:00"))
    assert events.open()[0].starts_at == at("2029-03-01 00:00")


# --- what a pass says of it --------------------------------------------------------


def told(memory, now=NOW, **said):
    return keep_event(memory.events, memory.rag, said, source="dreamer", timezone=ROME,
                      said_at=now, nobody={"user"})


def test_how_it_went_becomes_a_memory(memory):
    event, _ = note(memory.events, "picnic al parco", "2026-12-20", ["nico"])
    closed, change = told(memory, event=event.id, status="done", how_it_went="pioveva, pizza in auto")
    assert change == DONE and closed.outcome == "pioveva, pizza in auto"
    (found,) = memory.rag.recall("picnic parco", scope="event")
    assert "with nico: pioveva" in found.text and found.created_at == event.starts_at


@pytest.mark.parametrize("said, change", [
    ({"what": "esame", "day": "2027-01-08", "who": ["user", "marco"]}, "new"),
    ({"event": 77, "what": "esame", "day": "2027-01-08", "who": "marco"}, "new"),
    ({"what": "", "day": "2027-01-08"}, None),
    ({"what": "una cosa mai detta", "status": "called_off"}, None),
    # it has not been yet, whatever the pass made of it
    ({"what": "esame", "day": "2099-01-08", "status": "done", "how_it_went": "bene"}, "new"),
    ({"what": "esame", "day": 7, "who": {"a": 1}, "event": "x"}, "new"),
])
def test_what_a_pass_may_do(memory, said, change):
    kept = told(memory, **said)
    assert (kept and kept[1]) == change
    if kept:
        assert kept[0].status == PLANNED and "user" not in kept[0].people


def test_called_off_is_off(memory):
    note(memory.events, "cena da marco", "2027-01-03")
    assert told(memory, what="cena da marco", status="called_off")[1] == CALLED_OFF
    assert not memory.events.open()


# --- her own hands ----------------------------------------------------------------


@pytest.fixture
def skill(memory):
    config = SimpleNamespace(timezone=ROME, rhythm={}, attention={"quiet_hours": [0, 0]}, skills={})
    s = PresenceSkill(config, bus=None, expression=None, context=SimpleNamespace(
        memory=memory, skill_registry=SimpleNamespace(get=lambda n: None)))
    s.initialize()
    s.active = True
    return s


async def use(skill, name, **given):
    return await next(t for t in skill.tools() if t.name == name).handler(**given)


async def test_she_writes_changes_and_closes_one(memory, skill):
    names = {t.name for t in skill.tools()}
    assert "event_note" in names and "event_over" not in names
    assert "Written down as #1" in await use(skill, "event_note", what="mare", day="2099-07-01",
                                             who="nico, marco")
    assert "with nico, marco" in skill.events.render(ROME, at("2099-06-28 10:00"))
    assert "at Ostia" in await use(skill, "event_change", event=1, where="Ostia")
    assert "FAILED: it has not happened" in await use(skill, "event_over", event=1, how_it_went="ok")
    assert "Closed" in await use(skill, "event_over", event=1, how_it_went="pioveva", called_off=True)
    assert "it did not happen" in memory.rag.recall("mare pioveva", scope="event")[0].text
    assert "event_over" not in {t.name for t in skill.tools()}


# --- with whom -----------------------------------------------------------------


def test_people_follow_their_cards(memory, events):
    marco, luca = person(memory), person(memory, "luca", "telegram:8")
    event, _ = note(events, "cena", "2027-01-03", ["Luca"])
    assert event.person_ids == (luca,)
    merge_cards(memory.people, memory.people.get(marco), memory.people.get(luca))
    assert events.get(event.id).person_ids == (marco,)
    curation.delete_person(memory, marco)
    assert events.get(event.id).people == ("Luca",)


class Reach:
    def channels(self, person_id):
        return [SimpleNamespace(identity="telegram:7", platform="telegram", native_id="7",
                                reachable=True)]

    def is_on(self, platform):
        return True


async def test_she_asks_how_it_went_once_and_only_who_did_not_come_back(memory, events):
    marco = person(memory)
    memory.conversations.add(conversation_key="telegram:7", role="user", content="ciao",
                             platform="telegram", author_identity="telegram:7", display_name="marco")
    config = SimpleNamespace(timezone=ROME, rhythm={}, attention={"quiet_hours": [3, 9]}, skills={},
                             owner={})
    event, _ = note(events, "esame di storia", "2027-01-03 10:00", ["marco"])

    async def tick(moment, seen):
        memory.db.execute("UPDATE identities SET last_seen = ?", (at(seen),))
        await EventNudge(config=config, memory=memory, reach=Reach(),
                         clock=lambda: at(moment)).run_once()
        return [(i.note, i.conversation_key) for i in memory.agenda.pending()]

    assert not await tick("2027-01-03 14:00", "2027-01-02 10:00")  # barely over
    assert not await tick("2027-01-04 04:00", "2027-01-02 10:00")  # the middle of the night
    assert not await tick("2027-01-04 11:00", "2027-01-03 20:00")  # they have been here since
    asked = [("ask them how it went: esame di storia", "telegram:7")]
    assert await tick("2027-01-04 11:00", "2027-01-02 10:00") == asked
    assert await tick("2027-01-05 11:00", "2027-01-02 10:00") == asked  # once
    assert events.get(event.id).person_ids == (marco,)
    assert "you already asked" in events.render(ROME, at("2027-01-05 12:00"))


# --- the rest of her ---------------------------------------------------------------


def test_the_diary_knows_what_was_on_that_day(memory, events):
    note(events, "andare al parco", "2027-01-03", ["nico"])
    rows = [{"role": "user", "content": "allora ci vediamo", "ts": at("2027-01-03 09:00"),
             "display_name": "nico", "conversation_key": "telegram:7"}]
    known = before_the_day(memory, rows, session_id="s", card_of=lambda i: None, timezone=ROME)
    assert "Sunday 3 January 2027: andare al parco, with nico" in known


def test_the_owner_writes_and_corrects_them(memory):
    first = curation.save_event(memory, {"what": "mare", "starts_at": at("2026-07-01 00:00"),
                                         "all_day": True, "people": ["nico"]})
    assert curation.list_events(memory, ROME)["over"][0]["people"] == ["nico"]
    curation.save_event(memory, {"what": "mare", "starts_at": at("2026-07-01 00:00"),
                                 "all_day": True, "status": "done", "outcome": "scottatura epica",
                                 "every_year": True}, first, ROME)
    listed = curation.list_events(memory, ROME)
    assert listed["past"][0]["outcome"] == "scottatura epica"
    assert len(listed["ahead"]) + len(listed["over"]) == 1
    assert memory.rag.recall("scottatura mare", scope="event")
    curation.delete_event(memory, first)
    assert not memory.rag.recall("scottatura mare", scope="event")
    with pytest.raises(curation.NotFound):
        curation.delete_event(memory, first)
    with pytest.raises(ValueError):
        curation.save_event(memory, {"what": " "})


def test_an_older_store_gets_the_table(tmp_path):
    path = str(tmp_path / "bea.db")
    db = Database(path).init()
    db.execute("DROP TABLE event_people")
    db.execute("DROP TABLE events")
    db.close()
    m = MemoryStore(path)
    assert m.events.open() == [] and not m.events.render(ROME)
    m.close()


def test_an_hour_lasts_a_while(events):
    note(events, "call", "2026-12-30 11:00")
    assert "today" in events.render(ROME, NOW)
    assert "HOW DID IT GO" in events.render(ROME, NOW + 3 * HOUR)
