"""A turn from the call transcribed in pieces while the bot still decides whether it is over.

The bot sends what was said since the last silence a moment into each one, and
settles every piece once the hangover has decided: more follows, the turn ended
on it, or the turn is dropped. The mind must hear a finished turn exactly once,
as one line, and never an unfinished one.
"""

import asyncio
import threading
from types import SimpleNamespace

import pytest

from src.core.skills.voice.early import AGAIN, DROP, END, MORE, TurnPieces
from src.core.skills.voice.latency import STT, VoiceLatency

# --- the pieces ------------------------------------------------------------------


async def test_a_turn_in_one_piece_is_its_own_words():
    pieces = TurnPieces()
    pieces.begin("a", None)
    pieces.heard("a", "ciao bea")
    pieces.settle("a", END)
    assert await pieces.finish("a", wait=True) == "ciao bea"
    assert pieces.pending() == 0


async def test_the_pieces_of_a_turn_are_joined_in_the_order_they_were_said():
    pieces = TurnPieces()
    pieces.begin("a", None)
    pieces.begin("b", "a")
    pieces.heard("b", "il server")
    pieces.settle("a", MORE)
    assert await pieces.finish("a", wait=True) is None
    pieces.settle("b", END)
    ending = asyncio.ensure_future(pieces.finish("b", wait=True))
    await asyncio.sleep(0)
    assert not ending.done(), "joined before the first piece was transcribed"
    pieces.heard("a", "e poi")
    assert await ending == "e poi il server"
    assert pieces.pending() == 0


async def test_a_piece_waits_for_its_verdict():
    pieces = TurnPieces()
    pieces.begin("a", None)
    pieces.heard("a", "sì")
    waiting = asyncio.ensure_future(pieces.finish("a", wait=True))
    await asyncio.sleep(0)
    assert not waiting.done()
    pieces.settle("a", END)
    assert await waiting == "sì"


async def test_a_verdict_that_arrives_before_its_piece_is_kept_for_it():
    pieces = TurnPieces()
    pieces.settle("a", END)
    pieces.begin("a", None)
    pieces.heard("a", "sì")
    assert await pieces.finish("a", wait=True) == "sì"


async def test_the_rest_of_a_turn_ends_it_by_arriving():
    pieces = TurnPieces()
    pieces.begin("a", None)
    pieces.heard("a", "allora")
    pieces.settle("a", MORE)
    await pieces.finish("a", wait=True)
    pieces.begin("a+rest", "a")
    pieces.heard("a+rest", "ascolta")
    assert await pieces.finish("a+rest", wait=False) == "allora ascolta"


async def test_a_dropped_turn_forgets_every_piece_of_it():
    pieces = TurnPieces()
    pieces.begin("a", None)
    pieces.heard("a", "allora")
    pieces.settle("a", MORE)
    await pieces.finish("a", wait=True)
    pieces.settle("a", DROP)
    assert pieces.pending() == 0
    assert pieces.counts[DROP] == 1


async def test_a_piece_nobody_settles_drops_the_turn():
    pieces = TurnPieces(patience=0.05)
    pieces.begin("a", None)
    pieces.heard("a", "sì")
    assert await pieces.finish("a", wait=True) is None
    assert pieces.pending() == 0


async def test_what_was_handed_over_early_is_not_said_again_at_the_end():
    pieces = TurnPieces()
    pieces.begin("a", None)
    pieces.heard("a", "allora ieri")
    pieces.settle("a", MORE)
    assert await pieces.finish("a", wait=True) is None
    assert pieces.going_on("a")
    assert await pieces.so_far("a") == "allora ieri"
    assert await pieces.so_far("a") == "", "the same words were handed over twice"
    pieces.begin("b", "a")
    pieces.heard("b", "è esploso il server")
    pieces.settle("b", END)
    assert await pieces.finish("b", wait=True) == "è esploso il server"
    assert pieces.pending() == 0


