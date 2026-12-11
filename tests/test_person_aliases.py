"""One person under two names is one card.

She, or the dream, would write "mela (tommycommandos)" for someone who goes
by both, and that string matched no card: a third card was minted next to
"mela" and "TommyCommandos", and the link she had made lived only in a note.
A name with two names in it now lands on the cards those names already have,
folds them into one, and the card answers to every name afterwards.
"""

from types import SimpleNamespace

import pytest

from src.core.memory.store import MemoryStore
from src.core.skills.dream.dreamer import Dreamer
from src.core.skills.social.people import (
    promote_entry,
    record_person,
    repair_alias_cards,
    resolve_or_create_card,
    split_aliases,
)
from src.core.skills.social.social import SocialMemory


@pytest.fixture
def memory():
    store = MemoryStore(":memory:")
    yield store
    store.close()


def account_card(memory, identity, name, session="s0"):
    entry = memory.roster.record(identity=identity, display_name=name,
                                 platform=identity.split(":")[0], session_id=session,
                                 is_1on1=True)
    return promote_entry(memory.roster, memory.people, entry)


def legacy_card(memory, name, fact):
    """A card minted by a version that took a composite name as one name."""
    entry = memory.roster.record(identity=f"named:{name.lower()}", display_name=name,
                                 platform="named")
    card = memory.people.create_from_entry(entry, reason="you marked them")
    memory.roster.set_promoted(entry.identity, card.person_id)
    memory.people.add_fact(card.person_id, fact, source="bea")
    return card


@pytest.mark.parametrize("raw,names", [
    ("mela (tommycommandos)", ["mela", "tommycommandos"]),
    ("mela aka Tommy", ["mela", "Tommy"]),
    ("mela a.k.a. Tommy", ["mela", "Tommy"]),
    ("mela / Tommy", ["mela", "Tommy"]),
    ("mela, detta Tommy", ["mela", "Tommy"]),
    ("@mela", ["mela"]),
    ("Mario Rossi", ["Mario Rossi"]),
    ("Akash", ["Akash"]),
    ("mela (Mela)", ["mela"]),
])
def test_names_are_split_only_where_two_names_were_written(raw, names):
    assert split_aliases(raw) == names


def test_a_composite_name_lands_on_the_card_one_of_its_names_has(memory):
    tommy = account_card(memory, "minecraft:abc", "TommyCommandos")

    card = resolve_or_create_card(memory.roster, memory.people, "mela (tommycommandos)")

    assert card.person_id == tommy.person_id
    assert memory.people.count() == 1
    assert card.primary_name == "TommyCommandos"
    assert [n.lower() for n in card.display_names] == ["tommycommandos", "mela"]
    # and from now on "mela" alone is them too
    assert memory.people.find_by_name("mela").person_id == tommy.person_id


def test_a_composite_name_joins_two_cards_that_were_one_person(memory):
    tommy = account_card(memory, "minecraft:abc", "TommyCommandos")
    mela = account_card(memory, "telegram:42", "mela")
    memory.people.add_fact(mela.person_id, "lives in Rome")

    card = resolve_or_create_card(memory.roster, memory.people, "mela (TommyCommandos)")

    assert memory.people.count() == 1
    assert {"minecraft:abc", "telegram:42"} <= set(card.identities)
    assert "lives in Rome" in card.facts
    assert card.person_id in (tommy.person_id, mela.person_id)


def test_an_unknown_composite_name_mints_one_clean_card(memory):
    card = resolve_or_create_card(memory.roster, memory.people, "mela (tommycommandos)")

    assert memory.people.count() == 1
    assert card.primary_name == "mela"
    assert "tommycommandos" in card.display_names
    assert "mela (tommycommandos)" not in card.display_names


def test_a_display_name_with_brackets_stays_a_name(memory):
    mario = account_card(memory, "telegram:9", "Mario (work)")
    account_card(memory, "telegram:10", "work")

    card = record_person(memory.roster, memory.people, "Mario (work)")

    assert card.person_id == mario.person_id
    assert memory.people.count() == 2


