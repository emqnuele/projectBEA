"""What is hers about hearing: names, corrections, a backup, and changing ears while live."""

import threading
import wave

import numpy as np
import pytest

from src.core.config import BrainConfig
from src.interfaces.base_interfaces import STTInterface
from src.modules.STT import audio, vocabulary
from src.modules.STT.ears import BENCH_S, Ears
from src.modules.STT.factory import BUILDERS, build_stt
from src.modules.STT.local_stt import LocalSTT
from src.modules.STT.providers import PROVIDERS, model_for, warnings


class Fake(STTInterface):
    def __init__(self, says="", error=None, loaded=True):
        self.says, self.last_error, self.loaded = says, error, loaded
        self.words, self.asked, self.reloads = None, 0, 0

    def transcribe(self, audio_path, language=None):
        self.asked += 1
        return self.says

    def reload_config(self, config):
        self.reloads += 1

    def know(self, words):
        self.words = list(words)

    def status(self):
        return {"provider": "fake", "loaded": self.loaded, "last_error": self.last_error}


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = BrainConfig()
    config.stt_provider = "first"
    config.attention = {**config.attention, "hot_names": []}
    return config


def threads(*names):
    for thread in threading.enumerate():
        if thread.name in names:
            thread.join(5)


def ears(config, engines, clock=lambda: 0.0):
    built = Ears(config, "first", engines["first"], lambda _, name: engines[name], clock)
    threads("ears-backup")
    return built


# --- names ----------------------------------------------------------------------

@pytest.mark.parametrize("heard, meant", [
    ("ciao kaelthas", "ciao Kaelthas"),          # only the case was wrong
    ("did Calthas join?", "did Kaelthas join?"),  # the same sounds
    ("oggi factorio.", "oggi Factorio."),
    ("a Zorblacks fan", "a Zorblax fan"),
    ("did Calth has join, or not", "did Kaelthas join, or not"),   # cut in two
])
def test_a_name_that_sounds_right_is_written_right(heard, meant):
    assert vocabulary.Speller(["Kaelthas", "Factorio", "Zorblax"]).read(heard) == meant


@pytest.mark.parametrize("sentence", [
    "I like the beach and the bee outside",
    "che bella giornata, a che ora arrivi?",
    "I ate a lot of it and he is here", "Manuele, Emanuela and Mirco are other people", "a factory is a place", "",
])
def test_ordinary_words_are_left_alone(sentence):
    assert vocabulary.Speller(["Bea", "Emanuele", "Marco", "Factorio"]).read(sentence) == sentence


def test_a_correction_has_the_last_word_and_only_on_whole_words():
    speller = vocabulary.Speller(["Bea"], ["bae=Bea", "hey b=Hey Bea", "broken", "=x"])
    assert speller.read("Bae is here, hey B! bae") == "Bea is here, Hey Bea! Bea"
    assert speller.read("baeza") == "baeza"


def test_she_knows_her_own_name_and_who_she_cares_about(config):
    config.hearing = {"vocabulary": ["Factorio", "factorio", " "]}
    config.attention = {**config.attention, "hot_names": ["Kaelthas"]}
    words = vocabulary.of(config)
    assert words[0] == "Factorio" and words[-1] == "Kaelthas" and len(words) == 3


def test_the_engine_is_told_the_names_and_told_again_when_they_change(config):
    engine = Fake("ciao zorblax")
    config.hearing = {"vocabulary": ["Zorblax"]}
    hers = ears(config, {"first": engine})
    assert "Zorblax" in engine.words
    assert hers.transcribe("x.wav") == "ciao Zorblax"
    config.hearing = {"vocabulary": ["Quux"]}
    hers.reload_config(config)
    assert "Quux" in engine.words and "Zorblax" not in engine.words


# --- when they fail ---------------------------------------------------------------

def test_the_backup_listens_when_hers_cannot_and_goes_on_for_a_while(config):
    now = [0.0]
    first, second = Fake(error="402: no credit"), Fake("heard you")
    config.hearing = {"backup": "second"}
    hers = ears(config, {"first": first, "second": second}, lambda: now[0])

    assert hers.transcribe("x.wav") == "heard you"
    assert hers.transcribe("x.wav") == "heard you"
    assert first.asked == 1 and hers.status()["on_backup"]

    now[0] = BENCH_S + 1
    first.says, first.last_error = "back", None
    assert hers.transcribe("x.wav") == "back"


def test_silence_is_not_a_failure(config):
    first, second = Fake(""), Fake("invented")
    config.hearing = {"backup": "second"}
    assert ears(config, {"first": first, "second": second}).transcribe("x.wav") == ""
    assert second.asked == 0


