"""The silence every engine starts a line with, which is only more waiting in a call."""

import numpy as np

from src.core.expression.pcm import RUN_UP_S, Opening
from src.modules.STT.local_stt import LocalSTT

RATE = 24000


def voice(seconds, level=0.2):
    return (np.sin(np.arange(int(seconds * RATE)) / 7) * level).astype(np.float32)


def hiss(seconds):
    return np.full(int(seconds * RATE), 0.003, dtype=np.float32)


def seconds(audio):
    return len(audio) / RATE


def test_a_line_starts_a_moment_before_its_first_sound():
    heard = Opening().take(np.concatenate([hiss(0.35), voice(0.5)]), RATE)
    assert abs(seconds(heard) - (0.5 + RUN_UP_S)) < 0.011


def test_a_line_that_starts_at_once_loses_nothing():
    said = voice(0.5)
    assert len(Opening().take(said, RATE)) == len(said)


def test_silence_that_comes_in_parts_is_held_back_until_the_voice():
    opening = Opening()
    assert opening.take(hiss(0.1), RATE).size == 0
    assert opening.take(hiss(0.1), RATE).size == 0
    assert abs(seconds(opening.take(voice(0.2), RATE)) - (0.2 + RUN_UP_S)) < 0.011
    # from here on it is a voice, and its pauses are its own
    assert len(opening.take(hiss(0.3), RATE)) == len(hiss(0.3))


def test_a_piece_with_no_voice_in_it_is_handed_over_as_it_came():
    assert len(Opening().all_of(hiss(0.4), RATE)) == len(hiss(0.4))
    opening = Opening()
    opening.take(hiss(0.1), RATE)
    opening.take(hiss(0.2), RATE)
    assert abs(seconds(opening.rest()) - 0.3) < 0.001


def test_silence_is_not_held_back_for_ever():
    opening = Opening()
    given = sum(len(opening.take(hiss(0.4), RATE)) for _ in range(4))
    assert given >= 1.5 * RATE


def test_whole_numbers_are_a_voice_too():
    said = (np.concatenate([np.zeros(int(0.3 * RATE)), voice(0.3)]) * 32767).astype(np.int16)
    heard = Opening().take(said, RATE)
    assert heard.dtype == np.int16 and seconds(heard) < 0.35


def test_local_ears_are_warmed_once():
    class Model:
        heard = 0

        def hear(self, audio, language=None):
            self.heard += 1
            return "", ""

    model = Model()
    ears = LocalSTT(None, "parakeet", model=model)
    ears.warm()
    ears.warm()
    assert model.heard == 1
