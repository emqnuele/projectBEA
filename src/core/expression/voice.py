from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, List, Optional, Tuple

from src.core import talk
from src.core.config import BrainConfig
from src.core.events import EventCategory, EventManager
from src.core.expression import outlets, tags
from src.core.expression.browser import BrowserVoice
from src.core.expression.chunking import spoken_prefix
from src.core.expression.live import LiveLine, Rendered
from src.core.expression.pcm import ENVELOPE_FPS, CallResampler, Opening, duration_ms, envelope
from src.core.expression.player import DEFAULT_BUFFER_MS, DEFAULT_IDLE_CLOSE_S, LocalPlayer, selector_of
from src.core.expression.prosody import for_mood
from src.core.expression.wire import RECENT_SECONDS, Utterance
from src.core.mind.moods import DEFAULT_MOOD, normalize_mood
from src.core.skills.voice.latency import FLOOR, MIND, TTS
from src.interfaces.base_interfaces import AvatarInterface, CaptionInterface, TTSInterface
from src.utils import aio
from src.utils.late import late
from src.utils.logger import get_logger

if TYPE_CHECKING:
    import numpy as np
else:
    np = late("numpy")

logger = get_logger("bea.expression")

# how long a line she has not started saying waits for somebody to stop talking.
# The longest turn the bot sends: past it they are not pausing, they are giving
# a speech, and she may start while they go on.
FLOOR_HOLD_MAX_S = 30.0

# how long her next local line waits for the one being heard before it is settled anyway.
# It still queues behind it: this only bounds how long the mind stands still for it
LOCAL_HOLD_MAX_S = 30.0

# call lines whose face is remembered; only the newest is ever current
CALL_VISUALS_KEPT = 4

# how long a closed call line waits for the bot's first report before it is mimed
# without one. the real bot's first report lands 17-19 ms after a short line closes
# (tests/test_voice_call_e2e.py), because the whole line was pushed before it came back
REPORT_WAIT_S = 0.25
# the last fifth of a line covers the time she takes to think of the next one
CALL_PACE_SHARE = 0.8
# longer than any held button
LISTENING_HOLD_S = 60.0


@dataclass
class CallVisual:
    """What her face is doing for one line the room hears, apart from `is_speaking`."""

    mood: str
    # the bot reported playing it, so the face and mouth follow the room's clock
    started: bool = False
    begun: asyncio.Event = field(default_factory=asyncio.Event)
    # no report came before the line closed, so it is mimed the old way instead
    fell_back: bool = False
    ended: bool = False


