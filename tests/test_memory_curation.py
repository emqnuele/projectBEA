"""Everything she writes down can be read, corrected and taken back by hand.

The dashboard's memory screen edits rows by id. These hold the parts that can
go wrong without a browser: an edit lands on the row that was clicked, a
deleted card leaves its accounts on the roster as strangers, a corrected
memory is embedded again, and a missing row is a 404 rather than a silent
success.
"""

import json
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src.core.memory import curation
from src.core.memory.store import MemoryStore, RosterEntry
from src.web.routers import memory as routes


class Embedder:
    dim = 2

    def __init__(self):
        self.seen = []

    def embed(self, texts):
        self.seen.extend(texts)
        return [[1.0, 0.0] for _ in texts]


@pytest.fixture
def memory():
    store = MemoryStore(":memory:", embedder=Embedder(), min_similarity=0.0)
    yield store
    store.close()


def card(memory, identity="telegram:1", name="marco"):
    memory.roster.record(identity=identity, display_name=name, platform=identity.split(":")[0],
                         session_id="s1")
    entry = memory.roster.get(identity)
    return memory.people.create_from_entry(entry, reason="regular", seed_facts=["gioca a minecraft"])


def test_a_card_can_be_renamed_and_its_attitude_rewritten(memory):
    person = card(memory)

    curation.update_person(memory, person.person_id, name="Marco", attitude="mi sta simpatico",
                           warmth=0.6)

    detail = curation.person_detail(memory, person.person_id)
    assert detail["name"] == "Marco"
    assert detail["attitude"] == "mi sta simpatico"
    assert memory.people.get(person.person_id).warmth == pytest.approx(0.6, abs=0.01)
    assert detail["mood"] and "warmth" not in detail


def test_a_card_refuses_an_empty_name(memory):
    person = card(memory)
    with pytest.raises(ValueError):
        curation.update_person(memory, person.person_id, name="   ")


def test_facts_are_edited_by_id_and_marked_as_the_owners(memory):
    person = card(memory)
    curation.add_person_fact(memory, person.person_id, "vive a roma")
    rows = curation.person_detail(memory, person.person_id)["fact_rows"]
    target = next(r for r in rows if r["text"] == "vive a roma")

    curation.edit_person_fact(memory, person.person_id, target["id"], "vive a milano")

    rows = curation.person_detail(memory, person.person_id)["fact_rows"]
    assert [r["text"] for r in rows] == ["gioca a minecraft", "vive a milano"]
    assert rows[1]["source"] == curation.OWNER


def test_an_edit_that_repeats_another_fact_folds_into_it(memory):
    person = card(memory)
    curation.add_person_fact(memory, person.person_id, "vive a roma")
    rows = curation.person_detail(memory, person.person_id)["fact_rows"]

    curation.edit_person_fact(memory, person.person_id, rows[1]["id"], "gioca a minecraft")

    assert memory.people.get(person.person_id).facts == ["gioca a minecraft"]


def test_a_fact_from_another_card_is_not_found(memory):
    a = card(memory, "telegram:1", "marco")
    b = card(memory, "telegram:2", "luca")
    fact_id = curation.person_detail(memory, a.person_id)["fact_rows"][0]["id"]

    with pytest.raises(curation.NotFound):
        curation.delete_person_fact(memory, b.person_id, fact_id)
    assert memory.people.get(a.person_id).facts == ["gioca a minecraft"]


def test_deleting_a_card_leaves_its_accounts_as_strangers(memory):
    person = card(memory)
    memory.roster.set_promoted("telegram:1", person.person_id)

    curation.delete_person(memory, person.person_id)

    assert memory.people.get(person.person_id) is None
    entry = memory.roster.get("telegram:1")
    assert entry is not None and entry.message_count == 1
    assert not entry.promoted and entry.person_id is None


def test_an_account_on_the_wrong_card_can_be_taken_off(memory):
    person = card(memory)
    memory.roster.record(identity="discord:9", display_name="marco_dc", platform="discord",
                         session_id="s1")
    memory.people.link_identity(person.person_id, "discord:9")

    curation.unlink_account(memory, person.person_id, "discord:9")

    assert memory.people.get(person.person_id).identities == ["telegram:1"]
    with pytest.raises(curation.NotFound):
        curation.unlink_account(memory, person.person_id, "discord:9")


