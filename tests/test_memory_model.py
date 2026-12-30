"""Changing the model that reads her memory while she goes on using it."""

import asyncio
import threading
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src.core.brain import AIVtuberBrain
from src.core.config import BrainConfig
from src.core.memory import models
from src.core.memory.embedder import BIG_MODEL, DEFAULT_MODEL
from src.core.memory.store import MemoryStore
from src.core.perf import perf_enabled
from src.core.skills.dream.surface import DreamSkill
from src.web.deps import awake_brain
from src.web.routers.status import _status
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
    if memory.db.vec_enabled and perf_enabled():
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


# --- with somebody at home ------------------------------------------------------------


def test_she_stands_still_only_while_everything_is_read(memory, tmp_path):
    seen = []
    job = models.ModelChange(Wider)

    @contextmanager
    def still():
        seen.append(job.snapshot()["state"])
        assert not isinstance(memory.rag.embedder, Wider)
        yield
        seen.append(memory.rag.embedder.identity)

    assert job.start(BIG_MODEL, memory, str(tmp_path), lambda e: None, still)
    job.wait()
    assert seen == ["waiting", "wider@1"]
    end = job.snapshot()
    # forty pages, the pizza and what she knows of herself
    assert (end["state"], end["read"], end["total"]) == ("done", 42, 42)


def test_a_change_that_breaks_halfway_lets_her_go_and_changes_nothing(memory, tmp_path):
    freed = []

    class Halfway(Wider):
        read = 0

        def embed(self, texts):
            self.read += 1
            if self.read > 2:
                raise RuntimeError("out of memory")
            return super().embed(texts)

    @contextmanager
    def still():
        try:
            yield
        finally:
            freed.append(True)

    before, ready = memory.rag.embedder, memory.rag._vec_ready
    job = models.ModelChange(Halfway)
    job.start(BIG_MODEL, memory, str(tmp_path), lambda e: pytest.fail("took over"), still)
    job.wait()
    assert job.snapshot()["state"] == "failed" and freed == [True]
    assert memory.rag.embedder is before and memory.rag._vec_ready is ready
    assert memory.rag.recall("pizza da Gino", scope="diary")


def test_a_store_that_cannot_be_written_keeps_its_index(memory, monkeypatch):
    ready = memory.rag._vec_ready
    monkeypatch.setattr(memory.rag, "_replace_vectors",
                        lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        memory.rag.change_to(Wider(), {})
    assert memory.rag._vec_ready is ready and memory.rag.model != "wider@1"


def test_a_reading_cut_short_is_not_called_done(memory):
    """It used to be, and two models' vectors stayed side by side for good."""
    memory.rag.ensure_model("words@1")
    old = memory.rag.model
    memory.rag.embedder = type("Offline", (Wider,), {
        "embed": lambda self, texts: (_ for _ in ()).throw(OSError("no network"))})()
    memory.rag.ensure_model("wider@1")
    assert memory.rag.model == old and memory.rag.stale
    # what the words say is still there to go by
    assert "Gino" in memory.rag.recall("pizza da Gino", scope="diary")[0].text


class Mind:
    def __init__(self, loop):
        self._loop, self.sleeping, self.thinking, self.told = loop, False, False, []

    def sleep(self, reason=""):
        self.sleeping = True
        self.told.append("still")

    def wake(self):
        self.sleeping = False
        self.told.append("back")


def brain_with(memory, mind, tmp_path):
    brain = AIVtuberBrain.__new__(AIVtuberBrain)
    brain.memory, brain.consciousness, brain.skill_registry = memory, mind, None
    brain.config = BrainConfig()
    brain.config.skills = {"memory": {"embedding_cache_dir": str(tmp_path)}}
    brain.config.save_to_file = lambda *a, **k: None
    brain._install_matchers = lambda: None
    brain._pickers = []
    brain.model_change = models.ModelChange(Wider)
    return brain


async def settled(check):
    for _ in range(400):
        if check():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it never came to that")


def test_a_dream_is_waited_for_and_nobody_wakes_her_halfway(memory, tmp_path):
    gate = threading.Event()

    class Held(Wider):
        def embed(self, texts):
            if len(list(texts)) > 1:
                gate.wait(10)
            return super().embed(texts)

    async def scenario():
        mind = Mind(asyncio.get_running_loop())
        mind.sleeping = True
        brain = brain_with(memory, mind, tmp_path)
        brain.model_change = models.ModelChange(Held)
        assert brain.change_memory_model(BIG_MODEL)
        await settled(lambda: brain.model_change.snapshot()["state"] == "waiting")
        assert not brain.moving_memory
        mind.sleeping = False
        await settled(lambda: brain.model_change.snapshot()["state"] == "reading")
        assert brain.moving_memory and mind.sleeping
        brain.wake_up()
        assert mind.sleeping
        with pytest.raises(HTTPException) as refused:
            awake_brain(brain)
        assert refused.value.status_code == 409
        assert _status(brain_for_status(brain))["is_moving_memory"]
        gate.set()
        await settled(lambda: not brain.model_change.running and not mind.sleeping)
        assert mind.told == ["still", "back"] and not brain.moving_memory
        assert awake_brain(brain) is brain

    asyncio.run(scenario())


def brain_for_status(brain):
    return SimpleNamespace(
        is_speaking=False, is_sleeping=True, moving_memory=brain.moving_memory,
        model_change=brain.model_change, skill_registry=None, expression=None, config=brain.config,
        history_manager=SimpleNamespace(session_id="s"))


def test_what_was_owed_at_the_start_is_read_once_she_is_up(memory, tmp_path):
    async def scenario():
        mind = Mind(asyncio.get_running_loop())
        brain = brain_with(memory, mind, tmp_path)
        brain._read_it_again()
        assert not brain.model_change.running
        memory.rag.stale = True
        memory.rag.embedder.model_name = "wider"
        brain._read_it_again()
        await settled(lambda: brain.model_change.snapshot()["state"] == "done" and not mind.sleeping)
        assert not memory.rag.stale and memory.rag.model == "wider@1"

    asyncio.run(scenario())


def test_she_does_not_dream_between_two_models():
    dream = DreamSkill.__new__(DreamSkill)
    dream._dreaming, dream.sessions = False, None
    dream.context = SimpleNamespace(moving_memory=True)
    assert not asyncio.run(dream.run_dream())["ok"]
