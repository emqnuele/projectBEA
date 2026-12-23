"""Getting a model from Hugging Face onto this machine and into onnxruntime."""

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Tuple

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


def session(path: str, threads: int) -> Any:
    """An onnx session that gives its threads back between two runs."""
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = max(1, threads)
    options.inter_op_num_threads = 1
    # idle workers otherwise spin, and the cores they burn are the call's
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    options.log_severity_level = 3
    return ort.InferenceSession(path, options, providers=["CPUExecutionProvider"])
