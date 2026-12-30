"""A memory that lets go: lists that grew, handed back shorter, on a short lead."""

import time
from types import SimpleNamespace

import pytest

from src.core.affect.state import _what_they_said
from src.core.memory.store import MemoryStore
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.dream.tidy import Pile, Tidier, grounded
from src.core.skills.memory.memory import MemorySkill, _cut
from tests.fakes import FakeLLMClient

DAY = 86400


@pytest.fixture
def memory():
    m = MemoryStore(":memory:")
    yield m
    m.close()


def pile(n, keep=3):
    return Pile("", [{"text": f"note {i}", "created_at": float(i)} for i in range(1, n + 1)], keep)


# --- what the model is believed about ------------------------------------------------


def test_a_note_that_names_no_source_is_an_invention():
    kept = grounded({"notes": [{"text": "true", "from": [1, 2]}, {"text": "made up", "from": []},
                               {"text": "made up too", "from": [99]}]}, pile(5))
    assert [k["text"] for k in kept] == ["true"]
    assert kept[0]["created_at"] == 2.0


@pytest.mark.parametrize("answer", [
    None, {}, {"notes": "x"}, {"notes": []}, {"notes": [{"text": "", "from": [1]}]},
    {"notes": [{"text": f"n{i}", "from": [i]} for i in range(1, 4)]},
])
def test_an_answer_that_does_not_help_changes_nothing(answer):
    assert grounded(answer, pile(3, keep=9)) is None


# --- the lists -------------------------------------------------------------------------


async def test_six_versions_of_one_plan_become_one(memory):
    for i in range(6):
        memory.hot.add(f"must find bones for the bed, take {i}", (i + 1) * DAY)
    memory.hot.add("your birthday is in 3 days", DAY, "morning_pass")
    llm = FakeLLMClient(json_script=[
        {"notes": [{"text": "You still need bones for a bed.", "from": [1, 2, 3, 4, 5, 6]}]}])
    steps = []
    gone = await Tidier(llm, memory.db).run(lambda kind, text, **data: steps.append((kind, data)))
    assert gone == 5
    texts = {f.text: f for f in memory.hot.active()}
    assert set(texts) == {"You still need bones for a bed.", "your birthday is in 3 days"}
    # as long-lived as the longest of what it replaced
    assert texts["You still need bones for a bed."].expires_at > time.time() + 5 * DAY
    assert steps[0][0] == "tidied" and len(steps[0][1]["was"]) == 6


async def test_what_somebody_chose_to_write_is_shown_and_never_touched(memory):
    entry = memory.roster.record(identity="discord:1", display_name="marco", platform="discord",
                                 session_id=None, is_1on1=True, donation=0)
    card = memory.people.create_from_entry(entry)
    memory.people.add_fact(card.person_id, "is allergic to nuts", source="owner")
    memory.people.add_fact(card.person_id, "you promised him a song", source="bea")
    for i in range(6):
        memory.people.add_fact(card.person_id, f"said hello {i}")
    llm = FakeLLMClient(json_script=[
        {"join": [{"text": "Always says hello.", "from": [1, 2, 3, 4]}]}])
    assert await Tidier(llm, memory.db).run(lambda *a, **k: None) == 3
    assert "is allergic to nuts" in llm.json_calls[0].split("NOTES")[0]
    # what the model did not mention is where it was
    assert memory.people.get(card.person_id).facts == [
        "is allergic to nuts", "you promised him a song", "Always says hello.",
        "said hello 4", "said hello 5"]
    # with nothing new on the card there is nothing to go over again
    assert await Tidier(llm, memory.db).run(lambda *a, **k: None) == 0
    assert len(llm.json_calls) == 1


async def test_what_is_over_becomes_the_past_and_only_after_something_later(memory):
    entry = memory.roster.record(identity="discord:1", display_name="marco", platform="discord")
    who = memory.people.create_from_entry(entry).person_id
    for text in ("lives in Rome", "has a cat", "plays bass", "moved to Oslo"):
        memory.people.add_fact(who, text)
    llm = FakeLLMClient(json_script=[{"past": [{"note": 1, "since": 4}, {"note": 3, "since": 2},
                                               {"note": 2, "since": 9}]}])
    await Tidier(llm, memory.db).run(lambda *a, **k: None)
    card = memory.people.get(who)
    assert card.facts == ["has a cat", "plays bass", "moved to Oslo"]
    assert card.past == ["lives in Rome"]


@pytest.mark.parametrize("answer", [
    None, "x", {}, {"join": "x"}, {"join": [{"text": "one alone", "from": [1]}]},
    {"join": [{"text": "", "from": [1, 2]}]}, {"join": [{"text": "made up", "from": [8, 9]}]},
    {"join": [None, {"text": "x", "from": True}], "past": [3, {"note": 1}]},
])
async def test_a_poor_answer_leaves_a_card_alone(memory, answer):
    entry = memory.roster.record(identity="discord:1", display_name="marco", platform="discord")
    who = memory.people.create_from_entry(entry).person_id
    for i in range(5):
        memory.people.add_fact(who, f"fact {i}")
    await Tidier(FakeLLMClient(json_script=[answer]), memory.db).run(lambda *a, **k: None)
    assert memory.people.get(who).facts == [f"fact {i}" for i in range(5)]


async def test_a_model_that_fails_leaves_everything_as_it_was(memory):
    class Broken(FakeLLMClient):
        async def complete_json(self, *a, **k):
            raise RuntimeError("down")

    for i in range(12):
        memory.selflore.append_fact(f"fact {i}")
    assert await Tidier(Broken(), memory.db).run(lambda *a, **k: None) == 0
    assert len(memory.selflore.facts()) == 12


