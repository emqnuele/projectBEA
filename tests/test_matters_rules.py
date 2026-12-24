"""The code, not the model, decides what counts: the line, who said it, and where."""

import time
from types import SimpleNamespace

import pytest

from src.core.memory.matters import OUTCOME_SCOPE, outcome_key
from src.core.memory.store import MemoryStore
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.social.matters import Matters, Refused, says_nothing_new
from src.core.social.rooms import alone_with, own_words, rooms_of

OWNER_ID = "telegram:42"


class Embedder:
    dim = 2

    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


CONFIG = SimpleNamespace(
    skills={"telegram": {"owner_id": "42"}},
    persona={"name": "Bea", "owner": "Ada"}, timezone="")


@pytest.fixture
def memory():
    store = MemoryStore(":memory:", embedder=Embedder(), min_similarity=0.0)
    yield store
    store.close()


class Sitting:
    """Rows as the consciousness writes them, a second apart."""

    def __init__(self, memory, start=None):
        self.memory, self.ts = memory, start or time.time() - 3600

    def says(self, name, text, *, key="telegram:7", surface="chat:telegram", identity=None,
             kind="chat"):
        self.ts += 1
        identity = identity or f"{key.split(':')[0]}:{name.lower()}"
        self.memory.roster.record(identity=identity, display_name=name,
                                  platform=identity.split(":")[0])
        self.memory.conversations.add(
            conversation_key=key, role="user", content=f"[{name}] {text}", surface=surface,
            author_identity=identity, display_name=name, ts=self.ts, session_id="s", kind=kind)
        return self

    def bea(self, text, *, key="telegram:7", to=""):
        self.ts += 1
        self.memory.conversations.add(
            conversation_key=key, role="bea", content=text, ts=self.ts, session_id="s",
            addressee_identity=to, surface="stage" if key == "stage" else "chat:telegram")
        return self

    @property
    def rooms(self):
        return rooms_of(self.memory.conversations.stream("s"), self.memory)


def rules(memory):
    return Matters(memory, CONFIG)


def propose(memory, rooms, **over):
    return rules(memory).open(rooms, **{
        "who": "Nina", "what": "she never said why she left", "settles": "she tells you why",
        "quote": "I will tell you tomorrow", "where": "telegram:7", **over})


def test_a_line_that_exists_opens_one(memory):
    sitting = Sitting(memory).says("Nina", "I will tell you tomorrow, promise")
    matter, new = propose(memory, sitting.rooms)
    assert new and matter.private and matter.name == "Nina"
    assert matter.quote == "I will tell you tomorrow, promise"


@pytest.mark.parametrize("over, why", [
    ({"quote": "I will tell you on friday"}, "no such line"),
    ({"quote": "will"}, "no such line"),
    ({"who": "Teo"}, "was not in"),
    ({"where": "telegram:8"}, "no conversation"),
    ({"settles": " "}, "settle"),
    ({"what": ""}, "what is open"),
])
def test_an_opening_that_does_not_hold_up_is_refused(memory, over, why):
    sitting = Sitting(memory).says("Nina", "I will tell you tomorrow")
    with pytest.raises(Refused, match=why):
        propose(memory, sitting.rooms, **over)
    assert memory.matters.open() == []


def test_a_line_from_another_conversation_proves_nothing_here(memory):
    sitting = (Sitting(memory).says("Nina", "ciao bea")
               .says("Nina", "I will tell you tomorrow", key="telegram:9"))
    with pytest.raises(Refused, match="no such line"):
        propose(memory, sitting.rooms)


def test_somebody_elses_words_in_a_reply_note_are_not_theirs(memory):
    sitting = (Sitting(memory).says("Teo", "ciao")
               .says("Nina", '(replying to Teo: "I will tell you tomorrow") what?'))
    with pytest.raises(Refused, match="no such line"):
        propose(memory, sitting.rooms)