def test_an_alias_taken_off_a_card_is_forgotten(memory):
    person = card(memory)
    memory.people.add_alias(person.person_id, "Mela")

    curation.unlink_account(memory, person.person_id, "named:mela")

    assert memory.people.get(person.person_id).display_names == ["marco"]
    assert memory.db.query_one("SELECT 1 FROM identities WHERE identity = 'named:mela'") is None


def test_the_detail_carries_the_notes_written_about_them(memory):
    person = card(memory)
    memory.rag.remember(scope="person", scope_key="telegram:1", text="marco: aspetta la patch")
    memory.rag.remember(scope="person", scope_key="telegram:2", text="luca: odia i creeper")

    notes = curation.person_detail(memory, person.person_id)["notes"]

    assert [n["text"] for n in notes] == ["marco: aspetta la patch"]


def test_the_detail_finds_every_page_that_names_them(memory):
    person = card(memory)
    memory.rag.remember(scope="diary", scope_key="s1", text="stasera Marco ha costruito un castello")
    memory.rag.remember(scope="diary", scope_key="s2", text="una sera tranquilla senza nessuno")

    mentions = curation.person_detail(memory, person.person_id)["mentions"]

    assert [m["text"] for m in mentions] == ["stasera Marco ha costruito un castello"]


def test_the_detail_carries_what_they_said_from_every_account(memory):
    person = card(memory)
    memory.roster.record(identity="discord:9", display_name="marco_dc", platform="discord")
    memory.people.link_identity(person.person_id, "discord:9")
    memory.conversations.add(conversation_key="telegram:1", role="user", content="ciao bea",
                             author_identity="telegram:1", display_name="marco")
    memory.conversations.add(conversation_key="discord:5", role="user", content="ci sei?",
                             author_identity="discord:9", display_name="marco_dc")

    said = curation.person_detail(memory, person.person_id)["messages"]

    assert [m["content"] for m in said] == ["ciao bea", "ci sei?"]


def test_forgetting_an_account_takes_its_memories_with_it(memory):
    memory.roster.record(identity="twitch:5", display_name="anna", platform="twitch",
                         session_id="s1")
    memory.rag.remember(scope="person", scope_key="twitch:5", text="anna: ama i gatti")
    memory.rag.remember(scope="diary", scope_key="s1", text="una serata con anna e gli altri",
                        who_identity="twitch:5")

    assert curation.forget_account(memory, "twitch:5") == 2
    assert memory.roster.get("twitch:5") is None
    assert memory.rag.count() == 0


def test_the_notebook_filters_pages_and_counts(memory):
    for i in range(5):
        memory.rag.remember(scope="diary", scope_key=f"s{i}", text=f"pagina di diario numero {i}")
    memory.rag.remember(scope="conversation", scope_key="tg:1", text="con marco si parla di redstone")

    page = curation.list_memories(memory, scope="diary", limit=2, offset=1)
    found = curation.list_memories(memory, q="REDSTONE")

    assert page["total"] == 5
    assert [m["text"] for m in page["items"]] == ["pagina di diario numero 3",
                                                  "pagina di diario numero 2"]
    assert page["by_scope"] == {"diary": 5, "conversation": 1}
    assert [m["scope"] for m in found["items"]] == ["conversation"]


def test_a_corrected_memory_is_embedded_again(memory):
    old = memory.rag.remember(scope="conversation", scope_key="tg:1",
                              text="marco vive a roma da anni")
    when = memory.db.scalar("SELECT created_at FROM memories WHERE id = ?", (old,))

    new = curation.edit_memory(memory, old, "marco vive a milano da anni")

    assert new and new != old
    row = memory.db.query_one("SELECT * FROM memories WHERE id = ?", (new,))
    assert row["text"] == "marco vive a milano da anni"
    assert row["scope_key"] == "tg:1" and row["created_at"] == when
    assert row["embedding"] is not None
    assert "marco vive a milano da anni" in memory.embedder.seen
    assert memory.rag.count() == 1


