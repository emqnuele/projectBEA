"""Asking for a star: who has had her for a while is known by what she has already said."""

import io

from rich.console import Console

from src.core.memory.store import MemoryStore
from src.core.update import console, runner
from src.setup.banner import REPO


def test_her_lines_are_counted_wherever_she_said_them_and_only_hers(tmp_path):
    memory = MemoryStore(str(tmp_path / "bea.db"))
    talk = memory.conversations
    assert talk.lines_of_hers(100) == 0
    for key in ("stage", "discord:1", "telegram:2"):
        talk.add(conversation_key=key, role="bea", content="hi")
        talk.add(conversation_key=key, role="user", content="hello")
        talk.add(conversation_key=key, role="world", content="it rains")
    assert talk.lines_of_hers(100) == 3
    assert talk.lines_of_hers(2) == 2, "it reads no further than it is asked"


def _printed(status):
    out = io.StringIO()
    console._verdict(Console(file=out, width=80), runner.Report(status=status, headline="h"))
    return out.getvalue()


def test_an_update_that_worked_ends_asking_for_a_star():
    assert REPO in _printed(runner.UPDATED)
    assert REPO not in _printed(runner.FAILED_RUN)
    assert REPO not in _printed(runner.CURRENT)
