"""The half of the installer that is the same everywhere: getting her here.

`install.sh` and `install.ps1` do the one thing only a shell can, which is
installing uv, and hand over to this. It runs before she exists on the machine,
from a temporary file and with nothing but the standard library and dulwich, so
it imports nothing of hers:

    uv run --no-project --with dulwich python bootstrap.py [folder]

What it leaves is an ordinary git checkout, git or no git: updates need one.

BEA_DIR      where to put her (default: projectBEA, here)
BEA_REPO     where she comes from, for forks and mirrors
BEA_BRANCH   which line of her to follow (default: main)
BEA_SETUP    `terminal` asks the setup questions here instead of in the browser
BEA_START    `no` installs her and stops there
BEA_APP      `1` when the desktop app runs this: it is told how things go in lines
             it can read (see src/desktop.py), and does the rest itself
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional

REPO = os.environ.get("BEA_REPO") or "https://github.com/emqnuele/projectBEA.git"
BRANCH = os.environ.get("BEA_BRANCH") or "main"
TRIES = 3
APP = os.environ.get("BEA_APP") == "1"
HELP = "https://projectbea.emqnuele.dev/docs/setup"


class Gone(Exception):
    """Something the person has to be told, in words written for them."""


def say(text: str = "") -> None:
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        print(text.encode("ascii", "replace").decode(), flush=True)


def tell(event: str, **what: str) -> None:
    if APP:
        say("@bea " + json.dumps({"event": event, **what}))


class Working:
    """One line that moves while something slow happens, or one still line in a log."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.live = sys.stdout.isatty()
        self._over = threading.Event()
        self._started = time.monotonic()

    def _elapsed(self) -> str:
        seconds = int(time.monotonic() - self._started)
        return f"{seconds // 60}:{seconds % 60:02d}"

    def _draw(self) -> None:
        while not self._over.wait(0.5):
            sys.stdout.write(f"\r  ...  {self.text}  {self._elapsed()} ")
            sys.stdout.flush()

    def __enter__(self) -> "Working":
        if self.live:
            threading.Thread(target=self._draw, daemon=True).start()
        else:
            say(f"  ...  {self.text}")
        return self

    def __exit__(self, kind, *_) -> None:
        self._over.set()
        took = self._elapsed()
        if self.live:
            sys.stdout.write("\r" + " " * (len(self.text) + 20) + "\r")
        say(f"  {'OK ' if kind is None else 'x  '}  {self.text}  ({took})")


# --- where --------------------------------------------------------------------


def is_hers(folder: Path) -> bool:
    try:
        return 'name = "projectbea"' in (folder / "pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        return False


def _sensible(here: Path) -> Path:
    """The folder the terminal is in, unless it is one nobody should install into."""
    system = os.environ.get("SystemRoot")
    if system and str(here).lower().startswith(system.lower()):
        return Path.home()
    return here if os.access(here, os.W_OK) and here != Path(here.anchor) else Path.home()


def where() -> Path:
    told = os.environ.get("BEA_DIR")
    if told:
        target = Path(told).expanduser().resolve()
        if target.exists() and not is_hers(target) and any(target.iterdir()):
            raise Gone(f"{target} has something else in it. Choose another folder{'' if APP else ' with BEA_DIR'}.")
        return target
    base = _sensible(Path.cwd())
    for number in range(1, 100):
        target = base / ("projectBEA" if number == 1 else f"projectBEA-{number}")
        if is_hers(target) or not target.exists() or not any(target.iterdir()):
            return target
    raise Gone(f"There is no free folder for her in {base}.")


# --- getting her ----------------------------------------------------------------


def git_works() -> bool:
    """macOS has a `git` that only opens a window asking to install one."""
    program = shutil.which("git")
    if program is None:
        return False
    if sys.platform == "darwin" and program == "/usr/bin/git":
        said = subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True)
        if said.returncode != 0:
            return False
    return subprocess.run([program, "--version"], capture_output=True).returncode == 0


