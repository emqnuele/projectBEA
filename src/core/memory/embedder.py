"""Local, in-process embeddings (ONNX on CPU).

Lazy: the model (~220MB) is fetched on the first `embed`, so startup does not
wait for it — `bea --setup` offers to get it out of the way beforehand. Two
methods only, so a test can inject a deterministic fake.

The default is multilingual: with an English-only model, non-English sentences
collapse into the same region and retrieval becomes close to random. That one is run
from here, on a tokenizer read off the disk (`pieces.py`); any other model somebody
configures goes through fastembed, which knows how to run them all and costs more.
"""

from __future__ import annotations

import threading
import warnings
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, List, Optional, Sequence

from src.core.perf import onnx_providers, perf_enabled, physical_cores
from src.utils import ready_model
from src.utils.huggingface import download_hint
from src.utils.late import late
from src.utils.logger import get_logger

if TYPE_CHECKING:
    import numpy as np
else:
    np = late("numpy")

logger = get_logger("bea.memory.embedder")

DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DEFAULT_CACHE_DIR = "data/embeddings_cache"

# the one worth its size to somebody who has the room: see `docs/skills/memory.md`
BIG_MODEL = "google/embeddinggemma-300m"


@dataclass(frozen=True)
class Traits:
    """What a model has to be told, and how far recall should trust it on its own."""

    # what goes in front of a text: some models are trained to be told which of the two it is
    query: str = ""
    document: str = ""
    # how much the same words count next to the same meaning. The better a model
    # reads, the less there is to add: measured in `tools/recall_bench.py`
    words: float = 0.5


_TRAITS = {
    BIG_MODEL: Traits(query="task: search result | query: ", document="title: none | text: ",
                      words=0.3),
    DEFAULT_MODEL: Traits(words=0.8),
}

# where fastembed keeps the default model, and how wide its vectors are
_DEFAULT_FOLDER = "models--Qdrant--paraphrase-multilingual-MiniLM-L12-v2-onnx-Q"
_DEFAULT_FILES = ("model_optimized.onnx", "tokenizer.json")
_DEFAULT_DIM = 384

# numbers read at once, padding included: past this a batch only costs memory
_TOGETHER = 4096

# old config values meaning "the default": fastembed rejects them
_LEGACY_NAMES = frozenset({"local", "default", "", "none"})


def _fastembed_series() -> str:
    """`major.minor` of the installed fastembed, or "?" when it cannot be read.

    Patch releases are left out on purpose: the pooling of a model is the kind
    of thing that moves in a minor, and re-embedding a whole store on a bugfix
    would be a long startup for nothing.
    """
    try:
        return ".".join(metadata.version("fastembed").split(".")[:2])
    except Exception as e:
        logger.warning(f"Could not read the fastembed version ({e}).")
        return "?"


def resolve_model(name: Optional[str]) -> str:
    """The model to actually load, migrating the pre-sqlite config values."""
    candidate = (name or "").strip()
    if candidate.lower() in _LEGACY_NAMES:
        if candidate:
            logger.info(f"Embedding model '{candidate}' is from the old config; "
                        f"using {DEFAULT_MODEL}.")
        return DEFAULT_MODEL
    return candidate


def _threads() -> Optional[int]:
    """What the onnx pool is sized with. None means the library's default."""
    return physical_cores() if perf_enabled() else None


def _on_a_gpu() -> bool:
    return "CUDAExecutionProvider" in onnx_providers()


def _options() -> Any:
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.log_severity_level = 3
    return options


class _Multilingual:
    """The default model, run directly. Same vectors as fastembed's, a twentieth of the memory."""

    def __init__(self, folder: Path) -> None:
        from src.core.memory.pieces import Pieces
        from src.utils.onnx_model import session

        graph, tokenizer = (str(folder / name) for name in _DEFAULT_FILES)
        self._pieces = Pieces.of(tokenizer)
        self._session = session(graph, _threads() or 1, brief=True)

    @staticmethod
    def folder(cache_dir: Optional[str]) -> Optional[Path]:
        """Where the model is on this machine, or None when it was never downloaded."""
        home = Path(cache_dir or DEFAULT_CACHE_DIR) / _DEFAULT_FOLDER
        try:
            named = home / "snapshots" / (home / "refs" / "main").read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return named if all((named / name).is_file() for name in _DEFAULT_FILES) else None

    def embed(self, texts: Sequence[str]) -> Iterable[np.ndarray]:
        read = [self._pieces.encode(text) for text in texts]
        out: List[Optional[np.ndarray]] = [None] * len(read)
        for batch in _batches([len(ids) for ids in read]):
            wide = max(len(read[i]) for i in batch)
            ids = np.full((len(batch), wide), self._pieces.pad, dtype=np.int64)
            real = np.zeros((len(batch), wide), dtype=np.int64)
            for row, i in enumerate(batch):
                ids[row, :len(read[i])] = read[i]
                real[row, :len(read[i])] = 1
            states = self._session.run(None, {
                "input_ids": ids, "attention_mask": real, "token_type_ids": np.zeros_like(ids)})[0]
            total = np.sum(states, axis=1, where=real[:, :, None].astype(bool), dtype=np.float64)
            for i, vector in zip(batch, (total / real.sum(axis=1, keepdims=True)).astype(states.dtype),
                                 strict=True):
                out[i] = vector
        return [vector for vector in out if vector is not None]


def _batches(lengths: List[int]) -> Iterable[List[int]]:
    """Which texts to read together: the ones about as long, so little of it is padding."""
    batch: List[int] = []
    for i in sorted(range(len(lengths)), key=lengths.__getitem__, reverse=True):
        # the first of a batch is its longest, and what every other is padded to
        if batch and (len(batch) + 1) * lengths[batch[0]] > _TOGETHER:
            yield batch
            batch = []
        batch.append(i)
    if batch:
        yield batch


