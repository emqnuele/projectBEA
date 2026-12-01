"""Reading a saved conversation without switching to it."""

from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import HTTPException

from src.core.brain import AIVtuberBrain
from src.core.memory.store import MemoryStore
from src.utils.history_manager import HistoryManager
from src.web.routers.chat import read_session


@pytest.fixture
def memory():
    store = MemoryStore(":memory:")
    yield store
    store.close()


@pytest.fixture
def sessions(tmp_path):
    return HistoryManager(storage_dir=str(tmp_path), debounce_seconds=0)


def _brain(memory, sessions) -> AIVtuberBrain:
    return cast(AIVtuberBrain, SimpleNamespace(memory=memory, history_manager=sessions))


def _owner(memory, text, session_id):
    memory.conversations.add(conversation_key="stage", role="user", kind="chat",
                             content=text, surface="chat:ui", session_id=session_id)


def test_a_past_conversation_shows_only_its_own_lines(memory, sessions):
    _owner(memory, "[user] ieri", "s1")
    memory.conversations.add(conversation_key="stage", role="bea", kind="voice",
                             content="<mood:happy> ciao", surface="stage", session_id="s1")
    _owner(memory, "[user] oggi", "s2")

    rows = read_session("s1", _brain(memory, sessions))

    assert [(r["role"], r["content"]) for r in rows] == [
        ("user", "[user] ieri"), ("assistant", "ciao"),
    ]


def test_reading_a_conversation_does_not_switch_to_it(memory, sessions):
    sessions.create_session()
    old = sessions.session_id
    sessions.add_message("assistant", "<mood:sad> addio")
    sessions.create_session()
    current = sessions.session_id

    rows = read_session(old, _brain(memory, sessions))

    assert [r["content"] for r in rows] == ["addio"]
    assert sessions.session_id == current
    assert sessions.get_recent_history() == []


def test_a_conversation_that_does_not_exist_says_so(memory, sessions):
    with pytest.raises(HTTPException) as refused:
        read_session("session_0", _brain(memory, sessions))

    assert refused.value.status_code == 404


def test_a_session_id_cannot_walk_out_of_the_folder(memory, sessions):
    with pytest.raises(HTTPException) as refused:
        read_session("../config", _brain(memory, sessions))

    assert refused.value.status_code == 400