def _with_git(into: Path) -> None:
    done = subprocess.run(["git", "clone", "--quiet", "--depth", "1", "--branch", BRANCH, REPO, str(into)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if done.returncode != 0:
        raise OSError((done.stderr.strip().splitlines() or ["git stopped"])[-1])


def _without_git(into: Path) -> None:
    """The one branch and its last commit: a plain clone would bring every branch along."""
    from dulwich.client import get_transport_and_path
    from dulwich.repo import Repo

    head = f"refs/heads/{BRANCH}".encode()
    into.mkdir(parents=True)
    repo = Repo.init(str(into))
    try:
        config = repo.get_config()
        config.set((b"remote", b"origin"), b"url", REPO.encode())
        config.set((b"remote", b"origin"), b"fetch", f"+{head.decode()}:refs/remotes/origin/{BRANCH}".encode())
        config.set((b"branch", BRANCH.encode()), b"remote", b"origin")
        config.set((b"branch", BRANCH.encode()), b"merge", head)
        # what git for windows would decide; the files she ships ask for LF themselves
        config.write_to_path()

        def wants(refs, depth=None):
            if head not in refs:
                raise OSError(f"there is no {BRANCH} at {REPO}")
            return [refs[head]]

        client, path = get_transport_and_path(REPO, config=repo.get_config_stack())
        found = client.fetch(path, repo, determine_wants=wants, depth=1)
        commit = dict(found.refs)[head]
        repo.refs[f"refs/remotes/origin/{BRANCH}".encode()] = commit
        repo.refs[head] = commit
        repo.refs.set_symbolic_ref(b"HEAD", head)
        repo.get_worktree().reset_index()
    finally:
        repo.close()


def fetch(target: Path) -> None:
    """All of her or nothing: a download that stops halfway leaves no folder behind."""
    target.parent.mkdir(parents=True, exist_ok=True)
    clone = _with_git if git_works() else _without_git
    last: Optional[Exception] = None
    for attempt in range(TRIES):
        # beside the target, so the last step is a rename and not a copy
        workshop = Path(tempfile.mkdtemp(prefix=".projectbea-", dir=target.parent))
        try:
            clone(workshop / "her")
            if target.exists():
                target.rmdir()
            (workshop / "her").rename(target)
            return
        except Exception as e:  # noqa: BLE001 - git, dulwich and the disk each fail in their own way
            last = e
            time.sleep(2 * attempt)
        finally:
            shutil.rmtree(workshop, ignore_errors=True)
    raise Gone(f"She could not be downloaded: {last}\n     Check the internet connection and run this again.")


# --- what she runs on -------------------------------------------------------------


def uv() -> str:
    return os.environ.get("UV") or shutil.which("uv") or "uv"


def _run(command: List[str], folder: Path) -> "subprocess.CompletedProcess[str]":
    # what is around this script is not hers: she has an environment of her own
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME")}
    return subprocess.run(command, cwd=folder, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


# "Downloading torch (119.6MiB)", and " Downloaded torch" when it is there. The
# small ones uv keeps to itself
COMING = re.compile(r"\s*Downloading (\S+) \(([\d.]+)([KMG])iB\)")
CAME = re.compile(r"\s*Downloaded (\S+)")
MEGABYTES = {"K": 1 / 1024, "M": 1.0, "G": 1024.0}


def _run_aloud(command: List[str], folder: Path) -> "subprocess.CompletedProcess[str]":
    """The same, telling the app how much is still to download: minutes pass in here."""
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME")}
    said: List[str] = []
    waiting: Dict[str, float] = {}
    done = 0.0
    with subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace") as process:
        assert process.stdout is not None
        for line in process.stdout:
            said.append(line)
            if coming := COMING.match(line):
                waiting[coming[1]] = float(coming[2]) * MEGABYTES[coming[3]]
            elif (came := CAME.match(line)) and came[1] in waiting:
                done += waiting.pop(came[1])
            else:
                continue
            tell("packages", waiting=list(waiting.items()), done=done, total=done + sum(waiting.values()))
    return subprocess.CompletedProcess(command, process.returncode, "".join(said), "")


def packages(folder: Path) -> None:
    for attempt in range(TRIES):
        done = (_run_aloud if APP else _run)([uv(), "sync", "--no-progress"], folder)
        if done.returncode == 0:
            return
        time.sleep(2 * attempt)
    log = folder / "install.log"
    log.write_text(done.stdout + done.stderr, encoding="utf-8")
    space = shutil.disk_usage(folder).free / 1e9
    why = (f"There are only {space:.1f} GB free on this disk, and she needs about 3."
           if space < 2 else "Check the internet connection and run this again: it goes on from here.")
    raise Gone(f"Something she runs on could not be installed. {why}\n     What happened is in {log}")


def ears(folder: Path) -> None:
    """What she hears with. Not worth stopping for: she fetches it herself if it is missing."""
    _run([uv(), "run", "--quiet", "--no-sync", "python", "-m", "src.setup.ears"], folder)


def main() -> int:
    here = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    try:
        folder = here or where()
        tell("folder", path=str(folder))
        say()
        if is_hers(folder):
            say(f"  OK   Bea is already in {folder}")
        else:
            tell("step", step="download")
            with Working("Downloading Bea"):
                fetch(folder)
        tell("step", step="packages")
        with Working("Downloading what she runs on. A few minutes the first time"):
            packages(folder)
            ears(folder)
    except Gone as e:
        tell("error", message=str(e))
        say(f"\n  x    {e}\n\n     Help: {HELP}\n")
        return 1
    except KeyboardInterrupt:
        say("\n  Stopped. Run the same command to go on from here.\n")
        return 130
    if APP:
        return 0
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME")}
    # hers from here on: there is an environment to import from
    try:
        return subprocess.call([uv(), "run", "--quiet", "--no-sync", "python", "-m", "src.setup.arrive"],
                               cwd=folder, env=env)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
