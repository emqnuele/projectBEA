"""What makes the voice hers: pace, pitch, treatment, names, and who stands in."""

import asyncio
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from src.core.expression.prosody import Prosody
from src.interfaces.base_interfaces import TTSInterface
from src.modules.tts import effects, styled
from src.modules.tts.pronounce import Pronunciations
from src.modules.tts.styled import StyledVoice

RATE = 24000


def tone(seconds: float, hertz: float = 200.0, rate: int = RATE) -> np.ndarray:
    at = np.arange(int(seconds * rate)) / rate
    return (0.3 * np.sin(2 * np.pi * hertz * at)).astype(np.float32)


def pitch_of(audio: np.ndarray, rate: int = RATE) -> float:
    return float(np.abs(np.fft.rfft(audio)).argmax() * rate / audio.size)


class Engine(TTSInterface):
    """Says a 200 Hz tone, longer when it is asked to speak slower."""

    rates = (0.5, 2.0)

    def __init__(self, name="engine", fails=False, silent=False, parts=4):
        self.name, self.fails, self.silent, self.parts = name, fails, silent, parts
        self.said, self.closed, self.reloaded = [], False, 0

    def reload_config(self, config):
        self.reloaded += 1

    def close(self):
        self.closed = True

    async def generate_audio(self, text, prosody=None):
        self.said.append((text, prosody))
        if self.fails:
            raise RuntimeError("down")
        if self.silent:
            return np.zeros(0, dtype=np.float32), RATE
        return tone(1.0 / (prosody.rate if prosody else 1.0)), RATE

    async def generate_stream(self, text, prosody=None):
        audio, rate = await self.generate_audio(text, prosody)
        for part in np.array_split(audio, self.parts):
            yield part, rate


def config(**voice):
    return SimpleNamespace(tts_provider="edge", language="en", tts_voice="en-US-AvaNeural",
                           kokoro_voice="af_heart", kokoro_lang="en-us", piper_voice="",
                           voice=voice)


def dressed(engine, build=None, **voice):
    return StyledVoice(config(**voice), "edge", engine, build or (lambda c, name: Engine(name)))


def say(voice, text="hello there", prosody=None):
    return asyncio.run(voice.generate_audio(text, prosody))[0]


def stream(voice, text="hello there", prosody=None):
    async def gather():
        return [part async for part, _ in voice.generate_stream(text, prosody)]
    return asyncio.run(gather())


def until(true, seconds=5.0):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it never happened"
        time.sleep(0.005)


# --- nothing configured, nothing touched --------------------------------------


def test_an_unconfigured_voice_is_the_engines_own_sample_for_sample():
    engine = Engine()
    voice = dressed(engine)
    mood = Prosody(rate=1.1, pitch_hz=8.0, volume=0.9)
    assert np.array_equal(say(voice, prosody=mood), tone(1.0 / 1.1))
    assert np.array_equal(np.concatenate(stream(voice)), tone(1.0))
    # the very object the mood made, not a copy of it
    assert engine.said[0][1] is mood and engine.said[1][1] is None


@pytest.mark.parametrize("sizes", [[24000], [3000] * 8, [100, 900, 4000, 19000]])
def test_the_same_audio_however_it_arrives(sizes):
    """Growing parts are what edge sends, and they used to cost her the echo."""
    mix = effects.Mix(bass=4.0, room=0.5, echo=0.5, robot=0.4, chorus=0.3, evenness=0.5)
    whole = effects.Treatment(mix, RATE, speedup=1.2).push(tone(1.0), last=True)
    piece = effects.Treatment(mix, RATE, speedup=1.2)
    parts = [piece.push(part) for part in np.split(tone(1.0), np.cumsum(sizes)[:-1])]
    parts.append(piece.push(np.zeros(0, dtype=np.float32), last=True))
    parts = np.concatenate(parts)
    assert whole.size == parts.size
    assert np.abs(whole - parts).max() < 1e-4


# --- pitch and pace -----------------------------------------------------------


@pytest.mark.parametrize("semitones", [-5.0, -1.0, 2.0, 7.0])
def test_a_new_pitch_leaves_the_pace_where_it_was(semitones):
    audio = say(dressed(Engine(), pitch=semitones))
    assert audio.size == pytest.approx(RATE, rel=0.01)
    assert pitch_of(audio) == pytest.approx(200 * 2 ** (semitones / 12), rel=0.02)


def test_speed_changes_the_pace_and_not_the_pitch():
    audio = say(dressed(Engine(), speed=1.25))
    assert audio.size == pytest.approx(RATE / 1.25, rel=0.01)
    assert pitch_of(audio) == pytest.approx(200, rel=0.01)


