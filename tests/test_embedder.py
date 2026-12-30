"""The embedding model run from here, and the library it falls back to."""

import json
import sys
import types

import numpy as np
import pytest

from src.core.memory import embedder as embedder_module
from src.core.memory.embedder import DEFAULT_MODEL, FastEmbedEmbedder
from src.utils import onnx_model
from tests.test_pieces import description


class Graph:
    """Every number becomes a vector that says which one it was, padding a very loud one."""

    shapes: list = []

    def run(self, _, feed):
        ids = feed["input_ids"]
        Graph.shapes.append(ids.shape)
        loud = np.where(feed["attention_mask"] == 1, ids, 1e6)
        return [np.stack([loud, loud * 2.0], axis=-1).astype(np.float32)]


class Library:
    def __init__(self, **asked):
        self.asked = asked

    def embed(self, texts):
        return [np.array([1.0, 2.0], dtype=np.float32) for _ in texts]


@pytest.fixture
def model(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BEA_PERF", "on")
    monkeypatch.setattr(embedder_module, "_on_a_gpu", lambda: False)
    monkeypatch.setattr(onnx_model, "session", lambda *_, **__: Graph())
    monkeypatch.setitem(sys.modules, "fastembed", types.SimpleNamespace(TextEmbedding=Library))
    home = tmp_path / "cache" / embedder_module._DEFAULT_FOLDER
    (home / "refs").mkdir(parents=True)
    (home / "refs" / "main").write_text("abc")
    files = home / "snapshots" / "abc"
    files.mkdir(parents=True)
    (files / "model_optimized.onnx").write_text("graph")
    (files / "tokenizer.json").write_text(json.dumps(description()), encoding="utf-8")
    Graph.shapes = []
    return FastEmbedEmbedder(DEFAULT_MODEL, str(tmp_path / "cache"))


def test_texts_come_back_in_the_order_they_were_given_whatever_their_length(model):
    texts = ["ciao", "ciao come va " * 3, "", "draghi", "come va"]
    assert model.embed(texts) == [model.embed([text])[0] for text in texts]


def test_padding_does_not_count(model):
    alone = model.embed(["ciao"])[0]
    assert model.embed(["ciao", "come va draghi ciao"])[0] == alone
    assert max(alone) < 1000


def test_many_texts_are_read_a_few_at_a_time(model, monkeypatch):
    monkeypatch.setattr(embedder_module, "_TOGETHER", 40)
    model.embed(["ciao come va"] * 30 + ["ciao " * 10])
    assert len(Graph.shapes) > 1
    assert all(rows == 1 or rows * wide <= 40 for rows, wide in Graph.shapes)


def test_nothing_to_read_is_nothing(model):
    assert model.embed([]) == []


def test_the_width_is_known_before_the_model_is_there(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "fastembed", None)
    assert FastEmbedEmbedder(DEFAULT_MODEL, str(tmp_path)).dim == 384


@pytest.mark.parametrize("why", ["perf off", "a gpu", "another model", "an unknown tokenizer"])
def test_the_library_runs_it_when_this_cannot(model, monkeypatch, tmp_path, why):
    if why == "perf off":
        monkeypatch.setenv("BEA_PERF", "off")
    elif why == "a gpu":
        monkeypatch.setattr(embedder_module, "_on_a_gpu", lambda: True)
    elif why == "another model":
        model.model_name = "somebody/else"
    else:
        for file in (tmp_path / "cache").rglob("tokenizer.json"):
            file.write_text("{}")
    monkeypatch.setattr(FastEmbedEmbedder, "_prepared", lambda *_: {})
    assert model.embed(["ciao"]) == [[1.0, 2.0]]
    assert isinstance(model._model, Library) and not Graph.shapes


def test_a_model_that_wants_to_be_told_is_told(monkeypatch):
    seen = []
    big = FastEmbedEmbedder(embedder_module.BIG_MODEL)
    big._model = types.SimpleNamespace(embed=lambda texts: seen.extend(texts) or [[1.0]] * len(texts))
    big.embed(["una gita"])
    big.embed_query("dove siamo andati")
    assert seen == ["title: none | text: una gita", "task: search result | query: dove siamo andati"]


def test_the_default_reads_both_the_same_way():
    seen = []
    plain = FastEmbedEmbedder(DEFAULT_MODEL)
    plain._model = types.SimpleNamespace(embed=lambda texts: seen.extend(texts) or [[1.0]] * len(texts))
    plain.embed(["ciao"])
    plain.embed_query("ciao")
    assert seen == ["ciao", "ciao"]
