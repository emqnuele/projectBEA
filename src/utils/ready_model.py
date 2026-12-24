"""Models laid out for this processor once, and read straight off the disk after.

onnxruntime rewrites a model as it loads it: it merges operations, and packs the
weights into the shape this processor multiplies fastest. All of that lands in
memory, next to the original, every time she starts: 1.25 GB for Parakeet's 650.

Here the rewritten model is saved, weights and all, and later loads map that file
instead. The pages belong to the disk cache, so the system can take them back
when a game needs the memory, and there is nothing left to compute at start.

It costs disk: about twice the model, and none when the disk is nearly full. A copy is
good for one model file, one onnxruntime and one processor, and is made again when any
of them changes.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, Iterable, Optional, Sequence

from src.utils.late import late
from src.utils.logger import get_logger

if TYPE_CHECKING:
    import numpy as np
else:
    np = late("numpy")

logger = get_logger("bea.models")

READY_DIR = "data/models/.ready"

# below this the memory is not worth a second file
WORTH_IT = 16 * 1024 * 1024
# how many times the model its copy can take, and what is left to the rest of the machine
AT_MOST = 3
LEFT_FREE = 5 * 1024 ** 3

_WEIGHTS = "weights.bin"
_preparing = threading.Lock()


@lru_cache(maxsize=1)
def processor() -> str:
    """Which processor this is, down to the instructions it knows."""
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/cpuinfo", encoding="utf-8") as file:
                told = [line for line in file
                        if line.lower().startswith(("model name", "flags", "features", "cpu part"))]
            return "".join(sorted(set(told)))
        if sys.platform == "darwin":
            return subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"],
                                  capture_output=True, text=True, timeout=5).stdout
    except Exception as e:
        logger.debug(f"the processor would not say what it is: {e}")
    return platform.processor()


def ready(path: str, options: Callable[[], Any], beside: Iterable[str] = (),
          rewrite: Optional[Callable[[bytes], bytes]] = None,
          without: Sequence[str] = ()) -> Optional[str]:
    """The copy of `path` made for this machine, making it if there is none.

    `beside` are the files somebody will look for next to the model, and `rewrite` is
    what is done to it first: another name for it is another copy. `without` are the
    optimizations of the runtime that make this one slower. None means
    that the original has to do: it is small, the disk is full, or it cannot be saved.
    """
    try:
        source = os.path.realpath(path)
        size = os.path.getsize(source)
        if size < WORTH_IT:
            return None
        home = Path(READY_DIR) / f"{Path(path).stem}-{_short(_place_of(path))}"
        place = home / _key(source, " ".join([rewrite.__name__ if rewrite else "", *without]).strip())
        copy = place / Path(path).name
        with _preparing:
            # copies were once named after the whole path
            once = home.with_name(f"{Path(path).stem}-{_short(os.path.abspath(path))}")
            if once != home and once.is_dir() and not home.exists():
                once.rename(home)
            if not copy.is_file():
                if shutil.disk_usage(_first_existing(home)).free < AT_MOST * size + LEFT_FREE:
                    logger.info(f"no room on disk for a copy of {Path(path).name} that would "
                                f"save memory")
                    return None
                _prepare(source, copy, options(), beside, rewrite, without)
        return str(copy)
    except Exception as e:
        logger.warning(f"{path} is used as it is, it could not be prepared: {e}")
        return None


def arrays(path: str, name: str, make: Callable[[], Dict[str, np.ndarray]]) -> Dict[str, np.ndarray]:
    """Arrays worked out of `path` once and mapped off the disk after.

    `name` says what they are and changes when their layout does. A disk that will not
    take them costs memory, never the answer.
    """
    source = os.path.realpath(path)
    facts = os.stat(source)
    home = Path(READY_DIR) / f"{name}-{_short(_place_of(path))}"
    place = home / _short(f"{facts.st_size} {facts.st_mtime_ns}")
    if place.is_dir():
        try:
            return {file.stem: np.load(file, mmap_mode="r") for file in place.glob("*.npy")}
        except (OSError, ValueError) as e:
            logger.debug(f"{place} could not be read, making it again: {e}")
    made = make()
    try:
        with _preparing:
            _keep(made, home, place)
        return {file.stem: np.load(file, mmap_mode="r") for file in place.glob("*.npy")}
    except (OSError, ValueError) as e:
        logger.debug(f"{name} stays in memory, it could not be written: {e}")
        return made
    finally:
        _give_back()


def _keep(made: Dict[str, np.ndarray], home: Path, place: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    for old in home.iterdir():
        shutil.rmtree(old, ignore_errors=True)
    making = Path(tempfile.mkdtemp(prefix="making-", dir=home))
    try:
        for name, array in made.items():
            np.save(making / f"{name}.npy", array)
        os.replace(making, place)
    except BaseException:
        shutil.rmtree(making, ignore_errors=True)
        raise


def forget(copy: str) -> None:
    """Drops a copy that would not load."""
    shutil.rmtree(Path(copy).parent, ignore_errors=True)


def _place_of(path: str) -> str:
    """Where the model is, said the same way after her whole folder has moved: a copy made
    under another name would stay on the disk with nobody to replace it."""
    try:
        return Path(os.path.relpath(path)).as_posix()
    except ValueError:
        # another drive on windows
        return os.path.abspath(path)


def _short(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _key(source: str, rewritten: str = "") -> str:
    import onnxruntime as ort

    facts = os.stat(source)
    return _short(f"{facts.st_size} {facts.st_mtime_ns} {ort.__version__} {processor()}{rewritten}")


def _first_existing(folder: Path) -> Path:
    return next(place for place in (folder, *folder.absolute().parents) if place.exists())


def _give_back() -> None:
    """The memory it took, to the system: glibc keeps it for a process that is done with it."""
    if sys.platform.startswith("linux"):
        try:
            ctypes.CDLL(None).malloc_trim(0)
        except (OSError, AttributeError):
            # musl has none, and needs none
            pass


def _prepare(source: str, copy: Path, options: Any, beside: Iterable[str],
             rewrite: Optional[Callable[[bytes], bytes]] = None, without: Sequence[str] = ()) -> None:
    import onnxruntime as ort

    started = time.monotonic()
    home = copy.parent.parent
    home.mkdir(parents=True, exist_ok=True)
    # what is there was made for another processor, another version, or half made
    for old in home.iterdir():
        shutil.rmtree(old, ignore_errors=True)
    # made aside and moved into place, so one cut in half is never read
    making = Path(tempfile.mkdtemp(prefix="making-", dir=home))
    try:
        options.optimized_model_filepath = str(making / copy.name)
        for key, value in (("optimized_model_external_initializers_file_name", _WEIGHTS),
                           ("optimized_model_external_initializers_min_size_in_bytes", "1024"),
                           ("save_external_prepacked_constant_initializers", "1")):
            options.add_session_config_entry(f"session.{key}", value)
        model = rewrite(Path(source).read_bytes()) if rewrite else source
        left_out: Dict[str, Any] = {"disabled_optimizers": list(without)} if without else {}
        ort.InferenceSession(model, options, providers=["CPUExecutionProvider"], **left_out)
        for file in beside:
            shutil.copyfile(file, making / Path(file).name)
        os.replace(making, copy.parent)
    except BaseException:
        shutil.rmtree(making, ignore_errors=True)
        raise
    _give_back()
    logger.info(f"{copy.name} prepared for this processor in {time.monotonic() - started:.1f}s")
