"""The console screen `bea` opens in a terminal.

It used to be log lines and nothing else: a person who is not a programmer had
no way to tell whether she was still starting or stuck, and no idea that the
thing to open was an address buried in the middle of them. The screen shows
the start step by step, the dashboard as a button, and the conversation; the
log is a tab away. These pin what it promises: it appears only where there is
a person at a terminal, it follows the engine without owning it, it gets out
of the way at the end, and it stops her the way ctrl+c does.
"""

import asyncio
import io
import logging
import threading
import time

import pytest
from textual import events

from src.core import lifecycle
from src.core.events import EventCategory, EventManager
from src.tui import snapshot as snap
from src.tui import wanted
from src.tui.logbridge import ConsoleCatcher, LineQueue, TakeOver, sniff
from src.utils.logger import get_logger


class Args:
    def __init__(self, **kw):
        self.no_tui = False
        self.web = True
        self.__dict__.update(kw)


class Tty(io.StringIO):
    def __init__(self, tty=True):
        super().__init__()
        self.tty = tty

    def isatty(self):
        return self.tty


# --- when it appears -------------------------------------------------------------


def test_it_appears_for_a_person_at_a_terminal(monkeypatch):
    monkeypatch.delenv("BEA_NO_TUI", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    assert wanted(Args(), Tty(), Tty())


def test_a_pipe_a_flag_or_the_environment_keeps_the_plain_log(monkeypatch):
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("BEA_NO_TUI", raising=False)
    # a container's logs, `bea | tee`, a service: nobody to show a screen to
    assert not wanted(Args(), Tty(), Tty(tty=False))
    assert not wanted(Args(), Tty(tty=False), Tty())
    assert not wanted(Args(no_tui=True), Tty(), Tty())
    monkeypatch.setenv("BEA_NO_TUI", "1")
    assert not wanted(Args(), Tty(), Tty())


def test_a_dumb_terminal_keeps_the_plain_log(monkeypatch):
    monkeypatch.delenv("BEA_NO_TUI", raising=False)
    monkeypatch.setenv("TERM", "dumb")
    assert not wanted(Args(), Tty(), Tty())


def test_the_flag_exists():
    from src.cli import parse_args
    assert parse_args(["--web", "--no-tui"]).no_tui is True
    assert parse_args([]).no_tui is False


# --- what it shows -----------------------------------------------------------------


def test_a_bind_on_every_interface_is_opened_on_this_machine():
    assert snap.browse_url("http://0.0.0.0:8000") == "http://localhost:8000"
    assert snap.browse_url("http://:::8000") == "http://localhost:8000"
    assert snap.browse_url("http://127.0.0.1:9000") == "http://127.0.0.1:9000"
    assert snap.browse_url(None) is None
    # only a bind on every interface has another address worth showing
    assert snap.network_url("http://127.0.0.1:8000") is None


def test_uptime_reads_like_a_person_wrote_it():
    assert snap.uptime(None) == "-"
    assert snap.uptime(100, now=142) == "42s"
    assert snap.uptime(0, now=3 * 60 + 5) == "3m 05s"
    assert snap.uptime(0, now=2 * 3600 + 60) == "2h 01m"
    assert snap.uptime(0, now=86400 * 2 + 3600) == "2d 1h"


def test_a_printed_line_that_names_its_level_is_shown_at_it():
    assert sniff("INFO:     Uvicorn running on http://x", 30) == (20, "Uvicorn running on http://x")
    assert sniff("2026-01-01 10:00:00.1 | ERROR    | lib:1 - broke", 20) == (40, "lib:1 - broke")
    assert sniff("just a line", 30) == (30, "just a line")


def test_a_snapshot_without_a_brain_is_still_a_snapshot():
    s = snap.collect(None)
    assert s.name == "Bea" and s.skills == []


# --- the terminal is borrowed, and given back --------------------------------------


def test_log_lines_go_to_the_screen_and_come_back_after():
    lines = LineQueue()
    takeover = TakeOver(lines)
    logger = get_logger("bea.test.console")
    before = list(logger.handlers)
    takeover.start()
    try:
        logger.info("on the screen")
        made_now = get_logger("bea.test.console.later")
        made_now.warning("so is this")
        print("and a stray print")
    finally:
        takeover.stop()
    got = [(line.name, line.message) for line in lines.drain()]
    assert ("bea.test.console", "on the screen") in got
    assert ("bea.test.console.later", "so is this") in got
    assert ("console", "and a stray print") in got
    assert logger.handlers == before
    # a logger first made while the screen was up writes to the terminal afterwards
    assert get_logger("bea.test.console.later").handlers


def test_a_progress_bar_is_one_line_not_a_hundred():
    lines = LineQueue()
    out = ConsoleCatcher(lines, "console")
    out.write("10%\r50%\r100%\n")
    assert [line.message for line in lines.drain()] == ["100%"]


# --- stopping ----------------------------------------------------------------------


def test_a_stop_is_run_on_the_engines_loop_not_the_callers():
    progress = lifecycle.Lifecycle()
    assert progress.request_stop() is False

    ran_on = []
    ready = threading.Event()

    def engine():
        async def main():
            stop = asyncio.Event()

            def stopper():
                ran_on.append(threading.current_thread().name)
                stop.set()

            progress.on_stop(stopper)
            ready.set()
            await stop.wait()

        asyncio.run(main())

    thread = threading.Thread(target=engine, name="engine")
    thread.start()
    assert ready.wait(5)
    assert progress.request_stop() is True
    thread.join(5)
    assert ran_on == ["engine"]
    assert progress.stopping


# --- the whole screen, against an engine that does what the real one reports -------


class Skill:
    def __init__(self, name, enabled, active):
        self.skill_name, self.enabled, self.active = name, enabled, active


class Registry:
    def toggleable(self):
        return [Skill("discord", True, True), Skill("minecraft", False, False)]


class Config:
    llm_provider = "openrouter"
    openrouter_model = "some/model"
    tts_provider = "kokoro"
    stt_provider = "faster_whisper"
    language = "it"
    persona = {"name": "Bea"}


class Brain:
    def __init__(self):
        self.config = Config()
        self.event_manager = EventManager()
        self.skill_registry = Registry()
        self.is_speaking = self.is_sleeping = False
        self.heard = []

    async def generate_response(self, text):
        self.heard.append(text)
        self.event_manager.publish(EventCategory.INPUT, "chat:ui", text, {"author": "owner"})
        self.event_manager.publish(EventCategory.OUTPUT, "consciousness", "hello to you")
        return "neutral", "hello to you", {}


def fake_engine(brain, steps_done):
    async def main(_args):
        progress = lifecycle.current
        for step, _label in lifecycle.STEPS:
            progress.reach(step)
            steps_done.append(step)
            if step == "body":
                progress.attach(brain)
            await asyncio.sleep(0.01)
        stop = asyncio.Event()
        progress.on_stop(stop.set)
        progress.ready("http://0.0.0.0:8123")
        get_logger("bea").info("she is up")
        brain.event_manager.publish(EventCategory.INPUT, "discord:1", "hi bea", {"author": "tommy"})
        await stop.wait()
        progress.closing()
        await asyncio.sleep(0.05)
    return main


async def until(pilot, shown, seconds=10):
    """The screen draws on its own clock, late on a busy machine: wait for it, not for a time.

    Says nothing when it never comes. The asserts that follow do, and name what is missing.
    """
    deadline = time.monotonic() + seconds
    while not shown() and time.monotonic() < deadline:
        await pilot.pause(0.05)


@pytest.mark.asyncio
async def test_the_screen_follows_her_start_carries_the_chat_and_stops_her():
    from src.tui.app import BeaConsole
    from src.tui.runner import EngineThread

    progress = lifecycle.reset()
    brain = Brain()
    steps = []
    engine = EngineThread(Args(), fake_engine(brain, steps), progress)
    app = BeaConsole(progress, web=True, engine=engine)
    async with app.run_test(size=(140, 40)) as pilot:
        deadline = time.monotonic() + 10
        while not progress.online and time.monotonic() < deadline:
            await pilot.pause(0.05)
        assert progress.online
        await until(pilot, lambda: any(line.message == "she is up" for line in app.log_kept)
                    and any("hi bea" in line.plain for line in app.feed_kept)
                    and not app.query_one("#open").disabled
                    and not app.query_one("#say").disabled)

        assert steps == [s for s, _ in lifecycle.STEPS]
        assert any("hi bea" in line.plain for line in app.feed_kept)
        assert any(line.message == "she is up" for line in app.log_kept)
        assert not app.query_one("#open").disabled

        # at once, not a moment later: the first letter typed after it would be lost
        app.action_write()
        assert app.focused is app.query_one("#say")
        app.action_leave_input()

        await pilot.press("w", "h", "e", "y", "enter")
        deadline = time.monotonic() + 5
        while not any("hello to you" in line.plain for line in app.feed_kept) \
                and time.monotonic() < deadline:
            await pilot.pause(0.05)
        assert brain.heard == ["hey"]

        # typed faster than the screen draws: every letter is kept, a `w` among them too
        await pilot.press("escape")
        for key in ("w", "w", "o", "w", "enter"):
            typed = events.Key(key, key if len(key) == 1 else None)
            typed.set_sender(app)
            app._driver.send_message(typed)
        await until(pilot, lambda: len(brain.heard) == 2)
        assert brain.heard == ["hey", "wow"]

        await pilot.press("escape", "q")
        # the screen closes itself once she has finished stopping
        deadline = time.monotonic() + 5
        while app.return_code is None and time.monotonic() < deadline:
            await pilot.pause(0.05)
    assert progress.stopped
    assert app.return_code == 0
    engine.join(5)
    assert not engine.is_alive()


@pytest.mark.asyncio
async def test_a_start_that_fails_stays_on_screen_to_be_read():
    from src.tui.app import BeaConsole
    from src.tui.runner import EngineThread

    async def broken(_args):
        progress = lifecycle.current
        progress.reach("config")
        progress.reach("mind")
        logging.getLogger("bea").error("No usable model for role 'mind'.")
        progress.fail("No usable model for role 'mind'.")

    progress = lifecycle.reset()
    engine = EngineThread(Args(), broken, progress)
    app = BeaConsole(progress, web=True, engine=engine)
    async with app.run_test(size=(140, 40)) as pilot:
        deadline = time.monotonic() + 5
        while not progress.stopped and time.monotonic() < deadline:
            await pilot.pause(0.05)
        await until(pilot, lambda: "No usable model" in str(app.query_one("#steps").render()))
        # the engine is gone, the screen is not: the reason is still there to read
        assert app.is_running
        steps = app.query_one("#steps").render()
        assert "No usable model" in str(steps)
        await pilot.press("q")
    assert app.return_code == 0
