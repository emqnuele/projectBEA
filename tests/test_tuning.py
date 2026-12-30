"""Finding what this machine runs best."""

import threading
import time

import numpy as np
import pytest

from src.core.config import BrainConfig
from src.interfaces.base_interfaces import STTInterface, TTSInterface
from src.modules import tuning
from src.modules.tts.audition import STUDIO_LINES
from src.modules.tuning import EARS, VOICE, Candidate, Result, Tuner, candidates, picks

RATE = 24000


class Voice(TTSInterface):
    def __init__(self, seconds=4.0, wait=0.0, fails=""):
        self.seconds, self.wait, self.last_error = seconds, wait, fails
        self.said, self.closed = [], False

    async def generate_audio(self, text, prosody=None):
        self.said.append(text)
        time.sleep(self.wait)
        return np.full(0 if self.last_error else int(self.seconds * RATE), 0.2, dtype=np.float32), RATE

    def reload_config(self, config):
        pass

    def close(self):
        self.closed = True


class Ears(STTInterface):
    def __init__(self, says):
        self.says, self.languages = says, []

    def transcribe(self, audio_path, language=None):
        self.languages.append(language)
        return self.says

    def reload_config(self, config):
        pass


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = BrainConfig()
    config.language = "it"
    return config


def finished(tuner):
    end = time.monotonic() + 10
    while tuner.run.running:
        assert time.monotonic() < end, "it never finished"
        time.sleep(0.005)
    return tuner.state()


def one(kind, name):
    return Candidate(kind, name, name, True, 0)


def test_only_what_runs_here_and_knows_her_language_is_tried(config):
    assert {c.id for c in candidates(config) if c.kind == EARS} == {"tinyasr", "parakeet", "faster_whisper"}
    config.language = "ko"
    found = {(c.kind, c.id) for c in candidates(config)}
    assert (EARS, "sensevoice") in found and (EARS, "parakeet") not in found
    assert (EARS, "tinyasr") in found and (VOICE, "kokoro") not in found
    assert not any(c.here for c in candidates(config))


def test_each_one_says_and_hears_a_line_in_her_language(config):
    voice, ears = Voice(), Ears(STUDIO_LINES["it"])
    tuner = Tuner(lambda c, name: voice, lambda c, name: ears)
    assert tuner.start(config, [one(EARS, "parakeet"), one(VOICE, "supertonic")])
    state = finished(tuner)
    said, heard = state["results"]
    assert said["id"] == "supertonic" and said["pace"] > 1 and voice.closed
    assert STUDIO_LINES["it"] in voice.said
    assert heard["right"] == 1.0 and set(ears.languages) == {"it"}
    assert state["picks"][VOICE]["id"] == "supertonic" and state["picks"][EARS]["id"] == "parakeet"


def test_an_engine_that_fails_is_reported_and_the_others_go_on(config):
    made = {"kokoro": Voice(fails="no such file"), "piper": Voice()}
    tuner = Tuner(lambda c, name: made[name])
    tuner.start(config, [one(VOICE, "kokoro"), one(VOICE, "piper")])
    broken, fine = finished(tuner)["results"]
    assert broken["error"] == "no such file" and not fine["error"]
    assert tuner.state()["picks"][VOICE]["id"] == "piper"


def test_one_run_at_a_time_and_it_can_be_stopped(config):
    going, built = threading.Event(), []

    def build(_, name):
        built.append(name)
        going.wait(5)
        return Voice()

    tuner = Tuner(build)
    assert tuner.start(config, [one(VOICE, "kokoro"), one(VOICE, "piper")])
    assert not tuner.start(config, [one(VOICE, "piper")])
    tuner.stop()
    going.set()
    assert finished(tuner)["done"] == 1 and built == ["kokoro"]


def voice(name, ms, pace):
    return Result(VOICE, name, name, ms=ms, pace=pace)


def ears(name, ms, right):
    return Result(EARS, name, name, ms=ms, right=right)


def test_the_better_voice_wins_as_long_as_the_machine_keeps_up():
    assert picks([voice("piper", 60, 40), voice("supertonic", 400, 5)])[VOICE] == {
        "id": "supertonic", "comfortable": True}
    # a voice that falls behind is no voice, however good
    assert picks([voice("piper", 300, 6), voice("supertonic", 2500, 0.9)])[VOICE]["id"] == "piper"
    slow = picks([voice("piper", 1500, 1.5), voice("supertonic", 4000, 0.5)])[VOICE]
    assert slow == {"id": "piper", "comfortable": False}


def test_the_faster_ears_win_only_if_they_hear_as_well():
    assert picks([ears("parakeet", 300, 0.96), ears("faster_whisper", 2000, 0.98)])[EARS]["id"] == "parakeet"
    assert picks([ears("parakeet", 300, 0.60), ears("faster_whisper", 900, 0.98)])[EARS]["id"] == "faster_whisper"
    assert picks([]) == {}


def test_words_that_were_made_up_count_against_the_ears():
    line = STUDIO_LINES["en"]
    assert tuning.right(line.upper(), line) == 1.0
    assert tuning.right(line + " thanks for watching and see you next time", line) < 0.8


def test_what_an_engine_does_not_speak_is_known_before_it_is_picked(config):
    config.language = "auto"
    known = {(c.kind, c.id): c.languages for c in candidates(config)}
    assert "Italiano" not in known[EARS, "sensevoice"] and "English" in known[EARS, "sensevoice"]
    assert known[EARS, "faster_whisper"] == ()