async def test_a_turn_that_ends_while_it_is_read_early_is_told_once():
    pieces = TurnPieces()
    pieces.begin("a", None)
    pieces.begin("b", "a")
    early = asyncio.ensure_future(pieces.so_far("b"))
    pieces.settle("b", END)
    ending = asyncio.ensure_future(pieces.finish("b", wait=True))
    await asyncio.sleep(0)
    pieces.heard("a", "uno")
    pieces.heard("b", "due")
    assert sorted([await early, await ending]) == ["", "uno due"]


async def test_a_piece_with_nothing_in_it_leaves_no_gap_in_the_line():
    pieces = TurnPieces()
    pieces.begin("a", None)
    pieces.begin("b", "a")
    pieces.heard("a", "[Unintelligible]")
    pieces.heard("b", "ok")
    pieces.settle("a", MORE)
    await pieces.finish("a", wait=True)
    pieces.settle("b", END)
    assert await pieces.finish("b", wait=True) == "ok"


async def test_a_piece_taken_back_leaves_the_ones_before_it():
    pieces = TurnPieces()
    pieces.begin("a", None)
    pieces.heard("a", "allora ieri")
    pieces.settle("a", MORE)
    await pieces.finish("a", wait=True)
    pieces.begin("b", "a")
    pieces.heard("b", "è esplo")
    pieces.settle("b", AGAIN)
    assert await pieces.finish("b", wait=True) is None
    pieces.begin("c", "a")
    pieces.heard("c", "è esploso il server")
    pieces.settle("c", END)
    assert await pieces.finish("c", wait=True) == "allora ieri è esploso il server"
    assert pieces.pending() == 0


async def test_a_piece_taken_back_while_it_queued_is_never_transcribed():
    pieces = TurnPieces()
    pieces.one_at_a_time = lambda: True
    free, read = threading.Event(), []

    def transcribe(path):
        read.append(path)
        free.wait(2)
        return path

    for pid in ("a", "b", "c"):
        pieces.begin(pid, None)
    jobs = [asyncio.ensure_future(pieces.transcribe(pid, transcribe, pid)) for pid in ("a", "b", "c")]
    await asyncio.sleep(0.02)
    pieces.settle("b", AGAIN)
    free.set()
    assert await asyncio.gather(*jobs) == ["a", "", "c"]
    assert read == ["a", "c"]


async def test_a_remote_transcriber_takes_every_piece_at_once():
    pieces = TurnPieces()
    together = threading.Barrier(2, timeout=2)

    def transcribe(path):
        together.wait()
        return path

    for pid in ("a", "b"):
        pieces.begin(pid, None)
    assert await asyncio.gather(*(pieces.transcribe(p, transcribe, p) for p in ("a", "b"))) == ["a", "b"]


async def test_there_is_nothing_to_guess_once_the_bot_has_said():
    pieces = TurnPieces()
    pieces.begin("a", None)
    pieces.heard("a", "allora")
    assert await pieces.if_it_ends_here("a") == "allora"
    assert await pieces.if_it_ends_here("a") == "allora", "reading it took it"
    pieces.settle("a", MORE)
    assert await pieces.if_it_ends_here("a") == ""


def test_only_the_known_verdicts_are_taken():
    with pytest.raises(ValueError):
        TurnPieces().settle("a", "keep")


# --- what the brain does with them -----------------------------------------------


class VoiceStub:
    def __init__(self):
        self.log = []
        self.pieces = TurnPieces()
        self.latency = VoiceLatency()

    def perceive(self, transcript, user, **kw):
        self.log.append(("perceive", transcript))

    def finished(self, user, user_id, whitelisted, listeners):
        return False

    async def offer_cut_in(self, piece, user, user_id, **kw):
        return False

    def transcribed(self, user_id):
        self.log.append(("transcribed", user_id))

    async def foresee(self, piece, user, user_id, **kw):
        text = await self.pieces.if_it_ends_here(piece)
        self.log.append(("foresee", text))
        return SimpleNamespace(text=text) if text else None

    def foreseen(self, user_id, right):
        self.log.append(("foreseen", right))


class MindStub:
    """A mind that says whether it is free to guess, and what became of the guesses."""

    def __init__(self, free=False, forgets=True):
        self.free_to_guess, self.forgets = free, forgets
        self.settled = []

    def confirm(self, guess):
        self.settled.append(("right", guess.text))

    def withdraw(self, guess):
        self.settled.append(("wrong", guess.text))
        return self.forgets