# --- changing them while she is live -----------------------------------------------

def test_the_old_ears_listen_until_the_new_ones_are_ready(config):
    ready = threading.Event()
    engines = {"first": Fake("old"), "second": Fake("new")}

    def build(_, name):
        ready.wait(5)
        return engines[name]

    hers = Ears(config, "first", engines["first"], build)
    config.stt_provider = "second"
    hers.reload_config(config)
    assert hers.transcribe("x.wav") == "old" and hers.status()["loading"] == "second"
    ready.set()
    threads("ears-engine")
    assert hers.transcribe("x.wav") == "new"
    assert engines["second"].words is not None


def test_ears_that_do_not_load_leave_her_the_ones_she_had(config):
    hers = ears(config, {"first": Fake("old"), "second": Fake(loaded=False, error="no such key")})
    config.stt_provider = "second"
    hers.reload_config(config)
    threads("ears-engine")
    assert hers.transcribe("x.wav") == "old"
    assert hers.status()["error"] == "no such key"


# --- the table --------------------------------------------------------------------

def test_every_row_can_be_built_and_has_its_key_in_the_config(config):
    assert set(PROVIDERS) == set(BUILDERS)
    for row in PROVIDERS.values():
        for field in filter(None, (row.key_field, row.url_field)):
            assert hasattr(config, field)


@pytest.mark.parametrize("provider, configured, model", [
    ("deepgram", "whisper-large-v3-turbo", "nova-3"),     # left by the last provider
    ("mistral", "nova-3", "voxtral-mini-transcribe-3"),
    ("deepgram", "nova-9", "nova-9"),                     # newer than the table
    ("groq", "nova-3", "whisper-large-v3-turbo"),
    ("faster_whisper", "whisper-large-v3-turbo", "whisper-large-v3-turbo"),
    ("openai", "", "gpt-transcribe"),
    ("parakeet", "small", ""),
])
def test_a_model_of_another_provider_is_not_asked_of_this_one(provider, configured, model):
    assert model_for(PROVIDERS[provider], configured) == model


def test_ears_that_do_not_know_the_language_say_so_before_the_save(config):
    config.stt_provider, config.stt_language = "parakeet", "ja"
    assert "SenseVoice" in " ".join(warnings(config))
    config.stt_provider = "sensevoice"
    assert warnings(config) == ()


def test_no_provider_is_still_no_ears(config):
    config.stt_provider = ""
    assert build_stt(config) is None


# --- the ones that run here --------------------------------------------------------

class Model:
    """Hears each window as its length in seconds."""

    def __init__(self):
        self.pins = []

    def know(self, words):
        self.words = words

    def hear(self, clip, language):
        self.pins.append(language)
        return f"{clip.size // audio.SAMPLE_RATE}s", "ja"


def recording(path, samples):
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(audio.SAMPLE_RATE)
        out.writeframes((samples * 32767).astype("<i2").tobytes())
    return str(path)


def test_noise_never_reaches_the_model(config, tmp_path):
    model = Model()
    noise = np.random.default_rng(0).normal(0, 0.01, audio.SAMPLE_RATE * 2)
    hers = LocalSTT(config, "sensevoice", model)
    assert hers.transcribe(recording(tmp_path / "noise.wav", noise)) == ""
    assert model.pins == [] and hers.last_error is None


def test_a_long_recording_is_heard_in_pieces_and_loses_nothing(config, tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "has_speech", lambda clip: True)
    clip = np.random.default_rng(0).normal(0, 0.1, audio.SAMPLE_RATE * 100)
    clip[audio.SAMPLE_RATE * 35:audio.SAMPLE_RATE * 36] = 0    # a breath
    parts = audio.windows(clip.astype(np.float32))
    assert sum(part.size for part in parts) == clip.size
    assert 35 <= parts[0].size / audio.SAMPLE_RATE <= 36
    config.stt_language = "ja"
    model = Model()
    said = LocalSTT(config, "sensevoice", model).transcribe(recording(tmp_path / "long.wav", clip))
    assert len(said.split()) == len(parts) and set(model.pins) == {"ja"}


def test_a_model_that_breaks_is_reported_and_costs_only_the_turn(config, tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "has_speech", lambda clip: True)
    model = Model()
    model.hear = lambda clip, language: 1 / 0
    hers = LocalSTT(config, "parakeet", model)
    assert hers.transcribe(recording(tmp_path / "a.wav", np.zeros(16000))) == ""
    assert hers.status()["degraded"]
