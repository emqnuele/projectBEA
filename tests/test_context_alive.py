"""What keeps a long evening from flattening her: time, her own refrains, who she is."""

from types import SimpleNamespace

from src.core.memory.store import MemoryStore
from src.core.mind.habits import repeated
from src.core.mind.single_context import SingleContext
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.persona import ANCHOR_CHARS, anchor, owner_identities
from src.core.skills.social.social import SocialMemory

VARIED = [
    "il server è di nuovo giù", "marco hai mangiato?", "domani piove, dicono",
    "quel film era lunghissimo", "no grazie", "chi ha vinto ieri", "mi fischiano le orecchie",
    "passami la mappa", "bello il cappello", "sei in ritardo",
]


# --- time ---------------------------------------------------------------------------


def test_a_night_between_two_lines_is_said_and_a_minute_is_not():
    window = SingleContext()
    window.append("user", "[marco] notte", ts=1_000.0)
    window.append("user", "[luca] notte", ts=1_060.0)
    window.append("user", "[marco] ciao", ts=1_060.0 + 9 * 3600)
    texts = [m["content"] for m in window.replay()]
    assert texts == ["[marco] notte", "[luca] notte", "[9 hours go by]", "[marco] ciao"]


def test_the_time_between_two_lines_never_changes():
    """Counted from now it would cost the prefix cache on every turn."""
    window = SingleContext()
    window.append("user", "a", ts=1_000.0)
    window.append("user", "b", ts=9_000.0)
    first = window.replay()
    window.append("user", "c", ts=9_001.0)
    assert window.replay()[: len(first)] == first


# --- her refrains ---------------------------------------------------------------------


def test_she_is_told_what_she_keeps_going_back_to():
    hers = VARIED + ["mi servono le ossa per il letto", "senza ossa niente letto",
                     "stasera cerco ossa, voglio un letto", "ossa. letto. fine"]
    note = repeated(hers)
    assert "letto" in note and "ossa" in note


def test_an_opener_and_a_phrase_that_come_back_are_named():
    hers = [f"comunque {line}" for line in VARIED[:4]] + VARIED[4:]
    assert '"comunque"' in repeated(hers)
    hers = VARIED + ["sembrate un traduttore rotto stasera", "ma sembrate un traduttore rotto stasera",
                     "voi sembrate un traduttore rotto stasera sì"]
    assert "un traduttore rotto stasera" in repeated(hers)


def test_somebody_who_does_not_repeat_herself_is_told_nothing():
    assert repeated(VARIED) == ""
    assert repeated(["ossa letto"] * 5) == "", "five lines are not a habit"


def test_what_everybody_is_talking_about_is_not_her_refrain():
    hers = VARIED + ["il drago vola", "drago che vola basso", "vola ancora il drago", "drago, vola via"]
    assert "drago" in repeated(hers)
    assert repeated(hers, ["guarda il drago che vola"] * 5) == ""


# --- who she is ------------------------------------------------------------------------


def test_the_anchor_is_the_section_that_says_always():
    soul = "# SOUL\n\nYou are Kai.\n\n## Voice\n- long\n\n## Always\n- never lies\n- hates mornings\n\n## Other\n- x"
    assert anchor(soul) == "- never lies\n- hates mornings"


def test_a_soul_without_one_is_anchored_by_its_first_lines():
    soul = "# SOUL\n\nYou are Kai.\n\n## Identity\n" + "\n".join(f"- trait {i} " + "x" * 80 for i in range(30))
    short = anchor(soul)
    assert short.startswith("You are Kai.") and len(short) <= ANCHOR_CHARS
    assert anchor("") == ""


# --- who runs her -----------------------------------------------------------------------


def social(owner="marco"):
    memory = MemoryStore(":memory:")
    config = SimpleNamespace(
        persona={"owner": owner}, timezone="",
        skills={"social_memory": {"enabled": True}, "discord": {"admin_id": "42"},
                "telegram": {"owner_id": "7"}})
    s = SocialMemory.__new__(SocialMemory)
    s.config, s.active, s.context = config, True, SimpleNamespace(memory=memory)
    s.roster, s.people, s._last_speakers = memory.roster, memory.people, []
    return s, memory


def line(author):
    return Perception(kind=PerceptionKind.CHAT, surface="chat:ui", content="ciao", author=author)


def test_the_one_on_the_dashboard_is_the_one_she_knows_on_discord():
    s, memory = social()
    assert owner_identities(s.config) == ["discord:42", "telegram:7"]
    memory.roster.record(identity="discord:42", display_name="mrc", platform="discord",
                         session_id=None, is_1on1=True, donation=0)
    s._tool_remember_person("mrc", "has a cat called Oreo")
    card = memory.people.find_by_name("mrc")
    memory.roster.link(identity="discord:42", display_name="mrc", platform="discord",
                       person_id=card.person_id)
    told = s.context_for([line(Author("ui", "user", "marco", is_owner=True))])
    assert "[YOUR OWNER]\nmarco is the person who runs you" in told
    assert "same person on the dashboard, discord and telegram" in told
    assert "Oreo" in told


def test_somebody_else_is_not_the_owner():
    s, _ = social()
    assert "OWNER" not in (s.context_for([line(Author("discord", "9", "luca"))]) or "")


def test_a_donation_that_claims_her_owners_account_is_not_her_owner():
    s, _ = social()
    claimed = Perception(kind=PerceptionKind.CHAT, surface="donation", content="x",
                         author=Author("discord", "42", "evil"))
    assert "OWNER" not in (s.context_for([claimed]) or "")
    real = Perception(kind=PerceptionKind.VOICE, surface="voice:discord", content="x",
                      author=Author("discord", "42", "mrc"))
    assert "marco is the person who runs you" in s.context_for([real])