class Expression:
    """The single output sink for everything Bea expresses.

    Owns the VOICE actuator: TTS generation, local audio playback, the avatar and
    the caption and barge-in/interruption. Every surface that
    used to roll its own speech path (chat, discord voice, minecraft thoughts,
    monologue) routes through here so the rendering logic lives in one place.

    It drives two ports and knows neither of their backends: whether the avatar
    is a PNG in OBS, a VRM in a browser source or a Live2D model in VTube Studio
    is a line of config, not a branch in here.

    Routes:
    - "local"  -> generate audio and play it here: on the configured device (stream/OBS),
                  or in the dashboard page that asked for her voice, chosen per line.
    - "call"   -> generate audio, drive only the visuals, and push the samples
                  into the live voice call through the push channel.

    The call is a sink she *owns*, not a reply she hands back: nothing outside
    this class puts sound anywhere, which is the only reason ducking, stopping
    and knowing how far a sentence got can live in one place.
    """

    def __init__(self, config: BrainConfig, tts: TTSInterface, avatar: AvatarInterface,
                 caption: CaptionInterface, event_manager: EventManager):
        self.config = config
        self.tts = tts
        self.avatar = avatar
        self.caption = caption
        self.event_manager = event_manager

        # the last mood she was seen in, so a state change (falling asleep)
        # does not silently reset her face to neutral
        self._mood = DEFAULT_MOOD

        # what she goes back to when a line ends. `idle` most of the time, but
        # she is still listening after a line in a call and still asleep after
        # one she talked in her sleep: snapping back to idle would throw that away
        self._resting = "idle"
        self._listening = False
        self._listening_timer: Optional[asyncio.TimerHandle] = None

        self._is_speaking = False
        self.current_typing_task: Optional[asyncio.Task] = None
        self.current_speech_task: Optional[asyncio.Task] = None
        # the lines of the local output, oldest first: only the first is heard,
        # and the others wait for the room to hear the end of it
        self._aloud: List[LiveLine] = []
        # how many times she has been told to stop
        self.stops = 0

        # the sound card: one stream kept open, fed off the loop, timed by what reaches the speaker
        self.player = LocalPlayer(**self._player_settings(config))
        # the same calls, answered by a dashboard page that asked to be where she is heard
        self.browser = BrowserVoice(event_manager)

        # the live call, when there is one; the voice skill hands it over
        self.call = None
        # the stopwatch of the voice turn in flight; the voice skill hands it over
        self.latency = None
        # how she has been feeling; the brain hands it over, None means neutral
        self.affect = None
        # the last utterance a barge-in cut short, for the mind to be told about
        self.interrupted = None
        # the line being said right now, when there is one
        self._line: Optional[LiveLine] = None
        # lines heard outside the call, with when each was last in the air
        self._recent_lines: "deque[list]" = deque(maxlen=8)
        # told, when a line is over, what it was, its route, and whether it made any sound
        self.on_line_over: Optional[Callable[[str, str, bool], None]] = None
        # how a word she wrote inline becomes something she actually has. The
        # brain swaps these for ones that match by meaning; on their own they
        # only recognise what is already spelled correctly.
        self._match_mood = normalize_mood
        self._match_clip = lambda word: word

        # a call line's visuals run in their own task; it must be held onto, or
        # the garbage collector can cancel it between two sentences
        self._visual_tasks = set()
        # the face of each recent call line, by utterance id
        self._call_visuals: "OrderedDict[str, CallVisual]" = OrderedDict()

    def set_state(self, state: str, mood: Optional[str] = None) -> None:
        """A visible state that is not speech: sleeping, listening, idle.

        The state travels beside the mood rather than in place of it, so falling
        asleep does not also decide what her face is doing.
        """
        if mood is not None:
            self._mood = mood
        self._resting = state
        if self.is_speaking:
            # mid-line. Someone walking into the call is where she goes *back* to,
            # not a reason to take the talking face off her halfway through a word
            return
        self.avatar.show(self._mood, state)

    def show_thinking(self, active: bool) -> None:
        """Her face while a turn is being thought through, and back when it is over.

        Only between lines: once she is saying something the talking face owns
        the avatar. Never touches where she rests or whether she is speaking —
        barge-in reads those — and never waits on anything.
        """
        if self.is_speaking or self._line is not None or self._resting == "sleeping":
            return
        self._listening = False
        try:
            self.avatar.show(self._mood, "thinking" if active else self._resting)
        except Exception as e:
            # a face that fails must never cost her the turn
            logger.debug(f"showing the thinking face failed: {e}")

    def show_listening(self, active: bool) -> None:
        """Her face while the owner holds the button, and back when they let go.

        A passing face like thinking: it never moves where she rests, and
        letting go only undoes what holding down did.
        """
        if self._listening_timer is not None:
            self._listening_timer.cancel()
            self._listening_timer = None
        was, self._listening = self._listening, False
        if self.is_speaking or self._line is not None or self._resting == "sleeping":
            return
        if not active and not was:
            return
        try:
            self.avatar.show(self._mood, "listening" if active else self._resting)
        except Exception as e:
            logger.debug(f"showing the listening face failed: {e}")
            return
        if active:
            self._listening = True
            # a page closed mid-hold never says it let go
            self._listening_timer = asyncio.get_running_loop().call_later(
                LISTENING_HOLD_S, self.show_listening, False
            )

    def set_ports(self, avatar: AvatarInterface, caption: CaptionInterface) -> None:
        """Swaps the backends under her, mid-run, without dropping the mood."""
        self.avatar = avatar
        self.caption = caption
        self.avatar.show(self._mood, self._resting)

    def reload_config(self, config: BrainConfig) -> None:
        self.config = config
        self.player.configure(**self._player_settings(config))
        self.avatar.reload_config(config)
        self.caption.reload_config(config)

    @staticmethod
    def _player_settings(config) -> dict:
        return {
            "selector": selector_of(config),
            "buffer_ms": int(getattr(config, "audio_buffer_ms", DEFAULT_BUFFER_MS) or DEFAULT_BUFFER_MS),
            "idle_close_s": float(getattr(config, "audio_idle_close_s", DEFAULT_IDLE_CLOSE_S)),
            "latency_s": float(getattr(config, "audio_latency_s", 0.0) or 0.0),
        }

    # --- VOICE actuator -----------------------------------------------------

    @property
    def is_speaking(self) -> bool:
        """Sound of hers is coming out of something, somewhere, right now.

        The call has the last word: the OBS animation used to stand in for this,
        and it only ever knew the *estimated* length of the audio, not whether
        the room was still hearing it.
        """
        call = self.call
        if call is not None and call.current is not None:
            return True
        return self._is_speaking

    @is_speaking.setter
    def is_speaking(self, value: bool) -> None:
        self._is_speaking = bool(value)

    def set_call(self, call) -> None:
        """Hands over the live voice call, or None when there is none."""
        self.call = call

    def set_affect(self, affect) -> None:
        """Hands over what her standing mood is read from."""
        self.affect = affect

    def set_matchers(self, mood=None, clip=None) -> None:
        """How the words she writes inline are turned into things she has."""
        if mood is not None:
            self._match_mood = mood
        if clip is not None:
            self._match_clip = clip

    def match_mood(self, word: str) -> str:
        return self._match_mood(word)

    def match_clip(self, word: str) -> str:
        return self._match_clip(word)

    def prosody_for(self, mood: str, feeling=None):
        """How this line should sound, or None when nothing should colour it.

        `feeling` is how she felt when she decided to say it. The mind hands it
        down because local speech is rendered in a task that starts after the
        turn has already moved on — reading it here would colour the line with
        its own mood and flatten the difference between a first sharp remark and
        twenty minutes of being furious.
        """
        if self.affect is None or not self.affect.enabled:
            return None
        return for_mood(mood, self.affect.current if feeling is None else feeling)

    def warm_up(self) -> None:
        """A turn is starting: open the sound card now, while the model is still thinking.

        A bluetooth output that has been quiet takes a few hundred ms to open.
        Nothing is opened while she is in a call, where she is heard through the bot.
        A remote engine that can open its connection early does so either way.
        """
        if self.voice_route is None:
            return
        bind = getattr(self.tts, "bind_loop", None)
        if bind is not None:
            try:
                bind(asyncio.get_running_loop())
            except RuntimeError:
                pass
        warm = getattr(self.tts, "warm", None)
        if warm is not None:
            threading.Thread(target=warm, daemon=True, name="tts-warm").start()
        if self.call_is_live or self.browser.listening:
            return
        try:
            self.player.prepare()
        except Exception as e:
            # an output that will not open is found out again when she speaks
            logger.debug(f"warming up the sound card failed: {e}")

    @property
    def pieces_in_flight(self) -> int:
        """How many pieces of a line the engine may be making at once."""
        return int(getattr(self.tts, "pieces_in_flight", 1) or 1)

    @property
    def call_is_live(self) -> bool:
        """Whether sound she makes right now would be heard in a room."""
        return bool(self.call is not None and self.call.live)

    @property
    def voice_route(self) -> Optional[str]:
        """Where a line started now would go, or None when she has no voice to use.

        A call that drops mid-turn does not fall back on the speakers of
        somebody who only wanted her heard in calls.
        """
        if self.call_is_live and outlets.in_calls(self.config):
            return "call"
        return "local" if outlets.aloud(self.config) else None

    @property
    def output_name(self) -> str:
        """Where a line started now would be heard: `call`, `browser`, `device`, or `none`."""
        if self.voice_route is None:
            return "none"
        if self.voice_route == "call":
            return "call"
        return "browser" if self.browser.listening else "device"

    def recent_texts(self, within: float = RECENT_SECONDS) -> List[str]:
        """What she said outside the call in the last few seconds, for the echo guard."""
        now = time.monotonic()
        here = [tags.strip(line.caption or line.written)
                for line, at in reversed(self._recent_lines) if now - at <= within]
        return [text for text in here if text]

    async def wait_for_floor(self) -> bool:
        """Waits while somebody in the call is talking. False if they never stopped.

        Only ever asked before the first sound of a line: once she is heard,
        somebody starting to talk is a barge-in, and the barge-in deals with it.
        """
        call = self.call
        if call is None or not call.live or not hasattr(call, "until_quiet"):
            return True
        take = getattr(call, "take_floor", None)
        if take is not None:
            return await take(FLOOR_HOLD_MAX_S)
        return await call.until_quiet(FLOOR_HOLD_MAX_S)

    async def wait_my_turn(self, utterance_id: str) -> None:
        """Waits for the line already in the call to finish before this one starts."""
        call = self.call
        if call is None or not hasattr(call, "until_heard"):
            return
        before = getattr(call, "current", None)
        if before is None or before.id == utterance_id:
            return
        await call.until_heard(before.id)

    async def until_mostly_heard(self, utterance_id: str) -> None:
        """Holds her next step until most of this call line has been heard."""
        call = self.call
        if call is None or not hasattr(call, "until_heard"):
            return
        await call.until_heard(utterance_id, CALL_PACE_SHARE)

    def _ahead_of(self, line_id: Optional[str]) -> List[LiveLine]:
        """The local lines still being said that `line_id` would come after."""
        ahead = []
        for line in self._aloud:
            if line.line_id == line_id:
                break
            ahead.append(line)
        return ahead

    def is_free(self, line_id: Optional[str] = None) -> bool:
        """Whether a local line would be heard now rather than behind another one."""
        return not self._ahead_of(line_id)

    async def until_free(self, line_id: Optional[str] = None,
                         timeout: float = LOCAL_HOLD_MAX_S) -> bool:
        """Waits until the lines before this one are about to end. False at the limit.

        "About to end" is all of it handed to the output, the last moments still
        to be heard: enough to have the next line ready as this one finishes.
        """
        ahead = self._ahead_of(line_id)
        if not ahead:
            return True
        waits = [asyncio.ensure_future(line.delivered()) for line in ahead]
        try:
            _, late_ones = await asyncio.wait(waits, timeout=timeout)
            return not late_ones
        finally:
            for wait in waits:
                wait.cancel()

    def finish_sentence(self, line_id: Optional[str] = None) -> None:
        """She has something newer to say: no local line before it goes past the sentence it is on."""
        for line in self._ahead_of(line_id):
            line.wrap_up()

    async def speak(self, mood: str, message: str, *, route: str = "local", feeling=None,
                    line_id: Optional[str] = None):
        """Renders a spoken turn. Returns the Utterance when route='call'."""
        line = self.open_line(mood, route=route, feeling=feeling, caption=message, line_id=line_id)
        if line is None:
            return None
        line.say(message)
        return await line.close()

    def open_line(self, mood: str, *, route: str = "local", feeling=None,
                  caption: Optional[str] = None, line_id: Optional[str] = None) -> Optional[LiveLine]:
        """A line she can start saying before it has finished being written.

        `caption` is the whole line when the caller already has it: knowing it up
        front is what lets the words on screen be typed once instead of starting
        again at every sentence. Returns None when the route cannot be served —
        there is no call to speak into — so a caller can fall back rather than
        talk to nobody.
        """
        if not outlets.allowed(self.config, route):
            return None
        if route == "call" and self.call is None:
            return None
        line = LiveLine(self, mood, route=route, feeling=feeling, line_id=line_id)
        line.caption = caption
        return line

    async def _play_audio(self, audio_data, sample_rate, device_id=None, on_heard=None, output=None):
        """One piece out of the line's local output; returns once the next can follow it seamlessly.

        `device_id` is kept for callers and tests that pass it; the player
        already knows which output the config means. `on_heard` runs when the
        piece's first sample reaches the speaker.
        """
        # nothing to play needs no audio library: a failed synthesis hands back
        # an empty array, and on a headless box importing it raises
        if len(audio_data) == 0:
            return
        await (output or self.player).play(audio_data, sample_rate, on_heard=on_heard)

    def _output_of(self, line: LiveLine):
        """Where a local line is heard: settled when it opened, so it never moves halfway."""
        return line.state.get("output") or self.player

    def _tell_page(self, line: LiveLine) -> None:
        """A page is told which line the next pieces belong to, and what it says so far."""
        if self._output_of(line) is self.browser:
            self.browser.begin(line.line_id, line.caption or line.written)

    # --- the sink one live line drives --------------------------------------
    #
    # `LiveLine` owns the order things happen in; everything below is what one
    # beat actually does. Split that way so the ordering can be tested without
    # a sound card and the rendering without a queue.

    def playback_lock(self, line: LiveLine):
        """Only one line at a time may hold the local output."""
        return self._in_order(line) if line.route != "call" else contextlib.nullcontext()

    @contextlib.asynccontextmanager
    async def _in_order(self, line: LiveLine):
        """Holds a local line until the room has heard the end of the ones before it."""
        while ahead := self._ahead_of(line.line_id):
            await ahead[0].state["over"].wait()
        if not line.state.get("on_stage"):
            self._take_stage(line)
        yield

    def _leave(self, line: LiveLine) -> None:
        """This local line is over, however it ended: the next one may start."""
        if line in self._aloud:
            self._aloud.remove(line)
        over = line.state.get("over")
        if over is not None:
            over.set()

    def line_opened(self, line: LiveLine) -> None:
        """She has started saying something: dress the stage for it.

        A local line behind another one is only made meanwhile. It takes the
        stage when its turn comes, or she would cut herself off mid-sentence.
        """
        if line.route != "call":
            line.state["over"] = asyncio.Event()
            self._aloud.append(line)
            if self._aloud[0] is line:
                self._take_stage(line)
            return

        self._line = line
        self._mood = line.mood
        preview = tags.strip(line.caption or "")[:50]
        line.state = {"id": line.line_id, "seq": 0, "spoken_ms": 0, "frames": []}
        self._call_visuals[line.state["id"]] = CallVisual(line.mood)
        while len(self._call_visuals) > CALL_VISUALS_KEPT:
            self._call_visuals.popitem(last=False)
        self.event_manager.publish(
            EventCategory.OUTPUT, "tts", f"Speaking in the call: {preview}...",
            metadata={"utterance_id": line.state["id"]},
        )

    def _take_stage(self, line: LiveLine) -> None:
        """A local line is the one being said from here: her face, the caption, the output."""
        line.state["on_stage"] = True
        self._line = line
        self._mood = line.mood
        self._recent_lines.append([line, time.monotonic()])
        words = tags.strip(line.caption or "")
        preview = words[:50]

        self.is_speaking = True
        logger.info(f"Mood: {line.mood}")

        # the line before has been heard; its caption may still be on screen
        if self.current_typing_task and not self.current_typing_task.done():
            self.current_typing_task.cancel()

        output = self.browser if self.browser.listening else self.player
        line.state["output"] = output
        # opened while the first piece is still being made, so it never waits on the device
        output.prepare()
        self.caption.clear()
        self.avatar.show(line.mood, "talking")
        self.event_manager.publish(
            EventCategory.OUTPUT, "tts", f"Speaking: {preview}...",
            metadata={"device": output.device_name or selector_of(self.config)},
        )
        if words:
            self.current_typing_task = asyncio.create_task(self.caption.say(words))

    async def render(self, line: LiveLine, text: str, prosody,
                     into: Optional[Rendered] = None) -> Optional[List[Tuple[Any, int]]]:
        """What the engine makes of one piece, or None to abandon the line.

        Abandoning is not an error: it is the room having moved on while the
        rest of the line was still being made, and every piece not rendered
        after that is one nobody was going to hear anyway.

        `into` receives each part as the engine hands it over, so the call can
        start hearing a piece an engine streams before the end of it exists.
        """
        state = line.state
        # only the first piece: between two others the silence is a breath
        opening = Opening() if state.setdefault("opening", True) else None
        state["opening"] = False
        if line.route != "call":
            logger.info(f"Message: {text}")
            audio, rate = await self.tts.generate_audio(text, prosody)
            return [(audio if opening is None else opening.all_of(audio, rate), rate)]

        if self._call_moved_on(state["id"], state["seq"]):
            return None

        parts: List[Tuple[Any, int]] = into.parts if into is not None else []
        # the first piece of the line is where the mind's share of the wait ends
        self._clock(MIND)
        rate = 0
        async for audio, rate in self.tts.generate_stream(text, prosody):
            if opening is not None:
                audio = opening.take(audio, rate)
                if not getattr(audio, "size", 0):
                    continue
            self._clock(TTS)
            # against what has actually been pushed, never against what is only
            # rendered: nothing is playing yet while the first piece is made
            if self._call_moved_on(state["id"], state["seq"]):
                return None
            if into is not None:
                into.add((audio, rate))
            else:
                parts.append((audio, rate))
        if opening is not None and not opening.found:
            # nothing in it ever got loud enough to be sure of: it is heard as it was made
            audio = opening.rest()
            if audio.size:
                self._clock(TTS)
                if into is not None:
                    into.add((audio, rate))
                else:
                    parts.append((audio, rate))
        return parts

    def _clock(self, stage: str) -> None:
        """Marks a stage of the voice turn somebody is waiting on. Never raises."""
        latency = self.latency
        if latency is None:
            return
        try:
            latency.mark(stage)
        except Exception as e:
            logger.debug(f"marking the voice latency failed: {e}")

    def plays_as_made(self, line: LiveLine) -> bool:
        """Whether a piece can be heard while it is still being made.

        In a call playing is a push, so a part goes out the moment it exists.
        On the local device a piece is timed, lip-synced and captioned whole.
        """
        return line.route == "call"

    async def play(self, line: LiveLine, item: Rendered) -> None:
        """One rendered piece, out loud, now."""
        if line.route == "call":
            await self._push(line, item)
            return

        output = self._output_of(line)
        self._tell_page(line)
        typed = line.caption is not None
        for audio, rate in item.parts:
            if not len(audio):
                continue
            line.voiced = True
            frames = self._mouth_frames(audio, rate)

            def heard(frames=frames, typed=typed, text=item.beat.value) -> None:
                # the page runs the mouth off its own clock from here, so here is when the room hears it
                self._send_mouth(frames)
                if not typed:
                    # a line still being written has no whole caption to type, so the
                    # words follow the voice one sentence at a time
                    self._type_sentence(text)

            self.current_speech_task = asyncio.create_task(
                self._play_audio(audio, rate, on_heard=heard, output=output)
            )
            await self.current_speech_task
            typed = True

    async def _push(self, line: LiveLine, item: Rendered) -> None:
        """One rendered piece into the live call, part by part as it is made."""
        # taken once rather than read per piece: she can be pulled out of the
        # call between two sentences, and half a line should not raise
        call = self.call
        if call is None:
            return
        state = line.state
        if state["seq"] == 0:
            # the bot drops the line it is playing when a new one starts: this one queues behind it
            await self.wait_my_turn(state["id"])
            # the first sound of the line: somebody who has started talking
            # again gets to finish, or she answers half of what they meant
            await self.wait_for_floor()
            if line.abandoned or line.cancelled or self._call_moved_on(state["id"], state["seq"]):
                return
        # where this piece starts in the utterance, on the clock the room hears it by
        offset_ms = state["spoken_ms"]
        # one conversion across the whole piece, so its parts meet exactly
        # where they would have in one piece
        resampler = CallResampler()
        sent = 0
        while True:
            while sent < len(item.parts):
                # the room moved on while this was being made: parts already
                # rendered must not resurrect an utterance the call left behind
                if line.abandoned or line.cancelled or self._call_moved_on(state["id"], state["seq"]):
                    return
                audio, rate = item.parts[sent]
                sent += 1
                last = sent == len(item.parts) and (item.job is None or item.job.done())
                await self._send(call, line, resampler.push(audio, rate, last=last))
            # a piece still being made: wait for more of it, or for its end
            job = item.job
            if job is None or job.done():
                if sent >= len(item.parts):
                    break
                continue
            item.grew.clear()
            if sent < len(item.parts) or job.done():
                continue
            await item.grew.wait()
        if line.abandoned or line.cancelled or self._call_moved_on(state["id"], state["seq"]):
            return
        await self._send(call, line, resampler.flush())
        # the mouth over the whole piece, the way a piece made in one go gets it:
        # a part is normalised against its own loudest moment and loses the
        # last fraction of a frame, and the mouth drifts ahead of the voice
        pieces = [audio for audio, _ in item.parts if getattr(audio, "size", 0)]
        if pieces:
            whole = pieces[0] if len(pieces) == 1 else np.concatenate(pieces)
            frames = envelope(whole, item.parts[0][1], self._lipsync_fps)
            state["frames"].extend(frames)
            # after the send, never before it: the mouth must not cost the voice a millisecond
            self._publish_segment(state["id"], frames, offset_ms)

    async def _send(self, call, line: LiveLine, pcm: bytes) -> None:
        if not pcm:
            return
        state = line.state
        if state["seq"] == 0:
            # whatever she waited for the floor past having a sound to make
            self._clock(FLOOR)
        line.voiced = True
        await call.play(pcm, utterance_id=state["id"], text=line.caption or line.written,
                        seq=state["seq"], last=False)
        state["spoken_ms"] += duration_ms(pcm)
        state["seq"] += 1

    def wear(self, line: LiveLine, word: str) -> None:
        """Direction inside the line: her face changes from this word on."""
        mood = self.match_mood(word)
        line.mood = mood
        self._mood = mood
        if line.route == "call":
            visual = self._call_visuals.get(line.state.get("id", ""))
            if visual is not None:
                visual.mood = mood
        self._on_the_word(line, lambda: self.avatar.show(mood, "talking"))

    def behave(self, line: LiveLine, word: str) -> None:
        """Direction inside the line: she does something while she says it."""
        clip = self.match_clip(word)
        if clip:
            self._on_the_word(line, lambda: self.avatar.perform(clip))

    def _on_the_word(self, line: LiveLine, act) -> None:
        """Acts when the room reaches this point of the line, not when the queue does.

        Locally the words before it are still in the speaker's pipe when the
        direction is read, so it waits for them; a call line is timed by the call.
        """
        if line.route == "call":
            act()
            return
        try:
            self._tell_page(line)
            self._output_of(line).mark(act)
        except RuntimeError:
            act()

    async def line_closed(self, line: LiveLine):
        """The line is over. Returns the Utterance when it went to a call."""
        # a line that was interrupted is closed after the one that replaced it
        # has already started: it must not put that one's face away
        mine = self._line is line
        if mine:
            self._line = None
        for recent in self._recent_lines:
            if recent[0] is line:
                # a long line is still coming back at the mic when it ends, not when it starts
                recent[1] = time.monotonic()
        if line.cut_short and not line.cancelled:
            self._ended_early(line)
        elif not (line.cancelled or line.abandoned):
            talk.publish_talk(self.event_manager, "voiced", line_id=line.line_id, voiced=line.voiced)
            said = tags.strip(line.written)
            # "..." or an emoji makes no sound, and that is no failure
            if self.on_line_over is not None and any(c.isalnum() for c in said):
                self.on_line_over(said, line.route, line.voiced)
        elif line.route != "call" and not line.voiced and not line.cut_reported:
            # stopped before a sound of it: on screen it must not read as something she said
            line.cut_reported = True
            talk.publish_talk(self.event_manager, "cut", line_id=line.line_id, heard="")

        if line.route == "call":
            state = line.state
            # whoever cancelled it ended or stopped it; an end frame now would outlive the stop
            if line.abandoned or line.cancelled or self.call is None:
                return self.call.utterances.get(state["id"]) if self.call else None
            await self.call.end(state["id"])
            # an older line still on the wire is dropped when this one starts, so its visuals go too
            self._stop_visuals(keep=state["id"])
            task = asyncio.create_task(self._visual_only(
                line.mood, line.caption or line.spoken,
                state["spoken_ms"] / 1000.0, state["frames"], state["id"],
            ))
            self._visual_tasks.add(task)
            task.add_done_callback(self._visual_tasks.discard)
            return self.call.utterances.get(state["id"])

        try:
            if not line.cancelled:
                output = self._output_of(line)
                if output is self.browser:
                    self._tell_page(line)
                    self.browser.end(line.line_id)
                # the last piece handed over before it finished: the line ends when the room hears it end
                await output.drained()
        finally:
            self._leave(line)

        if self.current_typing_task and not self.current_typing_task.done():
            try:
                await self.current_typing_task
            except asyncio.CancelledError:
                logger.info("Output tasks cancelled (Interruption).")

        # a line that started meanwhile owns the stage, and one next in the queue is about to
        if mine and self._line is None and not self._aloud:
            self._leave_stage()
        return None

    def _leave_stage(self) -> None:
        self.caption.clear()
        self.avatar.show(self._mood, self._resting)
        self.is_speaking = False

    def _ended_early(self, line: LiveLine) -> None:
        """A line that stopped at the end of a sentence: the page and the mind are told where."""
        heard = tags.strip(line.spoken)
        whole = tags.strip(line.written)
        line.cut_reported = True
        talk.publish_talk(self.event_manager, "cut", line_id=line.line_id, heard=heard)
        # the same record an interruption leaves, on a clock of a second per character
        self.interrupted = Utterance(
            id=line.line_id, text=whole, state="stopped",
            sent_ms=len(whole) * 1000, played_ms=len(heard) * 1000)

    async def line_cancelled(self, line: LiveLine) -> None:
        """A line dropped halfway still has to be ended where it was being heard.

        Without its last frame the bot holds the utterance open, waiting for
        more of a line that is never coming.
        """
        if line.route != "call":
            if self._output_of(line) is self.browser:
                self.browser.end(line.line_id)
            self._leave(line)
            if self._line is line:
                self._line = None
                if self.current_typing_task and not self.current_typing_task.done():
                    self.current_typing_task.cancel()
            # also for one dropped just as it was about to take over: nobody else would rest her face
            if self._line is None and not self._aloud and self._is_speaking:
                self._leave_stage()
        call = self.call
        # by id, not seq: the channel tracks it before the socket has taken the first frame
        if line.route != "call" or call is None or not line.state.get("id"):
            return
        current = call.current
        # already over, or another line has the call now: leave it alone
        if current is None or current.id != line.state["id"]:
            return
        await call.end(line.state["id"])

    def _call_moved_on(self, utterance_id: str, seq: int) -> bool:
        """Whether it is still worth synthesising the rest of this line.

        Barge-in lands while the later sentences are still being generated:
        without this she keeps paying for words the room already stopped hearing.
        """
        call = self.call
        if call is None or not call.live:
            return True
        if seq == 0:
            return False
        current = call.current
        return current is None or current.id != utterance_id

    @property
    def _lipsync_fps(self) -> int:
        return int((getattr(self.config, "stage", None) or {}).get("lipsync_fps", ENVELOPE_FPS))

    def _move_mouth(self, audio_data, sample_rate: int) -> None:
        """Hands the avatar the loudness of the line she is about to say."""
        self._send_mouth(self._mouth_frames(audio_data, sample_rate))

    def _mouth_frames(self, audio_data, sample_rate: int):
        try:
            return envelope(audio_data, sample_rate, self._lipsync_fps)
        except Exception as e:
            # a mouth that fails must never stop her from speaking
            logger.error(f"Lip sync failed: {e}")
            return None

    def _send_mouth(self, frames) -> None:
        if frames is None:
            return
        try:
            self.avatar.mouth(frames, self._lipsync_fps)
        except Exception as e:
            logger.error(f"Lip sync failed: {e}")

    def _type_sentence(self, text: str) -> None:
        if self.current_typing_task and not self.current_typing_task.done():
            self.current_typing_task.cancel()
        self.current_typing_task = asyncio.create_task(self.caption.say(text))

    def _publish_segment(self, utterance_id: str, frames, offset_ms: int) -> None:
        """One piece's mouth, placed where it falls in the utterance, for a backend that keeps time."""
        if not len(frames) or not getattr(self.avatar, "supports_timeline", False):
            return
        try:
            self.avatar.mouth_at(frames, self._lipsync_fps, utterance_id, offset_ms)
        except Exception as e:
            # a mouth that fails must never stop her from speaking
            logger.error(f"Lip sync failed: {e}")

    def call_progress(self, utterance_id: str, played_ms: int, state: str) -> None:
        """The bot reported how much of a line the room has heard. Called on the socket loop: O(1), never raises.

        The first report puts the talking face on and starts the mouth; every
        one after re-anchors the mouth to what was actually heard; the last
        takes the face off. `is_speaking` is not touched: barge-in reads it,
        and it keeps the timing it always had.
        """
        visual = self._call_visuals.get(utterance_id)
        if visual is None or visual.ended or visual.fell_back:
            return
        try:
            if state in ("done", "stopped"):
                visual.ended = True
                # a stop was somebody's barge-in, and the barge-in settles the stage itself
                if state == "done" and visual.started:
                    self.avatar.show(visual.mood, self._resting)
                return
            if not visual.started:
                visual.started = True
                visual.begun.set()
                # wall-clock ms, to line up with the page's ?debug=1 log on the same machine
                logger.debug(f"call line {utterance_id[:8]} heard at {time.time() * 1000:.0f}")
                self.avatar.show(visual.mood, "talking")
            if getattr(self.avatar, "supports_timeline", False):
                self.avatar.mouth_sync(utterance_id, played_ms)
        except Exception as e:
            logger.debug(f"following the call's playback failed: {e}")

    async def _visual_only(self, mood: str, message: str, duration: float,
                           frames=None, utterance_id: str = ""):
        """Drives the visuals for a line the room hears, without playing it here.

        The face and mouth follow the bot's reports once one arrives; a line
        with none within `REPORT_WAIT_S` of closing is mimed from here, the
        whole line at once. The caption and `is_speaking` are timed from the
        close either way, exactly as they always were.
        """
        self.is_speaking = True
        self._mood = mood
        loop = asyncio.get_running_loop()
        closed_at = loop.time()
        visual = self._call_visuals.get(utterance_id)
        try:
            # held where barge-in can reach it: the caption for a line the room
            # hears is typed here, and an interruption has to stop it mid-word
            self.current_typing_task = asyncio.create_task(self.caption.say(tags.strip(message)))

            if visual is not None and not visual.started:
                with contextlib.suppress(asyncio.TimeoutError):
                    await aio.wait_for(visual.begun.wait(), REPORT_WAIT_S)
            following = visual is not None and visual.started
            if not following:
                if visual is not None:
                    visual.fell_back = True
                self.avatar.show(mood, "talking")
            # a backend that keeps time already has every piece; the others get the line whole
            if frames and not (following and getattr(self.avatar, "supports_timeline", False)):
                self.avatar.mouth(frames, self._lipsync_fps)

            # a caption backend that shows nothing returns at once, and the
            # visuals would snap back before the room finished hearing her
            left = max(0.0, duration - (loop.time() - closed_at))
            await asyncio.gather(self.current_typing_task, asyncio.sleep(left))

            # a newer line the room is already hearing owns the face; resting it here would still its mouth
            if not self._newer_line_heard(utterance_id):
                self.avatar.show(mood, self._resting)
            self.caption.clear()
        finally:
            self.is_speaking = False

    def _newer_line_heard(self, utterance_id: str) -> bool:
        """Whether a call line opened after `utterance_id` is playing in the room right now."""
        ids = list(self._call_visuals)
        if utterance_id not in ids:
            return False
        return any(self._call_visuals[i].started and not self._call_visuals[i].ended
                   for i in ids[ids.index(utterance_id) + 1:])

    def _stop_visuals(self, keep: str = "") -> None:
        """Stops miming lines the call is no longer playing, all but `keep`."""
        for task in list(self._visual_tasks):
            task.cancel()
        for utterance_id, visual in self._call_visuals.items():
            if utterance_id != keep:
                visual.ended = True

    # --- barge-in -----------------------------------------------------------

    async def silence_unwanted(self) -> None:
        """Cuts the line in progress when the owner has just closed the door it goes out of."""
        line = self._line or next(iter(self._aloud), None)
        if line is not None and not outlets.allowed(self.config, line.route):
            await self.interrupt()

    async def interrupt(self, ramp_ms: int = 200) -> str:
        """Stops current speech/typing, in the call, in a page and on the local device alike.

        The call answers with how far it actually got — that answer is what stops
        her believing she said a whole sentence the room only half heard.
        """
        logger.info("Interruption Signal Received!")

        # stop making the rest of the line before stopping the sound: whatever
        # is still being synthesised is already words nobody will hear
        self.stops += 1
        line, self._line = self._line, None
        # the ones waiting their turn go with it: she was told to stop, not to go on to the next
        queued = [other for other in self._aloud if other is not line]
        # a page is asked before the line is cancelled: cancelling it drops what is being asked about
        if line is not None and line.route != "call":
            self._tell_page(line)
        in_page = self.browser.begin_stop(ramp_ms)
        # newest first: a line cancelled before the ones behind it would hand them its turn
        for other in reversed(queued):
            await other.cancel(end=False)
        if line is not None:
            await line.cancel(end=False)
        for other in [*queued, *([line] if line is not None else [])]:
            if other.route != "call":
                self._leave(other)

        # never blocks: the chunk being written fades out and the rest is dropped
        self.player.flush()
        self.browser.flush()

        in_call = None
        call = self.call
        if call is not None and call.live:
            in_call = self.interrupted = await call.stop(ramp_ms=ramp_ms)

        if self.current_speech_task and not self.current_speech_task.done():
            self.current_speech_task.cancel()
        if self.current_typing_task and not self.current_typing_task.done():
            self.current_typing_task.cancel()
        self._stop_visuals()

        self.caption.clear()
        self.avatar.show(self._mood, self._resting)

        self.is_speaking = False

        # last, so a slow page never keeps her face talking; the call, where others listen, comes first
        in_page = await self.browser.settle(in_page)
        if in_page is not None and in_call is None:
            self.interrupted = in_page
        for cut in (in_call, in_page):
            if cut is None or cut.complete:
                continue
            for known in (line, *queued):
                if known is not None and known.line_id == cut.id:
                    known.cut_reported = True
            talk.publish_talk(self.event_manager, "cut", line_id=cut.id,
                              heard=spoken_prefix(cut.text, cut.played_ms, cut.sent_ms))
        return "Interrupted"

    # --- shutdown -----------------------------------------------------------

    def close(self) -> None:
        """Stops everything she is putting out, right now.

        Called on the way down: a line still being spoken locally, a caption
        still being typed and the visuals of a call line are cancelled, the
        sound card is released and the stage is put back. Best-effort and
        synchronous — it runs at the very end, where there is no guarantee of
        another turn of the loop to cancel for us.
        """
        for task in (self.current_speech_task, self.current_typing_task):
            if task is not None and not task.done():
                task.cancel()
        self.current_speech_task = self.current_typing_task = None
        self._stop_visuals()
        # a line still open must stop being rendered: what it had queued would
        # otherwise keep synthesising against a model pool this shutdown closes
        line, self._line = self._line, None
        for open_line in [*self._aloud, *([line] if line is not None else [])]:
            open_line.abandoned = True
        try:
            self.player.close()
        except Exception as e:
            logger.debug(f"Letting go of the sound card failed: {e}")
        close_voice = getattr(self.tts, "close", None)
        if close_voice is not None:
            try:
                close_voice()
            except Exception as e:
                logger.debug(f"Letting go of the voice's connections failed: {e}")
        try:
            self.browser.close()
        except Exception as e:
            logger.debug(f"Stopping her voice in the page failed: {e}")
        try:
            self.caption.clear()
        except Exception as e:
            logger.debug(f"Clearing the caption on shutdown failed: {e}")
        try:
            self.avatar.show(self._mood, self._resting)
        except Exception as e:
            logger.debug(f"Restoring the avatar on shutdown failed: {e}")
        self.is_speaking = False
