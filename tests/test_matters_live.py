"""What is open with somebody, in front of her: where it shows, and what she can do to it."""

import asyncio
import time
from types import SimpleNamespace

import pytest

from src.core.memory.store import MemoryStore
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.social.social import SocialMemory
from src.core.social.matters import HEADER, MANNERS

CONFIG = SimpleNamespace(
    skills={"social_memory": {"enabled": True}, "telegram": {"owner_id": "42"}},
    persona={"name": "Bea", "owner": "Ada"}, timezone="", language="")


@pytest.fixture
def memory():
    store = MemoryStore(":memory:")
    yield store
    store.close()


@pytest.fixture
def social(memory):
    context = SimpleNamespace(memory=memory, history_manager=SimpleNamespace(session_id="s"),
                              consciousness=SimpleNamespace(turn_batch=[]))
    skill = SocialMemory(CONFIG, bus=None, expression=None, context=context)
    skill.initialize()
    skill.active = True
    return skill


def person(memory, name, identity):
    entry = memory.roster.record(identity=identity, display_name=name,
                                 platform=identity.split(":")[0])
    return memory.people.create_from_entry(entry).person_id


def line(name="Nina", identity="telegram:nina", text="ciao", *, surface="chat:telegram",
         key="telegram:nina", kind=PerceptionKind.CHAT, **meta):
    platform, native = identity.split(":")
    return Perception(kind=kind, surface=surface, content=f"[{name}] {text}",
                      meta={"conversation_key": key, **meta},
                      author=Author(platform, native, name, is_owner=platform == "ui"))


# every room somebody can be met in, and whether it is a private one with them
def dm(**over):
    return line(is_dm=True, **over)


def everywhere_else(**who):
    return {
        "group": line(key="telegram:-9", **who),
        "call": line(surface="voice:discord", key="stage", kind=PerceptionKind.VOICE,
                     alone_with_speaker=True, **who),
        "game chat": line(surface="chat:mc", key="stage", room="game chat", **who),
        "whisper": line(surface="chat:mc", key="stage", room="game chat", whisper=True, **who),
        "stream chat": line(surface="chat:twitch", key="twitch:x", **who),
        "donation claiming a dm": line(surface="chat:donation", is_dm=True, **who),
    }


@pytest.mark.parametrize("room", [None, *everywhere_else()])
def test_a_private_matter_shows_in_a_private_chat_with_them_and_nowhere_else(memory, social, room):
    nina = person(memory, "Nina", "telegram:nina")
    memory.matters.keep(nina, what="the secret song", settles="she sends it", private=True)
    shown = social.context_for([dm() if room is None else everywhere_else()[room]])
    assert ("the secret song" in shown) is (room is None)


@pytest.mark.parametrize("speak, shown", [
    ({"enabled": False}, True),
    ({"enabled": True, "aloud": True, "dashboard": "written"}, True),
    # read out loud, a stream may be listening
    ({"enabled": True, "aloud": True, "dashboard": "voice"}, False),
])
def test_a_private_matter_of_the_owner_shows_on_the_dashboard_only_while_it_is_written(
        memory, social, monkeypatch, speak, shown):
    ada = person(memory, "Ada", "telegram:42")
    memory.matters.keep(ada, what="the birthday song", private=True)
    monkeypatch.setitem(CONFIG.skills, "speak", speak)
    dashboard = line("Ada", "ui:user", surface="chat:ui", key="dashboard:owner", is_dm=True)
    assert ("birthday" in social.context_for([dashboard])) is shown
    assert "birthday" in social.context_for([dm(name="Ada", identity="telegram:42",
                                                key="telegram:42")])


def test_a_second_person_in_the_turn_hides_the_private_ones(memory, social):
    nina = person(memory, "Nina", "telegram:nina")
    person(memory, "Teo", "telegram:teo")
    memory.matters.keep(nina, what="the secret song", private=True)
    other = dm(name="Teo", identity="telegram:teo", key="telegram:teo")
    assert "secret" not in social.context_for([dm(), other])
    assert "secret" not in social.context_for([other])


def test_a_public_matter_sits_next_to_the_card_wherever_they_are(memory, social):
    nina = person(memory, "Nina", "telegram:nina")
    kept = memory.matters.keep(nina, what="she owes you ten euros", why="you never lose",
                               settles="she pays", private=False)
    for room in [dm(), *everywhere_else().values()]:
        shown = social.context_for([room])
        assert shown.index("[WHO YOU'RE TALKING TO]") < shown.index(HEADER)
        assert f"#{kept.id} Nina" in shown and "she pays" in shown and MANNERS in shown
    teo = line("Teo", "telegram:teo", key="telegram:-9")
    assert HEADER not in (social.context_for([teo]) or "")


