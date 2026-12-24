"""The standing mood, with a real store under it and a clock we control.

The pure maths is in `test_affect_rules.py`. What is on trial here is what
touches the database: that it survives a restart correctly aged, that it only
blames somebody when there is somebody to blame, and that it never invents a
grudge out of a busy room.
"""

import time

import pytest

from src.core.affect.rules import PERSON_HALF_LIFE_SECONDS, Affect
from src.core.affect.state import AffectState
from src.core.memory.store import MemoryStore
from src.core.perception.types import Author, Perception, PerceptionKind
from tests.fakes import RecordingEvents

HOUR = 3600.0


class Clock:
    """Starts from the real clock: the store stamps its own rows with time.time()."""

    def __init__(self, now: float = None):
        self.now = time.time() if now is None else now

    def __call__(self) -> float:
        return self.now

    def tick(self, seconds: float) -> None:
        self.now += seconds


class Config:
    def __init__(self, **over):
        self.affect = {"enabled": True, "half_life_minutes": 25,
                       "person_half_life_hours": 60}
        self.affect.update(over)
        self.persona = {"name": "Bea", "owner": "Ada"}
        self.skills = {"telegram": {"owner_id": "42"}}


@pytest.fixture
def store():
    s = MemoryStore(":memory:")
    yield s
    s.close()


def affect(store, clock=None, events=None, **cfg) -> AffectState:
    return AffectState(Config(**cfg), store, events=events, clock=clock or Clock())


def said(text="sei una noia", name="marco", identity="discord:1", owner=False,
         surface="chat:discord", **meta) -> Perception:
    return Perception(
        kind=PerceptionKind.CHAT, surface=surface, content=f"[{name}] {text}", meta=meta,
        author=Author(platform=identity.split(":")[0], native_id=identity.split(":")[1],
                      display_name=name, is_owner=owner),
    )


def known(store, identity="discord:1", name="marco", sessions=("a", "b", "c")):
    """Someone she has seen enough times to already have a card."""
    for session in sessions:
        store.roster.record(identity=identity, display_name=name,
                            platform="discord", session_id=session)
    entry = store.roster.get(identity)
    card = store.people.create_from_entry(entry, reason="a regular")
    store.roster.set_promoted(identity, card.person_id)
    return card


# --- the standing mood ------------------------------------------------------


def test_she_starts_neutral(store):
    assert affect(store).current.strength == 0.0
    assert affect(store).render() == ""


def test_one_line_moves_her_without_making_a_mood(store):
    state = affect(store)
    state.spoke("angry", [said()])
    assert state.current.valence < 0
    assert state.render() == ""


def test_two_angry_lines_are_a_mood_she_can_feel(store):
    state = affect(store)
    state.spoke("angry", [said()])
    state.spoke("angry", [said()])
    assert "[HOW YOU FEEL]" in state.render()


def test_the_mood_wears_off_on_its_own(store):
    clock = Clock()
    state = affect(store, clock)
    state.spoke("angry", [said()])
    state.spoke("angry", [said()])
    assert state.render() != ""

    clock.tick(2 * HOUR)
    assert state.render() == ""


def test_turning_it_off_makes_her_neutral_and_silent(store):
    state = affect(store, enabled=False)
    state.spoke("angry", [said()])
    state.spoke("angry", [said()])
    assert state.current == Affect()
    assert state.render() == ""


# --- surviving a restart ----------------------------------------------------


def test_she_comes_back_still_annoyed(store):
    clock = Clock()
    state = affect(store, clock)
    state.spoke("angry", [said()])
    state.spoke("angry", [said()])

    clock.tick(60)
    restarted = affect(store, clock)
    assert restarted.render() == state.render()


def test_she_comes_back_calm_after_a_night(store):
    clock = Clock()
    state = affect(store, clock)
    state.spoke("angry", [said()])
    state.spoke("angry", [said()])

    clock.tick(8 * HOUR)
    assert affect(store, clock).render() == ""


def test_a_corrupt_saved_mood_is_not_a_failure_to_start(store):
    store.db.execute("INSERT INTO settings (key, value) VALUES ('affect.state', 'nonsense')")
    assert affect(store).current.strength == 0.0


