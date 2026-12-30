"""The ears she comes with: which pack, which language, and what is done with silence."""

import threading

import numpy as np
import pytest

from src.core.config import BrainConfig
from src.core.language import LANGUAGES
from src.modules.STT import audio, tinyasr
from src.modules.STT.local_stt import LocalSTT
from src.modules.STT.providers import PROVIDERS

PREPARE = tinyasr.TinyASR.prepare


def seconds(length, level=0.3):
    return np.full(int(length * audio.SAMPLE_RATE), level, dtype=np.float32)


class Pack:
    """Writes the language it was asked for, or what it was told to."""

    def __init__(self, says=None):
        self.says, self.asked = says or {}, []

    def write(self, clip, code, beam, words="", favour=0.0):
        self.asked.append((code, beam, words, favour, float(clip.max())))
        return self.says.get((code, beam), self.says.get(code, code))


class Which:
    def __init__(self, code="", sure=0.0):
        self.answer = code, sure

    def tell(self, clip):
        return self.answer


@pytest.fixture
def engine(monkeypatch):
    def make(pack=None, which=None, likely=None):
        hers = tinyasr.TinyASR(1, likely)
        pack = pack or Pack()
        hers._packs = {name: pack for name, _ in tinyasr.PACKS.values()}
        hers._which = which or Which()
        return hers
    return make


def test_the_library_runs_on_this_machine():
    assert tinyasr.library().tinyasr_version() == tinyasr.API and tinyasr.supported()


def test_a_machine_with_no_build_is_told_so(monkeypatch):
    monkeypatch.setattr(tinyasr, "library_path", lambda: None)
    tinyasr.library.cache_clear()
    try:
        assert not tinyasr.supported()
        hers = LocalSTT(BrainConfig(), "tinyasr")
        assert not hers.status()["loaded"] and "no build" in hers.status()["last_error"]
    finally:
        tinyasr.library.cache_clear()


def test_every_language_she_speaks_has_a_pack():
    assert set(tinyasr.PACKS) == set(LANGUAGES) == set(PROVIDERS["tinyasr"].languages)


def test_a_fresh_install_hears_with_it():
    assert BrainConfig().stt_provider == "tinyasr"


def test_words_that_say_so_are_written_without_a_space():
    assert tinyasr.written([{"text": "Ciao"}, {"text": "Bea."}]) == "Ciao Bea."
    assert tinyasr.written([{"text": "你"}, {"text": "好", "join": True}]) == "你好"


@pytest.mark.parametrize("length, sure, heard", [
    (1.0, 0.75, "it"), (1.0, 0.85, "ja"),      # a guess on one word is not believed easily
    (2.5, 0.5, "it"), (2.5, 0.65, "ja"),
    (6.0, 0.35, "it"), (6.0, 0.45, "ja")])
def test_the_longer_the_turn_the_sooner_its_language_is_believed(engine, length, sure, heard):
    hers = engine(which=Which("ja", sure), likely="it")
    assert hers.hear(seconds(length)) == (heard, "ja" if heard == "ja" else "")


def test_with_no_language_to_lean_on_the_guess_is_what_there_is(engine):
    assert engine(which=Which("fr", 0.1)).hear(seconds(1)) == ("fr", "")


def test_a_turn_her_language_makes_nothing_of_is_read_in_the_other(engine):
    hers = engine(Pack({"it": ""}), Which("de", 0.1), likely="it")
    assert hers.hear(seconds(1)) == ("de", "")


def test_a_pin_is_not_argued_with(engine):
    assert engine(which=Which("ja", 1.0)).hear(seconds(5), "it") == ("it", "")


def test_nobody_speaking_is_nothing_written(engine):
    pack = Pack()
    assert engine(pack, Which(), likely="it").hear(seconds(3)) == ("", "") and not pack.asked
    assert engine(pack).hear(np.zeros(0, dtype=np.float32), "it") == ("", "")


