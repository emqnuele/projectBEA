"""Getting a model from Hugging Face onto this machine and into onnxruntime."""

import os
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

from src.core.perf import perf_enabled
from src.utils import ready_model
from src.utils.huggingface import download_hint, quiet
from src.utils.logger import get_logger

logger = get_logger("bea.models")

MODELS_DIR = "data/models"


@dataclass(frozen=True)
class ModelFiles:
    """Named files of one repository, at one revision, kept in one folder."""

    repo: str
    # pinned: a file replaced upstream must not change how she sounds or hears, or its licence
    revision: str
    files: Tuple[str, ...]
    folder: str
    megabytes: int = 0

    def path(self, name: str) -> str:
        return str(Path(self.folder) / name)

    @property
    def here(self) -> bool:
        return all(os.path.isfile(self.path(name)) for name in self.files)

    def fetch(self) -> None:
        """Downloads what is missing. Raises, with a hint in the log, when it cannot."""
        if self.here:
            return
        from huggingface_hub import hf_hub_download

        logger.info(f"downloading {self.repo} (~{self.megabytes} MB)...")
        started = time.monotonic()
        try:
            with quiet():
                for name in self.files:
                    # moved into place once complete, so a killed download is never read
                    hf_hub_download(self.repo, name, revision=self.revision,
                                    local_dir=self.folder)
        except Exception as e:
            hint = download_hint(e)
            logger.error(f"could not download {self.repo}: {e}{f' {hint}' if hint else ''}")
            raise
        logger.info(f"{self.repo} downloaded in {time.monotonic() - started:.0f}s")


@lru_cache(maxsize=None)
def _tidy(plain: Any) -> Any:
    """The kind of session that hands the memory of a run back when the run is over."""
    import onnxruntime as ort

    tidy = ort.RunOptions()
    tidy.log_severity_level = 3
    tidy.add_run_config_entry("memory.enable_memory_arena_shrinkage", "cpu:0")

    class Tidy(plain):
        def run(self, output_names: Any, input_feed: Any, run_options: Any = None) -> Any:
            return super().run(output_names, input_feed, run_options or tidy)

    return Tidy


def session(path: str, threads: int, prepared: bool = True, brief: bool = False,
            rewrite: Optional[Callable[[bytes], bytes]] = None, without: Sequence[str] = ()) -> Any:
    """An onnx session that gives its threads and its memory back between two runs.

    Read from the copy prepared for this machine when there can be one: see
    `ready_model`. `prepared=False` is for a model that takes more memory that way.
    `brief` is for one whose runs last milliseconds, where waking a worker is most of it.
    `rewrite` is a quicker way to say the same model; one it cannot be done to runs as it is.
    `without` are the optimizations of the runtime that make this one slower.
    """
    import onnxruntime as ort

    big = perf_enabled() and os.path.getsize(path) >= ready_model.WORTH_IT
    open_session = _tidy(ort.InferenceSession) if big else ort.InferenceSession

    def options() -> Any:
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, threads)
        options.inter_op_num_threads = 1
        # idle workers otherwise spin, and the cores they burn are the call's
        options.add_session_config_entry("session.intra_op.allow_spinning", "1" if brief else "0")
        options.add_session_config_entry("session.force_spinning_stop", "1")
        # the memory plan of every new length of sentence is kept, and none comes twice
        options.enable_mem_pattern = False
        options.log_severity_level = 3
        return options

    providers = ["CPUExecutionProvider"]
    left_out: Dict[str, Any] = {"disabled_optimizers": list(without)} if without else {}
    copy = ready_model.ready(path, options, rewrite=rewrite, without=without) if prepared and perf_enabled() else None
    if copy:
        as_it_is = options()
        # it has been through all of it already
        as_it_is.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
        try:
            return open_session(copy, as_it_is, providers=providers)
        except Exception as e:
            logger.warning(f"the prepared copy of {path} would not load, making do without: {e}")
            ready_model.forget(copy)
    if rewrite is not None and perf_enabled():
        try:
            return open_session(rewrite(Path(path).read_bytes()), options(), providers=providers, **left_out)
        except Exception as e:
            logger.warning(f"{path} runs as it came, it could not be rewritten: {e}")
    return open_session(path, options(), providers=providers)