# --- who caused it ----------------------------------------------------------


def test_the_person_who_got_to_her_goes_cold(store):
    card = known(store)
    state = affect(store)
    state.spoke("angry", [said()])
    assert store.people.get(card.person_id).warmth < 0


def test_the_person_who_made_her_day_goes_warm(store):
    card = known(store)
    affect(store).spoke("happy", [said("sei bravissima")])
    assert store.people.get(card.person_id).warmth > 0


def test_a_grudge_fades_by_itself(store):
    card = known(store)
    a_half_life_ago = time.time() - PERSON_HALF_LIFE_SECONDS
    store.people.nudge_warmth(card.person_id, -0.8, now=a_half_life_ago)
    assert store.people.get(card.person_id).warmth == pytest.approx(-0.4, abs=0.01)


def test_a_mild_mood_is_nobody_in_particular_s_fault(store):
    card = known(store)
    affect(store).spoke("bored", [said()])
    assert store.people.get(card.person_id).warmth == 0.0


def test_a_busy_room_never_gets_a_face_pinned_on_it(store):
    card = known(store)
    crowd = [said(name="marco"), said(name="lucia", identity="discord:2")]
    affect(store).spoke("angry", crowd)
    assert store.people.get(card.person_id).warmth == 0.0


def test_her_own_bad_mood_blames_nobody(store):
    state = affect(store)
    state.spoke("angry", [])
    assert state.current.valence < 0
    assert store.people.count() == 0


def dashboard(text="you forgot my birthday again") -> Perception:
    return said(text, name="Ada", identity="ui:user", owner=True, surface="chat:ui")


def test_the_owner_gets_to_her_like_anybody_else(store):
    affect(store).spoke("angry", [dashboard()])
    [card] = store.people.known_as("Ada")
    assert card.warmth < 0


def test_the_owner_is_one_person_through_every_door(store):
    written = said("I told you so many times", name="Ada A", identity="telegram:42",
                   surface="chat:telegram", owner=True, is_dm=True)
    affect(store).spoke("angry", [dashboard(), written])
    assert store.people.count() == 1
    [card] = store.people.known_as("Ada")
    assert card.warmth < 0


def test_a_donation_signed_by_the_owner_is_not_pinned_on_them(store):
    claimed = said("I told you so many times", name="Ada", identity="telegram:42",
                   surface="chat:donation")
    affect(store).spoke("angry", [claimed])
    assert store.people.count() == 0


# --- remembering it happened -------------------------------------------------


def test_the_reason_stays_with_the_person_and_not_in_every_room(store):
    card = known(store)
    affect(store).spoke("angry", [said("il tuo stream fa schifo")])

    assert store.hot.active() == []
    assert 'over "il tuo stream fa schifo"' in store.people.get(card.person_id).render()


def test_two_people_keep_a_reason_each(store):
    marco, lucia = known(store), known(store, "discord:2", "lucia")
    state = affect(store)
    state.spoke("angry", [said("il tuo stream fa schifo")])
    state.spoke("angry", [said("canti proprio male oggi", name="lucia", identity="discord:2")])
    assert "fa schifo" in store.people.get(marco.person_id).render()
    assert "canti proprio male" in store.people.get(lucia.person_id).render()


def test_the_reason_shows_exactly_as_long_as_the_grudge(store):
    card = known(store)
    affect(store).spoke("angry", [said("il tuo stream fa schifo")])
    person = store.people.get(card.person_id)
    hours = PERSON_HALF_LIFE_SECONDS / HOUR
    # past the six hours it used to last, and until the last hour it can be seen
    shown = 0
    for later in range(0, int(hours)):
        at = time.time() - later * HOUR
        store.db.execute("UPDATE people SET warmth_at = ?", (at,))
        text = store.people.get(card.person_id).render()
        assert ("fa schifo" in text) is ("(you: " in text)
        shown += "fa schifo" in text
    assert person.warmth_why and shown > 6 and shown < hours


