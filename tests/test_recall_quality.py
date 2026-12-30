"""She remembers the right thing: her real recall on a set of pages and questions.

With the real model where it is already on the machine, and never downloading it.
`tools/recall_bench.py` prints the same numbers, for any model.
"""

import pytest

from src.core.memory.embedder import DEFAULT_CACHE_DIR, FastEmbedEmbedder, _Multilingual
from tools.recall_bench import load, measure


class Mute:
    """No model at all: what is left is the words."""

    dim = 4
    word_weight = 0.8

    def embed(self, texts):
        raise RuntimeError("no model")


def test_the_set_is_whole():
    kept = load()
    assert len(kept["pages"]) == len(set(kept["pages"])) == 40
    assert all(0 <= right < 40 for _, right in kept["asked"])


def test_the_words_alone_already_find_most_of_it():
    got = measure(Mute())
    assert got["chosen on, first 3"] >= 0.3 and got["checked on, first 3"] >= 0.4
    assert got["something for nothing"] <= 0.2


@pytest.mark.skipif(_Multilingual.folder(DEFAULT_CACHE_DIR) is None,
                    reason="the embedding model is not on this machine")
def test_with_the_default_model():
    got = measure(FastEmbedEmbedder())
    assert got["chosen on, first 2"] >= 0.78 and got["checked on, first 2"] >= 0.78
    assert got["something for nothing"] <= 0.3
