"""A page is written by somebody who remembers the week, not only the evening.

The writer used to get one day of lines and nothing else: no card, no plan, no
page from the day before, no clock. "See you sunday" about a trip long agreed came
out as "maybe we meet on sunday", and recall gave her that back as her own memory.
"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from src.core.memory.store import MemoryStore
from src.core.memory.transcript import day_of, render_stream
from src.core.skills.dream.dreamer import Dreamer
from src.core.skills.memory.generator import DiaryGenerator
from src.core.skills.memory.memory import MemorySkill

TONIGHT, ROOM = "s_tonight", "telegram:7"


def at(day, hour, minute=0, month=12, year=2026):
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc).timestamp()


class Embedder:
    dim = 2

    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


class LLM:
    def __init__(self, answer):
        self.answer, self.asked, self.told = answer, "", ""

    async def complete_json(self, user_input, system_prompt=None, history=None):
        self.asked, self.told = user_input, system_prompt
        return self.answer


@pytest.fixture
def memory():
    store = MemoryStore(":memory:", embedder=Embedder(), min_similarity=0.0)
    store.roster.record(identity="telegram:7", display_name="nico", platform="telegram")
    entry = store.roster.mark("telegram:7")
    store.people.create_from_entry(entry)
    yield store
    store.close()


def card(memory):
    return memory.people.get_by_identity("telegram:7")


def says(memory, text, ts, *, by="nico", session=TONIGHT, room=ROOM):
    hers = by == "bea"
    memory.conversations.add(
        conversation_key=room, role="bea" if hers else "user", surface="telegram",
        content=text if hers else f"[{by}] {text}", display_name=by, session_id=session,
        author_identity=None if hers else "telegram:7", ts=ts)


def tonight(memory):
    says(memory, "allora ci vediamo domenica", at(30, 17, 20))
    says(memory, "a domenica!", at(30, 17, 24), by="bea")


async def written(memory):
    config = SimpleNamespace(skills={"memory": {"enabled": True}}, timezone="UTC", persona={})
    skill = MemorySkill(config, None, None, SimpleNamespace(memory=memory, history_manager=None))
    skill.initialize()
    llm = LLM({"diary_content": "Domenica io e nico andiamo al parco.", "tags": []})
    skill.generator = DiaryGenerator(llm, timezone="UTC")
    skill.active = True
    assert await skill._process_session_async(TONIGHT)
    return llm


async def test_what_is_on_the_card_and_what_is_planned_are_in_front_of_the_writer(memory):
    memory.people.add_fact(card(memory).person_id, "domenica andate al parco divertimenti")
    memory.hot.add("domenica 3 gennaio: il parco con nico", 86400)
    memory.agenda.add("chiedere a nico i biglietti", due_ts=at(2, 10, month=1, year=2027))
    tonight(memory)

    asked = (await written(memory)).asked

    known, day = asked.split("CONVERSATION HISTORY:")
    assert "nico: domenica andate al parco divertimenti (noted " in known
    assert "domenica 3 gennaio: il parco con nico" in known
    assert "chiedere a nico i biglietti (Saturday 2 January 2027, 10:00)" in known
    assert "ci vediamo domenica" in day and "parco" not in day


async def test_the_days_before_are_there_and_the_ones_after_are_not(memory):
    page = dict(scope="diary", source="bea")
    memory.rag.remember(**page, scope_key="s_old", text="Nico vuole provare le montagne russe.",
                        created_at=at(28, 22))
    memory.rag.remember(**page, scope_key="s_next", text="Siamo tornati dal parco.",
                        created_at=at(4, 22, month=1, year=2027))
    says(memory, "ho preso i biglietti", at(28, 21), session="s_old")
    says(memory, "che giornata", at(4, 21, month=1, year=2027), session="s_next")
    tonight(memory)

    known = (await written(memory)).asked.split("CONVERSATION HISTORY:")[0]

    assert "Monday 28 December 2026: Nico vuole provare le montagne russe." in known
    assert "ho preso i biglietti" in known
    assert "tornati" not in known and "che giornata" not in known


async def test_secrets_stay_out_of_a_page_anybody_may_be_told(memory):
    keep = dict(scope="note", source="bea", created_at=at(20, 10))
    memory.rag.remember(**keep, scope_key="secret:telegram:7", text="nico ha paura del buio")
    memory.rag.remember(**keep, scope_key="shared", text="il gatto si chiama Pixel")
    memory.matters.keep(card(memory).person_id, what="nico ti deve una confessione", private=True)
    tonight(memory)

    known = (await written(memory)).asked.split("CONVERSATION HISTORY:")[0]

    assert "Pixel" in known
    assert "buio" not in known and "confessione" not in known


async def test_the_page_is_about_its_own_day_whenever_it_is_written(memory):
    tonight(memory)

    told = (await written(memory)).told

    assert "Tuesday 30 December 2026" not in told  # 2026-12-30 is a Wednesday
    assert "The day is: Wednesday 30 December 2026" in told
    assert "Sunday 3 January" in told


async def test_a_memory_that_cannot_be_read_costs_nothing_but_itself(memory, monkeypatch):
    tonight(memory)
    monkeypatch.setattr(memory.hot, "active", lambda: 1 / 0)
    memory.people.add_fact(card(memory).person_id, "ama le montagne russe")

    assert "ama le montagne russe" in (await written(memory)).asked


def test_a_line_says_when_it_was_said_once_and_again_after_a_silence():
    def row(text, ts):
        return {"conversation_key": ROOM, "role": "bea", "content": text, "ts": ts}

    rows = [row("uno", at(30, 23, 50)), row("due", at(30, 23, 55)),
            row("tre", at(31, 0, 5)), row("quattro", at(31, 9))]

    assert render_stream(rows, "UTC").splitlines()[1:] == [
        "[Wednesday 30 December 2026, 23:50]", "you: uno", "you: due",
        "[Thursday 31 December 2026, 00:05]", "you: tre",
        "[Thursday 31 December 2026, 09:00]", "you: quattro"]
    assert day_of(rows, "UTC").startswith(
        "Wednesday 30 December 2026, until Thursday 31 December 2026, 09:00")


async def test_the_dream_reads_the_day_with_the_cards_and_files_it_on_that_day(memory):
    memory.people.add_fact(card(memory).person_id, "domenica andate al parco divertimenti")
    tonight(memory)
    llm = LLM({"title": "x", "people": [{"name": "nico", "facts": ["ha preso le ferie"]}],
               "conversations": [{"key": ROOM, "recap": "vi siete dati appuntamento"}]})
    dreamer = Dreamer(
        llm=llm, history_manager=SimpleNamespace(set_session_title=lambda *a: True),
        roster=memory.roster, people=memory.people, selflore=memory.selflore, recent=memory.hot,
        sessions=memory.sessions, conversations=memory.conversations, rag=memory.rag,
        timezone="UTC")

    await dreamer.run()

    assert "ALREADY KNOWN ABOUT THEM:\n- nico: domenica andate al parco" in llm.asked
    assert "Wednesday 30 December 2026" in llm.told
    dated = memory.db.query("SELECT created_at FROM memories WHERE scope IN "
                            "('conversation', 'person')")
    assert [r["created_at"] for r in dated] == [at(30, 17, 24)] * 2