class BrainStub:
    def __init__(self, heard=("e poi il server",)):
        said = list(heard)
        self.stt = SimpleNamespace(transcribe=lambda path: said.pop(0))
        self.consciousness = MindStub()
        self.voice = VoiceStub()

    def _surface(self, name):
        return self.voice if name == "voice:discord" else None


async def _interaction(brain, early_id, follows=None):
    from src.core.brain import AIVtuberBrain

    return await AIVtuberBrain.process_discord_interaction(
        brain, "clip.wav", "guest", user_id="u", ended_ms_ago=150, early_id=early_id,
        follows=follows)


async def test_a_turn_sent_early_is_perceived_once_the_bot_says_it_ended():
    brain = BrainStub()
    turn = asyncio.ensure_future(_interaction(brain, "t1"))
    await asyncio.sleep(0.05)
    assert brain.voice.log == [], "perceived before the bot knew they were done"
    brain.voice.pieces.settle("t1", END)
    assert await turn == "e poi il server"
    assert brain.voice.log == [("perceive", "e poi il server"), ("transcribed", "u")]


async def test_a_sound_that_was_no_words_still_says_they_are_done():
    brain = BrainStub(heard=("grazie",))
    ended = []
    brain.voice.perceive = lambda *a, **kw: None
    brain.voice.finished = lambda user, user_id, *a: ended.append(user_id)
    brain.voice.pieces.settle("t1", END)
    await _interaction(brain, "t1")
    assert ended == ["u"], "she had stopped for them, and nothing ever told her to go on"


async def test_a_turn_in_two_pieces_reaches_her_as_one_line():
    brain = BrainStub(heard=("e poi", "il server"))
    brain.voice.pieces.settle("t1", MORE)
    assert await _interaction(brain, "t1") == ""
    brain.voice.pieces.settle("t2", END)
    assert await _interaction(brain, "t2", follows="t1") == "e poi il server"
    perceived = [entry for entry in brain.voice.log if entry[0] == "perceive"]
    assert perceived == [("perceive", "e poi il server")], "a breath split her line in two"
    # every piece released the floor it held
    assert brain.voice.log.count(("transcribed", "u")) == 2


async def test_a_piece_they_went_on_after_leaves_the_clock_of_the_next_running():
    brain = BrainStub(heard=("e poi", "il server"))
    first = asyncio.ensure_future(_interaction(brain, "t1"))
    await asyncio.sleep(0.05)
    # the next piece arrived while the first waited for its verdict
    brain.voice.pieces.settle("t2", END)
    second = asyncio.ensure_future(_interaction(brain, "t2", follows="t1"))
    await asyncio.sleep(0.05)
    clock = brain.voice.latency.turn
    brain.voice.pieces.settle("t1", MORE)
    await first
    assert await second == "e poi il server"
    assert brain.voice.latency.turn is clock, "the first piece stopped the clock of the next"
    assert STT in clock.stages


async def test_she_is_handed_a_turn_that_is_probably_over_and_told_when_it_is():
    brain = BrainStub()
    brain.consciousness = MindStub(free=True)
    turn = asyncio.ensure_future(_interaction(brain, "t1"))
    await asyncio.sleep(0.05)
    assert brain.voice.log == [("foresee", "e poi il server")]
    assert brain.consciousness.settled == []
    brain.voice.pieces.settle("t1", END)
    assert await turn == "e poi il server"
    assert brain.consciousness.settled == [("right", "e poi il server")]
    assert brain.voice.log[1:] == [("foreseen", True), ("transcribed", "u")], "heard twice"


@pytest.mark.parametrize("verdict", [MORE, AGAIN, DROP])
async def test_a_guess_is_taken_back_when_they_go_on(verdict):
    brain = BrainStub()
    brain.consciousness = MindStub(free=True)
    turn = asyncio.ensure_future(_interaction(brain, "t1"))
    await asyncio.sleep(0.05)
    brain.voice.pieces.settle("t1", verdict)
    assert await turn == ""
    assert brain.consciousness.settled == [("wrong", "e poi il server")]
    assert brain.voice.log == [("foresee", "e poi il server"), ("transcribed", "u")]