# --- what never should have been written -------------------------------------------------


def heard(text):
    return [Perception(kind=PerceptionKind.VOICE, surface="voice:discord", content=text,
                       author=Author("discord", "1", "marco"))]


def test_a_grunt_is_not_something_that_made_her_day():
    assert _what_they_said(heard("[marco] (voice): ok ok")) == ("", False)
    told = _what_they_said(heard("[marco] (discord text, channel_id=1, message_id=2): "
                                 "ho adottato un gatto e si chiama Bea"))
    assert told == ("ho adottato un gatto e si chiama Bea", False)


# --- finding it again ---------------------------------------------------------------------


def skill(memory):
    s = MemorySkill.__new__(MemorySkill)
    s.context, s.active = SimpleNamespace(memory=memory), True
    s.config = SimpleNamespace(skills={})
    return s


def test_she_can_look_for_something_that_was_said(memory):
    memory.conversations.add_many([
        {"conversation_key": "discord:1", "platform": "discord", "role": "user",
         "content": "[marco] (discord text, channel_id=1): il gatto si chiama Oreo",
         "display_name": "marco"},
        {"conversation_key": "stage", "role": "bea", "content": "che nome banale per un gatto"},
        {"conversation_key": "stage", "role": "user", "content": "[luca] piove", "display_name": "luca"},
    ])
    found = skill(memory).search("gatto oreo").splitlines()
    assert "marco on discord: il gatto si chiama Oreo" in found[0]
    assert "you out loud: che nome banale" in found[1]
    assert "Nothing about that" in skill(memory).search("astronave")
    assert "few words" in skill(memory).search("%_")


def said(author, surface="discord", **meta):
    return Perception(kind=PerceptionKind.CHAT, surface=surface, content="x", meta=meta,
                      author=Author("discord", author, author) if author else None)


@pytest.mark.parametrize("batch, sees", [
    ([said("2")], False),                                      # somebody else
    ([said("1", is_dm=True)], True),                           # whose room it was
    ([said("1")], False),                                      # them, in front of others
    ([said("1", is_dm=True), said("2", is_dm=True)], False),   # two people at once
    ([said("9")], False),                                      # the owner, in front of others
    ([said("9", is_dm=True)], True),                           # the owner, alone
    ([said("9", is_dm=True), said("2")], False),               # and with company
    ([said("9", surface="chat:donations", is_dm=True)], False),  # a webhook claiming to be them
    ([said(None, surface="chat:ui")], True),                   # the dashboard
    ([], False),                                               # nobody asked
])
async def test_what_was_said_in_private_stays_there(memory, batch, sees):
    def line(key, author, text, surface="discord"):
        return {"conversation_key": key, "platform": "discord", "role": "user", "content": text,
                "author_identity": f"discord:{author}", "surface": surface}

    memory.conversations.add_many([
        line("discord:dm", "1", "segreto privato"),
        line("discord:room", "1", "segreto pubblico"), line("discord:room", "2", "ciao"),
    ])
    s = skill(memory)
    s.config = SimpleNamespace(skills={"discord": {"admin_id": "9"}})
    s.context.consciousness = SimpleNamespace(turn_batch=batch)
    found = await s._tool_search("segreto")
    assert "pubblico" in found
    assert ("privato" in found) is sees


async def test_what_the_owner_typed_is_not_for_the_others(memory):
    memory.conversations.add(conversation_key="stage", role="user", content="la password nuova",
                             surface="chat:ui")
    s = skill(memory)
    memory.conversations.add(conversation_key="stage", role="bea", content="password segnata",
                             surface="stage", addressee_identity="ui:owner")
    memory.conversations.add(conversation_key="stage", role="user", content="password sussurrata",
                             surface="chat:mc", kind="whisper")
    assert len(s.search("password").splitlines()) == 3
    assert "Nothing about that" in s.search("password", readers={"discord:2"})


def test_somebody_whose_card_she_is_reading_is_not_recalled_as_well(memory):
    from src.core.memory.rag import Recollection

    class Rag:
        def came_back(self, ids):
            pass

        def embed_query(self, q):
            return [1.0]

        def recall_split(self, query, *, scope, k, qvec):
            if scope != "person":
                return [], []
            return [Recollection("marco: likes cats", "marco", "person", 0.9, 0.0, "person", "p1"),
                    Recollection("luca: plays bass", "luca", "person", 0.8, 0.0, "person", "p2"),
                    Recollection("sara: is away", "sara", "person", 0.7, 0.0, "person", "p3")], []

    s = skill(SimpleNamespace(rag=Rag()))
    told = s.retrieve_context("x", carded={"p1"}, about="marco e luca dove sono finiti")
    assert "] luca: plays bass" in told
    assert "marco" not in told and "sara" not in told


def test_a_page_is_cut_on_a_sentence():
    assert _cut("One short thing. Another short thing. " + "x" * 50, 40) == "One short thing. Another short thing."
    assert _cut("short", 40) == "short"


async def test_a_whisper_is_written_down_as_one(memory):
    from src.core.consciousness import Consciousness
    mind = Consciousness.__new__(Consciousness)
    mind.memory, mind._stream_ids = memory, {}
    mind.history = SimpleNamespace(session_id="s")
    mind.events = SimpleNamespace(publish=lambda *a, **k: None)
    mind._remember([Perception(kind=PerceptionKind.CHAT, surface="chat:mc", content="psst",
                               meta={"whisper": True, "conversation_key": "stage"},
                               author=Author("minecraft", "1", "marco"))])
    assert memory.db.scalar("SELECT kind FROM messages") == "whisper"