class FastEmbedEmbedder:
    def __init__(self, model_name: Optional[str] = DEFAULT_MODEL,
                 cache_dir: Optional[str] = DEFAULT_CACHE_DIR) -> None:
        self.model_name = resolve_model(model_name)
        self.cache_dir = cache_dir
        self.traits = _TRAITS.get(self.model_name, Traits())
        self._model: Optional[Any] = None
        self._dim: Optional[int] = None
        self._explained = False
        # the pickers, the memory and a page can all ask first
        self._loading = threading.Lock()

    def _ensure(self) -> Any:
        """The loaded model, loading it the first time. Returned, not just set,
        so a caller has the thing itself rather than a promise that it is there."""
        if self._model is not None:
            return self._model
        logger.info(f"Loading embedding model '{self.model_name}'…")
        with self._loading:
            if self._model is None:
                self._model = self._direct() or self._library()
        return self._model

    def _direct(self) -> Optional[_Multilingual]:
        """The default model run from here, or None when fastembed has to do it."""
        if not perf_enabled() or self.model_name != DEFAULT_MODEL or _on_a_gpu():
            return None
        try:
            if _Multilingual.folder(self.cache_dir) is None:
                self._download()
            folder = _Multilingual.folder(self.cache_dir)
            return _Multilingual(folder) if folder is not None else None
        except Exception as e:
            # fastembed comes next, and says what is wrong if something is
            logger.debug(f"the embedding model goes through fastembed: {e}")
            return None

    def _download(self) -> None:
        from fastembed import TextEmbedding

        # downloads the model and reads none of it
        TextEmbedding(model_name=self.model_name, cache_dir=self.cache_dir, lazy_load=True)

    def _library(self) -> Any:
        from fastembed import TextEmbedding  # lazy: heavy import

        try:
            with warnings.catch_warnings():
                # fastembed warns that it pools this model differently than it
                # used to. That is handled — `identity` carries the version, so
                # the store re-embeds — and printing a raw traceback about it on
                # every start reads like something is broken
                warnings.filterwarnings("ignore", message=".*mean pooling.*")
                kwargs: dict = {}
                threads = _threads()
                if threads is not None:
                    kwargs["threads"] = threads
                if perf_enabled():
                    kwargs.update(self._prepared(TextEmbedding))
                return TextEmbedding(model_name=self.model_name,
                                     cache_dir=self.cache_dir, **kwargs)
        except Exception as error:
            # the caller writes the memory anyway, without a vector, and comes
            # back for another try — so the explanation is said once, not once
            # per thing she remembers
            hint = download_hint(error)
            if hint and not self._explained:
                self._explained = True
                logger.error(hint)
            raise

    def _prepared(self, library: Any) -> dict:
        """Where fastembed finds the copy made for this processor, if there is one."""
        # downloads the model and reads none of it
        model = library(model_name=self.model_name, cache_dir=self.cache_dir, lazy_load=True).model
        try:
            folder, name = Path(model._model_dir), model.model_description.model_file
        except AttributeError as e:
            logger.debug(f"this fastembed keeps its models somewhere else: {e}")
            return {}
        if _on_a_gpu() or Path(name).name != name:
            return {}
        copy = ready_model.ready(str(folder / name), _options, [
            str(file) for file in folder.iterdir() if file.suffix != ".onnx" and file.is_file()])
        return {"specific_model_path": str(Path(copy).parent)} if copy else {}

    @property
    def identity(self) -> str:
        """What the stored vectors were made with, not merely which model.

        The same model name does not mean the same vector space: fastembed 0.6
        began mean-pooling the sentence-transformers models it used to read the
        CLS token of, which left every memory written before it in a space the
        new queries cannot be compared against. Nothing said so — recall simply
        got worse. Carrying the version here makes that a re-embed, which is
        what a changed model has always been.
        """
        return f"{self.model_name}@fastembed{_fastembed_series()}"

    @property
    def word_weight(self) -> float:
        return self.traits.words

    def embed(self, texts: Sequence[str]) -> List[List[float]]:
        """Things to be found: memories, and whatever else is compared with its like."""
        return self._vectors([self.traits.document + text for text in texts])

    def embed_query(self, text: str) -> List[float]:
        """Something to find them with."""
        return self._vectors([self.traits.query + text])[0]

    def _vectors(self, texts: List[str]) -> List[List[float]]:
        model = self._ensure()
        return [list(map(float, v)) for v in model.embed(texts)]

    @property
    def dim(self) -> int:
        """How wide the vectors are — looked up, not measured.

        This is asked for while the memory store is being wired, which is
        startup. Measuring it meant embedding a throwaway string, which meant
        loading the model, which on a fresh install meant downloading 220MB
        before she had said anything — the exact wait this module's laziness
        exists to avoid, undone by the one caller that only wanted a number.

        fastembed's own catalogue knows the width of every model it ships. A
        model that is not in it is someone's own repository, and for that there
        is still nothing to do but ask the model itself.
        """
        if self._dim is None:
            self._dim = self._declared_dim() or len(self.embed(["dim probe"])[0])
        return self._dim

    def _declared_dim(self) -> Optional[int]:
        if self.model_name == DEFAULT_MODEL:
            return _DEFAULT_DIM
        try:
            from fastembed import TextEmbedding

            for model in TextEmbedding.list_supported_models():
                if model.get("model") == self.model_name:
                    return int(model["dim"])
        except Exception as e:
            logger.debug(f"Could not read the width of '{self.model_name}' ({e}).")
        return None
