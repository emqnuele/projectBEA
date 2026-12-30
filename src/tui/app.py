"""The console screen: what `bea` shows in a terminal instead of a wall of log lines.

Left, the things a person looks for first: where the dashboard is (one key or
one click away), how the start is going, how she is, what she runs on and
which skills are up. Right, what is happening: the conversation as she reads
and answers it, and the full log behind a tab. At the bottom, a line to write
to her.

The engine runs on a thread of its own (see `runner`), so a model loading for
ten seconds never freezes this screen. Everything here reads the engine from
the outside: `lifecycle` for the start and the stop, a snapshot every two
seconds for the panels, the event stream for the feed.
"""

import asyncio
import os
import sys
import time
import webbrowser
from collections import deque
from datetime import datetime
from typing import Any, Deque, Dict, Optional

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.theme import Theme
from textual.widgets import Button, Footer, Input, RichLog, Static, TabbedContent, TabPane

from src.core.lifecycle import STEPS, Lifecycle
from src.tui import snapshot as snap
from src.tui.logbridge import LineQueue, LogLine, TakeOver

ACCENT = "#ff5f6d"

THEME = Theme(
    name="bea",
    primary=ACCENT,
    secondary="#c9243a",
    accent="#ff8a94",
    foreground="#ededf0",
    background="#111114",
    surface="#18181d",
    panel="#202027",
    success="#4ade80",
    warning="#facc15",
    error="#f87171",
    dark=True,
)

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

# the log tab's filter, cycled with `f`
LEVELS = ((0, "everything"), (20, "info and up"), (30, "warnings and errors"), (40, "errors only"))

# lines the log tab keeps to re-filter from
LOG_KEPT = 3000
FEED_KEPT = 1500

# an event that arrives this often and says nothing a person needs is kept off the feed
QUIET_SOURCES = ("tts", "attention")