def test_people_who_stop_together_are_read_side_by_side(monkeypatch):
    monkeypatch.setattr(tinyasr.perf, "physical_cores", lambda: 2)
    together = threading.Barrier(2, timeout=5)

    class Slow(Pack):
        def write(self, *args, **kwargs):
            together.wait()
            return "ok"

    hers = tinyasr.TinyASR(1)
    hers._packs = {name: Slow() for name, _ in tinyasr.PACKS.values()}
    heard = []
    turns = [threading.Thread(target=lambda: heard.append(hers.hear(seconds(1), "it")[0]))
             for _ in range(2)]
    for turn in turns:
        turn.start()
    for turn in turns:
        turn.join(timeout=10)
    assert heard == ["ok", "ok"]


def test_a_language_she_has_does_not_wait_for_one_that_is_loading(engine):
    hers = engine()
    with hers._loading:
        assert hers.hear(seconds(1), "it")[0] == "it"


def test_a_word_the_search_dropped_is_looked_for_again(engine):
    pack = Pack({("it", tinyasr.BEAM): "", ("it", tinyasr.GREEDY): "Sì."})
    assert engine(pack).hear(seconds(0.5), "it")[0] == "Sì."


def test_names_are_favoured_where_they_can_be_written(engine):
    pack = Pack()
    hers = engine(pack)
    hers.know(["Bea", "Kaelthas"])
    for code in ("it", "de", "ja"):
        hers.hear(seconds(1), code)
    assert [asked[2] for asked in pack.asked] == ["Bea Kaelthas"] * 3
    strong, gentle, none = (asked[3] for asked in pack.asked)
    assert strong > gentle > none == 0


def test_a_quiet_microphone_is_brought_up_and_a_good_one_left_alone(engine):
    pack = Pack()
    for level in (0.01, 0.3):
        engine(pack).hear(seconds(1, level), "it")
    assert [round(asked[4], 2) for asked in pack.asked] == [0.2, 0.3]


def test_a_pack_that_cannot_be_had_is_said_and_asked_for_again(monkeypatch, tmp_path):
    monkeypatch.setattr(tinyasr.TinyASR, "prepare", PREPARE)
    monkeypatch.setattr(tinyasr, "MODELS_DIR", str(tmp_path))
    asked = threading.Semaphore(0)

    def fetch(files):
        asked.release()
        raise OSError("no internet")

    monkeypatch.setattr(tinyasr.ModelFiles, "fetch", fetch)
    config = BrainConfig()
    hers = LocalSTT(config, "tinyasr")
    assert asked.acquire(timeout=10)
    for thread in threading.enumerate():
        if thread.name == "tinyasr-pack":
            thread.join(10)
    said = hers.status()
    assert said["loaded"] and not said["loading"] and said["last_error"] == "no internet"
    hers.reload_config(config)
    assert asked.acquire(timeout=10)
    hers.settle()
    assert not hers.status()["loaded"]


def test_a_new_language_is_fetched_when_it_is_chosen(monkeypatch):
    wanted = []
    monkeypatch.setattr(tinyasr.TinyASR, "prepare", lambda self, language: wanted.append(language))
    config = BrainConfig()
    config.language, config.stt_language = "it", "auto"
    hers = LocalSTT(config, "tinyasr")
    config.stt_language = "ja"
    hers.reload_config(config)
    assert wanted == ["it", "ja"]


def test_a_turn_too_short_to_tell_is_in_the_language_of_the_last_one(engine, monkeypatch, tmp_path):
    clips = {"long": seconds(4), "short": seconds(1.5)}
    monkeypatch.setattr(audio, "read", lambda path: clips[path.rsplit("/", 1)[-1]])
    monkeypatch.setattr("src.modules.STT.local_stt.os.path.exists", lambda path: True)
    config = BrainConfig()
    config.language = "it"
    model = engine(which=Which("en", 0.9))
    hers = LocalSTT(config, "tinyasr", model)
    assert hers.transcribe("x/short") == "en"
    model._which = Which("ja", 0.2)
    assert hers.transcribe("x/short") == "en"