async def test_words_she_already_acted_on_are_not_told_again():
    brain = BrainStub(heard=("e poi", "il server"))
    brain.consciousness = MindStub(free=True, forgets=False)
    turn = asyncio.ensure_future(_interaction(brain, "t1"))
    await asyncio.sleep(0.05)
    brain.voice.pieces.settle("t1", MORE)
    await turn
    assert ("foreseen", False) in brain.voice.log
    brain.consciousness.free_to_guess = False
    brain.voice.pieces.settle("t2", END)
    assert await _interaction(brain, "t2", follows="t1") == "il server"


async def test_a_turn_not_sent_early_is_perceived_as_it_always_was():
    brain = BrainStub()
    assert await _interaction(brain, None) == "e poi il server"
    assert brain.voice.log[0] == ("perceive", "e poi il server")


async def test_a_dropped_turn_never_reaches_her():
    brain = BrainStub()
    brain.voice.pieces.settle("t1", DROP)
    assert await _interaction(brain, "t1") == ""
    assert brain.voice.log == [("transcribed", "u")]


# --- the route the bot settles them on ----------------------------------------------


@pytest.fixture
def client(tmp_path, monkeypatch):
    from src.core import config as config_module
    from src.core.config import BrainConfig
    from src.web import deps
    from src.web.app import app
    from tests.web import BOT, BOT_TOKEN, local_client

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config_module, "CONFIG_FILE", "config.json")
    voice = SimpleNamespace(pieces=TurnPieces(),
                            transport=SimpleNamespace(api_token=BOT_TOKEN))
    stub = SimpleNamespace(config=BrainConfig(), stt=None,
                           skill_registry={"voice:discord": voice})
    previous = deps.brain_instance
    deps.brain_instance = stub
    try:
        yield local_client(app, headers=BOT, raise_server_exceptions=False), voice
    finally:
        deps.brain_instance = previous


def test_the_bot_settles_a_piece_over_http(client):
    http, voice = client
    assert http.post("/voice/early", json={"id": "t1", "verdict": "end"}).status_code == 200
    assert voice.pieces._settled["t1"][0] == END


def test_a_verdict_that_is_not_one_is_refused(client):
    http, _ = client
    assert http.post("/voice/early", json={"id": "t1", "verdict": "keep"}).status_code == 422


def test_a_verdict_with_no_call_to_settle_it_in_is_refused(client):
    http, voice = client
    voice.pieces = None
    assert http.post("/voice/early", json={"id": "t1", "verdict": "end"}).status_code == 409


# --- what the bot is started with -----------------------------------------------


def _transport(stt_provider, early=None):
    from src.core.config import BrainConfig
    from src.core.skills.voice.transport import DiscordTransport

    config = BrainConfig()
    config.stt_provider = stt_provider
    if early is not None:
        config.skills["discord"]["early_stt_ms"] = early
    return DiscordTransport(config).subprocess_env("t")["EARLY_STT_MS"]


def test_local_whisper_waits_out_a_short_pause_before_sending_a_piece():
    assert _transport("faster_whisper") == "300"


def test_a_transcriber_quicker_than_a_breath_is_asked_at_every_one():
    assert _transport("tinyasr") == _transport("parakeet") == _transport("sensevoice") == "60"


@pytest.mark.parametrize("name, queued", [
    ("tinyasr", False), ("parakeet", True), ("faster_whisper", True), ("openrouter", False)])
def test_only_a_transcriber_that_reads_one_clip_at_a_time_is_queued_for(name, queued):
    from src.core.config import BrainConfig
    from src.core.skills.voice.transport import queues_clips

    config = BrainConfig()
    config.stt_provider = name
    assert queues_clips(config) is queued


def test_a_remote_transcriber_gets_its_pieces_sooner():
    assert _transport("openrouter") == "150"


def test_a_chosen_value_wins_over_the_transcriber():
    assert _transport("faster_whisper", early=200) == "200"


def test_early_transcription_can_be_switched_off():
    assert _transport("openrouter", early=0) == "0"
