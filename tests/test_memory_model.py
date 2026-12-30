"""Changing the model that reads her memory while she goes on using it."""

import threading

import pytest

from src.core.memory import models
from src.core.memory.embedder import BIG_MODEL, DEFAULT_MODEL
from src.core.memory.store import MemoryStore
from tests.test_rag import WordEmbedder


class Wider(WordEmbedder):
    """Another model: other numbers, and more of them."""

    def __init__(self, *_, **__):
        super().__init__()
        self.identity = "wider@1"

    @property
    def dim(self):
        return super().dim + 8

    def embed(self, texts):
        return [[0.0] * 8 + list(v) for v in super().embed(texts)]


@pytest.fixture
def memory():
    m = MemoryStore(":memory:", embedder=WordEmbedder())
    for i in range(40):
        m.rag.remember(scope="diary", text=f"pagina numero {i} con marco")
    m.rag.remember(scope="diary", text="la pizza da Gino")
    m.selflore.append_fact("ama la pizza")
    m.facts.fill()
    yield m
    m.close()


def change(memory, build, tmp_path, done=lambda e: None):
    job = models.ModelChange(build)
    assert job.start(BIG_MODEL, memory, str(tmp_path), done)
    job.wait()
    return job.snapshot()


def test_it_takes_over_with_everything_read(memory, tmp_path):
    before = memory.rag.embedder
    memory.rag.recall("pizza", scope="diary")
    took = []
    state = change(memory, Wider, tmp_path, took.append)
    assert state["state"] == "done" and state["percent"] == 100
    assert memory.rag.embedder is took[0] is memory.embedder is memory.facts.embedder is not before
    assert memory.rag.model == "wider@1"
    width = took[0].dim * 4
    for table in ("memories", "self_facts"):
        assert not memory.db.scalar(
            f"SELECT COUNT(*) FROM {table} WHERE embedding IS NULL OR length(embedding) != ?", (width,))
    assert "Gino" in memory.rag.recall("pizza da Gino", scope="diary")[0].text
    if memory.db.vec_enabled:
        assert memory.db.scalar("SELECT COUNT(*) FROM vec_memories") == 41
    assert memory.rag.remember(scope="diary", text="una pagina dopo il cambio")


def test_what_is_written_meanwhile_is_not_lost(memory, tmp_path):
    class Slow(Wider):
        wrote = False

        def embed(self, texts):
            if not self.wrote and len(list(texts)) > 1:
                type(self).wrote = True
                memory.rag.remember(scope="diary", text="scritta nel mentre, sul mare")
            return super().embed(texts)

    assert change(memory, Slow, tmp_path)["state"] == "done"
    assert "nel mentre" in memory.rag.recall("mare", scope="diary")[0].text


def test_a_download_that_fails_leaves_her_as_she_was(memory, tmp_path):
    class Broken(Wider):
        def embed(self, texts):
            raise OSError("no network")

    before = memory.rag.embedder
    state = change(memory, Broken, tmp_path, lambda e: pytest.fail("took over"))
    assert state["state"] == "failed" and state["error"]
    assert memory.rag.embedder is before and memory.rag.recall("pizza Gino", scope="diary")


def test_one_at_a_time(memory, tmp_path):
    gate = threading.Event()

    class Waiting(Wider):
        def embed(self, texts):
            gate.wait(10)
            return super().embed(texts)

    job = models.ModelChange(Waiting)
    assert job.start(BIG_MODEL, memory, str(tmp_path), lambda e: None)
    assert job.running and not job.start(BIG_MODEL, memory, str(tmp_path), lambda e: None)
    gate.set()
    job.wait()
    assert not job.running


def test_what_the_page_is_told(tmp_path):
    first, big = models.described("", str(tmp_path))
    assert first["id"] == DEFAULT_MODEL and first["current"] and first["default"] and not first["here"]
    assert big["id"] == BIG_MODEL and not big["current"] and big["size_mb"] == 1240
    mine = models.described("some/other-model", str(tmp_path))
    assert mine[-1]["id"] == "some/other-model" and mine[-1]["current"] and len(mine) == 3
    snapshot = tmp_path / models.CHOICES[0].folder / "snapshots" / "x"
    snapshot.mkdir(parents=True)
    with open(snapshot / "model.onnx", "wb") as f:
        f.truncate(100 * models.MB)
    assert not models.on_this_machine(models.CHOICES[0], str(tmp_path))
    with open(snapshot / "model.onnx", "wb") as f:
        f.truncate(240 * models.MB)
    assert models.on_this_machine(models.CHOICES[0], str(tmp_path))
