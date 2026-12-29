"""A piece nobody is waiting for yet leaves half the machine to whatever else is running."""

import asyncio

import numpy as np

from src.core.ahead import Playhead, in_hand
from src.modules.tts import kokoro_tts_wrapper as kokoro
from tests.test_live_line import Script, ScriptedTTS, expression


class Voice:
    def __init__(self, name, asked):
        self.name, self.asked = name, asked

    def create(self, text, voice, speed, lang):
        self.asked.append(self.name)
        return np.zeros(24000, dtype=np.float32), 24000


def speaking(monkeypatch, cores=8, perf="on"):
    monkeypatch.setenv("BEA_PERF", perf)
    monkeypatch.setattr(kokoro, "physical_cores", lambda: cores)
    monkeypatch.setattr(kokoro, "resolve_providers", lambda: ["CPUExecutionProvider"])
    asked, sessions = [], []
    monkeypatch.setattr(kokoro, "_session", lambda path, threads: sessions.append(threads) or object())
    engine = kokoro.KokoroTTSWrapper.__new__(kokoro.KokoroTTSWrapper)
    engine.kokoro, engine.model_path = Voice("all", asked), "model.onnx"
    engine.voice, engine.speed, engine.lang = "af_bella", 1.0, "en-us"
    return engine, asked, sessions


async def loaded(engine):
    for _ in range(200):
        if engine._easy is not None:
            return
        await asyncio.sleep(0.005)
    raise AssertionError("the second session never came")


async def test_the_first_piece_takes_every_core_and_the_next_ones_half(monkeypatch):
    engine, asked, sessions = speaking(monkeypatch)
    await engine.generate_audio("The first one.")
    assert engine._easing is False, "a line of one piece must not pay for a second session"

    in_hand.set(5.0)
    await engine.generate_audio("While the first is heard.")
    await loaded(engine)
    engine._easy.name = "half"
    await engine.generate_audio("And so on.")
    in_hand.set(0.1)
    await engine.generate_audio("But this one is late.")
    assert asked == ["all", "all", "half", "all"]
    assert sessions == [4]


async def test_a_busy_machine_gets_every_core_sooner(monkeypatch):
    engine, _, _ = speaking(monkeypatch)
    engine._easy = Voice("half", [])
    in_hand.set(3.0)
    text = "A sentence of some forty letters or more."
    assert engine._engine_for(text) is engine._easy
    engine._learn(engine._easy, 40, 3.0, 6.0)
    assert engine._engine_for(text) is engine.kokoro


async def test_a_small_machine_is_left_as_it_is(monkeypatch):
    engine, asked, sessions = speaking(monkeypatch, cores=2)
    in_hand.set(9.0)
    await engine.generate_audio("Two cores are all she has.")
    await engine.generate_audio("And she needs both.")
    assert asked == ["all", "all"] and not sessions


async def test_the_switch_turns_it_off(monkeypatch):
    engine, _, sessions = speaking(monkeypatch, perf="off")
    in_hand.set(9.0)
    await engine.generate_audio("As it always was.")
    assert not engine._easing and not sessions


async def test_an_engine_is_told_how_much_of_the_line_is_in_hand(monkeypatch):
    script, told = Script(), []

    async def generate(self, text, prosody=None):
        told.append(in_hand.get())
        return np.zeros(4800, dtype=np.float32), 24000

    monkeypatch.setattr(ScriptedTTS, "generate_audio", generate)
    await expression(script).speak("neutral", "Ma tu guarda questa cosa. Non ci posso credere davvero.")
    # the piece is 0.2 s; adding it to a clock and taking the clock away rounds the last digits
    assert told[0] == 0.0 and 0.0 < told[1] <= 0.2 + 1e-6
    # a new line starts from nothing again
    await expression(script).speak("neutral", "Un'altra frase da capo.")
    assert told[2] == 0.0


def test_a_line_that_ran_dry_counts_from_when_the_next_piece_exists():
    now = [10.0]
    head = Playhead(clock=lambda: now[0])
    head.made([(np.zeros(24000), 24000)])
    now[0] = 10.5
    assert head.left() == 0.5
    now[0] = 20.0
    assert head.left() == 0.0
    head.made([(np.zeros(48000), 24000)])
    assert head.left() == 2.0