def test_an_old_reason_does_not_come_back_with_a_new_grudge(store):
    card = known(store)
    store.people.nudge_warmth(card.person_id, -0.4, why="the old thing",
                              now=time.time() - 4 * PERSON_HALF_LIFE_SECONDS)
    store.people.nudge_warmth(card.person_id, -0.4)
    text = store.people.get(card.person_id).render()
    assert "(you: " in text and "the old thing" not in text


def test_making_up_ends_the_reason(store):
    card = known(store)
    store.people.nudge_warmth(card.person_id, -0.3, why="the old thing")
    store.people.nudge_warmth(card.person_id, 0.7)
    assert store.people.get(card.person_id).warmth_why == ""


@pytest.mark.parametrize("room", [
    {"surface": "chat:discord", "is_dm": True},
    {"surface": "voice:discord", "alone_with_speaker": True},
])
def test_a_line_said_in_private_is_not_shown_elsewhere(store, room):
    card = known(store)
    affect(store).spoke("angry", [said("non ti sopporto quando canti", **room)])
    person = store.people.get(card.person_id)
    assert "canti" not in person.render() and "(you: " in person.render()
    assert "canti" in person.render(alone=True)


def test_somebody_elses_quoted_words_are_not_the_reason(store):
    card = known(store)
    affect(store).spoke("angry", [said(
        '(discord text, channel_id=1, replying to lucia: "il tuo stream fa schifo"): '
        "ha proprio ragione lei stavolta")])
    assert store.people.get(card.person_id).warmth_why == "ha proprio ragione lei stavolta"


# --- earning a card ---------------------------------------------------------


def test_a_stranger_who_really_got_to_her_earns_a_card(store):
    store.roster.record(identity="discord:9", display_name="nuovo", platform="discord")
    affect(store).spoke("angry", [said(name="nuovo", identity="discord:9")])

    card = store.people.get_by_identity("discord:9")
    assert card is not None and card.warmth < 0


def test_somebody_she_has_never_seen_is_not_invented(store):
    affect(store).spoke("angry", [said(name="fantasma", identity="discord:99")])
    assert store.people.get_by_identity("discord:99") is None


# --- how it reads -----------------------------------------------------------


def test_the_card_says_it_in_words_not_in_numbers(store):
    card = known(store)
    state = affect(store)
    state.spoke("angry", [said()])
    state.spoke("angry", [said()])

    rendered = store.people.get(card.person_id).render()
    assert "annoyed" in rendered
    assert "0." not in rendered


def test_a_settled_attitude_and_a_recent_one_both_show(store):
    card = known(store)
    store.people.set_attitude(card.person_id, "a friend")
    state = affect(store)
    state.spoke("angry", [said()])
    state.spoke("angry", [said()])

    rendered = store.people.get(card.person_id).render()
    assert "a friend" in rendered and "annoyed" in rendered


# --- the dashboard ----------------------------------------------------------


def test_a_change_of_mood_is_visible_to_whoever_is_watching(store):
    events = RecordingEvents()
    state = affect(store, events=events)
    state.spoke("angry", [said()])
    state.spoke("angry", [said()])
    assert any(source == "affect" for _, source, _, _ in events.events)


def test_an_unchanged_mood_is_not_reannounced_every_turn(store):
    events = RecordingEvents()
    state = affect(store, events=events)
    for _ in range(6):
        state.spoke("neutral", [said("ciao")])
    assert [e for e in events.events if e[1] == "affect"] == []


def test_the_people_page_is_given_the_words_and_never_the_number(store):
    """A value nobody can read is a value nobody can tell is stuck."""
    from src.web import app as web
    from src.web import deps
    from tests.web import local_client

    card = known(store)
    state = affect(store)
    state.spoke("angry", [said()])
    state.spoke("angry", [said()])

    class BrainStub:
        memory = store

    previous = deps.brain_instance
    deps.brain_instance = BrainStub()
    try:
        person = local_client(web.app).get("/memory/people").json()[0]
    finally:
        deps.brain_instance = previous

    assert person["person_id"] == card.person_id
    assert "annoyed" in person["mood"]
    assert "warmth" not in person
