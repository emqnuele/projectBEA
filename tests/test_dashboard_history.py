"""The owner's chat on the dashboard: what is in it, and what never is.

It is a conversation of its own, `dashboard:owner`. Before it had one its lines
were part of `stage`, together with everything she said out loud to anybody, and
the page showed all of it. The rows of that time are still read, the owner's by
where they came from and hers by whom she was answering.
"""

import pytest

from src.core.memory.store import MemoryStore


@pytest.fixture
def memory():
    store = MemoryStore(":memory:")
    yield store
    store.close()


def test_user_lines_survive_a_reload(memory):
    memory.conversations.add(conversation_key="stage", role="user", kind="chat",
                             content="[user] ciao", platform="ui",
                             author_identity="ui:user", display_name="user",
                             surface="chat:ui", session_id="s1")
    memory.conversations.add(conversation_key="stage", role="bea", kind="voice", addressee_identity="ui:user",
                             content="ei, ciao", surface="stage", session_id="s1")
    memory.conversations.add(conversation_key="stage", role="user", kind="chat",
                             content="[user] come va", platform="ui",
                             author_identity="ui:user", display_name="user",
                             surface="chat:ui", session_id="s1")

    rows = memory.conversations.dashboard_history()

    assert [(r["role"], r["content"]) for r in rows] == [
        ("user", "[user] ciao"), ("assistant", "ei, ciao"), ("user", "[user] come va"),
    ]
    assert all(r["timestamp"] for r in rows)


def test_other_conversations_do_not_leak_into_the_dashboard(memory):
    memory.conversations.add(conversation_key="telegram:55", role="user", kind="chat",
                             content="[marco] segreto", platform="telegram",
                             channel_id="55", author_identity="telegram:7",
                             display_name="marco", surface="chat:telegram",
                             session_id="s1")
    memory.conversations.add(conversation_key="stage", role="user", kind="chat",
                             content="[user] ciao", platform="ui",
                             author_identity="ui:user", display_name="user",
                             surface="chat:ui", session_id="s1")

    rows = memory.conversations.dashboard_history()

    assert [r["content"] for r in rows] == ["[user] ciao"]


def test_world_rows_stay_stored_without_taking_a_speaker_seat(memory):
    memory.conversations.add(conversation_key="stage", role="world", kind="game",
                             content="died to a skeleton", surface="game:mc",
                             session_id="s1")
    memory.conversations.add(conversation_key="stage", role="user", kind="chat",
                             content="[user] ciao", platform="ui",
                             author_identity="ui:user", display_name="user",
                             surface="chat:ui", session_id="s1")

    rows = memory.conversations.dashboard_history()

    assert [r["content"] for r in rows] == ["[user] ciao"]
    assert memory.conversations.count("stage") == 2


def test_the_live_room_does_not_leak_into_the_dashboard(memory):
    """A call, a player in the game and a donation all route to `stage` too.

    Filtering on the conversation key alone put every one of them in the
    owner's private chat as though he had typed it.
    """
    memory.conversations.add(conversation_key="stage", role="user", kind="voice",
                             content="[luca] (spoken): oi", platform="discord",
                             author_identity="discord:77", display_name="luca",
                             surface="voice:discord", session_id="s1")
    memory.conversations.add(conversation_key="stage", role="user", kind="chat",
                             content="[Steve] vieni qui", platform="minecraft",
                             author_identity="minecraft:Steve", display_name="Steve",
                             surface="game:mc", session_id="s1")
    memory.conversations.add(conversation_key="stage", role="user", kind="chat",
                             content="[Anon] tieni 5 euro", platform="donation",
                             author_identity="donation:anon", display_name="Anon",
                             surface="donation", session_id="s1")
    memory.conversations.add(conversation_key="stage", role="user", kind="chat",
                             content="[user] ciao", platform="ui",
                             author_identity="ui:user", display_name="user",
                             surface="chat:ui", session_id="s1")

    rows = memory.conversations.dashboard_history()

    assert [r["content"] for r in rows] == ["[user] ciao"]
    assert memory.conversations.count("stage") == 4


def test_what_she_says_out_loud_is_not_in_the_owners_chat(memory):
    memory.conversations.add(conversation_key="dashboard:owner", role="user", kind="chat",
                             content="[ema] ciao", surface="chat:ui", session_id="s1")
    memory.conversations.add(conversation_key="stage", role="bea", kind="voice",
                             content="che silenzio stasera", surface="stage", session_id="s1")
    memory.conversations.add(conversation_key="dashboard:owner", role="bea", kind="chat",
                             content="ei", surface="chat:ui", session_id="s1")

    assert [r["content"] for r in memory.conversations.dashboard_history()] == [
        "[ema] ciao", "ei"]


def test_the_chat_goes_on_across_days_and_is_read_backwards_in_pages(memory):
    for n in range(6):
        # half of it from before the chat had a conversation of its own
        old = n < 3
        memory.conversations.add(conversation_key="stage" if old else "dashboard:owner",
                                 role="user", kind="chat", content=f"{n}", surface="chat:ui",
                                 session_id=f"s{n}")

    last = memory.conversations.dashboard_history(limit=4)
    first = memory.conversations.dashboard_history(limit=4, before=last[0]["id"])

    assert [r["content"] for r in first + last] == ["0", "1", "2", "3", "4", "5"]


def test_history_rows_carry_their_id_and_session(memory):
    row = memory.conversations.add(conversation_key="dashboard:owner", role="bea", kind="voice",
                                   content="ei", surface="chat:ui", session_id="s7")

    (shown,) = memory.conversations.dashboard_history()

    assert (shown["id"], shown["session_id"]) == (row, "s7")


def test_direction_written_into_an_old_row_is_not_shown(memory):
    memory.conversations.add(conversation_key="stage", role="bea", kind="voice",
                             addressee_identity="ui:user",
                             content="<mood:happy> ei <do:wave> ciao", surface="stage")
    memory.conversations.add(conversation_key="stage", role="user", kind="chat",
                             content="[user] <b> is a tag", surface="chat:ui")

    rows = memory.conversations.dashboard_history()

    assert [r["content"] for r in rows] == ["ei ciao", "[user] <b> is a tag"]
