"""Her inside the desktop app (`desktop/`): what the two of them say to each other.

The app is a window, a tray icon and `uv`. It starts her as the icon's script
does, with `BEA_APP=1`, and has no terminal to show anybody, so she reports on
stdout, one json object behind a mark on each line, and everything she logs goes
to `data/run/bea.log`. In the other direction there is one pipe, her stdin: the
word `stop`, or the pipe closing, asks for the same stop as ctrl+c. Closing is
what happens when the app dies, and an engine nobody can see must not outlive it.

The app also looks for this very file, to know whether an install from before
the app can be started by it or has to be updated first.
"""

import json
import os
import threading
from typing import Any, Callable

from src.core import lifecycle

MARK = "@bea "


def say(event: str, **what: Any) -> None:
    try:
        # ascii, whatever code page the pipe was given
        print(MARK + json.dumps({"event": event, **what}), flush=True)
    except (OSError, ValueError):
        pass  # the app is gone, and the pipe she listens to says so too


def _hers_alone() -> int:
    """Her end of the pipe, out of the way of everything she starts.

    A child that inherits it on windows waits, before its first line, for the
    read that is pending on it here.
    """
    pipe = os.dup(0)
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    return pipe


def listen(pipe: int, stop: Callable[[], None]) -> None:
    """Calls `stop` once: when told to, or when there is nobody left to tell her."""
    heard = b""
    while b"stop" not in [line.strip() for line in heard.split(b"\n")[:-1]]:
        try:
            more = os.read(pipe, 256)
        except OSError:
            break
        if not more:
            break
        heard = (heard + more)[-1024:]
    stop()


def _stop() -> None:
    if lifecycle.current.stopping:
        return  # turned off from her page, and saving: hurrying her would lose it
    if not lifecycle.current.request_stop():
        # still loading: there is no server to ask yet
        import _thread
        _thread.interrupt_main()


def run(args: Any, engine_main: Callable[[Any], Any]) -> int:
    from src.commands import browser
    from src.tui.quiet import LOG_FILE, serve

    url = browser.running()
    if url is not None:
        # started some other way, from this same folder: shown, and not ours to stop
        say("ready", url=url, link=browser.link_to(url), attached=True)
        return 0
    args.port = browser.free_port(args.host, args.port)
    threading.Thread(target=listen, args=(_hers_alone(), _stop), daemon=True, name="app-pipe").start()

    def awake(url: Any) -> None:
        from src.web.security import gate

        url = browser.reachable(url or f"http://{args.host}:{args.port}")
        say("ready", url=url, link=gate.current().address(url), attached=False)

    progress = lifecycle.current
    progress.on_step(lambda step: say("step", step=step))
    progress.on_ready(awake)
    error = serve(args, engine_main)
    if error:
        say("error", message=error, log=str(LOG_FILE.resolve()))
        return 1
    return 0
