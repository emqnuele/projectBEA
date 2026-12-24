"""Asleep, she goes over what is still open with people, and only believes what holds up."""

import asyncio
import time
from types import SimpleNamespace

import pytest

from src.core.events import EventManager
from src.core.memory.matters import LAPSE_AFTER, OUTCOME_SCOPE
from src.core.memory.store import MemoryStore
from src.core.skills.dream.dreamer import DEFAULT_PROMPT_PATH as DREAMER_PROMPT
from src.core.skills.dream.dreamer import Dreamer
from src.core.skills.dream.matters import MAX_ATTEMPTS, MattersPass
from src.core.skills.dream.surface import DreamSkill
from src.utils.prompts import load_text

EVENING = {"title": "An evening"}
CONFIG = SimpleNamespace(timezone="", language="", skills={"dream": {"enabled": True}},
                         persona={"name": "Bea", "owner": "Ada"})


class Embedder:
    dim = 2

    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


@pytest.fixture
def memory():
    store = MemoryStore(":memory:", embedder=Embedder(), min_similarity=0.0)
    yield store
    store.close()


class LLM:
    """Answers the consolidation with an evening, and the matters from a script."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.read = []

    async def complete_json(self, user_input, system_prompt=None, history=None):
        if "STILL OPEN" not in user_input:
            return EVENING
        self.read.append(user_input)
        answer = self.answers.pop(0) if self.answers else {"opened": []}
        if isinstance(answer, BaseException):
            raise answer
        return answer


def says(memory, name, text, *, key="telegram:7", session="s1", surface="chat:telegram",
         identity=None):
    identity = identity or f"telegram:{name.lower()}"
    memory.roster.record(identity=identity, display_name=name, platform=identity.split(":")[0],
                         session_id=session)
    memory.conversations.add(
        conversation_key=key, role="user", content=f"[{name}] {text}", surface=surface,
        author_identity=identity, display_name=name, session_id=session)
    time.sleep(0.02)  # the clock on windows moves in steps of 15ms


def a_group(memory, session="s1"):
    says(memory, "Nina", "I will bring you the song tomorrow", session=session)
    says(memory, "Teo", "good night everybody", session=session)


def song(**over):
    return {"who": "Nina", "what": "she owes you a song", "why": "you asked twice",
            "next": "she sends it", "quote": "I will bring you the song tomorrow",
            "where": "telegram:7", **over}


def sleeper(memory, llm):
    history = SimpleNamespace(session_id="s1", set_session_title=lambda *a: True)
    context = SimpleNamespace(memory=memory, history_manager=history, consciousness=None,
                              skill_registry=None, event_manager=EventManager())
    skill = DreamSkill(CONFIG, bus=None, expression=None, context=context)
    skill.initialize()
    skill.active = True
    skill.dreamer = Dreamer(llm=llm, history_manager=history, roster=memory.roster,
                            people=memory.people, selflore=memory.selflore, recent=memory.hot,
                            sessions=memory.sessions, conversations=memory.conversations)
    return skill


def dream(memory, *answers):
    llm = LLM(*answers)
    skill = sleeper(memory, llm)
    result = asyncio.run(skill.run_dream())
    record = memory.dreams.get(memory.dreams.latest(1)[0]["id"])
    return SimpleNamespace(result=result, llm=llm, record=record, changes=[
        s["data"]["change"] for s in record["steps"] if s["kind"] == "matter"])


def test_a_dream_opens_moves_and_closes_on_the_record(memory):
    a_group(memory)
    night = dream(memory, {"opened": [song()]})
    matter, = memory.matters.open()
    assert (matter.name, matter.what, matter.private) == ("Nina", "she owes you a song", False)
    assert night.changes == ["opened"] and night.record["counts"]["matters"] == 1

    says(memory, "Nina", "it is half written, friday I swear", session="s2")
    says(memory, "Teo", "nice", session="s2")
    night = dream(memory, {"moved": [{"id": matter.id, "now": "half written, due on friday",
                                      "quote": "it is half written, friday I swear"}]})
    assert night.changes == ["moved"]
    assert f"id {matter.id}, with Nina" in night.llm.read[0]

    says(memory, "Nina", "here is your song", session="s3")
    says(memory, "Teo", "finally", session="s3")
    night = dream(memory, {"closed": [{"id": matter.id, "how": "she sent it on friday",
                                       "quote": "here is your song"}]})
    assert night.changes == ["closed"] and memory.matters.open() == []
    assert memory.rag.count(OUTCOME_SCOPE, matter.person_id) == 1


def test_what_does_not_hold_up_is_refused_and_written_in_the_diary_of_the_dream(memory):
    a_group(memory)
    night = dream(memory, {"opened": [song(who="Teo"), song(quote="a line nobody said"), "junk"],
                           "closed": [{"id": 99, "how": "done", "quote": "good night everybody"}]})
    assert night.changes == ["refused"] * 3
    assert memory.matters.open() == [] and night.result["ok"]


@pytest.mark.parametrize("answer", [
    None, [], {}, "sorry", {"notes": []}, {"opened": "Nina", "closed": None}, TimeoutError()])
def test_an_unusable_answer_changes_nothing_and_breaks_nothing(memory, answer):
    a_group(memory)
    dream(memory, {"opened": [song()]})
    before = memory.matters.open()
    says(memory, "Nina", "hello again", session="s2")
    says(memory, "Teo", "hello", session="s2")
    night = dream(memory, answer)
    assert memory.matters.open() == before
    assert night.record["status"] == "done" and night.record["titles"] == ["An evening"]


def test_at_most_two_new_ones_come_out_of_a_sitting(memory):
    for name in ("Nina", "Teo", "Leo"):
        says(memory, name, f"{name} will bring you the song")
    night = dream(memory, {"opened": [
        song(who=name, quote=f"{name} will bring you the song") for name in ("Nina", "Teo", "Leo")]})
    assert night.changes == ["opened", "opened", "refused"]


def test_two_proposals_about_one_person_leave_one_matter(memory):
    a_group(memory)
    says(memory, "Nina", "and I bet you ten euros on it")
    says(memory, "Teo", "wow")
    dream(memory, {"opened": [song(), song(what="she bet you ten euros", next="one of you pays",
                                           quote="I bet you ten euros on it")]})
    assert [m.what for m in memory.matters.open()] == ["she bet you ten euros"]


def test_private_rooms_are_read_apart_one_person_at_a_time(memory):
    a_group(memory)
    says(memory, "Nina", "a secret of nina", key="telegram:nina")
    says(memory, "Nina", "another secret", key="telegram:nina")
    says(memory, "Ada", "a secret of ada", key="stage", surface="chat:ui", identity="ui:user")
    says(memory, "Ada", "from the dashboard", key="stage", surface="chat:ui", identity="ui:user")
    night = dream(memory)
    public, nina, ada = night.llm.read
    assert "secret" not in public and "good night everybody" in public
    assert "a secret of nina" in nina and "good night everybody" not in nina and "ada" not in nina
    assert "a secret of ada" in ada and "nina" not in ada


def test_a_private_matter_is_not_shown_to_the_public_reading_but_may_end_in_public(memory):
    says(memory, "Nina", "I will tell you why tomorrow", key="telegram:nina")
    says(memory, "Nina", "good night", key="telegram:nina")
    dream(memory, {"opened": [song(
        what="she left without a word", quote="I will tell you why tomorrow",
        where="telegram:nina")]})
    matter, = memory.matters.open()
    assert matter.private

    a_group(memory, "s2")
    closing = {"closed": [{"id": matter.id, "how": "she told you",
                           "quote": "I will bring you the song tomorrow"}]}
    night = dream(memory, closing, closing)
    public, nina = night.llm.read
    assert "she left without a word" not in public and "she left without a word" in nina
    # the public reading may not touch what it was never shown
    assert night.changes == ["refused", "closed"]
    assert memory.rag.count(OUTCOME_SCOPE, f"private:{matter.person_id}") == 1
    assert memory.rag.count(OUTCOME_SCOPE, matter.person_id) == 0


def test_the_owner_has_matters_from_the_dashboard_and_they_are_private(memory):
    for text in ("you owe me a birthday song", "do not forget"):
        says(memory, "Ada", text, key="stage", surface="chat:ui", identity="ui:user")
    dream(memory, {"opened": [song(who="Ada", what="you owe her a birthday song",
                                   quote="you owe me a birthday song", where="dashboard")]})
    matter, = memory.matters.open()
    assert (matter.name, matter.private) == ("Ada", True)


def test_a_dream_cut_short_takes_the_sitting_up_again(memory):
    a_group(memory)

    class Stuck(LLM):
        async def complete_json(self, user_input, system_prompt=None, history=None):
            if "STILL OPEN" in user_input:
                self.read.append(user_input)
                await asyncio.sleep(3600)
            return EVENING

    async def woken():
        llm = Stuck()
        skill = sleeper(memory, llm)
        going = asyncio.create_task(skill.run_dream())
        while not llm.read:
            await asyncio.sleep(0)
        skill.wake_up()
        return await going

    assert asyncio.run(woken())["woken"]
    assert memory.sessions.dreamed() == {"s1"} and memory.matters.open() == []

    night = dream(memory, {"opened": [song()]})
    assert night.changes == ["opened"]
    assert dream(memory).llm.read == []


def test_a_sitting_that_never_reads_is_left_after_a_few_tries(memory):
    a_group(memory)
    tries = sum(len(dream(memory, None).llm.read) for _ in range(MAX_ATTEMPTS + 2))
    assert tries == MAX_ATTEMPTS


def test_fourteen_days_later_it_is_let_go_in_silence(memory):
    entry = memory.roster.record(identity="telegram:nina", display_name="Nina", platform="telegram")
    nina = memory.people.create_from_entry(entry).person_id
    memory.matters.keep(nina, what="a bet", private=False)
    memory.db.execute("UPDATE matters SET updated_at = ?", (time.time() - LAPSE_AFTER - 1,))
    assert dream(memory).changes == ["lapsed"]
    assert memory.rag.count(OUTCOME_SCOPE) == 0 and memory.hot.active() == []


def test_the_pass_that_cannot_even_start_does_not_cost_the_dream(memory, monkeypatch):
    a_group(memory)
    monkeypatch.setattr(MattersPass, "run", lambda self: 1 / 0)
    night = dream(memory)
    assert night.record["status"] == "done" and memory.sessions.dreamed() == {"s1"}


def test_the_consolidation_is_told_to_leave_the_game_and_open_matters_out():
    """They used to push each other out of the few facts that fit in her prompt."""
    text = load_text(DREAMER_PROMPT)
    rules = text[text.index("- self_facts:"):text.index("- people:")]
    for left_out in ("coordinates", "crafting", "inventory", "deaths", "steps of a game",
                     "still open with one person"):
        assert left_out in " ".join(rules.split()), left_out