def test_a_grudge_says_what_it_is_over_only_where_it_was_said(memory, social):
    nina = person(memory, "Nina", "telegram:nina")
    memory.people.nudge_warmth(nina, -0.5, why="you sing like a goat", private=True)
    assert "goat" in social.context_for([dm()])
    for room in everywhere_else().values():
        shown = social.context_for([room])
        assert "goat" not in shown and "rubbed you the wrong way" in shown


def test_the_owner_note_is_there_as_before_with_a_grudge_next_to_it(memory, social):
    ada = person(memory, "Ada", "telegram:42")
    memory.people.nudge_warmth(ada, -0.5, why="you forgot the birthday")
    shown = social.context_for([line("Ada", "ui:user", surface="chat:ui", key="stage")])
    assert shown.startswith("[YOUR OWNER]\nAda is the person who runs you, and the same person on")
    assert 'over "you forgot the birthday"' in shown


# --- her tools ----------------------------------------------------------------


def use(social, name, **arguments):
    tool = {t.name: t for t in social.tools()}[name]
    return asyncio.run(tool.handler(**arguments))


def hears(memory, social, p, session="s"):
    """The perception is in front of her, and in the stream, like in a real turn."""
    social.context_for([p])
    memory.conversations.add(
        conversation_key=p.meta["conversation_key"], role="user", content=p.content,
        author_identity=p.author.identity, display_name=p.author.display_name,
        surface=p.surface, kind=p.kind.value, ts=p.ts, session_id=session)
    social.context.consciousness.turn_batch = [p]
    time.sleep(0.02)


SONG = {"who": "Nina", "what": "she owes you a song", "settles": "she sends it",
        "quote": "tomorrow I send you the song"}


def test_closing_is_only_there_when_something_is_open(memory, social):
    assert "close_matter" not in {t.name for t in social.tools()}
    hears(memory, social, dm(text="tomorrow I send you the song"))
    assert use(social, "open_matter", **SONG).startswith("Kept in mind")
    assert "close_matter" in {t.name for t in social.tools()}


def test_a_matter_opened_on_the_spot_follows_the_same_rules(memory, social):
    hears(memory, social, dm(text="tomorrow I send you the song"))
    assert "FAILED" in use(social, "open_matter", **{**SONG, "quote": "a line nobody said"})
    assert "FAILED" in use(social, "open_matter", **{**SONG, "who": "Teo"})
    use(social, "open_matter", **SONG)
    matter, = memory.matters.open()
    assert matter.private

    refused = use(social, "close_matter", matter=matter.id, how="she never answered",
                  quote="tomorrow I send you the song")
    assert "FAILED" in refused
    hears(memory, social, dm(text="here it is, enjoy"))
    assert "settled" in use(social, "close_matter", matter=matter.id, how="she sent it",
                            quote="here it is, enjoy")
    assert memory.matters.open() == []


def test_a_line_from_another_room_opens_nothing_here(memory, social):
    hears(memory, social, dm(text="tomorrow I send you the song"))
    hears(memory, social, line(key="telegram:-9", text="ciao a tutti"))
    assert "FAILED" in use(social, "open_matter", **SONG)


def test_a_private_one_cannot_be_closed_or_guessed_at_from_a_public_room(memory, social):
    hears(memory, social, dm(text="tomorrow I send you the song"))
    use(social, "open_matter", **SONG)
    matter, = memory.matters.open()
    hears(memory, social, line(key="telegram:-9", text="here it is, enjoy"))
    answer = use(social, "close_matter", matter=matter.id, how="sent", quote="here it is, enjoy")
    assert answer.replace(str(matter.id), "N") == use(
        social, "close_matter", matter=777, how="sent", quote="here it is, enjoy").replace("777", "N")
    assert memory.matters.open()


def test_a_public_line_on_a_day_they_also_talked_alone_stays_private(memory, social):
    hears(memory, social, dm(text="do not tell anybody, it is for you"))
    for name in ("Nina", "Teo"):
        hears(memory, social, line(name, f"telegram:{name.lower()}", key="telegram:-9",
                                   text="tomorrow I send you the song"))
    assert "Kept" in use(social, "open_matter", **SONG)
    assert memory.matters.open()[0].private


def test_one_opened_in_front_of_everybody_is_public(memory, social):
    for name in ("Teo", "Nina"):
        hears(memory, social, line(name, f"telegram:{name.lower()}", key="telegram:-9",
                                   text="tomorrow I send you the song"))
    use(social, "open_matter", **SONG)
    assert not memory.matters.open()[0].private
