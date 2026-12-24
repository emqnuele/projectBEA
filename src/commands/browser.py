"""Opening the dashboard in this machine's browser, already signed in."""

import os
import socket
import sys
import threading
import webbrowser
from typing import Optional

from src.commands import runtime

PROBE_TIMEOUT = 1.5


def there_is_one() -> bool:
    """Whether opening a page would show it to anybody: not over ssh, not without a desktop."""
    if sys.platform in ("win32", "darwin"):
        return not os.getenv("SSH_CONNECTION")
    return bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY") or os.getenv("BROWSER"))


def reachable(url: str) -> str:
    """The address a browser here can use: a server bound to everything is on loopback."""
    return url.replace("://0.0.0.0", "://127.0.0.1").replace("://[::]", "://127.0.0.1")


def _show(url: str, link: str) -> bool:
    if not there_is_one():
        print(f"\n  Open her in a browser: {link}\n", flush=True)
        return False
    try:
        opened = webbrowser.open(link, new=2)
    except Exception:  # noqa: BLE001 - every platform has its own way of having no browser
        opened = False
    if not opened:
        print(f"\n  Open her in a browser: {link}\n", flush=True)
    return opened


def open_her(url: str) -> None:
    """For the engine itself, once it serves: off the loop, some browsers take their time."""
    from src.web.security import gate

    url = reachable(url)
    link = gate.current().address(url)
    threading.Thread(target=_show, args=(url, link), daemon=True, name="open-browser").start()


def link_to(url: str) -> str:
    """The address of an engine that is another process, signed in where that is possible.

    A ticket is good only for the engine that reads this same folder, so it is
    offered to the one that announced itself here and to no other.
    """
    import requests

    from src.web.security.tickets import Tickets, link

    record = runtime.read()
    if not record or str(record.get("url", "")).rstrip("/") != url.rstrip("/"):
        return url
    with requests.Session() as http:
        http.trust_env = False
        try:
            state = http.get(f"{url}/auth/session", timeout=PROBE_TIMEOUT).json()
        except (requests.RequestException, ValueError):
            return url
    if not state.get("auth_required") or state.get("exposed") or state.get("has_password", True):
        return url
    return link(url, Tickets().issue())


def running() -> Optional[str]:
    """The address of the engine this folder already has up, or None."""
    from src.commands.client import Engine

    record = runtime.read()
    url = str(record.get("url")).rstrip("/") if record and record.get("url") else ""
    return url if url and Engine(url).running() else None


def free_port(host: str, wanted: int, tries: int = 20) -> int:
    """`wanted`, or the next one nobody is using. `wanted` again when none is free."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    for port in range(wanted, min(wanted + tries, 65536)):
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            if sys.platform != "win32":
                # the way the server binds: a port left by a run just ended is free
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host.strip("[]"), port))
                return port
            except OSError:
                continue
    return wanted


def open_if_running() -> bool:
    """Her icon, clicked while she is up: the page again, not a second one of her."""
    url = running()
    if url is None:
        return False
    _show(url, link_to(url))
    return True
