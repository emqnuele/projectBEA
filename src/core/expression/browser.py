"""Her voice in a dashboard page, as an output the local route can be handed.

It answers to the same calls as `LocalPlayer` (play, mark, drained, flush), so
line order, the mouth, captions and direction written inside a line work the same
whether she is heard on the sound card or in a browser. The difference is who
keeps time: not a device ring but the page, which reports how many milliseconds
of each line it has actually played. Everything that has to match what the owner
hears fires off those reports.

A line is several pieces, so it is opened with `begin` and closed with `end`:
the page needs to know which pieces belong together to say how far it got.

A page can vanish in the middle of a sentence (a locked phone, a closed tab, a
frozen one) without saying so. Her turn must not wait for it: after a couple of
seconds without progress the line goes on against the clock, silently, and the
page loses her voice. It is not moved to the sound card, where the owner would
hear half of it twice or from the other end of the room.

Server to page: a binary `audio` frame (`wire.frame`, mono s16le at the rate in
its header), and the texts `end`, `stop`, `claimed`, `released`.
Page to server: `claim`, `release`, `playback`.

Everything here runs on the event loop; no method blocks on the socket.
"""

import asyncio
import json
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from src.core.events import EventCategory
from src.core.expression.pcm import to_int16, to_mono
from src.core.expression.player import as_playable
from src.core.expression.wire import RECENT_SECONDS, Utterance, frame
from src.utils import aio
from src.utils.logger import get_logger

logger = get_logger("bea.expression.browser")

# how long audio may be outstanding without the page getting any further through it
REPORT_TIMEOUT_S = 2.0

# how long an interruption waits to hear how far the page got
STOP_TIMEOUT_S = 1.0

# the next piece is asked for once this little is left unplayed
HANDOFF_MS = 500

# the page counts in samples and rounds: this close to the end is the end
TOLERANCE_MS = 60

# how many finished lines stay addressable, for a late report and for the echo guard
HISTORY = 8

# the page and this side round durations separately; a boundary may land a few ms apart
CUE_SLACK_MS = 5

# an offset no report reaches: such a cue fires when the line is over
_AT_END = 1 << 62


@dataclass
class _Cue:
    """Something to do when playback reaches `offset_ms` of a line."""

    offset_ms: int
    fire: Callable[[], None]
    # fired even if the line is stopped: somebody is waiting on it
    always: bool = False
    handle: Optional[asyncio.TimerHandle] = None


@dataclass
class _Line:
    record: Utterance
    page: Optional["_Page"]
    cues: List[_Cue] = field(default_factory=list)
    seq: int = 0
    ended: bool = False
    stopped: bool = False
    # set once nothing more of it will be heard, timed or reported
    finished: bool = False
    # the page is gone: the loop time at which offset 0 would have been heard
    clock_base: Optional[float] = None
    finish_handle: Optional[asyncio.TimerHandle] = None


class _Page:
    """One connected tab, and the single task that writes to its socket."""

    def __init__(self, ws, on_dead: Callable[[Any], None]):
        self.ws = ws
        self._on_dead = on_dead
        self._outbox: Deque[Tuple[str, Any, str]] = deque()
        self._ready = asyncio.Event()
        self._task = asyncio.create_task(self._write(), name="browser-voice-out")

    def send(self, message: Dict[str, Any]) -> None:
        self._put("text", json.dumps(message, separators=(",", ":")), "")

    def send_audio(self, data: bytes, utterance_id: str) -> None:
        self._put("bytes", data, utterance_id)

    def close_socket(self) -> None:
        self._put("close", None, "")

    def drop_audio(self, utterance_id: str) -> None:
        """Takes back what has not left yet of a line nobody should hear."""
        self._outbox = deque(item for item in self._outbox if item[2] != utterance_id)

    def forget(self) -> None:
        self._outbox.clear()
        if self._task is not asyncio.current_task():
            self._task.cancel()

    def _put(self, kind: str, payload: Any, utterance_id: str) -> None:
        self._outbox.append((kind, payload, utterance_id))
        self._ready.set()

    async def _write(self) -> None:
        try:
            while True:
                await self._ready.wait()
                self._ready.clear()
                while self._outbox:
                    kind, payload, _ = self._outbox.popleft()
                    if kind == "bytes":
                        await self.ws.send_bytes(payload)
                    elif kind == "text":
                        await self.ws.send_text(payload)
                    else:
                        await self.ws.close(code=1001)
                        return
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"the browser voice socket failed mid-send: {e}")
            self._on_dead(self.ws)


