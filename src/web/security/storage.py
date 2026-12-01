"""Where sign-in state lives: `data/auth/`, readable by the owner of the process only.

Apart from her memory on purpose: nothing that backs up, dreams over or serves
`data/bea.db` ever touches these files.
"""

import json
import os
from pathlib import Path
from typing import Any, Optional, Tuple

from src.utils.files import atomic_write_text, read_text
from src.utils.logger import get_logger

logger = get_logger("bea.web.security")

AUTH_DIR = Path("data/auth")

Signature = Optional[Tuple[int, int, int]]


def write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    atomic_write_text(path, text)
    os.chmod(path, 0o600)


def read_json(path: Path) -> Any:
    """The parsed file, or None when it is missing or unreadable."""
    try:
        return json.loads(read_text(path))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        logger.error(f"Could not read {path}: {e}")
        return None


def signature(path: Path) -> Signature:
    """Changes whenever the file is replaced or removed, by this process or another."""
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_ino, stat.st_size