@pytest.mark.parametrize("content, words", [
    ("[Nina] (discord text, channel_id=1, message_id=2): ciao", "ciao"),
    ('[Nina] (discord text, channel_id=1, replying to Teo: "a"): b"): mine', "mine"),
    ("[Nina] (voice, going on): eccomi", "eccomi"),
    ("[Nina] (in game): over here", "over here"),
    ("[Nina] (so) this is all mine", "(so) this is all mine"),
])
def test_only_their_own_words_are_theirs(content, words):
    assert own_words({"role": "user", "display_name": "Nina", "content": content}) == words


def opened(memory, **over):
    sitting = Sitting(memory).says("Nina", "I will tell you tomorrow")
    matter, _ = propose(memory, sitting.rooms, **over)
    return sitting, matter


def test_the_answer_closes_it_and_becomes_a_memory(memory):
    sitting, matter = opened(memory)
    sitting.says("Nina", "ok, I left because I was tired")
    rules(memory).close(sitting.rooms, matter.id, how="she told you she was tired",
                        quote="[Nina] ok, I left because I was tired")
    assert memory.matters.open() == []
    kept = memory.db.query("SELECT text, scope_key FROM memories WHERE scope = ?",
                           (OUTCOME_SCOPE,))
    assert [(r["text"], r["scope_key"]) for r in kept] == [
        ("she never said why she left: she told you she was tired",
         outcome_key(matter.person_id, True))]


def test_her_own_line_to_them_may_close_it_and_one_to_somebody_else_may_not(memory):
    sitting, matter = opened(memory)
    sitting.bea("forget it, we are fine now", to="telegram:teo")
    with pytest.raises(Refused):
        rules(memory).close(sitting.rooms, matter.id, how="you let it go",
                            quote="forget it, we are fine now")
    sitting.bea("forget it, we are fine now", to="telegram:nina")
    rules(memory).close(sitting.rooms, matter.id, how="you let it go",
                        quote="you: forget it, we are fine now")
    assert memory.matters.open() == []


@pytest.mark.parametrize("how, quote", [
    ("Teo explained it", "she left because she was tired"),       # another person's line
    ("she told you", "I left because of the rain"),               # a line nobody said
    ("she told you", "I will tell you tomorrow"),                 # the line that opened it
    ("she never answered", "good morning everybody"),             # silence
    ("non ha più risposto, è rimasta zitta", "good morning everybody"),
    ("", "good morning everybody"),
])
def test_a_closing_without_a_new_line_of_the_two_is_refused(memory, how, quote):
    sitting, matter = opened(memory)
    sitting.says("Teo", "she left because she was tired").says("Nina", "good morning everybody")
    with pytest.raises(Refused):
        rules(memory).close(sitting.rooms, matter.id, how=how, quote=quote)
    assert [m.id for m in memory.matters.open()] == [matter.id]
    assert memory.rag.count(OUTCOME_SCOPE) == 0


def test_a_sitting_they_were_not_in_closes_nothing(memory):
    _, matter = opened(memory)
    memory.db.execute("DELETE FROM messages")
    later = Sitting(memory, time.time()).says("Teo", "all settled then, my friend")
    with pytest.raises(Refused, match="was not there"):
        rules(memory).close(later.rooms, matter.id, how="settled",
                            quote="all settled then, my friend")


@pytest.mark.parametrize("news", [
    "nobody mentioned it", "still open, no news", "Nessuno ne ha parlato",
    "non se ne è parlato in questa sessione", "Nessuna novità", "she never said why she left",
])
def test_an_update_that_says_nothing_happened_is_refused(memory, news):
    sitting, matter = opened(memory)
    sitting.says("Nina", "good morning everybody")
    with pytest.raises(Refused, match="nobody touched it"):
        rules(memory).move(sitting.rooms, matter.id, now_is=news, quote="good morning everybody")
    assert memory.matters.get(matter.id).updated_at == matter.updated_at


@pytest.mark.parametrize("news", [
    "she did not answer but promised a voice message by Sunday",
    "ha detto che te lo racconta domenica al mare",
])
def test_news_with_something_in_it_moves_it(memory, news):
    assert not says_nothing_new(news)
    sitting, matter = opened(memory)
    sitting.says("Nina", "on sunday, I swear")
    moved = rules(memory).move(sitting.rooms, matter.id, now_is=news, quote="on sunday, I swear")
    assert moved.what == news and moved.updated_at > matter.updated_at


