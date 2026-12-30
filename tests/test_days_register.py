"""The register of her days: what happened between a dream and the next, and what she made of it."""

import json
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import HTTPException

from src.core.brain import AIVtuberBrain
from src.core.memory.store import MemoryStore
from src.utils.history_manager import HistoryManager
from src.web.routers import days as api


@pytest.fixture
def memory():
    store = MemoryStore(":memory:")
    yield store
    store.close()


@pytest.fixture
def brain(memory, tmp_path) -> AIVtuberBrain:
    history = HistoryManager(storage_dir=str(tmp_path), debounce_seconds=0)
    memory.sessions.record("s1", 1000.0)
    memory.sessions.record("s2", 5000.0)
    history.resume_session("s2")
    return cast(AIVtuberBrain, SimpleNamespace(memory=memory, history_manager=history))


def line(memory, room, content, *, day="s1", role="user", surface="", who="", **more):
    return memory.conversations.add(conversation_key=room, role=role, content=content,
                                    surface=surface, display_name=who, session_id=day, **more)


def a_day(memory):
    line(memory, "dashboard:owner", "[ema] ciao", surface="chat:ui", who="ema", ts=1001.0)
    line(memory, "dashboard:owner", "ei", surface="chat:ui", role="bea", ts=1002.0)
    line(memory, "telegram:7", "[luca] oi", surface="chat:telegram", who="luca", ts=1003.0)
    line(memory, "stage", "died to a skeleton", surface="game:mc", role="world", kind="game", ts=1004.0)
    line(memory, "stage", "che palle", surface="stage", role="bea", kind="voice", ts=1005.0)


def read(brain, day_id="s1", **asked):
    asked = {"room": "", "limit": 100, "before": None, "after": None, **asked}
    return api.day_messages(day_id, brain=brain, **asked)["messages"]


def test_a_day_is_everything_that_happened_wherever_it_happened(memory, brain):
    a_day(memory)

    (day,) = api.list_days(limit=30, before=None, brain=brain)["days"]

    assert (day["id"], day["messages"], day["events"], day["ended_at"]) == ("s1", 4, 1, 1005.0)
    assert {r["room"]: r["people"] for r in day["rooms"]} == {
        "dashboard": ["ema"], "telegram:7": ["luca"], "minecraft": [], "stage": []}
    assert [m["content"] for m in read(brain)] == [
        "[ema] ciao", "ei", "[luca] oi", "died to a skeleton", "che palle"]


def test_a_day_is_read_one_place_at_a_time_and_a_page_at_a_time(memory, brain):
    a_day(memory)

    assert [m["content"] for m in read(brain, room="dashboard")] == ["[ema] ciao", "ei"]
    assert [m["content"] for m in read(brain, room="stage")] == ["che palle"]
    last = read(brain, limit=2)
    assert [m["content"] for m in last] == ["died to a skeleton", "che palle"]
    assert [m["content"] for m in read(brain, limit=2, before=last[0]["id"])] == ["ei", "[luca] oi"]
    assert [m["content"] for m in read(brain, limit=2, after=0)] == ["[ema] ciao", "ei"]


def test_a_day_carries_the_page_she_wrote_and_the_dream_that_closed_it(memory, brain):
    a_day(memory)
    memory.db.execute(
        "INSERT INTO memories (scope, scope_key, who_name, text, source, tags, created_at) "
        "VALUES ('diary', 's1', '', 'Caro diario', 'bea', '', 1)")
    dream = memory.dreams.begin("night")
    memory.dreams.add(dream, "reading", "Going back over 4 lines", {"session": "s1"})

    day = api.get_day("s1", brain=brain)

    assert (day["page"], day["dream"], day["active"]) == ("Caro diario", dream, False)


def test_a_day_with_nothing_in_it_is_not_listed_and_the_newest_comes_first(memory, brain):
    a_day(memory)
    assert [d["id"] for d in api.list_days(limit=30, before=None, brain=brain)["days"]] == ["s1"]

    line(memory, "stage", "eccomi", role="bea", day="s2")
    listed = api.list_days(limit=30, before=None, brain=brain)["days"]
    assert [(d["id"], d["active"]) for d in listed] == [("s2", True), ("s1", False)]
    assert [d["id"] for d in api.list_days(limit=30, before=5000.0, brain=brain)["days"]] == ["s1"]


def test_a_day_is_renamed_in_both_places_that_know_its_name(memory, brain, tmp_path):
    line(memory, "stage", "eccomi", role="bea", day="s2")

    api.rename_day("s2", api.DayRename(title="  La sera del drago "), brain=brain)

    assert api.get_day("s2", brain=brain)["title"] == "La sera del drago"
    assert json.loads((tmp_path / "s2.json").read_text(encoding="utf-8"))["title"] == "La sera del drago"


def test_the_day_she_is_in_cannot_be_deleted_and_any_other_can(memory, brain):
    a_day(memory)
    line(memory, "stage", "eccomi", role="bea", day="s2")

    with pytest.raises(HTTPException) as refused:
        api.delete_day("s2", brain=brain)
    assert refused.value.status_code == 409

    api.delete_day("s1", brain=brain)
    assert memory.db.scalar("SELECT COUNT(*) FROM messages WHERE session_id = 's1'") == 0
    assert memory.db.scalar("SELECT COUNT(*) FROM messages WHERE session_id = 's2'") == 1


@pytest.mark.parametrize("asked, status", [("nope", 404), ("../config", 400)])
def test_a_day_that_is_not_one_says_so(brain, asked, status):
    with pytest.raises(HTTPException) as refused:
        api.get_day(asked, brain=brain)
    assert refused.value.status_code == status
