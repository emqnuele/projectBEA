"""The live audio link to the bot: the only way sound reaches a call.

Before this, audio could only leave the brain as the return value of an HTTP
request the bot had made — so Bea could answer, and nothing else. She could not
speak into a silence, could not react to something she overheard, and a turn
that said two sentences delivered only the first one to the room.

This is the missing pipe, and it is deliberately dumb: it moves frames and
reports what was actually played. Every decision — whether to speak, when to
stop, what to say — stays above it.

Wire format, brain -> bot (frames as in `expression/wire.py`):
  binary  one frame of header and pcm
  text    {"type": "stop" | "duck" | "cancel" | "calls" | "manners", ...}

bot -> brain:
  text    {"type": "joined" | "left" | "members" | "playback" | "hearing", ...}
"""

import asyncio
import json
import re
import time
from collections import OrderedDict
from typing import Any, Callable, Collection, Dict, List, Optional, Set

from src.core.expression.pcm import duration_ms
from src.core.expression.wire import RECENT_SECONDS, Utterance, frame, unframe
from src.core.floor.manners import CROWD, MANNERS, NATURAL, Manners, is_crowd
from src.utils import aio
from src.utils.logger import get_logger

__all__ = ["Utterance", "VoiceChannel", "frame", "unframe"]

logger = get_logger("bea.skills.voice.channel")

# how many finished utterances stay addressable for a late playback report
HISTORY = 8

# how long somebody can be believed to be talking without the bot saying they
# stopped. Past the longest turn the bot sends, so only a lost message hits it.
TALKING_MAX_S = 35.0

# how long a turn can be on its way to the transcriber before it is given up on
TRANSCRIPT_MAX_S = 15.0

# how late a playback report may be, past the time the line takes to play, before it is lost
HEARD_SLACK_S = 1.0

# how long a floor she has taken stays hers while the line is being made
CLAIM_S = 8.0

# one player frame: the bot reports what it has pushed, never an exact finish
FRAME_MS = 60


# a display name is written by a stranger and read inside her instructions
_NOT_A_NAME = re.compile(r"[^\w .'\-]+")
NAME_CHARS = 32


def as_name(raw: Any) -> str:
    """A display name as data: no brackets, no line breaks, no room for a sentence."""
    return " ".join(_NOT_A_NAME.sub(" ", str(raw or "")).split())[:NAME_CHARS].strip()