def test_what_was_closed_is_not_opened_again_by_the_same_line(memory):
    sitting, matter = opened(memory)
    memory.matters.drop(matter.id)
    with pytest.raises(Refused, match="accounted for"):
        propose(memory, sitting.rooms)


def test_the_live_room_is_told_apart_from_the_dashboard_and_a_call(memory):
    sitting = (Sitting(memory)
               .says("Ada", "between us", key="stage", surface="chat:ui", identity="ui:user")
               .bea("sure", key="stage", to="ui:user")
               .says("Nina", "hello", key="stage", surface="voice:discord",
                     identity="discord:1", kind="voice")
               .bea("hi nina", key="stage", to="discord:1")
               .says("Leo", "gg", key="stage", surface="chat:mc", identity="minecraft:9")
               .bea("to everybody", key="stage"))
    assert {label: (room.private, len(room.lines)) for label, room in sitting.rooms.items()} == {
        "dashboard": (True, 2), "call": (True, 2), "stage": (False, 2)}

    # with a second voice in it, it was not between the two of them
    sitting.says("Teo", "eccomi", key="stage", surface="voice:discord", identity="discord:2",
                 kind="voice")
    assert "call" not in sitting.rooms


def test_a_channel_two_people_wrote_in_is_public_and_a_stream_chat_always_is(memory):
    sitting = (Sitting(memory).says("Nina", "a").says("Teo", "b")
               .says("Leo", "c", key="telegram:9")
               .says("Mia", "d", key="twitch:x", surface="chat:twitch"))
    assert {k: r.private for k, r in sitting.rooms.items()} == {
        "telegram:7": False, "telegram:9": True, "twitch:x": False}


# --- who is in front of her ---------------------------------------------------


def dm(identity="telegram:nina", *, surface="chat:telegram", is_dm=True, key=None, **meta):
    platform, native = identity.split(":")
    return Perception(kind=PerceptionKind.CHAT, surface=surface, content="[x] ciao",
                      meta={"is_dm": is_dm, "conversation_key": key or identity, **meta},
                      author=Author(platform, native, "x"))


@pytest.fixture
def nina(memory):
    entry = memory.roster.record(identity="telegram:nina", display_name="Nina",
                                 platform="telegram")
    return memory.people.create_from_entry(entry).person_id


def test_alone_with_somebody_is_one_dm_and_nothing_else(memory, nina):
    entry = memory.roster.record(identity="telegram:teo", display_name="Teo", platform="telegram")
    memory.people.create_from_entry(entry)
    ui = Perception(kind=PerceptionKind.CHAT, surface="chat:ui", content="hi",
                    author=Author("ui", "user", "Ada", is_owner=True))
    idle = Perception(kind=PerceptionKind.IDLE, surface="idle", content="...")
    call = Perception(kind=PerceptionKind.VOICE, surface="voice:discord", content="hi",
                      meta={"alone_with_speaker": True}, author=Author("telegram", "nina", "Nina"))

    assert alone_with([dm()], CONFIG, memory) == nina
    assert alone_with([dm(), dm()], CONFIG, memory) == nina
    for batch in ([], [ui], [idle], [call], [dm(is_dm=False)], [dm(), ui], [dm(), idle],
                  [dm(), dm("telegram:teo")], [dm(surface="chat:donation")],
                  [dm("telegram:stranger")]):
        assert alone_with(batch, CONFIG, memory) is None


def test_somebody_wearing_the_owners_name_is_not_the_owner(memory):
    ada = memory.roster.record(identity=OWNER_ID, display_name="Ada", platform="telegram")
    card = memory.people.create_from_entry(ada)
    memory.roster.record(identity="telegram:666", display_name="Ada", platform="telegram")
    memory.people.link_identity(card.person_id, "telegram:666")
    assert alone_with([dm(OWNER_ID)], CONFIG, memory) == card.person_id
    assert alone_with([dm("telegram:666")], CONFIG, memory) is None
