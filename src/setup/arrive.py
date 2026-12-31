"""The last part of an installation: her page, her icon, and the first time she opens.

`tools/bootstrap.py` runs this once she and her packages are on the disk. It
says little, because whoever reads it did not ask for any of the words in it,
and it ends with her in the browser rather than with a command to remember.
"""

import json
import logging
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import List, Optional

from src.commands import browser, runtime
from src.setup import banner, launcher, node, toolchain

# a slow disk reads a few hundred megabytes of packages for the first time
WAKING_S = 300


def _say(text: str = "") -> None:
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        print(text.encode("ascii", "replace").decode(), flush=True)


class _Working:
    def __init__(self, text: str) -> None:
        self.text, self._over, self._began = text, threading.Event(), time.monotonic()

    def _took(self) -> str:
        seconds = int(time.monotonic() - self._began)
        return f"{seconds // 60}:{seconds % 60:02d}"

    def _draw(self) -> None:
        while not self._over.wait(0.5):
            sys.stdout.write(f"\r  ...  {self.text}  {self._took()} ")
            sys.stdout.flush()

    def __enter__(self) -> "_Working":
        if sys.stdout.isatty():
            threading.Thread(target=self._draw, daemon=True).start()
        else:
            _say(f"  ...  {self.text}")
        return self

    def over(self, ok: bool) -> None:
        self._over.set()
        if sys.stdout.isatty():
            sys.stdout.write("\r" + " " * (len(self.text) + 20) + "\r")
        _say(f"  {'OK ' if ok else '!  '}  {self.text}  ({self._took()})")

    def __exit__(self, kind, *_) -> None:
        if not self._over.is_set():
            self.over(kind is None)


# where her icon opens one of its own, and two are on the screen now
_HER_WINDOW = (" Keep the other one, called Bea: she lives in it."
               if sys.platform in ("win32", "darwin") else "")


def start(icon: Optional[Path]) -> bool:
    """Starts her as her icon does, in a life of her own: this window may be closed."""
    script = launcher.script_path()
    try:
        if sys.platform == "win32":
            os.startfile(str(icon or script), arguments="--web --open")  # type: ignore[attr-defined]
        elif sys.platform == "darwin" and icon is not None:
            subprocess.run(["open", str(icon)], check=True, timeout=30)
        else:
            subprocess.Popen([str(script), "--web", "--open"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def _awake() -> Optional[str]:
    record = runtime.read()
    if not record:
        return None
    try:
        # never through a proxy: she is on this computer
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"{record['url']}/health", timeout=2) as answer:
            json.loads(answer.read())
    except (OSError, ValueError, KeyError):
        return None
    return str(record["url"])


def wait_for_her(patience_s: float = WAKING_S) -> Optional[str]:
    until = time.monotonic() + patience_s
    while time.monotonic() < until:
        url = _awake()
        if url:
            return url
        time.sleep(0.5)
    return None


def _command() -> str:
    """How to call her in this very terminal, which may not have her on its PATH yet."""
    import shutil

    if shutil.which("bea"):
        return "bea"
    script = Path.home() / ".local" / "bin" / launcher.script_path().name
    return str(script) if script.is_file() else str(launcher.script_path())


def _in_the_terminal() -> int:
    """The questions here, for a machine with no browser or somebody who prefers it."""
    if not sys.stdin.isatty():
        _say(f"\n  Bea is installed. Set her up with:\n\n     {_command()} setup\n")
        return 0
    from src.setup.wizard import run_setup

    code = run_setup()
    if code == 0:
        _say(f"\n  Start her with:\n\n     {_command()} --web\n")
    return code


def main(argv: Optional[List[str]] = None) -> int:
    logging.disable(logging.WARNING)
    with _Working("Getting her page ready") as work:
        ok, why = node.install(node.named("dashboard"))
        work.over(ok)
    if not ok:
        _say(f"       {why}\n       She tries again when she starts.")

    icons = launcher.install()
    if icons:
        _say("  OK   Her icon is on your desktop and among your programs" if len(icons) > 1
             else "  OK   Her icon is among your programs")

    if os.environ.get("BEA_SETUP") == "terminal" or not browser.there_is_one():
        return _in_the_terminal()
    if (os.environ.get("BEA_START") or "").lower() in ("no", "0", "false"):
        _say(f"\n  Bea is installed in {toolchain.ROOT}. Start her from her icon, or with `{_command()} --web --open`.\n")
        return 0

    already = _awake()
    with _Working("Waking her up") as work:
        url = start(icons[0] if icons else None) and wait_for_her()
        work.over(bool(url))
    if not url:
        _say("\n  She is installed, but she did not wake up. Click her icon to try again."
             f"\n  What happened is in {(toolchain.ROOT / 'data/run/bea.log')}\n")
        return 1
    _say(f"\n  Bea is {'still ' if already else ''}open in your browser. If you do not see her, run:  {_command()} open"
         "\n\n  You can close this window." + _HER_WINDOW + " Next time, click her icon."
         f"\n\n  {banner.STAR}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
