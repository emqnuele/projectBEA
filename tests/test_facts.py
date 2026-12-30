"""Facts that live: none pushed out, the right ones in front of her, the old ones as past."""

from types import SimpleNamespace

import pytest

from src.core.config import BrainConfig
from src.core.memory.facts import FACTS_SHOWN, Fact, meant
from src.core.memory.store import MemoryStore
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.social.people import merge_cards
from src.core.skills.social.social import SocialMemory
from tests.test_rag import WordEmbedder


@pytest.fixture(params=["with a model", "with words alone"])
def memory(request):
    m = MemoryStore(":memory:", embedder=WordEmbedder() if request.param == "with a model" else None)
    yield m
    m.close()


def person(memory, name="marco", identity="discord:1"):
    entry = memory.roster.record(identity=identity, display_name=name, platform="discord")
    card = memory.people.create_from_entry(entry)
    memory.roster.set_promoted(identity, card.person_id)
    return card.person_id


def fill(memory, who, n=30):
    for i in range(n):
        memory.people.add_fact(who, f"una cosa qualunque numero {i}")


def said(text, identity="discord:1"):
    return Perception(PerceptionKind.CHAT, "chat:discord", text,
                      author=Author("discord", identity.split(":")[1], "marco"))


@pytest.fixture
def social(memory):
    s = SocialMemory(BrainConfig(), bus=None, expression=None, context=SimpleNamespace(
        memory=memory, history_manager=SimpleNamespace(session_id="s")))
    s.initialize()
    s.active = True
    return s


def test_nothing_is_ever_pushed_off_a_card(memory):
    who = person(memory)
    memory.people.add_fact(who, "allergico alle noci", source="owner")
    fill(memory, who, 200)
    assert len(memory.people.get(who).facts) == 201


def test_what_belongs_to_the_moment_is_in_front_of_her(memory, social):
    who = person(memory)
    memory.people.add_fact(who, "il suo gatto si chiama Oreo")
    fill(memory, who)
    told = social.context_for([said("il gatto oggi mi ha svegliato alle cinque")])
    assert "Oreo" in told and "numero 29" in told
    assert "23 more with recall_person" in told
    assert "Oreo" not in social.context_for([said("che caldo che fa oggi")])


def test_a_short_card_is_shown_whole(memory):
    who = person(memory)
    fill(memory, who, FACTS_SHOWN)
    shown = memory.facts.for_card(who, "qualcosa")
    assert [f.text for f in shown] == memory.people.get(who).facts


async def test_what_stops_being_true_becomes_the_past(memory, social):
    who = person(memory)
    memory.people.add_fact(who, "vive a Roma")
    memory.people.add_fact(who, "suona il basso")
    remember = next(t for t in social.tools() if t.name == "remember_person")
    told = remember.handler(name="marco", note="vive a Oslo", instead_of="viveva a Roma")
    assert "used to be: vive a Roma" in told
    card = memory.people.get(who)
    assert card.facts == ["suona il basso", "vive a Oslo"] and card.past == ["vive a Roma"]
    whole = social._tool_recall_person("marco")
    assert "What used to be true:\n- vive a Roma (until " in whole


def test_something_true_again_comes_back(memory):
    who = person(memory)
    rome = memory.people.add_fact(who, "vive a Roma")
    memory.people.add_fact(who, "vive a Oslo", replaces=[rome])
    assert memory.people.add_fact(who, "Vive a Roma.") == rome
    assert set(memory.people.get(who).facts) == {"vive a Oslo", "vive a Roma"}


def test_a_fact_of_somebody_else_is_never_touched(memory):
    marco, luca = person(memory), person(memory, "luca", "discord:2")
    theirs = memory.people.add_fact(luca, "vive a Roma")
    memory.people.add_fact(marco, "vive a Oslo", replaces=[theirs, 999])
    assert memory.people.get(luca).facts == ["vive a Roma"]


def test_two_cards_folded_keep_everything(memory):
    marco, luca = person(memory), person(memory, "luca", "discord:2")
    old = memory.people.add_fact(luca, "vive a Roma")
    memory.people.add_fact(luca, "vive a Oslo", replaces=[old])
    fill(memory, luca, 20)
    fill(memory, marco, 20)
    card = merge_cards(memory.people, memory.people.get(marco), memory.people.get(luca))
    assert len(card.facts) == 21 and card.past == ["vive a Roma"]


def test_somebody_who_is_talked_about_comes_to_mind(memory, social):
    luca = person(memory, "luca", "discord:2")
    memory.people.add_fact(luca, "suona il basso")
    told = social.context_for([said("hai sentito luca ultimamente?")])
    assert "[WHO THEY ARE TALKING ABOUT]\n- **luca**" in told and "suona il basso" in told
    assert "TALKING ABOUT" not in social.context_for([said("hai mangiato?")])


def test_vectors_are_filled_in_and_dropped_with_the_model(memory):
    who = person(memory)
    fill(memory, who, 3)
    memory.selflore.append_fact("ama la pizza")
    assert memory.facts.fill() == (4 if memory.embedder else 0)
    memory.facts.forget_vectors()
    assert not memory.db.scalar("SELECT COUNT(*) FROM facts WHERE embedding IS NOT NULL")


def test_what_she_knows_of_herself_comes_back_when_it_matters(memory):
    memory.selflore.append_fact("odia l'ananas sulla pizza")
    for i in range(20):
        memory.selflore.append_fact(f"una cosa di lei {i}")
    always = memory.selflore.shown()
    assert "odia l'ananas sulla pizza" not in always
    found = memory.facts.about_her("che pizza prendiamo?", but=always)
    assert [f.text for f in found] == ["odia l'ananas sulla pizza"]


def test_which_one_she_means():
    known = [Fact(1, "vive a Roma", "bea", 0), Fact(2, "ha un gatto che si chiama Oreo", "bea", 0)]
    assert meant("viveva a Roma", known).id == 1
    assert meant("vive a Milano", [known[1]]) is None and meant("", known) is None
