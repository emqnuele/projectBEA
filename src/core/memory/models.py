"""Which model reads her memories, and changing it while she is running.

Two are worth choosing between: the one she comes with, and one that remembers a good
deal better and takes five times the room. Changing used to be a name typed into a
field, a restart, and a start that sat there downloading and reading without a word.
Here the new model is fetched while she goes on with the old one. Then she stands still,
the way she does asleep, for as long as it takes to read everything she has, so that
nothing is written or looked for halfway between the two. Whatever goes wrong leaves her
as she was, and what is going on can be read at any moment.
"""

import threading
import time
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, ContextManager, Dict, List, Optional

from src.core.memory.embedder import (
    BIG_MODEL,
    DEFAULT_CACHE_DIR,
    DEFAULT_MODEL,
    FastEmbedEmbedder,
    resolve_model,
)
from src.core.memory.facts import TABLES
from src.core.memory.vectors import to_blob
from src.utils.huggingface import download_hint, watched
from src.utils.logger import get_logger

logger = get_logger("bea.memory.models")

MB = 1_000_000
READ_AT_ONCE = 16
# what was written meanwhile is read too: a page being saved does not wait for this
CATCH_UPS = 5


@dataclass(frozen=True)
class Choice:
    id: str
    size_mb: int
    # where fastembed keeps it
    folder: str


CHOICES = (
    Choice(DEFAULT_MODEL, 240, "models--Qdrant--paraphrase-multilingual-MiniLM-L12-v2-onnx-Q"),
    Choice(BIG_MODEL, 1240, "models--onnx-community--embeddinggemma-300m-ONNX"),
)


def choice(model: str) -> Optional[Choice]:
    return next((c for c in CHOICES if c.id == model), None)


def on_this_machine(pick: Choice, cache_dir: Optional[str]) -> bool:
    """Whether it was downloaded already, whole: one cut short is smaller than it should be."""
    snapshots = Path(cache_dir or DEFAULT_CACHE_DIR) / pick.folder / "snapshots"
    try:
        found = sum(f.stat().st_size for f in snapshots.rglob("*") if f.is_file())
    except OSError:
        return False
    return found >= pick.size_mb * MB * 0.9


# downloading: it is on its way. loading: it was here already. waiting: she is dreaming, or
# finishing a sentence. reading: she stands still and it goes through all she has
GOING = ("downloading", "loading", "waiting", "reading")


class ModelChange:
    """One change at a time, on a thread of its own, readable from any other."""

    def __init__(self, build: Callable[..., Any] = FastEmbedEmbedder) -> None:
        self._build = build
        self._lock = threading.Lock()
        self._state: Dict[str, Any] = {"state": "idle"}
        self._thread: Optional[threading.Thread] = None

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._state)

    @property
    def running(self) -> bool:
        return self.snapshot()["state"] in GOING

    def _say(self, **state: Any) -> None:
        with self._lock:
            self._state.update(state)

    def start(self, model: str, memory, cache_dir: Optional[str],
              done: Callable[[Any], None],
              still: Callable[[], ContextManager[Any]] = nullcontext) -> bool:
        """False when one is already going on. `done` gets the embedder that took over.

        `still` is what keeps her from thinking while her memories are between two models.
        """
        pick = choice(model)
        arrives = pick is not None and not on_this_machine(pick, cache_dir)
        with self._lock:
            if self._state["state"] in GOING:
                return False
            self._state = {"state": "downloading" if arrives else "loading", "model": model,
                           "percent": 0, "read": 0, "total": 0, "error": ""}
        self._thread = threading.Thread(target=self._run,
                                        args=(model, memory, cache_dir, done, still),
                                        daemon=True, name="memory-model")
        self._thread.start()
        return True

    def wait(self, timeout: float = 30.0) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self, model: str, memory, cache_dir: Optional[str], done, still) -> None:
        began = time.monotonic()
        try:
            embedder = self._build(model, cache_dir)
            self._fetch(embedder, model, cache_dir)
            self._say(state="waiting", percent=0, total=_to_read(memory))
            with still():
                self._say(state="reading")
                self._take_over(embedder, memory)
                done(embedder)
        except Exception as e:  # noqa: BLE001 - a thread that dies silently leaves the bar there for ever
            logger.error(f"Could not change the memory model: {type(e).__name__}: {e}")
            self._say(state="failed", error=download_hint(e) or f"{type(e).__name__}: {e}")
            return
        self._say(state="done", percent=100)
        logger.info(f"Her memory is read by {model} now ({time.monotonic() - began:.0f}s).")

    def _fetch(self, embedder, model: str, cache_dir: Optional[str]) -> None:
        pick = choice(model)
        whole = pick.size_mb * MB if pick else 0

        def arrived(size: int) -> None:
            if whole:
                self._say(percent=min(99, int(size * 100 / whole)))

        # reading one line is what downloads it, and what finds out that it cannot run
        failed = watched(lambda: embedder.embed(["warm-up"]), cache_dir or DEFAULT_CACHE_DIR, arrived)
        if failed is not None:
            raise failed

    def _take_over(self, embedder, memory) -> None:
        rag, vectors = memory.rag, {}
        for _ in range(CATCH_UPS):
            rows = [r for r in rag.db.query("SELECT id, text FROM memories ORDER BY id")
                    if r["id"] not in vectors]
            if not rows:
                break
            for start in range(0, len(rows), READ_AT_ONCE):
                block = rows[start:start + READ_AT_ONCE]
                for row, vector in zip(block, embedder.embed([r["text"] for r in block]),
                                       strict=True):
                    vectors[row["id"]] = to_blob(vector)
                self._has_read(len(vectors))
        rag.change_to(embedder, vectors)
        memory.embedder = embedder
        memory.facts.change_to(embedder)
        memories = len(vectors)
        memory.facts.fill(lambda facts: self._has_read(memories + facts))

    def _has_read(self, read: int) -> None:
        total = max(read, self.snapshot()["total"])
        self._say(read=read, total=total, percent=min(99, int(read * 100 / max(1, total))))


def _to_read(memory) -> int:
    return sum(int(memory.db.scalar(f"SELECT COUNT(*) FROM {table}") or 0)
               for table in ("memories", *TABLES))


def described(current: str, cache_dir: Optional[str]) -> List[Dict[str, Any]]:
    """The choices as the page shows them, and whatever else is in the config by hand."""
    current = resolve_model(current)
    out = [{"id": c.id, "size_mb": c.size_mb, "default": c.id == DEFAULT_MODEL,
            "here": on_this_machine(c, cache_dir), "current": c.id == current} for c in CHOICES]
    if choice(current) is None:
        out.append({"id": current, "size_mb": 0, "default": False, "here": True, "current": True})
    return out