class VoiceChannel:
    """The bot's audio socket, plus what is playing on it right now.

    One socket, because there is one bot process. `live` is the question every
    caller actually has: can sound reach a room right now?
    """

    def __init__(self):
        self._ws = None
        self.channel_id: Optional[str] = None
        self.listeners: int = 0
        self.utterances: "OrderedDict[str, Utterance]" = OrderedDict()
        self.current: Optional[Utterance] = None
        # the bot is the authority on which call she is in: she can be dragged
        # into one, or pulled out of one, without the brain having asked
        # whether she may be in a call at all; None is nobody having said
        self.calls_allowed: Optional[Callable[[], bool]] = None
        self.on_call_change: Optional[Callable[[Optional[str], int], None]] = None
        # the bot heard-it-first report: the only honest end of the latency clock
        self.on_first_sound: Optional[Callable[[], None]] = None
        # every playback report, (utterance id, ms heard, state): what the mouth keeps time by
        self.on_progress: Optional[Callable[[str, int, str], None]] = None
        # who is talking right now, and since when
        self.talking: Dict[str, float] = {}
        # and has said enough for it to be words: a cough never gets here
        self.voiced: Set[str] = set()
        # turns that left the bot and have not been transcribed yet, oldest first
        self.awaiting: Dict[str, List[float]] = {}
        # somebody started, sent a turn, or stopped: (user_id, state)
        self.on_hearing: Optional[Callable[[str, str], None]] = None
        # who is in the call with her, by discord id
        self.people: Dict[str, str] = {}
        # how she takes her turn, read live: the owner may change it mid-call
        self.manners: Callable[[], Manners] = lambda: MANNERS[NATURAL]
        # how many people make a group, read live too
        self.group_size: Callable[[], int] = lambda: CROWD
        # what the bot has to know of all that, and what it was last told
        self.bot_manners: Optional[Callable[[], Dict[str, Any]]] = None
        self._told_manners: Optional[Dict[str, Any]] = None
        # until when the next line may start over people who are talking
        self._claimed_until = 0.0
        # whose monologue she was just offered to cut into
        self._offered: Optional[str] = None
        self._hearing_changed = asyncio.Event()
        self._progress = asyncio.Event()

    # --- the socket ---------------------------------------------------------

    @property
    def connected(self) -> bool:
        return self._ws is not None

    @property
    def live(self) -> bool:
        """Connected *and* sitting in a voice channel: sound would be heard."""
        return self._ws is not None and self.channel_id is not None

    def attach(self, ws) -> None:
        if self._ws is not None:
            logger.warning("a second bot connected to the voice channel; keeping the newer one")
        self._ws = ws
        self._told_manners = None
        logger.info("voice push channel attached")
        try:
            self._announcing = asyncio.get_running_loop().create_task(self._introduce())
        except RuntimeError:
            pass

    async def _introduce(self) -> None:
        await self.announce_calls()
        await self.announce_manners()

    async def announce_manners(self) -> bool:
        """Tells the bot when talking over her stops her, if that changed since last time."""
        if self.bot_manners is None or self._ws is None:
            return False
        manners = self.bot_manners()
        if manners == self._told_manners:
            return False
        if not await self._send_json({"type": "manners", **manners}):
            return False
        self._told_manners = manners
        return True

    async def announce_calls(self) -> bool:
        """Tells the bot whether anybody may bring her into a call."""
        if self.calls_allowed is None:
            return False
        return await self._send_json({"type": "calls", "allowed": bool(self.calls_allowed())})

    def detach(self, ws=None) -> None:
        """Drops the socket. A stale socket must not silently swallow her voice."""
        if ws is not None and ws is not self._ws:
            return
        had = self._ws is not None or self.channel_id is not None
        self._ws = None
        self.channel_id = None
        self.listeners = 0
        self.people = {}
        self._forget_hearing()
        self._abandon_current("the bot went away")
        self._announce_call()
        if had:
            logger.info("voice push channel detached")

    # --- brain -> bot -------------------------------------------------------

    async def play(self, pcm: bytes, *, utterance_id: str, text: str = "",
                   seq: int = 0, last: bool = True) -> bool:
        """Queues audio in the call. Returns whether it left the building."""
        if not pcm:
            return False
        utterance = self.utterances.get(utterance_id)
        if utterance is None:
            utterance = self._track(Utterance(id=utterance_id, text=text, over=self.claimed))
            self._claimed_until = 0.0
            self.current = utterance
        # a line arrives in pieces and the first of them is not all of it
        if text and len(text) > len(utterance.text):
            utterance.text = text
        utterance.sent_ms += duration_ms(pcm)
        header = {"type": "play", "utterance_id": utterance_id, "seq": seq, "last": last}
        if utterance.over:
            header["over"] = True
        return await self._send(frame(header, pcm))

    async def end(self, utterance_id: str) -> bool:
        """Closes an utterance: the last sentence has been sent, nothing follows."""
        if utterance_id not in self.utterances:
            return False
        return await self._send(frame(
            {"type": "play", "utterance_id": utterance_id, "seq": -1, "last": True}, b"",
        ))

    async def stop(self, ramp_ms: int = 200, timeout: float = 1.0) -> Optional[Utterance]:
        """Fades out what is playing and waits to hear how far it got.

        The answer is the point: without it she believes she said the whole
        sentence, and refers later to half a line nobody heard.
        """
        utterance = self.current
        if utterance is None:
            return None
        await self._send_json({"type": "stop", "utterance_id": utterance.id,
                               "ramp_ms": ramp_ms})
        try:
            await aio.wait_for(utterance.done.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            # no report is not proof she was heard. Claiming the whole line
            # would make a cut-off look complete, and she would go on referring
            # to words the room never got
            logger.debug(f"no playback report for {utterance.id}; not assuming it played")
            utterance.state = "stopped"
            self._progress.set()
            # the bot not answering does not mean it still holds the floor: left
            # set, `current` outlived the utterance and every later turn read her
            # as still speaking — against a call nobody was hearing
            utterance.done.set()
            if self.current is utterance:
                self.current = None
        return utterance

    async def until_heard(self, utterance_id: str, share: float = 1.0) -> bool:
        """Waits until the room has heard `share` of an utterance, or it ended.

        The bot cuts the line on the wire when another one starts, so the next
        line waits on this. False when the reports stopped coming.
        """
        utterance = self.utterances.get(utterance_id)
        if utterance is None:
            return True
        while not utterance.done.is_set():
            left_ms = share * utterance.sent_ms - utterance.played_ms
            if left_ms <= FRAME_MS:
                return True
            # it plays in real time from the last report: past that only a lost report keeps it here
            since = utterance.heard_at or utterance.at
            remaining = since + left_ms / 1000.0 + HEARD_SLACK_S - time.monotonic()
            if remaining <= 0:
                logger.debug(f"no playback report for {utterance.id}; not waiting for it any longer")
                return False
            self._progress.clear()
            try:
                await aio.wait_for(self._progress.wait(), min(remaining, 0.25))
            except TimeoutError:
                pass
        return True

    async def duck(self, gain: float, ramp_ms: int = 250) -> bool:
        """Turns her down without stopping her — the soft half of a barge-in."""
        if self.current is None:
            return False
        return await self._send_json({"type": "duck", "utterance_id": self.current.id,
                                      "gain": max(0.0, min(1.0, gain)), "ramp_ms": ramp_ms})

    async def cancel_pending(self) -> bool:
        """Drops what has not started yet, leaving what is already sounding alone."""
        if self.current is None:
            return False
        return await self._send_json({"type": "cancel", "utterance_id": self.current.id})

    # --- bot -> brain -------------------------------------------------------

    def on_message(self, message: Dict[str, Any]) -> None:
        """Folds one report from the bot into the state. Never raises."""
        kind = str(message.get("type", ""))
        if kind == "joined":
            self.channel_id = str(message.get("channel_id") or "") or None
            self.listeners = int(message.get("listeners") or 0)
            self._meet(message)
            logger.info(f"bot joined voice channel {self.channel_id} ({self.listeners} listener(s))")
            self._announce_call()
        elif kind == "left":
            self.channel_id = None
            self.listeners = 0
            self.people = {}
            self._forget_hearing()
            self._abandon_current("she left the call")
            self._announce_call()
        elif kind == "members":
            self.listeners = int(message.get("listeners") or 0)
            self._meet(message)
            self._announce_call()
        elif kind == "playback":
            self._on_playback(message)
        elif kind == "hearing":
            self._on_hearing(message)

    # --- somebody talking -----------------------------------------------------

    def _meet(self, message: Dict[str, Any]) -> None:
        people = message.get("people")
        if isinstance(people, list):
            self.people = {str(p.get("id")): as_name(p.get("name"))
                           for p in people if isinstance(p, dict) and p.get("id")}

    @property
    def crowded(self) -> bool:
        return is_crowd(self.listeners, self.group_size())

    def talking_for(self, user_id: Optional[str]) -> float:
        """How long this person has been talking without stopping, in seconds."""
        since = self.talking.get(str(user_id))
        return 0.0 if since is None else time.monotonic() - since

    def offer(self, user_id: Optional[str]) -> None:
        """While this person goes on talking, a line of hers may start over them."""
        self._offered = str(user_id)

    def quiet_for(self) -> Optional[float]:
        """Seconds since she last opened her mouth in here, None if she never has."""
        last = next(reversed(self.utterances.values()), None)
        return None if last is None else time.monotonic() - last.at

    @property
    def claimed(self) -> bool:
        return time.monotonic() < self._claimed_until

    async def take_floor(self, timeout: float) -> bool:
        """Waits for her turn to talk. False when she starts over somebody.

        Among a few people that is waiting for quiet. In a crowd it is waiting
        for a gap, briefly, and then talking the way everybody else there does.
        A floor once taken stays taken while the line is made, so the wait
        before the first sound does not start again from nothing.
        """
        if self.claimed:
            return False
        if self._offered in self.talking:
            self._claimed_until = time.monotonic() + CLAIM_S
            return False
        if not self.crowded:
            return await self.until_quiet(timeout)
        if await self.until_quiet(min(timeout, self.manners().patience_s)):
            return True
        self._claimed_until = time.monotonic() + CLAIM_S
        return False

    def busy(self, users: Optional[Collection[str]] = None) -> bool:
        """Whether somebody is talking, or a turn of theirs is still being transcribed.

        `users` narrows it to some of the people in the call.

        A turn only reaches the mind once it is over and transcribed, seconds
        after the person started it. This is the part of it she can know sooner:
        the rest of a sentence is on its way.
        """
        now = time.monotonic()
        if any(now - since <= TALKING_MAX_S for user, since in self.talking.items()
               if users is None or user in users):
            return True
        return self.transcribing(users)

    def transcribing(self, users: Optional[Collection[str]] = None) -> bool:
        """Whether something already said is on its way to being words."""
        now = time.monotonic()
        return any(now - sent <= TRANSCRIPT_MAX_S
                   for user, turns in self.awaiting.items() if users is None or user in users
                   for sent in turns)

    def transcribed(self, user_id: Optional[str]) -> None:
        """A turn of theirs is transcribed, whatever came of it."""
        turns = self.awaiting.get(str(user_id)) if user_id is not None else None
        if not turns:
            return
        turns.pop(0)
        if not turns:
            del self.awaiting[str(user_id)]
        self._hearing_changed.set()

    async def until_quiet(self, timeout: float) -> bool:
        """Waits until nobody is talking and nothing is on its way. False at the limit."""
        deadline = time.monotonic() + timeout
        while self.busy():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            self._hearing_changed.clear()
            # woken by a change, or often enough to notice a state timing out
            try:
                await aio.wait_for(self._hearing_changed.wait(), min(remaining, 0.25))
            except TimeoutError:
                pass
        return True

    def _on_hearing(self, message: Dict[str, Any]) -> None:
        user = str(message.get("user_id") or "")
        state = str(message.get("state") or "")
        if not user:
            return
        now = time.monotonic()
        if state == "start":
            self.talking[user] = now
            self.voiced.discard(user)
        elif state == "voiced":
            self.voiced.add(user)
        elif state == "sent":
            self.awaiting.setdefault(user, []).append(now)
        elif state == "end":
            self.talking.pop(user, None)
            self.voiced.discard(user)
            if self._offered == user:
                self._offered = None
        else:
            return
        self._hearing_changed.set()
        if self.on_hearing is not None:
            try:
                self.on_hearing(user, state)
            except Exception as e:  # a listener must never break the socket loop
                logger.debug(f"hearing listener failed: {e}")

    def _forget_hearing(self) -> None:
        self.talking.clear()
        self.voiced.clear()
        self.awaiting.clear()
        self._offered = None
        self._claimed_until = 0.0
        self._hearing_changed.set()

    def _announce_call(self) -> None:
        if self.on_call_change is None:
            return
        try:
            self.on_call_change(self.channel_id, self.listeners)
        except Exception as e:  # a listener must never break the socket loop
            logger.debug(f"call-change listener failed: {e}")

    def _on_playback(self, message: Dict[str, Any]) -> None:
        utterance = self.utterances.get(str(message.get("utterance_id", "")))
        if utterance is None:
            return
        if utterance.state == "pending" and self.on_first_sound is not None:
            try:
                self.on_first_sound()
            except Exception as e:
                logger.debug(f"first-sound listener failed: {e}")
        utterance.played_ms = max(utterance.played_ms, int(message.get("played_ms") or 0))
        utterance.heard_at = time.monotonic()
        resumed = int(message.get("resumed") or 0)
        if resumed > utterance.resumed:
            utterance.resumed = resumed
            logger.info(f"utterance {utterance.id} resumed {resumed} time(s) after the player ran dry")
        state = str(message.get("state") or "playing")
        utterance.state = state
        if state in ("done", "stopped"):
            utterance.done.set()
            if self.current is utterance:
                self.current = None
        self._progress.set()
        if self.on_progress is not None:
            try:
                self.on_progress(utterance.id, utterance.played_ms, state)
            except Exception as e:  # a listener must never break the socket loop
                logger.debug(f"progress listener failed: {e}")

    # --- internals ----------------------------------------------------------

    def recent_texts(self, within: float = RECENT_SECONDS) -> "list[str]":
        """What she has said out loud in the last few seconds, newest first.

        Read by the echo guard, which has to tell her own voice coming back off
        somebody's speakers from something they actually said. Bounded in time
        on purpose: the same sentence ten minutes later is somebody quoting her.
        """
        now = time.monotonic()
        return [u.text for u in reversed(self.utterances.values())
                if u.text and now - u.at <= within]

    def _track(self, utterance: Utterance) -> Utterance:
        self.utterances[utterance.id] = utterance
        while len(self.utterances) > HISTORY:
            self.utterances.popitem(last=False)
        return utterance

    def _abandon_current(self, why: str) -> None:
        if self.current is None:
            return
        logger.debug(f"utterance {self.current.id} abandoned: {why}")
        self.current.state = "stopped"
        self.current.done.set()
        self.current = None
        self._progress.set()

    async def _send_json(self, message: Dict[str, Any]) -> bool:
        return await self._send(json.dumps(message, separators=(",", ":")))

    async def _send(self, payload) -> bool:
        """A dead socket is a fact to report, never an exception to propagate."""
        ws = self._ws
        if ws is None:
            return False
        try:
            if isinstance(payload, bytes):
                await ws.send_bytes(payload)
            else:
                await ws.send_text(payload)
            return True
        except Exception as e:
            logger.warning(f"voice push channel failed mid-send: {e}")
            self.detach(ws)
            return False