def test_the_boot_repair_folds_the_duplicates_already_on_disk(memory):
    tommy = account_card(memory, "minecraft:abc", "TommyCommandos")
    legacy_card(memory, "mela (tommycommandos)", "is TommyCommandos on minecraft")

    folded = repair_alias_cards(memory.roster, memory.people)

    assert folded == 1
    [card] = memory.people.all()
    assert card.person_id == tommy.person_id
    assert card.primary_name == "TommyCommandos"
    assert "is TommyCommandos on minecraft" in card.facts
    assert "mela" in card.display_names
    assert not any("(" in n for n in card.display_names)
    # nothing left to do the second time
    assert repair_alias_cards(memory.roster, memory.people) == 0


def test_the_boot_repair_cleans_a_lone_composite_card(memory):
    legacy_card(memory, "mela (tommycommandos)", "likes cats")

    assert repair_alias_cards(memory.roster, memory.people) == 0

    [card] = memory.people.all()
    assert card.primary_name == "mela"
    assert card.display_names == ["mela", "tommycommandos"]


def test_the_prompt_names_every_name_they_go_by(memory):
    card = resolve_or_create_card(memory.roster, memory.people, "mela (tommycommandos)")

    assert "also known as tommycommandos" in memory.people.get(card.person_id).render()


# --- she says it herself -----------------------------------------------------

class SocialConfig:
    def __init__(self):
        self.skills = {"social_memory": {"enabled": True}}


def social_skill(memory):
    skill = SocialMemory(SocialConfig(), bus=None, expression=None,
                         context=SimpleNamespace(memory=memory, history_manager=None))
    skill.initialize()
    skill.active = True
    return skill


def test_remember_person_with_another_name_merges_the_cards(memory):
    tommy = account_card(memory, "minecraft:abc", "TommyCommandos")
    mela = account_card(memory, "telegram:42", "mela")

    social_skill(memory)._tool_remember_person(
        "mela", "plays with me on minecraft", also_known_as="TommyCommandos")

    # which of two equal cards survives is a tie on clocks that tick in 15ms
    # steps (windows): what matters is that one is left, holding both
    [card] = memory.people.all()
    assert card.person_id in (tommy.person_id, mela.person_id)
    assert "plays with me on minecraft" in card.facts
    assert {"minecraft:abc", "telegram:42"} <= set(card.identities)


# --- the dream says it -------------------------------------------------------

class ScriptedLLM:
    def __init__(self, reply):
        self.reply = reply

    async def complete_json(self, user_input, system_prompt=None, history=None):
        return self.reply


class History:
    def set_session_title(self, session_id, title):
        return True


async def test_the_dream_aka_merges_the_two_cards(memory):
    tommy = account_card(memory, "minecraft:abc", "TommyCommandos")
    mela = account_card(memory, "telegram:42", "mela")
    for role, text in (("user", "[mela] sono tommy su minecraft"), ("bea", "ah!")):
        memory.conversations.add(
            conversation_key="telegram:42", role=role, content=text,
            author_identity="telegram:42" if role == "user" else None,
            display_name="mela" if role == "user" else "bea", session_id="tonight")
    reply = {"title": "una sera", "people": [
        {"name": "mela", "aka": ["TommyCommandos"], "facts": ["is TommyCommandos"],
         "attitude": ""}]}

    await Dreamer(llm=ScriptedLLM(reply), history_manager=History(), roster=memory.roster,
                  people=memory.people, selflore=memory.selflore, recent=memory.hot,
                  sessions=memory.sessions, conversations=memory.conversations).run()

    [card] = memory.people.all()
    assert card.person_id in (tommy.person_id, mela.person_id)
    assert {"minecraft:abc", "telegram:42"} <= set(card.identities)
    assert "is TommyCommandos" in card.facts


# --- the owner says it -------------------------------------------------------

def test_the_dashboard_merges_cards_and_keeps_every_name(memory):
    from src.web.routers.memory import MergePeople, memory_people_merge

    tommy = account_card(memory, "minecraft:abc", "TommyCommandos")
    mela = legacy_card(memory, "mela", "lives in Rome")

    out = memory_people_merge(MergePeople(into=tommy.person_id, others=[mela.person_id],
                                          aliases=["Tommy"]),
                              brain=SimpleNamespace(memory=memory))

    assert memory.people.count() == 1
    assert out["name"] == "TommyCommandos"
    assert {"mela", "Tommy"} <= set(out["names"])
    assert "lives in Rome" in memory.people.get(tommy.person_id).facts
