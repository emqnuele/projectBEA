"""The programs she needs that a person's computer does not come with.

Her discord voice is a node program, and "install Node.js 22.12 or newer" is a
sentence that ended the evening for whoever read it without knowing what node
is. So nobody is asked: a node that is already there and new enough is used,
and otherwise she keeps one of her own under `data/tools`, where it touches
nothing else on the machine and goes away with her folder.

It comes from PyPI through uv, which she already depends on, so it is pinned,
checked, and needs neither administrator rights nor a second download site.
"""

import os
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.utils.logger import get_logger

logger = get_logger("bea.setup.tools")

ROOT = Path(__file__).resolve().parents[2]

# what the dashboard's build and the bot's packages ask for
NODE_MINIMUM = (22, 12)
NODE_PACKAGE = "nodejs-wheel-binaries==24.19.0"

# a cold download of sixty megabytes, on a line that may be slow
DOWNLOAD_TIMEOUT = 30 * 60


def home(root: Optional[Path] = None) -> Path:
    return (root or ROOT) / "data" / "tools" / "node"


def uv() -> Optional[str]:
    """uv, wherever it is. Started from an icon she has no shell profile to put it on PATH."""
    told = os.environ.get("UV")
    if told and Path(told).is_file():
        return told
    found = shutil.which("uv")
    if found:
        return found
    name = "uv.exe" if os.name == "nt" else "uv"
    for folder in (Path.home() / ".local" / "bin", Path.home() / ".cargo" / "bin"):
        if (folder / name).is_file():
            return str(folder / name)
    return None


@lru_cache(maxsize=None)
def _version(program: str, stamp: float) -> Tuple[int, ...]:
    try:
        said = subprocess.run([program, "--version"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return ()
    found = re.match(r"v(\d+)\.(\d+)", said.strip())
    return tuple(int(part) for part in found.groups()) if found else ()


def _new_enough(program: str) -> bool:
    try:
        stamp = os.path.getmtime(program)
    except OSError:
        stamp = 0.0
    return _version(program, stamp) >= NODE_MINIMUM


def _own_node(root: Optional[Path] = None) -> Optional[str]:
    package = home(root) / "nodejs_wheel"
    program = package / "node.exe" if os.name == "nt" else package / "bin" / "node"
    return str(program) if program.is_file() else None


def _own_npm(root: Optional[Path] = None) -> Optional[str]:
    package = home(root) / "nodejs_wheel"
    for script in (package / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js",
                   package / "node_modules" / "npm" / "bin" / "npm-cli.js"):
        if script.is_file():
            return str(script)
    return None


def node(root: Optional[Path] = None) -> Optional[str]:
    """The node to run her with: the machine's if it is new enough, else her own.

    An older one is still better than none, and is what installs from before
    this was looked after have been running on.
    """
    machine = shutil.which("node")
    if machine and _new_enough(machine):
        return machine
    return _own_node(root) or machine


def npm(root: Optional[Path] = None) -> Optional[List[str]]:
    """What to put in front of `ci` or `run build`.

    Under the full name `which` returns: windows ships `npm.cmd`, and subprocess
    only ever looks for an `.exe` under a bare name.
    """
    machine, program = shutil.which("node"), shutil.which("npm")
    if program and machine and _new_enough(machine):
        return [program]
    own, script = _own_node(root), _own_npm(root)
    if own and script:
        return [own, script]
    return [program] if program else None


def ready(root: Optional[Path] = None) -> bool:
    program = node(root)
    return bool(program and _new_enough(program) and npm(root))


def environment(root: Optional[Path] = None) -> Dict[str, str]:
    """Hers first on PATH: what npm runs, runs `node` by its bare name."""
    env = dict(os.environ)
    program = node(root)
    if program:
        env["PATH"] = str(Path(program).parent) + os.pathsep + env.get("PATH", "")
    return env


def fetch_node(root: Optional[Path] = None) -> Tuple[bool, str]:
    """Gives her a node of her own if the machine has none. Returns (ok, what went wrong)."""
    if ready(root):
        return True, ""
    program = uv()
    if program is None:
        return False, ("this part of her needs Node.js 22.12 or newer, and it could not be "
                       "downloaded without uv. Get it from https://nodejs.org")
    target = home(root)
    logger.info("Downloading Node.js for her own use (about 60 MB)…")
    try:
        result = subprocess.run(
            [program, "pip", "install", "--quiet", "--no-deps", "--upgrade",
             "--target", str(target), NODE_PACKAGE],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=DOWNLOAD_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"Node.js could not be downloaded: {e}"
    if result.returncode != 0:
        said = (result.stderr or result.stdout or "").strip().splitlines()
        return False, f"Node.js could not be downloaded: {said[-1] if said else 'no reason given'}"
    if not ready(root):
        return False, ("the Node.js that was downloaded does not run on this machine. "
                       "Get it from https://nodejs.org instead")
    return True, ""
