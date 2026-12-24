"""The short list of what is open with people: its limits, its privacy, its end."""

import sqlite3
import time

import pytest

from src.core.memory import curation
from src.core.memory.db import Database
from src.core.memory.matters import LAPSE_AFTER, MAX_OPEN, OUTCOME_SCOPE, outcome_key
from src.core.memory.store import MemoryStore
from src.core.skills.social.people import merge_cards

DAY = 86400.0


class Embedder:
    dim = 2

    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


@pytest.fixture
def memory():
    store = MemoryStore(":memory:", embedder=Embedder(), min_similarity=0.0)
    yield store
    store.close()


def card(memory, name="Nina", identity=None):
    identity = identity or f"telegram:{name.lower()}"
    entry = memory.roster.record(identity=identity, display_name=name, platform="telegram")
    return memory.people.create_from_entry(entry).person_id


def test_one_matter_per_person_and_a_new_one_updates_it(memory):
    nina = card(memory)
    first = memory.matters.keep(nina, what="she owes you an answer", private=False, said_at=100.0,
                                now=200.0)
    second = memory.matters.keep(nina, what="she bet you would lose", private=False, said_at=150.0,
                                 now=200.0)
    assert second.id == first.id
    assert [m.what for m in memory.matters.open(200.0)] == ["she bet you would lose"]
    assert (second.opened_at, second.updated_at) == (100.0, 150.0)


def test_the_table_itself_refuses_a_second_open_matter(memory):
    nina = card(memory)
    memory.matters.keep(nina, what="a bet")
    with pytest.raises(sqlite3.IntegrityError):
        memory.db.execute("INSERT INTO matters (person_id, what, opened_at, updated_at) "
                          "VALUES (?, 'another', 1, 1)", (nina,))


def test_a_full_list_takes_nobody_new(memory):
    for n in range(MAX_OPEN):
        assert memory.matters.keep(card(memory, f"p{n}"), what="a debt")
    assert memory.matters.keep(card(memory, "late"), what="a debt") is None
    assert len(memory.matters.open()) == MAX_OPEN


def test_fourteen_days_without_news_let_it_go(memory):
    nina, now = card(memory), time.time()
    memory.matters.keep(nina, what="a promise", said_at=now)
    assert memory.matters.open(now + LAPSE_AFTER - 1)
    assert memory.matters.open(now + LAPSE_AFTER) == []
    assert [m.what for m in memory.matters.lapse(now + LAPSE_AFTER)] == ["a promise"]
    assert memory.matters.lapse(now + LAPSE_AFTER) == []
    # and the place is free again
    assert memory.matters.keep(nina, what="another", now=now + LAPSE_AFTER)


def test_what_touched_a_private_room_never_goes_back_to_public(memory):
    nina = card(memory)
    memory.matters.keep(nina, what="a bet", private=False, conversation_key="stage")
    moved = memory.matters.keep(nina, what="the bet, again", private=True,
                                conversation_key="telegram:1")
    assert (moved.private, moved.conversation_key) == (True, "telegram:1")
    assert memory.matters.move(moved.id, what="still the bet", private=False).private


def test_merged_cards_keep_the_freshest_matter_and_every_ending(memory):
    nina, other = card(memory), card(memory, "Nina due")
    memory.matters.keep(nina, what="the old one", said_at=time.time() - DAY)
    memory.matters.keep(other, what="the new one")
    memory.rag.remember(scope=OUTCOME_SCOPE, scope_key=outcome_key(other, True),
                        text="the bet: she won it")

    merge_cards(memory.people, memory.people.get(nina), memory.people.get(other))

    assert [(m.person_id, m.what) for m in memory.matters.open()] == [(nina, "the new one")]
    found = memory.rag.recall("bet", scope=OUTCOME_SCOPE, scope_key=outcome_key(nina, True))
    assert [r.text for r in found] == ["the bet: she won it"]


@pytest.mark.parametrize("forget", [
    lambda memory, person: curation.delete_person(memory, person),
    lambda memory, person: curation.forget_account(memory, "telegram:nina"),
])
def test_forgetting_somebody_forgets_what_was_open_with_them(memory, forget):
    nina = card(memory)
    memory.matters.keep(nina, what="a promise")
    for private in (True, False):
        memory.rag.remember(scope=OUTCOME_SCOPE, scope_key=outcome_key(nina, private),
                            text="a promise: kept")
    forget(memory, nina)
    assert memory.db.scalar("SELECT COUNT(*) FROM matters") == 0
    assert memory.rag.count(OUTCOME_SCOPE) == 0


def test_a_database_from_before_the_matters_gains_the_table(tmp_path):
    path = str(tmp_path / "bea.db")
    db = Database(path).init()
    db.execute("DROP TABLE matters")
    db.execute("INSERT INTO people (person_id, primary_name, created_at, updated_at) "
               "VALUES ('p1', 'Nina', 1, 1)")
    db.close()

    store = MemoryStore(path)
    try:
        assert store.people.get("p1").primary_name == "Nina"
        assert store.matters.keep("p1", what="a promise").name == "Nina"
    finally:
        store.close()


def test_the_owner_reads_the_list_and_closes_one_from_the_dashboard(memory):
    from types import SimpleNamespace

    from src.web import app as web
    from src.web import deps
    from tests.web import local_client

    opened = memory.matters.keep(card(memory), what="she owes you a song", private=True)
    previous, deps.brain_instance = deps.brain_instance, SimpleNamespace(memory=memory)
    try:
        client = local_client(web.app)
        [row] = client.get("/memory/matters").json()
        assert (row["person"], row["what"], row["private"]) == ("Nina", "she owes you a song", True)
        assert client.post(f"/memory/matters/{opened.id}/close").json() == []
        assert client.post(f"/memory/matters/{opened.id}/close").status_code == 404
    finally:
        deps.brain_instance = previous
    assert memory.rag.count(OUTCOME_SCOPE) == 0