def _clock(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M:%S")


def _short(name: str) -> str:
    if name.startswith("bea."):
        return name[4:]
    if name.startswith("uvicorn"):
        return "web"
    return name


def _surface(source: str) -> str:
    """`discord:123` reads as discord; the dashboard's own chat reads as you."""
    if source.startswith("chat:ui") or source in ("dashboard", "ui"):
        return "dashboard"
    return source.split(":", 1)[0] or source


def can_open_browser() -> bool:
    """A terminal with no desktop would open a text browser on top of this screen."""
    if sys.platform.startswith(("win", "darwin")):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _signed_in(url: str) -> str:
    """The address with the ticket that opens it, on a machine that has no password yet."""
    from src.web.security import gate

    return gate.current().address(url)


class Card(Vertical):
    """A titled box on the left."""

    def __init__(self, title: str, *children, **kwargs) -> None:
        super().__init__(*children, **kwargs)
        self.border_title = title


class BeaConsole(App):
    CSS_PATH = "app.tcss"
    TITLE = "ProjectBEA"
    ENABLE_COMMAND_PALETTE = False

    BINDINGS = [
        Binding("d", "open_dashboard", "Dashboard"),
        Binding("c", "copy_link", "Copy link"),
        Binding("a", "show_tab('activity')", "Activity"),
        Binding("l", "show_tab('log')", "Log"),
        Binding("t", "toggle_thoughts", "Thoughts"),
        Binding("f", "cycle_level", "Log filter"),
        # priority: run before the next key is handed out, or letters typed fast after it are lost
        Binding("w", "write", "Write to her", priority=True),
        Binding("escape", "leave_input", "Stop writing"),
        Binding("q", "quit_bea", "Quit"),
        Binding("ctrl+c", "quit_bea", "Quit", show=False, priority=True),
        Binding("ctrl+q", "quit_bea", "Quit", show=False, priority=True),
    ]

    def __init__(self, progress: Lifecycle, *, web: bool, lines: Optional[LineQueue] = None,
                 engine: Any = None) -> None:
        super().__init__()
        self.progress = progress
        self.web = web
        self.lines = lines or LineQueue()
        self.takeover = TakeOver(self.lines)
        self.engine = engine
        self.snapshot = snap.Snapshot()
        self.log_kept: Deque[LogLine] = deque(maxlen=LOG_KEPT)
        # what the feed shows, to lay it out again at a new width
        self.feed_kept: Deque[Text] = deque(maxlen=FEED_KEPT)
        self._relayout: Any = None
        self.level_index = 1
        self.show_thoughts = True
        self.events_queue: Optional["asyncio.Queue[Dict[str, Any]]"] = None
        self.subscribed_to: Any = None
        self.typing = False
        self.quit_asked_at: Optional[float] = None
        # asked to quit between the brain being built and the way to stop it being there
        self.stop_pending = False
        self.announced_online = False
        self.tick = 0
        self.feed_empty = True
        self.closed = False
        # set once the screen is on its way out: the timers still due find nothing to draw on
        self.leaving = False
        self._shown: Dict[str, Text] = {}

    # --- layout ----------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Static(id="top")
        with Horizontal(id="body"):
            with VerticalScroll(id="side"):
                with Card("Dashboard", id="dash"):
                    yield Static(id="dash-url")
                    with Horizontal(id="dash-buttons"):
                        yield Button("Open dashboard", id="open", variant="primary")
                        yield Button("Copy link", id="copy")
                    yield Static(id="dash-note")
                yield Card("Starting up", Static(id="steps"), id="start")
                yield Card("Status", Static(id="status"), id="status-card")
                yield Card("Running on", Static(id="engine"), id="engine-card")
                yield Card("Skills", Static(id="skills"), id="skills-card")
            with Vertical(id="main"):
                with TabbedContent(initial="activity", id="tabs"):
                    with TabPane("Activity", id="activity"):
                        yield RichLog(id="feed", wrap=True, markup=False, highlight=False,
                                      max_lines=FEED_KEPT, auto_scroll=True, min_width=20)
                    with TabPane("Log", id="log"):
                        yield Static(id="log-bar")
                        yield RichLog(id="logs", wrap=True, markup=False, highlight=False,
                                      max_lines=LOG_KEPT, auto_scroll=True, min_width=20)
                yield Input(placeholder="Write to her here and press Enter", id="say",
                            disabled=True)
        yield Footer()

    def on_mount(self) -> None:
        self.register_theme(THEME)
        self.theme = "bea"
        # after the app took the terminal: from here a log line is a line on screen
        self.takeover.start()
        self.query_one("#status-card").display = False
        self.query_one("#say", Input).border_title = "Chat"
        # once laid out: the feed wraps a line at the width it has when it is written
        self.call_after_refresh(self._welcome)
        self._render_log_bar()
        self.set_interval(0.1, self._fast_tick)
        self.set_interval(2.0, self._refresh_snapshot)
        self.set_interval(1.0, self.takeover.sweep)
        self._fast_tick()
        self._refresh_snapshot()
        if self.engine is not None:
            self.engine.start()

    def check_action(self, action: str, parameters: "tuple[object, ...]") -> Optional[bool]:
        # `escape` is only worth a place in the footer while writing to her
        if action == "leave_input":
            return isinstance(self.focused, Input)
        # while writing to her, `w` is a letter like the others
        if action == "write":
            return not isinstance(self.focused, Input)
        return True

    def on_resize(self) -> None:
        width = self.size.width
        self.screen.set_class(width < 110, "narrow")
        self.screen.set_class(width < 76, "tiny")
        # a line is wrapped once, when written: a new width means writing them again
        if self._relayout is not None:
            self._relayout.stop()
        self._relayout = self.set_timer(0.2, self._relayout_text)

    def _relayout_text(self) -> None:
        self._relayout = None
        feed = self.query_one("#feed", RichLog)
        feed.clear()
        for line in self.feed_kept:
            feed.write(line)
        self._rerender_logs()

    def _write_feed(self, line: Text) -> None:
        self.feed_kept.append(line)
        self.query_one("#feed", RichLog).write(line)

    def _show(self, selector: str, text: Text) -> None:
        """Redraws a panel only when what it says changed: the engine shares the GIL with this."""
        if self._shown.get(selector) == text:
            return
        self._shown[selector] = text
        self.query_one(selector, Static).update(text)

    def _leave(self, code: int) -> None:
        self.leaving = True
        self.exit(return_code=code)

    def release_terminal(self) -> None:
        if not self.closed:
            self.closed = True
            self.takeover.stop()

    def on_unmount(self) -> None:
        self.release_terminal()

    # --- the feed --------------------------------------------------------------

    def _welcome(self) -> None:
        text = Text()
        text.append("Welcome.\n", style=f"bold {ACCENT}")
        text.append("What she reads and what she says will show up here as it happens.\n", style="dim")
        if self.web:
            text.append("Set her up, read her memory and change her settings from the dashboard: "
                        "press ", style="dim")
            text.append("D", style=f"bold {ACCENT}")
            text.append(" or click the button on the left once it is ready.\n", style="dim")
        else:
            text.append("The dashboard is off in this mode. To have it, quit and start with ",
                        style="dim")
            text.append("uv run bea --web", style="bold")
            text.append(".\n", style="dim")
        text.append("Press ", style="dim")
        text.append("W", style=f"bold {ACCENT}")
        text.append(" to write to her, ", style="dim")
        text.append("L", style=f"bold {ACCENT}")
        text.append(" for the full log, ", style="dim")
        text.append("Q", style=f"bold {ACCENT}")
        text.append(" to quit.", style="dim")
        self._write_feed(text)

    def _feed_line(self, event: Dict[str, Any]) -> Optional[Text]:
        category = event.get("category", "")
        source = str(event.get("source", ""))
        message = str(event.get("message", "")).strip()
        meta = event.get("metadata") or {}
        if not message or source in QUIET_SOURCES:
            return None
        line = Text()
        line.append(_clock(event.get("timestamp") or time.time()) + "  ", style="dim")
        if category == "input":
            author = meta.get("author") or "someone"
            line.append(str(author), style="bold #8ab4ff")
            line.append(f"  {_surface(source)}", style="dim italic")
            line.append("\n  " + message)
        elif category == "output":
            line.append(self.snapshot.name, style=f"bold {ACCENT}")
            mood = meta.get("mood")
            if mood and mood != "neutral":
                line.append(f"  {mood}", style="dim italic")
            line.append("\n  " + message)
        elif category == "thought":
            if not self.show_thoughts:
                return None
            line.append("thinking  ", style="dim italic")
            line.append(message, style="dim italic")
        elif category == "error":
            line.append("problem  ", style="bold red")
            line.append(message, style="red")
        elif category == "tool":
            line.append("did  ", style="dim")
            line.append(message, style="dim")
        else:
            line.append(f"{_surface(source)}  ", style="dim")
            line.append(message, style="dim")
        return line

    def _subscribe(self) -> None:
        brain = self.progress.brain
        events = getattr(brain, "event_manager", None)
        if events is None or self.subscribed_to is events:
            return
        self.subscribed_to = events
        # on this loop: the engine hands each event across with call_soon_threadsafe
        self.events_queue = events.subscribe(backlog=30)
        self._read_events(self.events_queue)

    @work(exclusive=True, group="events")
    async def _read_events(self, queue: "asyncio.Queue[Dict[str, Any]]") -> None:
        while True:
            event = await queue.get()
            if event.get("shutdown"):
                return
            if "live" in event:
                data = event.get("data") or {}
                if event["live"] == "talk":
                    phase = data.get("phase")
                    self.typing = phase == "writing"
                continue
            line = self._feed_line(event)
            if line is not None:
                if self.feed_empty:
                    self.feed_empty = False
                    self._write_feed(Text(""))
                self._write_feed(line)

    # --- the log ----------------------------------------------------------------

    def _log_text(self, line: LogLine) -> Text:
        text = Text()
        text.append(_clock(line.created) + " ", style="dim")
        if line.level >= 40:
            text.append("ERROR ", style="bold red")
            body = "red"
        elif line.level >= 30:
            text.append("WARN  ", style="bold yellow")
            body = "yellow"
        elif line.level >= 20:
            text.append("INFO  ", style="cyan")
            body = ""
        else:
            text.append("DEBUG ", style="dim")
            body = "dim"
        text.append(f"{_short(line.name)[:12]:<12} ", style="dim")
        text.append(line.message, style=body)
        return text

    def _render_log_bar(self) -> None:
        level, label = LEVELS[self.level_index]
        bar = Text()
        bar.append(" Showing ", style="dim")
        bar.append(label, style=f"bold {ACCENT}")
        bar.append("   press F to change", style="dim")
        self.query_one("#log-bar", Static).update(bar)

    def _drain_logs(self) -> None:
        fresh = self.lines.drain()
        if not fresh:
            return
        level = LEVELS[self.level_index][0]
        logs = self.query_one("#logs", RichLog)
        for line in fresh:
            self.log_kept.append(line)
            if line.level >= level:
                logs.write(self._log_text(line))
            # an error that stops her start is shown where people look first
            if line.level >= 40 and not self.progress.online and not self.progress.stopping:
                self.notify(line.message.splitlines()[0][:300], title="Problem",
                            severity="error", timeout=12)

    def _rerender_logs(self) -> None:
        level = LEVELS[self.level_index][0]
        logs = self.query_one("#logs", RichLog)
        logs.clear()
        for line in self.log_kept:
            if line.level >= level:
                logs.write(self._log_text(line))

    # --- the panels -------------------------------------------------------------

    def _state(self) -> "tuple[str, str]":
        p = self.progress
        if p.error and not p.online:
            return "Could not start", "red"
        if p.stopped:
            return "Stopped", "red"
        if p.stopping:
            return "Closing", "yellow"
        if not p.online:
            return "Starting", "yellow"
        if self.snapshot.moving_memory:
            return "Moving her memory", "#a78bfa"
        if self.snapshot.sleeping:
            return "Asleep", "#a78bfa"
        if self.snapshot.speaking:
            return "Speaking", ACCENT
        if self.typing:
            return "Writing", ACCENT
        return "Online", "green"

    def _render_top(self) -> None:
        label, color = self._state()
        top = Text()
        top.append(" ◆ ", style=f"bold {ACCENT}")
        top.append(self.snapshot.name.upper(), style="bold")
        if self.snapshot.version:
            top.append(f"  v{self.snapshot.version}", style="dim")
        top.append("    ")
        busy = label in ("Starting", "Closing")
        dot = SPINNER[self.tick % len(SPINNER)] if busy else "●"
        top.append(f"{dot} {label}", style=f"bold {color}")
        if self.progress.online:
            top.append(f"   up {snap.uptime(self.progress.online_at)}", style="dim")
        url = snap.browse_url(self.progress.url)
        if url and self.progress.online:
            top.append("    dashboard ", style="dim")
            top.append(url, style=f"underline {ACCENT} link {url}")
        self._show("#top", top)

    def _render_steps(self) -> None:
        p = self.progress
        steps = [s for s in STEPS if self.web or s[0] != "server"]
        keys = [s[0] for s in steps]
        at = keys.index(p.step) if p.step in keys else -1
        text = Text()
        for i, (_key, label) in enumerate(steps):
            if p.online or i < at:
                text.append("  ✓ ", style="green")
                text.append(label + "\n")
            elif i == at and p.error:
                text.append("  ✗ ", style="bold red")
                text.append(label + "\n", style="red")
            elif i == at:
                text.append(f"  {SPINNER[self.tick % len(SPINNER)]} ", style=f"bold {ACCENT}")
                text.append(label + "…\n", style="bold")
            else:
                text.append("  ○ ", style="dim")
                text.append(label + "\n", style="dim")
        if p.error:
            text.append("\n")
            text.append(p.error[:400], style="red")
            text.append("\n\nThe Log tab (L) says more. To fix her settings run ", style="dim")
            text.append("uv run bea --setup", style="bold")
            text.append(", or ", style="dim")
            text.append("uv run bea --doctor", style="bold")
            text.append(" to see what is missing. Q closes this screen.", style="dim")
        elif not p.online and at >= 1:
            text.append("\nThe first start can take a few minutes:\nmodels are being downloaded.",
                        style="dim")
        self._show("#steps", text)
        started = p.online or (p.stopping and p.brain is not None)
        self.query_one("#start").display = not started or bool(p.error)
        self.query_one("#status-card").display = started and not p.error
        # what she runs on is only known once she exists
        for card in ("#engine-card", "#skills-card"):
            self.query_one(card).display = p.brain is not None

    def _render_dashboard(self) -> None:
        url_widget = self.query_one("#dash-url", Static)
        note = self.query_one("#dash-note", Static)
        open_button = self.query_one("#open", Button)
        copy_button = self.query_one("#copy", Button)
        if not self.web:
            url_widget.update(Text("Off in this mode", style="dim"))
            note.update(Text.assemble(("To manage her from the browser, quit (Q) and start with ",
                                       "dim"), ("uv run bea --web", "bold")))
            open_button.disabled = copy_button.disabled = True
            note.display = True
            return
        url = snap.browse_url(self.progress.url)
        if self.progress.error and not self.progress.online:
            url_widget.update(Text("Not available: she did not start.", style="dim"))
            note.display = False
            open_button.disabled = copy_button.disabled = True
            return
        if not (url and self.progress.online):
            url_widget.update(Text("Getting it ready…", style="dim"))
            note.display = False
            open_button.disabled = copy_button.disabled = True
            return
        open_button.disabled = copy_button.disabled = False
        link = Text(url, style=f"bold underline {ACCENT}")
        link.stylize(f"link {url}")
        url_widget.update(link)
        lines = Text()
        lines.append("\n")
        if self.snapshot.frontend_missing:
            lines.append("The dashboard pages are not installed yet. Quit and run ", style="yellow")
            lines.append("uv run bea --install-node", style="bold")
            lines.append(" once (it needs Node 20+).\n", style="yellow")
        if self.snapshot.setup_code:
            lines.append("First time? Create your account with this setup code: ", style="dim")
            lines.append(self.snapshot.setup_code + "\n", style=f"bold {ACCENT}")
        elif self.snapshot.needs_account:
            lines.append("No account yet: open it and create one.\n", style="dim")
        other = snap.network_url(self.progress.url)
        if other:
            lines.append("From another device: ", style="dim")
            lines.append(other + "\n")
        if not can_open_browser():
            lines.append("No desktop here: open the link from your own computer's browser.",
                         style="dim")
        lines.rstrip()
        note.update(lines)
        note.display = bool(lines.plain.strip())

    def _render_status(self) -> None:
        s = self.snapshot
        label, color = self._state()
        rows = Text()

        def row(key: str, value: Any, style: str = "") -> None:
            rows.append(f"{key:<10}", style="dim")
            rows.append(f"{value}\n", style=style)

        row("State", f"● {label}", f"bold {color}")
        row("Up for", snap.uptime(self.progress.online_at))
        row("Chat", f"{s.session_messages} messages")
        if s.memory:
            row("Knows", f"{s.memory.get('people', 0)} people")
            row("Memories", f"{s.memory.get('memories', 0)} kept")
        row("Uses", f"{s.cpu:.0f}% CPU · {s.ram_mb:,.0f} MB")
        rows.rstrip()
        self._show("#status", rows)

    def _render_engine(self) -> None:
        s = self.snapshot
        rows = Text()

        def row(key: str, value: str, style: str = "") -> None:
            rows.append(f"{key:<8}", style="dim")
            rows.append(f"{value or '-'}\n", style=style)

        row("Mind", s.model or s.provider)
        if s.model:
            row("", f"via {s.provider}", "dim")
        row("Voice", s.voice)
        row("Ears", s.ears)
        if s.language:
            row("Speaks", s.language)
        row("OBS", "connected" if s.obs else "not connected", "" if s.obs else "dim")
        rows.rstrip()
        self._show("#engine", rows)

    def _render_skills(self) -> None:
        rows = Text()
        if not self.snapshot.skills:
            rows.append("None yet", style="dim")
        for skill in self.snapshot.skills:
            if skill.active:
                rows.append("● ", style="green")
                rows.append(f"{skill.name}\n")
            elif skill.enabled:
                rows.append("◐ ", style="yellow")
                rows.append(f"{skill.name}", style="")
                rows.append("  starting\n", style="dim")
            else:
                rows.append("○ ", style="dim")
                rows.append(f"{skill.name}\n", style="dim")
        if self.snapshot.skills and self.web:
            rows.append("\nTurn them on and off in the dashboard.", style="dim")
        rows.rstrip()
        self._show("#skills", rows)

    def _fast_tick(self) -> None:
        if self.leaving:
            return
        try:
            self._draw_tick()
        except NoMatches:
            pass  # the screen is closing under the timer

    def _draw_tick(self) -> None:
        self.tick += 1
        self._drain_logs()
        if self.progress.brain is not None:
            self._subscribe()
        self._render_top()
        if self.tick % 2 == 0:
            self._render_steps()
            self._render_dashboard()
        if self.tick % 10 == 0 and self.progress.online:
            self._render_status()
        say = self.query_one("#say", Input)
        writable = self.progress.online and self.progress.brain is not None
        if say.disabled == writable:
            say.disabled = not writable
        say.border_subtitle = f"{self.snapshot.name} is writing…" if self.typing else ""
        if self.progress.online and not self.announced_online:
            self.announced_online = True
            self._went_online()
        if self.stop_pending and self.progress.request_stop():
            self.stop_pending = False
        if self.progress.stopped:
            self._engine_finished()

    def _went_online(self) -> None:
        if self.web and self.progress.url:
            self.notify(f"Press D to open the dashboard: {snap.browse_url(self.progress.url)}",
                        title=f"{self.snapshot.name} is online", timeout=10)
        else:
            self.notify("Write to her in the box at the bottom.",
                        title=f"{self.snapshot.name} is online", timeout=8)

    def _engine_finished(self) -> None:
        # a stop someone asked for closes the screen; one nobody asked for stays up to be read
        if self.quit_asked_at is not None:
            self._leave(0)

    def _refresh_snapshot(self) -> None:
        self._collect()

    @work(thread=True, exclusive=True, group="snapshot")
    def _collect(self) -> None:
        result = snap.collect(self.progress.brain, web=self.web)
        self.call_from_thread(self._apply_snapshot, result)

    def _apply_snapshot(self, result: snap.Snapshot) -> None:
        self.snapshot = result
        if self.leaving:
            return
        self._render_status()
        self._render_engine()
        self._render_skills()
        self._render_dashboard()
        self.title = f"{result.name} · ProjectBEA"

    # --- actions ----------------------------------------------------------------

    @on(Button.Pressed, "#open")
    def _open_pressed(self) -> None:
        self.action_open_dashboard()

    @on(Button.Pressed, "#copy")
    def _copy_pressed(self) -> None:
        self.action_copy_link()

    def action_open_dashboard(self) -> None:
        if not self.web:
            self.notify("The dashboard is off in this mode. Quit and start with: uv run bea --web",
                        severity="warning", timeout=8)
            return
        url = snap.browse_url(self.progress.url)
        if not (url and self.progress.online):
            self.notify("The dashboard is not ready yet: it opens as soon as she is up.",
                        severity="warning")
            return
        link = _signed_in(url)
        if not can_open_browser():
            self.copy_to_clipboard(link)
            self.notify(f"No desktop to open a browser on. The link is copied: {url}", timeout=10)
            return
        self._open_browser(link)
        self.notify(f"Opening {url} in your browser", timeout=4)

    @work(thread=True, group="browser")
    def _open_browser(self, url: str) -> None:
        try:
            opened = webbrowser.open(url, new=2)
        except Exception:
            opened = False
        if not opened:
            self.call_from_thread(self.notify, f"Could not open a browser. Go to {url}",
                                  severity="warning", timeout=10)

    def action_copy_link(self) -> None:
        url = snap.browse_url(self.progress.url)
        if not (self.web and url):
            self.notify("There is no dashboard link yet.", severity="warning")
            return
        self.copy_to_clipboard(_signed_in(url))
        self.notify(f"Copied {url}", timeout=4)

    def action_show_tab(self, tab: str) -> None:
        self.query_one("#tabs", TabbedContent).active = tab

    def action_toggle_thoughts(self) -> None:
        self.show_thoughts = not self.show_thoughts
        self.notify("Her thoughts are shown in the feed" if self.show_thoughts
                    else "Her thoughts are hidden from the feed", timeout=3)

    def action_cycle_level(self) -> None:
        self.level_index = (self.level_index + 1) % len(LEVELS)
        self._render_log_bar()
        self._rerender_logs()
        self.action_show_tab("log")

    def action_write(self) -> None:
        say = self.query_one("#say", Input)
        if say.disabled:
            self.notify("You can write to her once she is up.", severity="warning")
            return
        # `say.focus()` waits for the next turn of the loop, and a letter typed before it is lost
        self.set_focus(say)

    def action_leave_input(self) -> None:
        self.set_focus(None)

    @on(Input.Submitted, "#say")
    def _said(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        event.input.value = ""
        if text:
            self._send(text)

    @work(group="send")
    async def _send(self, text: str) -> None:
        brain, loop = self.progress.brain, self.progress.loop
        if brain is None or loop is None or loop.is_closed():
            self.notify("She is not listening yet.", severity="warning")
            return
        try:
            future = asyncio.run_coroutine_threadsafe(brain.generate_response(text), loop)
            await asyncio.wrap_future(future)
        except Exception as e:
            self.notify(f"That did not reach her: {e}", severity="error")

    def action_quit_bea(self) -> None:
        p = self.progress
        if p.stopped or (p.error and not p.online):
            self._leave(0)
            return
        now = time.monotonic()
        if self.quit_asked_at is not None:
            if now - self.quit_asked_at < 0.6:
                return  # a key held down is one press
            self.notify("Closing without waiting.", severity="warning")
            p.request_stop()
            self._leave(130)
            return
        self.quit_asked_at = now
        if p.request_stop():
            self.notify("Saving what she learned and closing. Press Q again to close at once.",
                        title="Closing", timeout=30)
        elif p.brain is None:
            # still loading: there is nothing to save yet
            self._leave(0)
        else:
            # her skills may be starting: they are stopped properly as soon as they can be
            self.stop_pending = True
            self.notify("Closing as soon as she has finished starting. Press Q again to close at once.",
                        title="Closing", timeout=30)