def test_a_pitch_past_what_the_engine_can_slow_down_by_is_still_reached():
    engine = Engine()
    engine.rates = (0.9, 1.1)
    audio = say(dressed(engine, pitch=6.0))
    assert audio.size == pytest.approx(RATE, rel=0.02)
    assert pitch_of(audio) == pytest.approx(200 * 2 ** 0.5, rel=0.03)
    assert engine.said[0][1].rate >= 0.9 - 1e-6


def test_an_engine_with_no_pace_of_its_own_is_only_shifted():
    engine = Engine()
    engine.rates = None
    audio = say(dressed(engine, pitch=4.0))
    assert engine.said[0][1] is None
    assert audio.size == RATE
    assert pitch_of(audio) == pytest.approx(200 * 2 ** (4 / 12), rel=0.03)


def test_the_mood_moves_the_pitch_only_where_the_engine_cannot_and_when_asked():
    up = Prosody(pitch_hz=20.0)
    assert pitch_of(say(dressed(Engine()), prosody=up)) == pytest.approx(200, rel=0.01)
    assert pitch_of(say(dressed(Engine(), mood_pitch=True), prosody=up)) == pytest.approx(220, rel=0.02)
    able = Engine()
    able.has_pitch = True
    assert pitch_of(say(dressed(able, mood_pitch=True), prosody=up)) == pytest.approx(200, rel=0.01)


# --- the treatment ------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(effects.PRESETS))
def test_every_preset_leaves_her_audible_and_never_over_the_top(name):
    audio = say(dressed(Engine(), **effects.PRESETS[name]))
    assert audio.dtype == np.float32
    assert np.isfinite(audio).all()
    assert 0.02 < np.abs(audio).max() <= 1.0


def test_a_room_rings_after_the_last_word_and_then_stops():
    dry, wet = say(dressed(Engine())), say(dressed(Engine(), room=0.8))
    assert wet.size > dry.size
    assert abs(wet[-1]) < 1e-3


def test_an_unreadable_or_absurd_knob_never_costs_her_the_voice():
    mix = effects.mix_from({"pitch": "banana", "bass": 900, "room": float("nan"),
                            "speed": None, "unknown": 3})
    assert mix == effects.Mix(bass=12.0)


# --- how she says a name ------------------------------------------------------


def test_a_word_is_said_the_way_it_was_written_down():
    words = Pronunciations(["GG=gi gi", "c++=ci plus plus", "BEA=Bea", "broken", "=x"])
    assert words.apply("gg, bea! I like C++ and beans, GGWP") == \
        "gi gi, Bea! I like ci plus plus and beans, GGWP"


def test_the_longer_name_wins_over_the_one_inside_it():
    assert Pronunciations(["mc=em si", "mc donald=mac donald"]).apply("Mc Donald, mc") == \
        "mac donald, em si"


def test_the_engine_is_told_how_to_say_it():
    engine = Engine()
    say(dressed(engine, pronunciations=["GG=gi gi"]), "GG all")
    assert engine.said[0][0] == "gi gi all"


# --- somebody else speaks when she cannot -------------------------------------


def _with_backup(engine, standin, clock=time.monotonic):
    voice = StyledVoice(config(backup="piper"), "edge", engine, lambda c, name: standin, clock=clock)
    until(lambda: voice.backup is not None)
    return voice


@pytest.mark.parametrize("broken", [{"fails": True}, {"silent": True}])
def test_a_voice_that_fails_hands_the_line_to_the_backup(broken):
    now = [0.0]
    engine, standin = Engine(**broken), Engine("piper")
    voice = _with_backup(engine, standin, clock=lambda: now[0])
    assert say(voice).size and len(engine.said) == 1
    assert np.concatenate(stream(voice)).size
    # it is not asked again at every sentence while it is down
    assert len(engine.said) == 1 and len(standin.said) == 2
    assert voice.status()["on_backup"]
    now[0] += styled.BENCH_S + 1
    engine.fails = engine.silent = False
    say(voice)
    assert len(engine.said) == 2 and len(standin.said) == 2


def test_silence_for_nothing_to_say_is_not_a_failure():
    standin = Engine("piper")
    voice = _with_backup(Engine(silent=True), standin)
    assert say(voice, "...").size == 0
    assert standin.said == []


def test_without_a_backup_a_failure_is_the_callers_to_know():
    with pytest.raises(RuntimeError):
        say(dressed(Engine(fails=True)))


def test_a_line_that_broke_halfway_is_not_said_twice():
    class Half(Engine):
        async def generate_stream(self, text, prosody=None):
            yield tone(0.1), RATE
            raise RuntimeError("cut")

    standin = Engine("piper")
    voice = _with_backup(Half(), standin)
    with pytest.raises(RuntimeError):
        stream(voice)
    assert standin.said == []


# --- changing engine while she is live ----------------------------------------


