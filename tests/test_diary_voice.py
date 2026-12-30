"""A diary page is hers: it has no speaker.

The diary prompt asked the model for a `user_id` and showed "owner" as the
example, and the page was saved as something a person said, under that name.
So recall gave her own page back to her as "owner: Caro diario...", and she
read her diary as if the owner had written it.
"""

from types import SimpleNamespace

import pytest

from src.core.memory.db import Database
from src.core.memory.store import MemoryStore
from src.core.skills.memory.memory import DIARY_HEADER, MemorySkill

SESSION = "session_tonight"
PAGE = "Caro diario, oggi marco mi ha parlato della patch e non vedo l'ora."


class Embedder:
    dim = 2

    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


class OwnerGenerator:
    """Answers the way the old prompt taught the model to."""

    async def generate_diary(self, transcript, **about):
        return {"diary_content": PAGE, "tags": ["marco"], "user_id": "owner"}


@pytest.fixture
def memory():
    store = MemoryStore(":memory:", embedder=Embedder(), min_similarity=0.0)
    yield store
    store.close()


def skill(memory) -> MemorySkill:
    config = SimpleNamespace(skills={"memory": {"enabled": True}})
    context = SimpleNamespace(memory=memory, history_manager=None)
    built = MemorySkill(config, None, None, context)
    built.initialize()
    built.generator = OwnerGenerator()
    built.active = True
    return built


def talked(memory):
    add = memory.conversations.add
    add(conversation_key="telegram:55", role="user", kind="chat", surface="telegram",
        content="[marco] bea domani esce la patch", platform="telegram",
        author_identity="telegram:7", display_name="marco", session_id=SESSION, ts=10.0)
    add(conversation_key="telegram:55", role="bea", kind="chat", surface="chat:telegram",
        content="ci gioco subito", platform="telegram", display_name="bea",
        session_id=SESSION, ts=11.0)


async def test_a_page_is_saved_as_hers_whatever_user_id_the_model_sends(memory):
    talked(memory)

    assert await skill(memory)._process_session_async(SESSION)

    row = memory.db.query_one(
        "SELECT source, who_name, who_identity FROM memories WHERE scope = 'diary'")
    assert row["source"] == "bea"
    assert row["who_name"] == ""
    assert row["who_identity"] is None


async def test_recall_gives_the_page_back_as_her_diary_not_as_someone_speaking(memory):
    talked(memory)
    written = skill(memory)
    await written._process_session_async(SESSION)

    found = written.retrieve_context("marco patch", limit=3)

    assert DIARY_HEADER in found
    assert PAGE in found
    assert "owner:" not in found
    # a page is not a line she said to someone, nor a fact a person told her
    assert "THINGS YOU SAID BEFORE" not in found
    assert "[LONG TERM MEMORY]" not in found


def test_a_page_an_older_version_filed_as_a_person_still_reads_as_hers(memory):
    """Before the store is repaired, recall must not hand it over under a name."""
    memory.rag.remember(scope="diary", scope_key="old", text=PAGE, who="owner",
                        source="person")

    found = skill(memory).retrieve_context("marco patch", limit=3)

    assert DIARY_HEADER in found
    assert "owner:" not in found


def test_the_pages_already_saved_are_put_right_when_the_store_opens(tmp_path):
    path = tmp_path / "bea.db"
    db = Database(str(path)).init()
    db.execute(
        "INSERT INTO memories (scope, scope_key, who_identity, who_name, text, source, "
        "created_at) VALUES ('diary', 's1', 'owner', 'owner', ?, 'person', 1.0)", (PAGE,))
    db.execute(
        "INSERT INTO memories (scope, scope_key, who_identity, who_name, text, source, "
        "created_at) VALUES ('person', 'p1', 'telegram:7', 'marco', "
        "'marco aspetta la patch', 'person', 1.0)")
    db.close()

    db = Database(str(path)).init()
    try:
        page = db.query_one("SELECT source, who_name, who_identity FROM memories "
                            "WHERE scope = 'diary'")
        note = db.query_one("SELECT source, who_name, who_identity FROM memories "
                            "WHERE scope = 'person'")
    finally:
        db.close()

    assert (page["source"], page["who_name"], page["who_identity"]) == ("bea", "", None)
    # only the diary: what a person said stays theirs
    assert (note["source"], note["who_name"], note["who_identity"]) == (
        "person", "marco", "telegram:7")


def test_the_repair_is_a_no_op_on_a_clean_store(tmp_path):
    path = tmp_path / "bea.db"
    Database(str(path)).init().close()
    db = Database(str(path)).init()
    try:
        assert db.scalar("SELECT COUNT(*) FROM memories") == 0
    finally:
        db.close()


def test_the_prompt_no_longer_asks_who_wrote_the_page():
    with open("data/prompts/diary.md", encoding="utf-8") as f:
        prompt = f.read()
    assert "user_id" not in prompt
    assert '"owner"' not in prompt
