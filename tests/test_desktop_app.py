"""Her inside the desktop app: what she tells it, and how it turns her off."""

import asyncio
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from src import desktop
from src.commands import browser
from src.core import lifecycle
from src.setup import launcher
from src.tui import quiet
from src.utils import aio

ROOT = Path(__file__).resolve().parents[1]


def told(text):
    return [json.loads(line[len(desktop.MARK):]) for line in text.splitlines() if line.startswith(desktop.MARK)]


@pytest.fixture
def app(monkeypatch, tmp_path):
    """The app has just started her, in a folder where nothing else is running."""
    progress = lifecycle.reset()
    monkeypatch.setattr(quiet, "_to_a_file", lambda: None)
    monkeypatch.setattr(browser, "running", lambda: None)
    monkeypatch.setattr(browser, "free_port", lambda host, port: port + 1)
    reader, writer = os.pipe()
    monkeypatch.setattr(desktop, "_hers_alone", lambda: reader)
    yield SimpleNamespace(args=SimpleNamespace(host="127.0.0.1", port=8000), writer=writer)
    # what listens on the pipe must end with the test, and not interrupt the next one
    progress.stopping = True
    try:
        os.close(writer)
    except OSError:
        pass
    for thread in threading.enumerate():
        if thread.name == "app-pipe":
            thread.join(5)
    lifecycle.reset()


def engine(during):
    """An engine that serves until it is asked to stop."""
    async def main(args):
        stop = asyncio.Event()
        lifecycle.current.reach("server")
        lifecycle.current.on_stop(stop.set)
        lifecycle.current.ready(f"http://{args.host}:{args.port}")
        during()
        await aio.wait_for(stop.wait(), 10)
    return main


def test_the_app_hears_every_step_and_where_she_is(app, capsys):
    assert desktop.run(app.args, engine(lambda: os.write(app.writer, b"stop\n"))) == 0
    said = told(capsys.readouterr().out)
    assert said[0] == {"event": "step", "step": "server"}
    assert said[1]["event"] == "ready" and said[1]["url"] == "http://127.0.0.1:8001"
    assert said[1]["link"].startswith(said[1]["url"]) and not said[1]["attached"]


def test_an_app_that_dies_takes_her_with_it(app):
    assert desktop.run(app.args, engine(lambda: os.close(app.writer))) == 0


def test_why_she_could_not_start_reaches_the_window(app, capsys):
    async def broken(args):
        raise RuntimeError("no room left")

    assert desktop.run(app.args, broken) == 1
    [said] = told(capsys.readouterr().out)
    assert said["event"] == "error" and "no room left" in said["message"]


def test_one_already_running_is_shown_and_not_started_twice(app, monkeypatch, capsys):
    monkeypatch.setattr(browser, "running", lambda: "http://127.0.0.1:8000")
    monkeypatch.setattr(browser, "link_to", lambda url: f"{url}/#open=once")
    assert desktop.run(app.args, lambda args: pytest.fail("a second one of her")) == 0
    assert told(capsys.readouterr().out) == [
        {"event": "ready", "url": "http://127.0.0.1:8000", "link": "http://127.0.0.1:8000/#open=once", "attached": True}]


def test_a_stop_that_arrives_in_pieces_is_one_stop():
    reader, writer = os.pipe()
    asked = threading.Event()
    threading.Thread(target=desktop.listen, args=(reader, asked.set), daemon=True).start()
    os.write(writer, b"st")
    assert not asked.wait(0.2)
    os.write(writer, b"op\r\n")
    assert asked.wait(5)
    os.close(writer)


def test_what_she_starts_does_not_wait_on_the_pipe_of_the_app():
    """The real pipe, and a child that reads its stdin while she listens on it."""
    code = ("import subprocess, sys, threading\n"
            "from src import desktop\n"
            "pipe = desktop._hers_alone()\n"
            "over = threading.Event()\n"
            "threading.Thread(target=desktop.listen, args=(pipe, over.set), daemon=True).start()\n"
            "child = subprocess.run([sys.executable, '-c', 'import sys; print(len(sys.stdin.read()))'], timeout=30)\n"
            "print('child', child.returncode, flush=True)\n"
            "print('stopped', over.wait(30), flush=True)\n")
    with subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as her:
        assert her.stdin is not None and her.stdout is not None
        assert [her.stdout.readline().strip() for _ in range(2)] == ["0", "child 0"]
        her.stdin.write("stop\n")
        her.stdin.flush()
        assert her.stdout.readline().strip() == "stopped True"


def test_a_stop_before_there_is_a_server_still_stops_her(monkeypatch):
    lifecycle.reset()
    asked = []
    monkeypatch.setattr("_thread.interrupt_main", lambda: asked.append(True))
    desktop._stop()
    assert asked


def test_an_app_closed_while_she_is_saving_does_not_hurry_her(monkeypatch):
    lifecycle.reset().stopping = True
    monkeypatch.setattr("_thread.interrupt_main", lambda: pytest.fail("interrupted"))
    desktop._stop()
    lifecycle.reset()


def test_inside_the_app_there_is_no_icon_to_make(monkeypatch):
    from src.web.routers import system

    monkeypatch.setenv(launcher.FLAG, "1")
    monkeypatch.setenv(launcher.APP_FLAG, "1")
    can = system.what_can_be_done()
    assert can["has_icon"] and not can["can_make_icon"] and can["can_restart"]


@pytest.mark.parametrize("name", ["icon.png", "icon-mac.png", "icon.ico"])
def test_every_system_shows_her_face(name):
    # the mac's was once a black square, and no build complains about that
    icon = Image.open(ROOT / "desktop" / "build" / name).convert("RGBA").resize((64, 64))
    pixels = [icon.getpixel((x, y)) for x in range(64) for y in range(64)]
    red_hair = [1 for r, g, b, a in pixels if a == 255 and r > 90 and r > 2 * g and r > 2 * b]
    assert len(red_hair) > 64 * 64 / 10