def test_a_correction_too_short_to_keep_leaves_the_original(memory):
    old = memory.rag.remember(scope="diary", scope_key="s1", text="una sera tranquilla")

    with pytest.raises(ValueError):
        curation.edit_memory(memory, old, "ok")

    assert memory.rag.count() == 1


def test_recall_carries_the_row_so_it_can_be_taken_back(memory):
    mem_id = memory.rag.remember(scope="diary", scope_key="s1", text="una sera di minecraft")

    facts, _ = memory.rag.recall_split("minecraft", k=3)
    assert facts[0].id == mem_id

    curation.delete_memory(memory, facts[0].id)
    assert memory.rag.count() == 0
    with pytest.raises(curation.NotFound):
        curation.delete_memory(memory, mem_id)


def test_her_self_lore_is_edited_by_id(memory):
    memory.selflore.append_fact("odia il lunedi")
    memory.selflore.append_fact("ama la pizza")
    facts = curation.self_snapshot(memory)["facts"]

    curation.edit_self_fact(memory, facts[0]["id"], "odia la domenica")
    curation.delete_self_fact(memory, facts[1]["id"])

    assert memory.selflore.facts() == ["odia la domenica"]


def test_a_fact_the_owner_adds_is_the_owners(memory):
    curation.add_self_fact(memory, "ama la pizza")
    assert memory.db.scalar("SELECT source FROM self_facts") == curation.OWNER


def test_profile_and_live_facts(memory):
    curation.set_profile(memory, "birthday", "03-14")
    curation.add_hot_fact(memory, "sta giocando a minecraft", hours=2)
    snap = curation.self_snapshot(memory)
    assert snap["profile"] == {"birthday": "03-14"}
    hot = snap["hot_facts"][0]
    assert hot["source"] == curation.OWNER
    assert hot["expires_at"] - time.time() == pytest.approx(7200, abs=5)

    curation.delete_hot_fact(memory, hot["id"])
    curation.set_profile(memory, "birthday", "")

    snap = curation.self_snapshot(memory)
    assert snap["hot_facts"] == [] and snap["profile"] == {}


def test_intentions_can_be_added_moved_closed_and_removed(memory):
    person = card(memory)
    due = time.time() + 3600
    item = curation.add_agenda(memory, "chiedere a marco della patch", due, person.person_id)

    listing = curation.list_agenda(memory)
    assert listing["pending"][0]["person"] == "marco"

    curation.update_agenda(memory, item, due_ts=due + 60, done=True)
    listing = curation.list_agenda(memory)
    assert listing["pending"] == [] and listing["done"][0]["due_ts"] == due + 60

    curation.delete_agenda(memory, item)
    assert curation.list_agenda(memory) == {"pending": [], "done": []}
    with pytest.raises(curation.NotFound):
        curation.delete_agenda(memory, item)


def test_deleting_a_card_keeps_the_intentions_about_them(memory):
    person = card(memory)
    curation.add_agenda(memory, "salutare marco", time.time() + 60, person.person_id)

    curation.delete_person(memory, person.person_id)

    assert curation.list_agenda(memory)["pending"][0]["person_id"] == ""


# --- the routes ------------------------------------------------------------------


def brain_with(memory):
    return SimpleNamespace(memory=memory)


def test_a_missing_row_is_a_404(memory):
    with pytest.raises(HTTPException) as caught:
        routes.memory_person("nobody", brain_with(memory))
    assert caught.value.status_code == 404


def test_an_empty_fact_is_a_422(memory):
    person = card(memory)
    with pytest.raises(HTTPException) as caught:
        routes.add_person_fact(person.person_id, routes.TextBody(text="  "), brain_with(memory))
    assert caught.value.status_code == 422


def test_the_notebook_needs_the_memory_skill():
    memory = SimpleNamespace(rag=None)
    with pytest.raises(HTTPException) as caught:
        routes.delete_memory_entry(1, brain_with(memory))
    assert caught.value.status_code == 400


def test_the_people_route_still_lists_cards(memory):
    card(memory)
    people = json.loads(routes.memory_people(brain_with(memory)).body)
    assert people[0]["name"] == "marco" and people[0]["facts"] == ["gioca a minecraft"]
    assert isinstance(RosterEntry, type)
