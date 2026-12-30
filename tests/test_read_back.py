"""Looking for what was really said, and reading it again as it went."""

import datetime
from types import SimpleNamespace

import pytest

from src.core.memory.store import MemoryStore
from src.core.skills.memory.memory import FOUND_CHARS, MemorySkill

LUCA, MARCO = "telegram:7", "telegram:9"


def at(day, clock="12:00"):
    return datetime.datetime.fromisoformat(f"{day}T{clock}").timestamp()


@pytest.fixture
def memory():
    store = MemoryStore(":memory:")
    yield store
    store.close()


@pytest.fixture
def skill(memory):
    config = SimpleNamespace(skills={"memory": {"enabled": True}}, timezone="", language="",
                             persona={"name": "Bea"})
    memory.roster.record(identity=LUCA, display_name="Luca", platform="telegram")
    return MemorySkill(config, bus=None, expression=None, context=SimpleNamespace(memory=memory))


def said(memory, room, text, ts, *, who="", identity="", role="user", surface="", platform=""):
    return memory.conversations.add(
        conversation_key=room, role=role, content=text, ts=ts, display_name=who,
        author_identity=identity or None, surface=surface, platform=platform or room.split(":")[0],
        session_id="s")


def a_month(memory):
    said(memory, LUCA, "[Luca] il gatto si chiama Oreo", at("2026-05-01"), who="Luca", identity=LUCA)
    said(memory, LUCA, "come i biscotti", at("2026-05-01", "12:01"), role="bea")
    said(memory, LUCA, "[Luca] esatto", at("2026-05-01", "12:02"), who="Luca", identity=LUCA)
    said(memory, MARCO, "[Marco] il gatto dorme", at("2026-05-03"), who="Marco", identity=MARCO)
    said(memory, "dashboard:owner", "[ema] il gatto ha 100% ragione", at("2026-05-04"), who="ema",
         identity="ui:user", surface="chat:ui", platform="ui")


def numbers(found):
    return [int(row.split("#")[1].split()[0]) for row in found.splitlines() if "#" in row]


def test_exact_words_are_found_as_they_are(memory, skill):
    a_month(memory)
    assert numbers(skill.search("", exact="si chiama Oreo")) == [1]
    # neither is a wildcard: they are what was typed
    assert numbers(skill.search("", exact="100%")) == [5]
    assert "Nothing about that" in skill.search("", exact="gatto_")


@pytest.mark.parametrize("asked, found", [
    ({"since": "2026-05-02"}, [5, 4]),
    ({"until": "2026-05-03"}, [4, 1]),
    ({"since": "2026-05-03", "until": "2026-05-03"}, [4]),
    ({"where": "telegram"}, [4, 1]),
    ({"where": "The dashboard"}, [5]),
    ({"where": LUCA}, [1]),
    ({"said_by": "luca"}, [1]),
])
def test_the_search_is_narrowed_by_when_where_and_who(memory, skill, asked, found):
    a_month(memory)
    assert numbers(skill.search("gatto", **asked)) == found


def test_she_can_look_for_what_she_said_herself(memory, skill):
    a_month(memory)
    for herself in ("me", "Bea"):
        assert numbers(skill.search("", said_by=herself)) == [2]


def test_more_than_fits_is_on_the_next_page(memory, skill):
    for n in range(11):
        said(memory, LUCA, f"gatto {n}", at("2026-05-01", f"12:{n:02d}"), who="Luca", identity=LUCA)
    first, second = skill.search("gatto"), skill.search("gatto", page=2)

    assert "page 2" in first and "page 3" not in second
    assert numbers(first) + numbers(second) == list(range(11, 0, -1))


def test_a_long_line_is_shown_where_the_word_is(memory, skill):
    said(memory, LUCA, "bla " * 200 + "ornitorinco " + "bla " * 200, at("2026-05-01"), who="Luca")
    found = skill.search("ornitorinco")
    assert "ornitorinco" in found and len(found) < FOUND_CHARS + 80


def test_a_day_that_is_not_a_day_is_refused_and_not_ignored(memory, skill):
    a_month(memory)
    assert skill.search("gatto", since="ieri").startswith("FAILED")
    assert skill.read_back(day="2026-13-40").startswith("FAILED")
    assert skill.read_back().startswith("FAILED")


def test_a_line_is_read_with_what_was_around_it_and_only_there(memory, skill):
    a_month(memory)
    text = skill.read_back(line=2)

    assert text.splitlines() == [
        "[2026-05-01, telegram:7]",
        "- #1 12:00 Luca: il gatto si chiama Oreo",
        "> #2 12:01 you: come i biscotti",
        "- #3 12:02 Luca: esatto",
    ]


def test_a_day_says_where_she_talked_and_a_place_gives_the_lines(memory, skill):
    a_month(memory)
    assert "telegram:7: 3 lines, with Luca" in skill.read_back(day="2026-05-01")
    assert numbers(skill.read_back(day="2026-05-01", where="telegram")) == [1, 2, 3]
    assert "Nothing was said" in skill.read_back(day="2026-04-01")


def test_a_long_day_is_read_a_piece_at_a_time(memory, skill):
    for n in range(50):
        said(memory, LUCA, f"riga {n}", at("2026-05-01") + n, who="Luca", identity=LUCA)
    first = skill.read_back(day="2026-05-01", where=LUCA)
    assert "after=40" in first
    assert numbers(skill.read_back(day="2026-05-01", where=LUCA, after=40)) == list(range(41, 51))


def test_somebody_elses_private_talk_stays_shut_however_she_asks(memory, skill):
    """Luca is the one reading: nothing of Marco's, nor of the owner's, comes up."""
    a_month(memory)
    here = {LUCA}
    assert numbers(skill.search("gatto", readers=here)) == [1]
    assert numbers(skill.search("", since="2026-05-01", readers=here)) == [3, 2, 1]
    for other in (4, 5):
        assert skill.read_back(line=other, readers=here).startswith("FAILED")
    for day in ("2026-05-03", "2026-05-04"):
        assert "Nothing was said" in skill.read_back(day=day, readers=here)
        assert "Nothing was said there" in skill.read_back(day=day, where="telegram", readers=here) \
            or "Nothing was said" in skill.read_back(day=day, where="dashboard", readers=here)
    assert skill.read_back(line=1, readers=set()).startswith("FAILED")


def test_what_she_and_the_owner_said_is_the_owners_alone(memory, skill):
    a_month(memory)
    said(memory, "dashboard:owner", "è un segreto", at("2026-05-04", "13:00"), role="bea",
         surface="chat:ui", platform="dashboard")
    assert "segreto" in skill.search("segreto")
    assert "Nothing about that" in skill.search("segreto", readers={LUCA})
