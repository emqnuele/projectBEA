"""Which model reads her memories, and changing it while she is running.

Two are worth choosing between: the one she comes with, and one that remembers a good
deal better and takes five times the room. Changing used to be a name typed into a
field, a restart, and a start that sat there downloading. Here the new model is fetched
and reads everything she has while she goes on with the old one, and only when it is
done does it take its place. Whatever goes wrong before that leaves her as she was.
"""

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from src.core.memory.embedder import (
    BIG_MODEL,
    DEFAULT_CACHE_DIR,
    DEFAULT_MODEL,
    FastEmbedEmbedder,
    resolve_model,
)
from src.core.memory.vectors import to_blob
from src.utils.huggingface import download_hint, watched
from src.utils.logger import get_logger

logger = get_logger("bea.memory.models")

MB = 1_000_000
READ_AT_ONCE = 16
# what was written meanwhile is read too, before the last of it is done standing still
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
        return self.snapshot()["state"] in ("downloading", "reading")

    def _say(self, **state: Any) -> None:
        with self._lock:
            self._state.update(state)

    def start(self, model: str, memory, cache_dir: Optional[str],
              done: Callable[[Any], None]) -> bool:
        """False when one is already going on. `done` gets the embedder that took over."""
        with self._lock:
            if self._state["state"] in ("downloading", "reading"):
                return False
            self._state = {"state": "downloading", "model": model, "percent": 0, "error": ""}
        self._thread = threading.Thread(target=self._run, args=(model, memory, cache_dir, done),
                                        daemon=True, name="memory-model")
        self._thread.start()
        return True

    def wait(self, timeout: float = 30.0) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self, model: str, memory, cache_dir: Optional[str], done) -> None:
        began = time.monotonic()
        try:
            embedder = self._build(model, cache_dir)
            self._fetch(embedder, model, cache_dir)
            self._say(state="reading", percent=0)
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
            whole = len(vectors) + len(rows)
            for start in range(0, len(rows), READ_AT_ONCE):
                block = rows[start:start + READ_AT_ONCE]
                for row, vector in zip(block, embedder.embed([r["text"] for r in block]),
                                       strict=True):
                    vectors[row["id"]] = to_blob(vector)
                self._say(percent=min(99, int(len(vectors) * 100 / whole)))
        rag.change_to(embedder, vectors)
        memory.embedder = embedder
        memory.facts.change_to(embedder)
        memory.facts.fill()


def described(current: str, cache_dir: Optional[str]) -> List[Dict[str, Any]]:
    """The choices as the page shows them, and whatever else is in the config by hand."""
    current = resolve_model(current)
    out = [{"id": c.id, "size_mb": c.size_mb, "default": c.id == DEFAULT_MODEL,
            "here": on_this_machine(c, cache_dir), "current": c.id == current} for c in CHOICES]
    if choice(current) is None:
        out.append({"id": current, "size_mb": 0, "default": False, "here": True, "current": True})
    return out
