"""The voices that run on this machine, without their weights.

The graphs are faked at the onnx session: what is worth testing is everything
around them, which text and which style they are handed and what comes of it.
"""

import asyncio
import json
from types import SimpleNamespace

import numpy as np
import pytest

from src.core.expression.prosody import Prosody
from src.modules.tts import blend, piper_catalogue, piper_tts, supertonic_tts
from src.modules.tts.piper_tts import Piper, PiperTTSWrapper
from src.modules.tts.supertonic_tts import SupertonicTTSWrapper
from src.utils import onnx_model


def run(voice, text, prosody=None):
    return asyncio.run(voice.generate_audio(text, prosody))


# --- one voice out of several -------------------------------------------------


@pytest.mark.parametrize("spec, parts", [
    ("F1", [("F1", 1.0)]),
    ("F1:30+F2:10", [("F1", 0.75), ("F2", 0.25)]),
    ("a + b", [("a", 0.5), ("b", 0.5)]),
    ("a:x+b:0", [("a", 1.0)]),
    ("", []),
])
def test_a_blend_is_read_as_shares_of_one(spec, parts):
    assert blend.parse(spec) == parts


def test_a_blend_is_the_weighted_average_and_belongs_to_its_largest_part():
    styles = {"a": np.array([0.0, 1.0]), "b": np.array([1.0, 0.0])}
    assert np.allclose(blend.mix("a:25+b:75", styles.__getitem__), [0.75, 0.25])
    assert blend.main_voice("a:25+b:75") == "b"
    assert blend.mix("a", styles.__getitem__) is styles["a"]


# --- supertonic ---------------------------------------------------------------


class FakeSupertonic:
    sample_rate = 44100

    def __init__(self):
        self.styles = {name: (np.full((1, 2, 2), i, dtype=np.float32),
                              np.full((1, 1, 2), i, dtype=np.float32))
                       for i, name in enumerate(supertonic_tts.VOICES)}
        self.said = []

    def say(self, text, style, language, steps, speed):
        self.said.append(SimpleNamespace(text=text, style=style, language=language,
                                         steps=steps, speed=speed))
        return np.full(100, 0.5, dtype=np.float32)


@pytest.fixture
def supertonic():
    return SupertonicTTSWrapper("F2", steps=5, model=FakeSupertonic())


def test_each_line_is_read_in_its_own_language_by_the_same_voice(supertonic):
    for line in ("Ma certo, dimmi pure.", "Sure, what do you want to know?", "今日は何をする?"):
        run(supertonic, line)
    said = supertonic.model.said
    assert [one.language for one in said] == ["it", "en", "ja"]
    assert all(one.style[0] is said[0].style[0] for one in said)


def test_a_line_that_does_not_say_keeps_the_language_she_was_speaking(supertonic):
    for line in ("Che bello, grazie!", "Ahah.", "Minecraft!"):
        run(supertonic, line)
    assert [one.language for one in supertonic.model.said] == ["it"] * 3


def test_a_language_the_model_was_not_trained_on_is_left_to_the_letters(supertonic):
    run(supertonic, "你好世界")
    assert supertonic.model.said[0].language == supertonic_tts.ANY_LANGUAGE


@pytest.mark.parametrize("nothing", ["", "...", "😀", "  "])
def test_nothing_to_pronounce_never_reaches_the_model(supertonic, nothing):
    assert run(supertonic, nothing)[0].size == 0
    assert supertonic.model.said == []


def test_the_mood_reaches_the_pace_and_the_volume(supertonic):
    audio, rate = run(supertonic, "Hello you", Prosody(rate=1.2, volume=0.5))
    assert rate == 44100 and audio.max() == pytest.approx(0.25)
    assert supertonic.model.said[0].speed == pytest.approx(supertonic_tts.NATURAL_SPEED * 1.2)


def test_a_voice_that_is_not_there_is_replaced_and_not_silence(supertonic):
    supertonic.voice = "nobody:50+F1:50"
    run(supertonic, "Hello you")
    assert supertonic.model.said[0].style is supertonic.model.styles["F1"]


