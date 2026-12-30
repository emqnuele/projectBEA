"""Which words of a line say what it is about, and when two of them are the same."""

import pytest

from src.core.memory.words import asked, fold, indexed, telling


@pytest.mark.parametrize("line", [
    "ciao", "ahahah", "AHAHAHAH", "lol", "buonanotte!!", "ok grazie", "hahaha", "kkkk", "jajaja",
    "😂😂", "...", "", "e tu?", "こんにちは", "谢谢", "ㅋㅋㅋ",
])
def test_nothing_to_remember_anything_by(line):
    assert telling(line) == []


@pytest.mark.parametrize("line, words", [
    ("ciao, com'era Edimburgo?", ["era", "edimburgo"]),
    ("PERCHÉ non andiamo al mare", ["andiamo", "mare"]),
    ("東京タワー", ["東京", "京タ", "タワ", "ワー"]),
    ("nel 7 ci vediamo", ["7", "vediamo"]),
])
def test_what_is_left_is_what_it_is_about(line, words):
    assert telling(line) == words


def test_accents_and_case_are_not_differences():
    assert fold("PERCHÉ Città") == "perche citta"
    assert fold("がぎぐ") == "がぎぐ"


def test_an_ending_may_change():
    assert asked("torte") == ['"tort"*'] == asked("torta")
    assert indexed("La Torta!", "Marco") == "la torta marco"