class BrowserVoice:
    """The dashboard page that asked to be where she is heard, if one did."""

    def __init__(self, event_manager=None, *, clock: Callable[[], float] = time.monotonic,
                 report_timeout_s: float = REPORT_TIMEOUT_S):
        self.event_manager = event_manager
        self._clock = clock
        self._report_timeout_s = report_timeout_s
        self._pages: Dict[Any, _Page] = {}
        self._holder: Optional[_Page] = None
        self._lines: "OrderedDict[str, _Line]" = OrderedDict()
        self._current: Optional[_Line] = None
        self._moved = asyncio.Event()
        self._progress_at = 0.0
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._watch: Optional[asyncio.Task] = None

    # --- the pages ----------------------------------------------------------

    @property
    def listening(self) -> bool:
        """A page holds her voice and said it can play it."""
        return self._holder is not None

    @property
    def device_name(self) -> Optional[str]:
        return "browser" if self.listening else None

    def attach(self, ws) -> None:
        self._pages[ws] = _Page(ws, self.detach)

    def detach(self, ws) -> None:
        page = self._pages.pop(ws, None)
        if page is None:
            return
        self._take_from(page, "the page closed")
        page.forget()

    def claim(self, ws) -> None:
        """The newest page to ask is the one that speaks."""
        page = self._pages.get(ws)
        if page is None:
            return
        old = self._holder
        if old is not None and old is not page:
            self._take_from(old, None)
            old.send({"type": "released"})
        self._holder = page
        page.send({"type": "claimed"})
        logger.info("a dashboard page took her voice")

    def release(self, ws) -> None:
        page = self._pages.get(ws)
        if page is None or page is not self._holder:
            return
        self._take_from(page, None)
        page.send({"type": "released"})

    def disconnect(self) -> None:
        """Closes every page's socket; the process is going down."""
        for page in list(self._pages.values()):
            page.close_socket()

    def on_message(self, ws, message: Any) -> None:
        """Folds one message from a page into the state. Never raises."""
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        if kind == "claim":
            self.claim(ws)
        elif kind == "release":
            self.release(ws)
        elif kind == "playback":
            self._on_playback(ws, message)

    # --- the output surface -------------------------------------------------

    def configure(self, **_settings) -> None:
        """Nothing to configure: the page owns its device and its buffer."""

    def prepare(self) -> None:
        """Nothing to open ahead of time: the page's audio is already running."""

    def begin(self, utterance_id: str, text: str = "") -> None:
        """What follows belongs to this line. Safe to repeat as the text grows."""
        self._loop = asyncio.get_running_loop()
        line = self._lines.get(utterance_id)
        if line is None:
            line = _Line(Utterance(id=utterance_id), self._holder)
            if line.page is None:
                self._to_clock(line)
            self._lines[utterance_id] = line
            self._trim()
        if len(text) > len(line.record.text):
            line.record.text = text
        if not line.finished:
            self._current = line

    async def play(self, audio, rate: int, on_heard: Optional[Callable[[], None]] = None) -> None:
        """Sends one piece and returns once the next should follow it.

        `on_heard` runs when the page reports reaching the piece. Cancelling the
        wait stops everything sent.
        """
        line = self._current
        data = as_playable(audio)
        if line is None or line.stopped or line.finished or data.size == 0:
            return
        pcm = to_int16(to_mono(data)).astype("<i2").tobytes()
        offset = line.record.sent_ms
        duration = round(len(pcm) / 2 * 1000 / int(rate))
        if line.clock_base is None and not self._outstanding():
            self._progress_at = self._clock()
        if line.clock_base is not None:
            self._keep_time(line)
        line.record.sent_ms += duration
        if on_heard is not None:
            self._cue(line, _Cue(offset, on_heard))
        if line.page is not None:
            line.page.send_audio(frame({"type": "audio", "utterance_id": line.record.id,
                                        "seq": line.seq, "sample_rate": int(rate)}, pcm),
                                 line.record.id)
            line.seq += 1
            self._watch_reports()
        try:
            while not (line.stopped or line.finished) and self._unplayed_ms(line) > HANDOFF_MS:
                await self._wait_for_movement()
        except asyncio.CancelledError:
            self.flush()
            raise

    def mark(self, fire: Callable[[], None]) -> None:
        """Runs `fire` when the page reaches the end of what has been sent."""
        line = self._current
        if line is None or line.finished or line.stopped:
            asyncio.get_running_loop().call_soon(fire)
            return
        self._cue(line, _Cue(line.record.sent_ms, fire))

    def end(self, utterance_id: str) -> None:
        """The last piece of the line has been sent."""
        line = self._lines.get(utterance_id)
        if line is None or line.ended or line.finished or line.stopped:
            return
        owed = self._outstanding()
        line.ended = True
        if line.record.sent_ms == 0:
            # nothing to hear, so no page will ever report on it
            self._finish(line, "done")
            return
        if line.clock_base is not None:
            self._finish_on_the_clock(line)
            return
        if line.page is not None:
            if not owed:
                self._progress_at = self._clock()
            line.page.send({"type": "end", "utterance_id": utterance_id})
            self._watch_reports()

    async def drained(self) -> None:
        """Returns when the owner has heard the end of everything sent, or it was stopped."""
        line = next((x for x in reversed(self._lines.values())
                     if x.record.sent_ms and not x.finished), None)
        if line is None or line.stopped:
            return
        done = asyncio.get_running_loop().create_future()

        def finish() -> None:
            if not done.done():
                done.set_result(None)

        # an ended line is over when the page says so; an open one when what was sent has been through
        self._cue(line, _Cue(_AT_END if line.ended else line.record.sent_ms, finish, always=True))
        await done

    def flush(self) -> None:
        """Stops her now, without waiting to hear how far she got."""
        self.begin_stop(ramp_ms=0)

    def begin_stop(self, ramp_ms: int = 200) -> Optional[Utterance]:
        """Tells the page to stop and returns the line it was playing.

        Synchronous on purpose: whoever interrupts must ask this before
        cancelling the line, or the record of how far it got is gone.
        """
        stopping = [x for x in self._lines.values() if not (x.finished or x.stopped)]
        heard_now: Optional[Utterance] = None
        for line in stopping:
            line.stopped = True
            if heard_now is None and line.record.sent_ms:
                heard_now = line.record
            if line.clock_base is not None:
                played = (self._now() - line.clock_base) * 1000
                line.record.played_ms = max(line.record.played_ms,
                                            min(line.record.sent_ms, max(0, round(played))))
            self._drop_cues(line)
            if line.page is not None and line.record.sent_ms:
                line.page.drop_audio(line.record.id)
                line.page.send({"type": "stop", "utterance_id": line.record.id, "ramp_ms": ramp_ms})
            else:
                self._finish(line, "stopped")
        self._moved.set()
        return heard_now

    async def settle(self, utterance: Optional[Utterance], timeout: float = STOP_TIMEOUT_S) -> Optional[Utterance]:
        """Waits for the page to say how far a stopped line got."""
        if utterance is None:
            return None
        try:
            await aio.wait_for(utterance.done.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            # no report is not proof she was heard: keep what was last known
            logger.debug(f"no playback report for {utterance.id}; not assuming it played")
            line = self._lines.get(utterance.id)
            if line is not None:
                self._finish(line, "stopped")
        return utterance

    async def stop(self, ramp_ms: int = 200, timeout: float = STOP_TIMEOUT_S) -> Optional[Utterance]:
        return await self.settle(self.begin_stop(ramp_ms), timeout)

    def close(self) -> None:
        """Stops everything on the way down. Quick, and needs no further loop turns."""
        self.flush()
        for line in self._lines.values():
            self._finish(line, "stopped")
        if self._watch is not None:
            self._watch.cancel()
            self._watch = None

    def recent_texts(self, within: float = RECENT_SECONDS) -> List[str]:
        """What she said through a page in the last few seconds, newest first."""
        now = time.monotonic()
        return [x.record.text for x in reversed(self._lines.values())
                if x.record.text and now - x.record.at <= within]

    # --- the page's reports -------------------------------------------------

    def _on_playback(self, ws, message: Dict[str, Any]) -> None:
        page = self._pages.get(ws)
        line = self._lines.get(str(message.get("utterance_id", "")))
        # only the page the line was sent to knows anything about it
        if page is None or line is None or line.finished or line.page is not page:
            return
        try:
            played = int(message.get("played_ms") or 0)
        except (TypeError, ValueError, OverflowError):
            return
        state = message.get("state")
        if state not in ("playing", "done", "stopped"):
            return
        if state == "done" and not (line.ended or line.stopped):
            # more of it is still coming: the page only caught up with what it has
            state = "playing"
        record = line.record
        played = max(record.played_ms, min(played, record.sent_ms))
        if played > record.played_ms or record.state == "pending" or state != "playing":
            self._progress_at = self._clock()
        record.played_ms = played
        record.state = state
        self._moved.set()
        if state == "playing":
            if not line.stopped:
                self._fire_up_to(line, played)
            return
        if state == "done" and not line.stopped:
            record.played_ms = record.sent_ms
        self._finish(line, state)

    # --- cues ---------------------------------------------------------------

    def _cue(self, line: _Line, cue: _Cue) -> None:
        line.cues.append(cue)
        if line.clock_base is not None:
            self._arm(line, cue)
        elif line.record.state == "playing" and cue.offset_ms <= line.record.played_ms:
            asyncio.get_running_loop().call_soon(self._fire, line, cue)

    def _fire_up_to(self, line: _Line, played_ms: int) -> None:
        for cue in [c for c in line.cues if c.offset_ms <= played_ms + CUE_SLACK_MS]:
            self._fire(line, cue)

    def _fire(self, line: _Line, cue: _Cue) -> None:
        if cue not in line.cues:
            return
        line.cues.remove(cue)
        try:
            cue.fire()
        except Exception as e:
            logger.debug(f"a cue on her line failed: {e}")

    def _drop_cues(self, line: _Line) -> None:
        """Discards what was only decoration; wakes whoever was waiting."""
        cues, line.cues = line.cues, []
        for cue in cues:
            if cue.handle is not None:
                cue.handle.cancel()
            if cue.always:
                try:
                    cue.fire()
                except Exception as e:
                    logger.debug(f"a cue on her line failed: {e}")

    def _finish(self, line: _Line, state: str) -> None:
        if line.finished:
            return
        line.finished = True
        if line.finish_handle is not None:
            line.finish_handle.cancel()
        line.record.state = state
        if state == "done" and not line.stopped:
            for cue in sorted(line.cues, key=lambda c: c.offset_ms):
                if cue.handle is not None:
                    cue.handle.cancel()
                self._fire(line, cue)
        self._drop_cues(line)
        line.record.done.set()
        if self._current is line:
            self._current = None
        self._moved.set()

    # --- without a page -------------------------------------------------------

    def _now(self) -> float:
        # kept from `begin`, so a close on the way down needs no running loop
        assert self._loop is not None
        return self._loop.time()

    def _clock_end(self, besides: Optional[_Line] = None) -> float:
        """When everything already running on the clock will have been through."""
        ends = [x.clock_base + x.record.sent_ms / 1000 for x in self._lines.values()
                if x is not besides and x.clock_base is not None and not x.finished]
        return max([self._now(), *ends])

    def _to_clock(self, line: _Line) -> None:
        """The rest of this line happens against the clock, unheard."""
        line.page = None
        line.clock_base = self._clock_end(besides=line) - line.record.played_ms / 1000
        for cue in list(line.cues):
            self._arm(line, cue)
        if line.ended:
            self._finish_on_the_clock(line)

    def _keep_time(self, line: _Line) -> None:
        """A piece made late starts now, not in the past."""
        assert line.clock_base is not None
        start = self._clock_end(besides=line)
        line.clock_base = max(line.clock_base, start - line.record.sent_ms / 1000)

    def _arm(self, line: _Line, cue: _Cue) -> None:
        assert line.clock_base is not None
        # a cue past the end belongs to the end
        offset = min(cue.offset_ms, line.record.sent_ms)
        delay = max(0.0, line.clock_base + offset / 1000 - self._now())
        cue.handle = asyncio.get_running_loop().call_later(delay, self._fire, line, cue)

    def _finish_on_the_clock(self, line: _Line) -> None:
        assert line.clock_base is not None
        delay = max(0.0, line.clock_base + line.record.sent_ms / 1000 - self._now())
        line.finish_handle = asyncio.get_running_loop().call_later(delay, self._finish, line, "done")

    def _unplayed_ms(self, line: _Line) -> float:
        if line.clock_base is not None:
            return (line.clock_base + line.record.sent_ms / 1000 - self._now()) * 1000
        return sum(x.record.sent_ms - x.record.played_ms for x in self._lines.values()
                   if x.page is not None and not (x.finished or x.stopped))

    async def _wait_for_movement(self) -> None:
        self._moved.clear()
        try:
            await aio.wait_for(self._moved.wait(), 0.05)
        except asyncio.TimeoutError:
            pass

    # --- losing a page --------------------------------------------------------

    def _take_from(self, page: _Page, lost: Optional[str]) -> None:
        """The page no longer speaks for her. `lost` says why, when it did not choose to."""
        if self._holder is page:
            self._holder = None
        orphans = [x for x in self._lines.values() if x.page is page and not x.finished]
        for line in orphans:
            if line.stopped:
                line.page = None
                self._finish(line, "stopped")
            else:
                self._to_clock(line)
        self._moved.set()
        if lost and orphans:
            logger.warning(f"her voice was lost mid-line ({lost}); the rest of it is not heard")
            if self.event_manager is not None:
                self.event_manager.publish(
                    EventCategory.ERROR, "browser_voice",
                    f"The page playing her voice was lost mid-line: {lost}.")

    def _outstanding(self) -> bool:
        """Whether a page owes a report."""
        return any(
            x.page is not None and not (x.finished or x.stopped)
            and (x.ended or x.record.sent_ms - x.record.played_ms > TOLERANCE_MS)
            for x in self._lines.values())

    def _watch_reports(self) -> None:
        if self._watch is None or self._watch.done():
            self._watch = asyncio.create_task(self._watchdog(), name="browser-voice-watch")

    async def _watchdog(self) -> None:
        tick = max(0.01, min(0.25, self._report_timeout_s / 4))
        while self._outstanding():
            await asyncio.sleep(tick)
            page = self._holder
            if page is None or not self._outstanding():
                continue
            if self._clock() - self._progress_at > self._report_timeout_s:
                self._take_from(page, "it stopped reporting")
                page.send({"type": "released"})

    def _trim(self) -> None:
        finished = [key for key, line in self._lines.items() if line.finished]
        for key in finished[:max(0, len(self._lines) - HISTORY)]:
            del self._lines[key]