def test_the_old_engine_keeps_talking_until_the_new_one_is_loaded():
    ready = threading.Event()
    before, after = Engine("edge"), Engine("piper")

    def build(_config, name):
        assert name == "piper"
        ready.wait(5)
        return after

    voice = dressed(before, build)
    changed = config()
    changed.tts_provider = "piper"
    voice.reload_config(changed)
    assert voice.status()["loading"] == "piper"
    say(voice)
    assert before.said and not before.closed
    # the settings of the new engine mean nothing to the old one
    assert before.reloaded == 0
    ready.set()
    until(lambda: voice.name == "piper")
    say(voice)
    until(lambda: before.closed)
    assert after.said and voice.status() == {
        "engine": "piper", "loading": "", "error": "", "backup": "", "on_backup": False,
        "languages": {}}


def test_an_engine_that_cannot_be_loaded_leaves_her_the_one_she_had():
    def build(_config, _name):
        raise RuntimeError("no internet")

    voice = dressed(Engine(), build)
    changed = config()
    changed.tts_provider = "piper"
    voice.reload_config(changed)
    until(lambda: voice.status()["error"])
    assert voice.name == "edge" and "no internet" in voice.status()["error"]
    assert say(voice).size


def test_going_back_before_it_loaded_keeps_the_first_engine():
    ready, late = threading.Event(), Engine("piper")

    def build(_config, _name):
        ready.wait(5)
        return late

    voice = dressed(Engine(), build)
    there, back = config(), config()
    there.tts_provider = "piper"
    voice.reload_config(there)
    voice.reload_config(back)
    ready.set()
    until(lambda: late.closed)
    assert voice.name == "edge"


def test_a_line_cut_short_reaches_the_engines_own_clean_up_at_once():
    cleaned = []

    class Tidy(Engine):
        async def generate_stream(self, text, prosody=None):
            try:
                for _ in range(10):
                    yield tone(0.1), RATE
            finally:
                cleaned.append(True)

    async def cut():
        made = dressed(Tidy(), bass=3.0).generate_stream("hello")
        await made.__anext__()
        await made.aclose()
        return list(cleaned)

    assert asyncio.run(cut()) == [True]


# --- another voice for another language ----------------------------------------


ITALIAN = "ciao, come stai oggi? io sto bene"
ENGLISH = "hello, how are you doing today?"


def bilingual(**built):
    """Hers is italian; `en` is somebody else's to say."""
    made = {}

    def build(config, name):
        made[name] = built.get(name) or Engine(name)
        made[name].config = config
        return made[name]

    hers = Engine("hers")
    voice = StyledVoice(config(languages=["en=kokoro/af_heart"]), "edge", hers, build)
    until(lambda: voice.speakers)
    return voice, hers, made


def test_each_language_is_said_by_its_own_voice():
    voice, hers, made = bilingual()
    say(voice, ITALIAN)
    say(voice, ENGLISH)
    assert [text for text, _ in hers.said] == [ITALIAN]
    assert [text for text, _ in made["kokoro"].said] == [ENGLISH]
    assert made["kokoro"].config.kokoro_voice == "af_heart"
    assert voice.status()["languages"] == {"en": "kokoro"}


def test_a_word_that_could_be_any_language_stays_with_who_was_speaking():
    voice, hers, made = bilingual()
    say(voice, ENGLISH)
    say(voice, "Ahah!")
    assert not hers.said and len(made["kokoro"].said) == 2


def test_a_language_voice_that_fails_leaves_the_line_to_hers():
    voice, hers, _ = bilingual(kokoro=Engine(fails=True))
    assert say(voice, ENGLISH).size and hers.said


def test_a_language_taken_off_the_list_goes_back_to_her_voice():
    voice, hers, made = bilingual()
    voice.reload_config(config())
    assert made["kokoro"].closed and not voice.speakers
    say(voice, ENGLISH)
    assert hers.said


def test_an_entry_nobody_can_read_changes_nothing():
    from src.modules.tts.providers import cast_of
    assert cast_of(["en=kokoro/af_heart", "xx=kokoro/a", "it=nobody/b", "junk", 3]) == {
        "en": ("kokoro", "af_heart")}
    assert cast_of(None) == {}


def test_a_voice_that_cannot_say_its_language_is_called_out():
    from src.modules.tts.providers import warnings
    said = " ".join(warnings(config(languages=["ko=kokoro/af_heart", "it=kokoro/af_heart"])))
    assert "no 한국어 voice" in said and "chosen for Italiano speaks English" in said


def test_one_voice_for_two_languages_is_loaded_once():
    built = []

    def build(config, name):
        built.append(config)
        return Engine(name)

    voice = StyledVoice(config(languages=["en=supertonic/F1", "fr=supertonic/F1"]), "edge", Engine(), build)
    until(lambda: voice.speakers)
    assert len(built) == 1 and built[0].language == "auto"
    assert set(voice.status()["languages"]) == {"en", "fr"}
