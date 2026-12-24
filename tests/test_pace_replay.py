"""The replay counts what it says it counts, on conversations nobody really had."""

import json

from src.core.agent.types import AssistantMessage, ToolCall
from tests.fakes import FakeLLMClient
from tools import pace_replay
from tools.pace_replay import EXAMPLES, Moment, Side, moments, request


def test_the_examples_show_both_a_note_and_its_absence():
    found = moments(json.loads(EXAMPLES.read_text(encoding="utf-8")))
    last = {m.name: bool(m.note) for m in found}
    assert last["evening, nothing special"]
    assert not last["asked for a story: the note stays out"]
    assert not last["already the right size: the note stays out"]


def test_lines_in_a_row_are_one_moment():
    [first, second] = moments([{"lines": [["a", "uno"], ["b", "due"], ["bea", "tre"], ["a", "quattro"]]}])
    assert (first.before, first.now) == ([], [("a", "uno"), ("b", "due")])
    assert len(second.before) == 3 and second.now == [("a", "quattro")]


def test_the_numbers_are_over_the_answers_she_wrote():
    side = Side()
    side.add(["ok domani\nsenti che caldo che fa oggi"], ["ci vediamo domani"])
    side.add(["boh"], ["che dici"])
    side.add([], ["ciao"])
    assert list(side.report().values()) == [4.5, 1.5, 2 / 3, 0.5]
    assert side.unwritten == 1


def test_the_note_is_the_only_difference_between_the_two_requests():
    moment = Moment("", [("a", "ei"), ("bea", "ciao")], [("a", "che fai")])
    plain, noted = (request(moment, "SYSTEM", "SOUL", note) for note in ("", "[THE PACE HERE]"))
    assert [m for m in plain if m not in noted] == [plain[-2]]
    assert noted[-2]["content"] == plain[-2]["content"] + "\n\n[THE PACE HERE]"


def test_a_whole_replay_prints_both_sides(monkeypatch, capsys):
    client = FakeLLMClient(script=[
        AssistantMessage(tool_calls=[ToolCall(id="c", name="send_message", arguments={"text": "notte"})])
        for _ in range(200)])
    monkeypatch.setattr(pace_replay, "build_client", lambda *a: client)
    monkeypatch.setattr("sys.argv", ["pace_replay.py", "--samples", "1"])
    assert pace_replay.main() == 0
    out = capsys.readouterr().out
    assert "words per answer" in out and "100%" in out
    assert client.call_count % 2 == 0
