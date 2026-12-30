"""A day goes from dream to dream, whatever happens to the program in between."""

import datetime
from types import SimpleNamespace

import pytest

from src.core.brain import AIVtuberBrain
from src.core.days import day_to_resume
from src.core.memory.store import MemoryStore
from src.utils.history_manager import HistoryManager

NOON = datetime.datetime(2026, 5, 10, 12, 0).timestamp()
HOUR = 3600.0


def open_day(last_at=NOON):
    return {"session_id": "s1", "last_at": last_at}


@pytest.mark.parametrize("last, dreams, now, resumed", [
    (None, True, NOON, ""),
    (open_day(), True, NOON + HOUR, "s1"),
    # nobody turned her on for three days: no dream closed it, so it is still open
    (open_day(), True, NOON + 72 * HOUR, "s1"),
    (open_day(), False, NOON + HOUR, "s1"),
    (open_day(), False, NOON + 13 * HOUR, ""),
])
def test_which_day_she_wakes_up_in(last, dreams, now, resumed):
    assert day_to_resume(last, dreams=dreams, now=now) == resumed


def test_midnight_is_midnight_where_she_lives():
    late = datetime.datetime(2026, 5, 10, 21, 30, tzinfo=datetime.timezone.utc).timestamp()
    assert day_to_resume(open_day(late), dreams=False, now=late + HOUR, timezone="Europe/Rome") == ""
    assert day_to_resume(open_day(late), dreams=False, now=late + HOUR, timezone="UTC") == "s1"


class Home:
    """What outlives a restart: the database and the folder."""

    def __init__(self, tmp_path):
        self.folder = str(tmp_path / "talks")
        self.memory = MemoryStore(":memory:")

    def boot(self, dreams=True):
        brain = AIVtuberBrain.__new__(AIVtuberBrain)
        brain.config = SimpleNamespace(skills={"dream": {"enabled": dreams}}, timezone="")
        brain.memory = self.memory
        brain.history_manager = HistoryManager(storage_dir=self.folder, debounce_seconds=0)
        brain.skill_registry = None
        brain.expression = None
        brain.consciousness = None
        brain._open_the_day()
        return brain

    def says(self, brain, text, ts=None):
        self.memory.conversations.add(conversation_key="stage", role="bea", content=text, ts=ts,
                                      session_id=brain.history_manager.session_id)
        brain.history_manager.add_message("assistant", text)


@pytest.fixture
def home(tmp_path):
    h = Home(tmp_path)
    yield h
    h.memory.close()


def test_restarting_her_does_not_start_a_new_day(home):
    first = home.boot()
    home.says(first, "torno subito")

    again = home.boot()

    assert again.history_manager.session_id == first.history_manager.session_id
    assert [m["content"] for m in again.history_manager.history] == ["torno subito"]


def test_a_day_goes_on_without_its_file(home, tmp_path):
    first = home.boot()
    for file in (tmp_path / "talks").glob("*.json"):
        file.unlink()

    again = home.boot()

    assert again.history_manager.session_id == first.history_manager.session_id
    assert (tmp_path / "talks" / f"{first.history_manager.session_id}.json").exists()


def test_a_dream_closes_the_day_she_was_in(home):
    first = home.boot()
    home.memory.sessions.mark_dreamed(first.history_manager.session_id)

    assert home.boot().history_manager.session_id != first.history_manager.session_id


def test_without_dreams_a_day_ends_at_midnight_and_owes_its_page(home):
    first = home.boot(dreams=False)
    yesterday = first.history_manager.session_id
    home.memory.db.execute("UPDATE sessions SET started_at = started_at - 172800")
    home.says(first, "buonanotte", ts=datetime.datetime.now().timestamp() - 86400)

    again = home.boot(dreams=False)

    assert again.history_manager.session_id != yesterday
    assert again._day_before == yesterday


def test_left_on_without_dreams_she_turns_the_day_by_herself(home, monkeypatch):
    monkeypatch.setattr(AIVtuberBrain, "is_sleeping", property(lambda self: False))
    brain = home.boot(dreams=False)
    before = brain.history_manager.session_id
    brain._turn_the_day()
    assert brain.history_manager.session_id == before

    home.memory.db.execute("UPDATE sessions SET started_at = started_at - 86400")
    brain._turn_the_day()
    assert brain.history_manager.session_id != before


@pytest.mark.parametrize("key, surface, comes_back", [
    ("stage", "chat:ui", "dashboard:owner"),    # as versions before 2.32.2 filed the owner's chat
    ("stage", "voice:discord", "stage"),
    ("stage", "chat:twitch", "stage"),
    ("telegram:7", "chat:telegram", "stage"),
])
def test_a_reminder_promised_in_the_old_dashboard_comes_back_in_the_owners_chat(
        tmp_path, key, surface, comes_back):
    path = str(tmp_path / "bea.db")
    old = MemoryStore(path)
    for said, where in ((NOON - 60, "chat:ui"), (NOON - 5, surface)):
        old.db.execute(
            "INSERT INTO messages (conversation_key, platform, role, surface, session_id, content, ts) "
            "VALUES (?, 'x', 'user', ?, 's1', 'ricordami la pizza', ?)",
            (key if where == surface else "stage", where, said))
    old.db.execute("INSERT INTO agenda (note, conversation_key, due_ts, created_at, repeat) "
                   "VALUES ('la pizza', 'stage', ?, ?, 'daily')", (NOON + 3600, NOON))
    old.db.close()

    for _ in range(2):
        new = MemoryStore(path)
        assert new.db.scalar("SELECT conversation_key FROM agenda") == comes_back
        new.db.close()
