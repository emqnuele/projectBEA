"""Where a running engine says it can be reached, for the commands to find it.

The dashboard's port is a flag, not a setting: `bea --web --port 9000` leaves
nothing in config.json saying so. So the server writes this small file when it
starts serving and takes it away when it stops, and `bea status` on any port
finds it without being told. A file left by a crash is recognised by its pid.
"""

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

from src.utils.files import atomic_write_text

RUN_FILE = Path(os.getenv("BEA_RUN_FILE") or "data/run/engine.json")


def _reachable_host(host: str) -> str:
    # a server bound to every address is reached on this machine through loopback
    if host in ("", "0.0.0.0", "::", "[::]"):
        return "127.0.0.1"
    return f"[{host}]" if ":" in host and not host.startswith("[") else host


def announce(host: str, port: int, path: Optional[Path] = None) -> None:
    """Best-effort: a read-only disk must not stop her from serving."""
    path = path or RUN_FILE
    record = {
        "pid": os.getpid(),
        "host": host,
        "port": port,
        "url": f"http://{_reachable_host(host)}:{port}",
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, json.dumps(record, indent=2))
    except OSError:
        pass


def withdraw(path: Optional[Path] = None) -> None:
    """Removes the file, but only if it is this process's own."""
    path = path or RUN_FILE
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if record.get("pid") == os.getpid():
        try:
            path.unlink()
        except OSError:
            pass


def _alive(pid: Any) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        import psutil

        return psutil.pid_exists(pid)
    except Exception:
        return True


def read(path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """The running engine's record, or None when there is none (or it died)."""
    path = path or RUN_FILE
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or not _alive(record.get("pid")):
        return None
    return record