def test_a_style_of_your_own_is_a_voice_and_blends(supertonic, tmp_path, monkeypatch):
    monkeypatch.setattr(supertonic_tts, "STYLES_DIR", str(tmp_path))
    style = {name: {"data": [[[4.0] * 2] * n], "dims": [1, n, 2]}
             for name, n in (("style_ttl", 2), ("style_dp", 1))}
    (tmp_path / "me.json").write_text(json.dumps(style))
    supertonic.voice = "me:50+F1:50"
    text, duration = supertonic.style()
    assert text.shape == (1, 2, 2) and np.allclose(text, 2.0) and np.allclose(duration, 2.0)


def test_a_voice_name_never_reaches_outside_the_styles_folder(supertonic, tmp_path, monkeypatch):
    monkeypatch.setattr(supertonic_tts, "STYLES_DIR", str(tmp_path / "voices"))
    (tmp_path / "secret.json").write_text("{}")
    with pytest.raises(OSError):
        supertonic._load("../secret", 0)


@pytest.mark.parametrize("written, read", [
    ("Ciao", "Ciao."), ("**wow** ok!", "wow ok!"), ("a / b", "a b."), ("hey 😀", "hey."),
    ("<laugh> you", "<laugh> you."), ("wait , what ?", "wait, what?"),
])
def test_what_the_model_is_given_to_read(written, read):
    assert supertonic_tts.clean(written) == read


# --- piper --------------------------------------------------------------------


CONFIG = {
    "audio": {"sample_rate": 22050}, "espeak": {"voice": "it"}, "num_speakers": 2,
    "inference": {"noise_scale": 0.6, "length_scale": 1.0, "noise_w": 0.8},
    "phoneme_id_map": {"_": [0], "^": [1], "$": [2], "a": [3], "ɪ": [4], "aɪ": [5], "c": [6],
                       "\u0327": [7]},
}


@pytest.fixture
def piper(tmp_path, monkeypatch):
    voice = piper_catalogue.PiperVoice("it_IT-test-medium", "Test", "CC0")
    monkeypatch.setattr(piper_catalogue, "MODELS_DIR", str(tmp_path))
    files = voice.files
    path = tmp_path / "piper" / files.files[0]
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(CONFIG))
    fed = []

    class Session:
        def run(self, _outputs, feed):
            fed.append(feed)
            return [np.ones((1, 1, 1, 50), dtype=np.float32)]

    monkeypatch.setattr(piper_tts, "session", lambda path, threads: Session())
    model = Piper(voice)
    model.fed = fed
    return model


def test_a_diphthong_the_voice_knows_as_one_symbol_is_sent_as_one(piper):
    # ç arrives composed and is known only in two pieces; ʘ is not known at all
    assert piper.tokens("aɪaçʘ") == [1, 0, 5, 0, 3, 0, 6, 0, 7, 0, 2]


def test_speaking_faster_is_a_shorter_line(piper, monkeypatch):
    monkeypatch.setattr(piper_tts, "phonemize", lambda text, language: "a")
    voice = PiperTTSWrapper("it_IT-test-medium", model=piper)
    audio, rate = run(voice, "ciao", Prosody(rate=2.0, volume=0.5))
    assert rate == 22050 and audio.shape == (50,) and audio.max() == 0.5
    assert piper.fed[0]["scales"][1] == pytest.approx(0.5)
    assert piper.fed[0]["sid"].tolist() == [0]


def test_every_piper_voice_says_under_what_terms_it_is_used():
    free = ("CC0", "public domain", "CC-BY", "Apache")
    for voice in piper_catalogue.VOICES:
        assert voice.licence.startswith(free), voice.id
        assert voice.files.files[1].endswith(f"{voice.id}.onnx")


def test_an_unknown_piper_voice_is_the_first_one():
    assert piper_catalogue.find("typo") is piper_catalogue.VOICES[0]


# --- getting the files --------------------------------------------------------


def test_only_what_is_missing_is_downloaded_and_at_the_pinned_revision(tmp_path, monkeypatch):
    asked = []

    def download(repo, name, revision, local_dir):
        asked.append((repo, name, revision))
        (tmp_path / name).write_text("x")

    monkeypatch.setattr("huggingface_hub.hf_hub_download", download)
    files = onnx_model.ModelFiles("a/b", "abc", ("one", "two"), str(tmp_path))
    assert not files.here
    files.fetch()
    assert asked == [("a/b", "one", "abc"), ("a/b", "two", "abc")] and files.here
    files.fetch()
    assert len(asked) == 2
