import asyncio
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Set, Tuple

from src.core import talk
from src.core.agent.llm_client import LLMClient
from src.core.agent.messages import assistant_to_message, tool_result_message
from src.core.agent.streaming import SpokenCall, spoken_call
from src.core.agent.tools import Tool
from src.core.agent.types import AssistantMessage, ToolCall, Usage
from src.core.events import EventCategory, during_turn
from src.core.expression import outlets, tags
from src.core.expression.chunking import spoken_prefix
from src.core.expression.live import LiveLine
from src.core.floor.manners import CROWD_RESTARTS
from src.core.language import directive, speaks_first
from src.core.memory.store import DASHBOARD_SURFACE, WHISPER
from src.core.mind import pace
from src.core.mind.correlation import CorrelationRegistry
from src.core.mind.habits import RECENT, repeated
from src.core.mind.handoff import HandoffWorker
from src.core.mind.moods import DEFAULT_MOOD, normalize_mood
from src.core.mind.operating import unarmed
from src.core.mind.routing import (
    DASHBOARD,
    DASHBOARD_CHANNEL,
    DASHBOARD_PLATFORM,
    STAGE,
    channel_of,
    conversation_key,
    platform_of,
    purpose_of,
)
from src.core.mind.single_context import SingleContext
from src.core.mind.token_budget import budget_from_config
from src.core.mind.tools import MindTools
from src.core.mind.turnlog import TurnLog, turn_record
from src.core.mind.verdicts import DROP, NOTE, REACT, Did, judge, shown
from src.core.perception.types import Perception, PerceptionKind
from src.core.persona import anchor, role_section
from src.core.skills.platform import Sent
from src.core.skills.voice.latency import CONTEXT, GATHER
from src.core.usage import Job, job_for, spending_on
from src.utils import aio
from src.utils.logger import get_logger
from src.utils.prompts import compose
from src.utils.sanitize import clean_model_output

logger = get_logger("bea.consciousness")

# the handoff recap as a settings row: the window mirror holds entries, and
# the prose that opens the next window is not one — without this a restart
# restores the evening without its head
HANDOFF_PROSE_KEY = "handoff_prose"

# how many written perception ids the double-write guard keeps: the bus pops,
# so seeing the same id twice is a caller bug worth surviving cheaply
_STREAM_ID_CAP = 5000


# what an answer tool tells her mid-turn: the turn is still hers, and a
# promise she just made is the next thing to keep. Only the live result says
# it — the window replays her lines with the bare "Spoken." / "Sent."
GO_ON = ("The turn is still yours: do now what you said you would, answer what "
         "is still waiting — or, if that was all, end the turn by calling nothing.")
UNSAID_NEWS = ("Not said: they wrote or spoke to you while you were still saying the line "
               "before it. What they said is next: answer that, and say this only if it "
               "still fits.")
UNSAID_STOPPED = "Not said: you were stopped. Nobody heard this line."
SPOKEN_GO_ON = f"Spoken — they heard it; do not say it again. {GO_ON}"
# her voice failing is not said again at every line: she is told once, and until a
# line is heard this is what `speak` answers
VOICE_LOST = ("Your voice is not working: your last line made no sound, so this one may not "
              "be heard either. The words are only on the dashboard. If somebody needs the "
              f"answer, write it to them. {GO_ON}")
# a written answer is read, not heard, and the other side writes back: what is
# left of the turn is what she promised to do, never more to add to it
SENT_GO_ON = ("They read it as it arrives: do not add to it, and do not write it "
              "again. The turn is still yours for anything you said you would do "
              "right now, and for anyone else still waiting; if that was all, end "
              "the turn by calling nothing.")

# how long without a request before the model is worth warming up again: under the
# 90 s its connection is kept open, and far under what a prompt cache lasts
MIND_COOLS_S = 60.0
MIND_WARM_TIMEOUT_S = 10.0
WARM_UP = "[Nothing happened. Reply with the single word ok and call no tool.]"

# how long somebody who starts again has to say something, and her fade when they do
STARTS_AGAIN_S = 0.7
GIVES_WAY_RAMP_MS = 100

# enough of each dropped line to know which one it was
UNSENT_CHARS = 160


def unsent_note(p: Perception) -> str:
    """What she never got to send because this message stopped her typing.

    Her history records every line she asked for. When somebody writes while
    she is still typing, the rest of the queue is dropped — and without this
    she goes on referring to lines they never read.
    """
    unsent = (p.meta or {}).get("unsent") or []
    if not unsent:
        return ""
    quoted = []
    for line in unsent:
        flat = " ".join(str(line).split())
        if len(flat) > UNSENT_CHARS:
            flat = flat[:UNSENT_CHARS - 1].rstrip() + "…"
        quoted.append(f'"{flat}"')
    return ("[YOU STOPPED TYPING] The next message arrived while you were still "
            "typing, so you stopped. These lines of yours never went out: "
            f"{' / '.join(quoted)}. They never read them: do not talk as if they had.")


def _block(what: str, produce) -> str:
    """One part of the briefing, or nothing when building it went wrong.

    Her context is assembled from a dozen independent sources, and any one of
    them raising used to cost the entire turn — she went silent, and the log
    said only what the exception had said. Losing one block is a worse answer;
    losing every turn is not an answer at all.
    """
    try:
        return produce() or ""
    except Exception as e:
        logger.error(f"Leaving {what} out of the briefing: {e}", exc_info=True)
        return ""


def _tool_failed(call: Dict[str, Any]) -> bool:
    """A tool observation that says the call did not land."""
    return str(call.get("result", "")).startswith(("ERROR", "FAILED"))


# how many messages in a row she may send somebody who has not written back
IN_A_ROW = 2

# a chat that lost this many messages in a row is left alone for a while: told of
# each loss she tries again, and with the platform down that would never end
LOST_IN_A_ROW = 2
LOST_REST_S = 60.0

# calls of hers sent back on purpose: the rule worked, nothing broke
NOT_SENT = "FAILED: not sent"
NOT_YET = "FAILED: not yet"
_HELD = (NOT_SENT, NOT_YET, UNSAID_NEWS, UNSAID_STOPPED)


# how a game action says it did not get there
_WENT_WRONG = ("FAILURE", "FAILED", "ERROR", "TIMEOUT", "INTERRUPTED")


def _went_wrong(result: str) -> bool:
    return result.lstrip().upper().startswith(_WENT_WRONG)


def _same_args(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """The same request, however the model spelled it this time: "TommyCommandos"
    and "tommycommandos", 3 and "3", an empty argument and a missing one."""
    def plain(args: Dict[str, Any]) -> Dict[str, str]:
        return {str(k): " ".join(str(v).split()).lower() for k, v in (args or {}).items()
                if v not in (None, "", [], {})}
    return plain(a) == plain(b)


def with_pictures(frame: Dict[str, Any], pictures: List[Any]) -> Dict[str, Any]:
    """The frame with what she sees beside it, for this one request.

    A copy: the pictures never join the window, where each would be paid for
    again on every turn after it.
    """
    if not pictures:
        return frame
    parts: List[Dict[str, Any]] = [{"type": "text", "text": frame["content"]}]
    for seen in pictures:
        parts.append({"type": "text", "text": seen.caption})
        parts.append({"type": "image_url", "image_url": {"url": seen.url}})
    return {**frame, "content": parts}


def without_pictures(messages: List[Dict[str, Any]]) -> bool:
    """Takes every picture out of a request, in place. True when there was one."""
    found = False
    for m in messages:
        if isinstance(m.get("content"), list):
            m["content"] = m["content"][0].get("text", "")
            found = True
    return found


def looks_like_no_eyes(error: BaseException) -> bool:
    """Whether a provider is refusing the pictures, as opposed to failing."""
    text = str(error).lower()
    return any(word in text for word in ("image", "vision", "multimodal", "unknown variant"))


class Consciousness:
    """The single, always-on mind.

    One context, one loop: it drains perceptions from every surface, orders
    them by priority, reasons over the one sliding window, and acts through
    unified tools. Speaking is non-blocking and game actions run async, so she
    can talk and play at once. A telegram DM and a minecraft session live in
    the same window — answering one never forgets the other.
    """

    # the mind's own ways of answering that the manuals have to name
    _ANSWER_TOOLS = {"speak", "stay_silent", "say_nothing"}

    # the only calls that end a turn on their own: choosing to say nothing.
    # Saying something never does. A turn is a loop, the way an agent works:
    # she keeps going — talks, acts, talks again — until a step in which she
    # calls nothing. `speak` used to end it, and "ok, I'll do that" was the
    # last thing she ever did about it: the tool she had just promised was
    # never called, because there was no step left to call it in.
    _ENDING_TOOLS = {"stay_silent", "say_nothing"}

    # how long shutdown waits for a message still being typed out
    _DELIVERY_GRACE = 10.0

    # how long one skill may hold the shutdown. Sequential and unbounded meant
    # a single hung connection (telegram polling, the game socket) ate the
    # whole stop and starved every skill after it — including the discord bot.
    _SURFACE_STOP_TIMEOUT = 5.0

    # one rescue, not a loop: plain text is private thinking, so a text-only
    # answer means nobody heard her. Rather than staying mute, she gets told once.
    # somebody spoke to her and is still waiting while she keeps busy: she is
    # reminded once, after this many of her steps that answered nobody
    _WAITING_STEPS = 2

    _NO_TOOL_NUDGE = (
        "[NOTICE — nobody saw your last message: plain text is private thinking. "
        "Call {doors} now with your answer, or stay_silent/say_nothing "
        "if it needs none.]"
    )

    def __init__(self, *, config, llm, bus, expression, surfaces, history_manager,
                 event_manager, soul_getter, operating_getter, memory, profiler,
                 attention=None, affect=None, warm_ears=None):
        self.config = config
        # opens the transcriber's connection while somebody is still talking
        self.warm_ears = warm_ears
        self.llm = llm
        self.bus = bus
        self.expression = expression
        self.surfaces = surfaces
        self.history = history_manager
        self.events = event_manager
        self.attention = attention
        self.affect = affect
        # append-only durable log (dream/recall/dashboard read it; no context
        # is ever built from it) and the background profiler of person cards.
        # required, not optional: a defaulted `memory=None` let a refactor drop
        # the wiring and every write return at its own first line, for days
        self.memory = memory
        self.profiler = profiler
        self._get_soul = soul_getter
        self._get_operating = operating_getter
        self.background_llm: Optional[LLMClient] = None

        cc = config.consciousness
        # the one sliding window: every turn is mirrored here for the budget,
        # and the handoff prose it produces comes back as continuity
        budget, hot = budget_from_config(cc)
        self.sliding_window = SingleContext(budget, hot_tokens=hot, store=memory.window)
        # the loop the window belongs to: a resize posted from a dashboard
        # thread has to land on it, never run beside it
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._handoff = HandoffWorker(language=getattr(config, "language", ""))
        self._handoff_task: Optional[asyncio.Task] = None
        # every persist in flight, not just the latest: a fast pair of turns
        # must not orphan the first write while the second is awaited
        self._persist_tasks: set = set()
        self._read_knobs(cc)
        # the follow-up gate reads the one window, never sqlite: without this
        # the gate is blind and every "are they answering me" is a flat no
        if attention is not None and getattr(attention, "window", None) is None:
            attention.window = self.sliding_window

        # what provoked the turn in flight: `speak` needs it to know who to pin
        # a strong reaction on, and a tool handler is not handed the batch
        self._batch: List[Perception] = []
        # ids already on the stream: a second write of the same perception is
        # a caller bug, not a second event — skip it instead of duplicating
        self._stream_ids: Dict[str, None] = {}
        self.total_tokens = 0
        self.total_calls = 0
        self.alive = False
        self.sleeping = False
        self._loop_task: Optional[asyncio.Task] = None
        self._action_task: Optional[asyncio.Task] = None
        # what her hands still have to do, in the order she asked, and the plan
        # it belongs to: things asked in one turn queue, a later one replaces them
        self._action_queue: List[Tuple[Tool, Dict[str, Any]]] = []
        # what she has asked for and is not over yet, each with the step that asked
        self._unfinished: List[Tuple[int, str, Dict[str, Any]]] = []
        self._steps_taken = 0
        self._action_plan = -1
        # the calls of this step that only set something going in the background
        self._backgrounded: set = set()
        # what the turn in flight is about, for the token count
        self._job = Job()
        # this turn has already been given its one extra step by a skill
        self._pushed = False
        # a line already on its way out while the tool call that asked for it is
        # still being written
        self._live: Optional[LiveLine] = None
        # the turn in flight, so the call can call it off: somebody went on
        # talking before she had said or done anything about the first half
        self._turn_task: Optional[asyncio.Task] = None
        self._start_over = False
        # when the model was last asked for anything: a while ago, it has gone cold
        self._asked_at = time.monotonic()
        # the tool running right now, if any: one half way through is never cut
        self._dispatching: Optional[str] = None

        # tools she is not given on the step in flight: act first, then talk
        self._held_back: Set[str] = set()
        self._room_checked: Set[str] = set()
        self._chatty: Set[str] = set()
        self._heard_at: Dict[Tuple[str, str], Tuple[int, int]] = {}
        # the turn whose actions share one queue: what she asks for across the
        # steps of one turn is one plan, until something new reaches her
        self._plan_id = 0

        # what this turn has done so far, for the record written at the end of it
        self._thought: List[str] = []
        self._acted: List[Dict[str, Any]] = []
        # the turn she is on, or was last on, and what it took
        self._turn_id = ""
        self._tally: Dict[str, Any] = {}
        self._otherwise_answered: Set[str] = set()
        self._said: Optional[Dict[str, Any]] = None
        # every line she said this turn, in order: a turn is a loop now, and
        # she may talk, act and talk again within it
        self._spoken: List[Dict[str, Any]] = []
        # a message in the owner's chat that was read out loud as well
        self._read_out: Optional[Dict[str, Any]] = None
        self._sent: List[Dict[str, Any]] = []
        # what she typed into a game, this turn
        self._typed: List[Dict[str, str]] = []
        # the turn as it went, in order: what she was shown, said and did. The
        # window is written from it, so it reads the way it happened
        self._journal: List[Tuple[str, float, Any]] = []
        # words she wrote that no tool has carried anywhere yet: the rescue
        # at the end of the turn is owed to them, and the log must be able
        # to say a turn ended mute and why
        self._unheard_words = False
        self._rescued = False
        self._pushed = False
        # she wrote in the owner's chat herself this turn, and the line on its way out is for it
        self._wrote_page = False
        self._live_to_page = False
        # shown to her mid-turn, these never come back as a turn of their own
        self._owed: set = set()
        # who spoke to her directly this turn and has had no answer yet, by
        # conversation, with the step at which she was shown them. A loop that
        # keeps her busy must never be one in which the people talking to her
        # are left hanging: they are reminded to her, and the turn does not end
        # quietly over them
        self._waiting: Dict[str, Tuple[str, int]] = {}
        # how many times in a row this turn was started over for the call
        self._restarts = 0
        # she stopped a line she had just started, for somebody who was not done
        self._gave_way = False
        self._reminded: set = set()
        # a line of hers started streaming during this step: the step is no
        # longer only thinking, and is never cut short
        self._line_opened = False
        self._bg_tasks: set = set()
        # the written answers still going out: shutdown waits for these, so a
        # conversation does not end halfway through her own sentence
        self._deliveries: set = set()
        # chats whose last messages never landed: how many in a row, and when the last did not
        self._lost_in: Dict[str, Tuple[int, float]] = {}
        # her last line made no sound at all, and none has been heard since
        self._voice_lost = False
        if self.expression is not None:
            self.expression.on_line_over = self._line_over
        self.turns = TurnLog(
            cc.get("turn_log_dir", "data/turns"), cc.get("turn_log_days", 14),
        ) if cc.get("turn_log", True) else None

        # a request lifecycle, not part of thinking
        self.correlations = CorrelationRegistry()

        self.tools = MindTools(surfaces, speak=self._speak, stay_silent=self._stay_silent,
                               send_text=self._send_text, react_to=self._react_to,
                               say_nothing=self._say_nothing,
                               voice=lambda: self.expression.voice_route,
                               # by the switches and never by the turn: a schema that
                               # moved with every line would cost the prompt cache
                               reads_page_aloud=lambda: (
                                   self.expression.voice_route == "local"
                                   and not outlets.dashboard_written(self.config)))
        # the skill sections the promise check last looked at: it only has
        # something to say when they change, and they change rarely
        self._promised: str = ""

    def _read_knobs(self, cc: Dict[str, Any]) -> None:
        """The live knobs, read the same way at start and on every reload."""
        self._handoff_enabled = bool(cc.get("context_handoff", True))
        # ram first: the turn only marks the window dirty, and the write
        # happens behind it — never inside it
        self._persist_after_turn = bool(cc.get("window_persist_after_turn", True))
        # how long a turn waits for retrieved context before answering
        # without it: the disk must never hold the conversation hostage
        self._dynamic_timeout = float(cc.get("dynamic_context_timeout", 5.0))
        self.idle_after = cc.get("idle_after", 30.0)
        self.burst_steps = cc.get("burst_steps", 12)
        self.correlation_timeout = cc.get("correlation_timeout", 90.0)
        # whether a line starts being spoken while the model is still writing it
        self.stream_speech = bool(cc.get("stream_speech", True))

    # --- lifecycle ----------------------------------------------------------

    async def start(self):
        self.alive = True
        self._loop = asyncio.get_running_loop()
        # before the first turn, not after: the follow-up gate and the
        # cooldowns read the window, and a restart used to leave them blind to
        # a conversation that was two minutes old
        restored = self.sliding_window.restore()
        if restored:
            logger.info(f"Window restored: {restored} entr(ies) from the last run.")
        self._load_bridge()
        for s in self.surfaces.all():
            try:
                await s.start()
            except Exception as e:
                logger.error(f"Surface '{s.name}' failed to start: {e}")
        self._listen_to_the_call()
        self._loop_task = asyncio.create_task(self.run())
        logger.info("Consciousness started.")

    @property
    def thinking(self) -> bool:
        """Whether a turn is going on."""
        return self._turn_task is not None

    def sleep(self, reason: str = "") -> None:
        """Bea goes to sleep: stop reacting and show the sleeping avatar."""
        if self.sleeping:
            return
        self.sleeping = True
        try:
            self.expression.set_state("sleeping")
        except Exception as e:
            logger.error(f"Failed to set sleeping avatar: {e}")
        self.events.publish(EventCategory.SYSTEM, "consciousness", f"Bea fell asleep ({reason}).")
        logger.info(f"Consciousness asleep ({reason}).")

    def wake(self) -> None:
        """Bea wakes up: resume reacting and restore the normal avatar."""
        if not self.sleeping:
            return
        self.sleeping = False
        try:
            self.expression.set_state("idle", mood=DEFAULT_MOOD)
        except Exception as e:
            logger.error(f"Failed to restore avatar on wake: {e}")
        self.events.publish(EventCategory.SYSTEM, "consciousness", "Bea woke up.")
        logger.info("Consciousness awake.")

    async def set_surface_active(self, name: str, state: bool) -> None:
        """Live capability toggle from the UI: arm/disarm a surface at runtime."""
        s = self.surfaces.get(name)
        if not s:
            return
        if state and not s.active:
            await s.start()
        elif not state and s.active:
            await s.stop()
        logger.info(f"Surface '{name}' -> {'active' if s.active else 'inactive'}.")

    async def stop(self):
        self.alive = False
        # a written answer is handed over and not waited on, so at shutdown
        # there may be lines of it still going out at a human pace. Dropping
        # them would end a conversation halfway through her own sentence.
        await self._drain_deliveries()
        # background flushes still in flight must land first: otherwise one
        # could overwrite with an older snapshot what is flushed below
        pending = [t for t in self._persist_tasks if not t.done()]
        self._persist_tasks.clear()
        for task in pending:
            try:
                await asyncio.shield(task)
            except (asyncio.CancelledError, Exception):
                pass
        # the one synchronous write: stopping is the moment blocking on the
        # disk is correct, and this is what a restart wakes up to
        try:
            if self.sliding_window.flush():
                logger.info("Window flushed at shutdown.")
            self._save_bridge()
        except Exception as e:
            logger.warning(f"Could not flush the window at shutdown: {e}")
        if self._loop_task:
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
        # a swap landing after shutdown would rewrite a window nobody reads;
        # cancel it and consume it so no exception goes unretrieved
        if self._handoff_task:
            self._handoff_task.cancel()
            try:
                await self._handoff_task
            except (asyncio.CancelledError, Exception):
                pass
            self._handoff_task = None
        await self._cancel_background()
        await asyncio.gather(*(self._stop_surface(s) for s in self.surfaces.all()))
        logger.info("Consciousness stopped.")

    async def _stop_surface(self, s) -> None:
        """Stops one skill without letting it hold the shutdown hostage."""
        try:
            await aio.wait_for(s.stop(), timeout=self._SURFACE_STOP_TIMEOUT)
        except (asyncio.TimeoutError, TimeoutError):
            logger.error(f"Surface '{s.name}' did not stop in "
                         f"{self._SURFACE_STOP_TIMEOUT:.0f}s; carrying on.")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            # said out loud: a skill that fails to stop may leave a process behind
            logger.error(f"Surface '{s.name}' failed to stop: {e}")

    async def _cancel_background(self) -> None:
        """Cancels an action of hers, a profile pass or a line still playing."""
        pending = [t for t in (self._action_task, *self._bg_tasks) if t is not None and not t.done()]
        self._action_task = None
        for task in pending:
            task.cancel()
        # consumed, so none of them is reported as an exception never retrieved
        await asyncio.gather(*pending, return_exceptions=True)

    # --- HTTP correlation ---------------------------------------------------

    def register_correlation(self, route: str = "local") -> "tuple[str, asyncio.Future]":
        """Lets an HTTP caller wait for Bea's next spoken reply to its input."""
        return self.correlations.register(route)

    # --- the loop -----------------------------------------------------------

    async def run(self):
        while self.alive:
            started_over = False
            turn = ""
            try:
                idle = self.surfaces.get("idle")
                patience = idle.patience(self.idle_after) if idle and idle.active else None
                if patience is not None:
                    batch = await self.bus.wait_or_idle(patience)
                else:
                    # monologue is off, or she has said enough to an empty room:
                    # block until something real happens, never self-trigger
                    batch = await self.bus.drain()
                batch = [p for p in batch if not p.is_withdrawn]

                if idle:
                    idle.noticed(batch)

                # a caller the batch carries must still be freed, not left
                # hanging until its timeout
                self.correlations.start_batch(batch)

                # written down before any gate decides it deserved a turn: what
                # she is asked about tomorrow is what happened, not what she
                # chose to answer
                self._remember(batch)

                # asleep: she stops reacting, not perceiving. The stream above
                # keeps everything for the consolidation; the window stays out
                # of it, because she is not there to experience any of it.
                if self.sleeping and self._spoken_to(batch):
                    self._end_light_sleep()
                if self.sleeping:
                    self._show_slept_through(batch)
                if self.sleeping or not batch:
                    continue

                # texture, not events: game snapshots already live in the live
                # state, and reasoning over every heartbeat would burn the
                # budget for nothing. Everything else wakes the one loop.
                if not self._needs_mind(batch):
                    continue

                if all(p.kind is PerceptionKind.IDLE for p in batch):
                    # nothing to wander with: no key yet, and nobody asked her anything
                    if getattr(self.llm, "missing", False):
                        continue
                    # her mind wanders out loud: with no voice there is nowhere for it to go
                    if self.expression.voice_route is None:
                        continue
                    if idle:
                        idle.filling()

                turn = self._turn_id = uuid.uuid4().hex[:12]
                started_over = await self._run_turn(batch)
            except asyncio.CancelledError:
                break
            except Exception as e:
                # the message alone names neither the line nor the skill it came
                # from, and this is the one place every turn fails through
                # a timeout's message is empty: the type is then all there is
                logger.error(f"Consciousness loop error: {type(e).__name__}: {e}",
                             exc_info=True)
                with during_turn(turn):
                    self.events.publish(EventCategory.ERROR, "consciousness",
                                        f"A turn failed: {type(e).__name__}: {e}",
                                        metadata={"page": self._answering_page()})
                await asyncio.sleep(1)
            finally:
                # a turn that raised must not leave its caller hanging for the
                # whole correlation timeout. One started over is still owed its
                # answer: the same callers come back with the same batch.
                if not started_over:
                    self._restarts = 0
                    self.correlations.release()
                await self._drop_unspoken()

    async def _run_turn(self, batch: List[Perception]) -> bool:
        """One turn, in a task the call can call off. True when it was started over.

        Waited on rather than awaited, so a turn called off from outside and the
        loop itself being stopped stay two different things.
        """
        # what `_can_start_over` reads, true of this turn from its first moment
        # rather than from wherever `_turn` gets round to resetting it
        self._batch = list(batch)
        self._clear_the_turn()
        self._start_over = False
        # an idle tick is her own mind wandering, not somebody waiting on an answer
        thinking = not all(p.kind == PerceptionKind.IDLE for p in batch)
        if thinking:
            self.expression.show_thinking(True)
            # somebody is waiting on an answer: the sound card opens while the model thinks, not when she speaks
            warm_up = getattr(self.expression, "warm_up", None)
            if warm_up is not None:
                warm_up()
        self._tally = {}
        began = time.perf_counter()
        # whatever is published from inside the turn says which one it belongs to
        with during_turn(self._turn_id):
            task = asyncio.create_task(self._turn(batch))
        self._turn_task = task
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise
        finally:
            self._turn_task = None
            if thinking:
                self.expression.show_thinking(False)
        if task.cancelled():
            if not self._start_over:
                raise asyncio.CancelledError()
            self._show_over(began, "restarted")
            # what they said so far goes back on the bus, where it waits for the
            # rest of the sentence and comes back as one turn
            back = [p for p in self._batch or batch if not p.is_withdrawn]
            for p in back:
                self.bus.put(p)
            # nothing left of it: they were not done, and the whole line is coming
            return bool(back)
        error = task.exception()
        if error is not None:
            self._show_over(began, "failed")
            raise error
        self._show_over(began)
        return False

    # --- thinking before it is certain ----------------------------------------

    @property
    def free_to_guess(self) -> bool:
        """Whether a guess would start a turn of its own, one that can be called off.

        In the middle of anything else it would only be steered into what she
        is doing, where it cannot be taken back.
        """
        return self._turn_task is None or self._can_start_over()

    def confirm(self, p: Perception) -> None:
        """The guess was right: it happened, and it is written down."""
        if p.guess is not None:
            p.guess.settle(True)
        self._remember([p])

    def withdraw(self, p: Perception) -> bool:
        """The guess was wrong. True when nothing is left of it anywhere.

        False when she had already done something about it: then it stays
        something she heard, and what comes next is the rest of it.
        """
        in_turn = self._turn_task is not None and any(q is p for q in self._batch)
        # already called off for something else they said: nothing came of it either
        if in_turn and not self._start_over and not self._can_start_over():
            self.confirm(p)
            return False
        if p.guess is not None:
            p.guess.settle(False)
        if in_turn and self._turn_task is not None and not self._start_over:
            logger.info("They were not done: dropping what she was thinking.")
            self._start_over = True
            self._turn_task.cancel()
        return True

    async def _until_certain(self) -> None:
        """Waits until everything this turn is about has actually happened."""
        for p in list(self._batch):
            if p.is_guess and p.guess is not None:
                await p.guess.settled()

    # --- somebody in the call went on talking --------------------------------

    def _listen_to_the_call(self) -> None:
        voice = self.surfaces.get("voice:discord")
        channel = getattr(voice, "channel", None)
        if channel is not None:
            channel.on_hearing = self._on_hearing

    def _on_hearing(self, user_id: str, state: str) -> None:
        """The rest of somebody's sentence is on its way: start over, if nothing is lost.

        Only `sent` counts. A cough or a breath also starts somebody talking,
        and her line simply waits for it to be over; a turn on its way to the
        transcriber is words, and answering what came before them is answering
        half of what was meant.
        """
        if state == "start":
            if self.warm_ears is not None:
                threading.Thread(target=self.warm_ears, daemon=True, name="stt-warm").start()
            self._warm_the_mind()
            if self._is_answering(user_id):
                self._in_background(self._mind_the_start(user_id))
        if not self._worth_starting_over(user_id, state) or not self._can_start_over():
            return
        logger.info("They kept talking before she said anything: "
                    "starting the turn over with the rest of it.")
        self._start_over = True
        self._restarts += 1
        if self._turn_task is not None:
            self._turn_task.cancel()

    def _is_answering(self, user_id: str) -> bool:
        """Whether the turn in flight is about what this person in the call said.

        Not in a crowd: people talk over each other there, and nobody gives way.
        """
        return self._turn_task is not None and not self._call_is_crowded and any(
            p.kind is PerceptionKind.VOICE and str((p.meta or {}).get("user_id")) == user_id
            for p in self._batch)

    async def _mind_the_start(self, user_id: str) -> None:
        """Somebody she is answering has started again: were they only catching their breath?

        Half a second of silence is the end of most turns, not of all of them.
        Her line may be a few milliseconds old, or on its way out: the floor was
        free when it left, so this watches for it instead of looking once.

        A cough starts like a word does. She stops only once the bot has heard
        enough voice to send it as a turn (`voiced`): stopping for less would
        leave her silent, with nothing on its way to answer.
        """
        limit = getattr(self.surfaces.get("voice:discord"), "gives_way_ms", 0)
        if limit <= 0 or self._finishes_her_line:
            return
        call = getattr(self.expression, "call", None)
        talking = getattr(call, "talking", {})
        voiced = getattr(call, "voiced", set())
        hers = None
        until = time.monotonic() + STARTS_AGAIN_S
        while time.monotonic() < until and user_id in talking and self._is_answering(user_id):
            line = getattr(call, "current", None)
            if line is not None:
                # judged by where she was when they started, not when it was sure
                if line is not hers and (line.over or line.played_ms > limit):
                    return
                hers = line
                if user_id in voiced:
                    self._gave_way = True
                    await self._give_way(user_id)
                    return
            await asyncio.sleep(0.02)

    async def _give_way(self, user_id: str) -> None:
        """Stops at once, as anybody would, and lets them finish."""
        logger.info("They were not done: she stops and lets them finish.")
        voice = self.surfaces.get("voice:discord")
        told = getattr(voice, "foreseen", None)
        if told is not None:
            told(user_id, right=False)
        await self.expression.interrupt(ramp_ms=GIVES_WAY_RAMP_MS)

    def _warm_the_mind(self) -> None:
        """Asks the model for nothing, while somebody who will need it is still talking.

        After a silence the next request pays for a new connection and for a
        prompt the provider no longer has at hand, which together cost more than
        half a second (docs/performance.md#voice-turn). Everything the turn will
        send that is already known goes out now, so it finds both ready.
        """
        idle = time.monotonic() - self._asked_at
        voice = self.surfaces.get("voice:discord")
        if (idle < MIND_COOLS_S or self.sleeping or self._turn_task is not None
                or getattr(self.llm, "missing", False)
                or not getattr(voice, "thinks_ahead", False)):
            return
        self._asked_at = time.monotonic()
        self._in_background(self._ask_for_nothing())

    async def _ask_for_nothing(self) -> None:
        try:
            messages = [self._system_message(),
                        *self.sliding_window.replay(armed=set(self.tools.names())),
                        {"role": "user", "content": WARM_UP}]
            with spending_on("upkeep"):
                await aio.wait_for(
                    self.llm.complete(messages, tools=self.tools.schemas(without=set())),
                    timeout=MIND_WARM_TIMEOUT_S)
        except Exception as e:
            logger.debug(f"the model could not be warmed: {e}")

    def _worth_starting_over(self, user_id: str, state: str) -> bool:
        """Whether this is the rest of what the turn is about.

        In a crowd a stranger to the turn is not the rest of anything, and
        starting over for every voice is how she never gets to open her mouth.
        """
        voices = [p for p in self._batch if p.kind == PerceptionKind.VOICE]
        whole = [p for p in voices if not p.is_partial]
        if voices and not whole:
            # she was deciding whether to cut in, and they have finished
            return state == "end" and any(
                str((p.meta or {}).get("user_id")) == user_id for p in voices)
        if state != "sent":
            return False
        if not self._call_is_crowded:
            return True
        return self._restarts < CROWD_RESTARTS and any(
            str((p.meta or {}).get("user_id")) == user_id for p in whole)

    @property
    def _call_is_crowded(self) -> bool:
        channel = getattr(self.surfaces.get("voice:discord"), "channel", None)
        return bool(getattr(channel, "crowded", False))

    @property
    def _finishes_her_line(self) -> bool:
        return bool(getattr(self.surfaces.get("voice:discord"), "finishes_her_line", False))

    def _cuts_in_on_her(self, p: Perception, among: List[Perception]) -> bool:
        """Whether a line from the call is one to drop everything for."""
        if p.kind is not PerceptionKind.VOICE or p.is_partial:
            return False
        if not self._call_is_crowded or p.surface != "voice:discord":
            return True
        if self.attention and self.attention.addressed(p):
            return True
        return p.author is not None and any(
            q.author is not None and q.author.identity == p.author.identity
            for q in among if q is not p and q.kind is PerceptionKind.VOICE)

    def _barged_in(self, batch: List[Perception]) -> bool:
        """Whether what was heard stops the line she is in the middle of."""
        if not self.expression.is_speaking:
            return False
        current = getattr(getattr(self.expression, "call", None), "current", None)
        if getattr(current, "over", False) or (current is not None and self._finishes_her_line):
            return any(p.kind == PerceptionKind.VOICE and p.surface != "voice:discord"
                       for p in batch)
        return any(self._cuts_in_on_her(p, []) for p in batch)

    def _can_start_over(self) -> bool:
        """Whether calling this turn off costs nothing but the thinking.

        Nothing said, nothing sent, no tool run or half way through, nothing of
        hers in the room — and the turn is about the call at all.
        """
        task = self._turn_task
        if task is None or task.done():
            return False
        if not any(p.kind == PerceptionKind.VOICE for p in self._batch):
            return False
        if self._acted or self._said is not None or self._sent or self._typed:
            return False
        if self._dispatching not in (None, "speak"):
            return False
        if self.expression.is_speaking:
            return False
        return not self._line_heard(self._live)

    @staticmethod
    def _line_heard(line: Optional[LiveLine]) -> bool:
        """Whether any of this line has already left for the room."""
        if line is None:
            return False
        return bool(line.spoken) or getattr(line, "state", {}).get("seq", 0) > 0

    async def _turn(self, batch: List[Perception]) -> None:
        """One batch, one frame, one turn."""
        is_idle = all(p.kind == PerceptionKind.IDLE for p in batch)
        if not is_idle:
            logger.info(f"batch of {len(batch)} perception(s): "
                        f"{', '.join(p.surface for p in batch)}")

        # a voice input barges in on an ongoing monologue; text is just queued.
        # The call answers how far she got only once its fade is over, and the
        # frame is the one thing that needs the answer: the context is built
        # while she fades rather than after
        barge: Optional[asyncio.Task] = None
        if self._barged_in(batch):
            barge = asyncio.create_task(self.expression.interrupt())

        # the stopwatch of the turn somebody in the call is waiting on, if this is it
        latency = self._voice_latency if self._from_the_call(batch) else None
        clocked = latency.turn if latency else None
        if latency:
            latency.mark(GATHER)

        try:
            annotated = self._annotate(batch)
            self._show_reading(annotated)
            # the perception that pulled hardest is what the turn is spent on
            self._job = self._job_of([p for p, _ in annotated])
            t_ctx = time.perf_counter()
            system = self._system_message()
            # replayed as plain text, her past lines taught her to answer in it
            window_msgs = self.sliding_window.replay(armed=set(self.tools.names()))
            briefing = await self._build_briefing(batch, is_idle=is_idle)
            if not is_idle:
                logger.info(f"context built in {(time.perf_counter() - t_ctx) * 1000:.0f}ms")
        finally:
            if barge is not None:
                await barge
        if latency:
            latency.mark(CONTEXT)
        context: List[Dict[str, Any]] = [system, *window_msgs]
        if briefing:
            context.append(briefing)
        frame = self._frame(annotated)
        context.append(with_pictures(frame, self.surfaces.pictures(batch)))
        self._batch = list(batch)

        t_turn = time.perf_counter()
        steps = 0
        spent = Usage()
        self._clear_the_turn()
        self._owes_a_line = any(self._talks_to_her(p) for p in batch)
        self._stops_seen = getattr(self.expression, "stops", 0)
        self._note("shown", annotated)
        self._wait_for(annotated, 0)
        last: Optional[AssistantMessage] = None
        for _ in range(self.burst_steps):
            # whatever arrived since the last step joins the context. It never
            # stops what she is doing and never makes her wait: it is simply
            # there at her next step, to answer, fold in, or let pass
            steer = self._steering()
            if steer:
                self.correlations.extend_batch(steer)
                self._remember(steer)
                if any(self._talks_to_her(p) for p in steer):
                    self._owes_a_line = True
                    self._stops_seen = getattr(self.expression, "stops", 0)
                if self._needs_mind(steer):
                    answered = self._answered()
                    still_coming = [p for p in steer if not self._is_answered(p, answered)]
                    after_reply = [p for p in steer if self._is_answered(p, answered)]
                    for part, after in ((still_coming, False), (after_reply, True)):
                        if not part:
                            continue
                        steered = self._annotate(part)
                        self._show_reading(steered)
                        steer_frame = self._frame(steered, steering=True, after_reply=after)
                        # a photo sent mid-turn is seen too; the game is not looked at again
                        context.append(with_pictures(steer_frame, self.surfaces.attachments(part)))
                        self._note("shown", steered)
                        # a decision taken on news replaces the plan made before it
                        self._plan_id += 1
                        self._wait_for(steered, steps)
                    self._owed |= {self._room(p) for p in after_reply if p.is_memorable}
                    self._batch.extend(steer)
            if not self._batch:
                break

            reminder = self._reminder(steps)
            if reminder:
                context.append({"role": "user", "content": reminder})

            # somebody who spoke meanwhile is never made to wait for her hands
            self._held_back = (set() if steps or self._waiting
                               else self.surfaces.held_back(self._batch))
            steps += 1
            assistant = await self._step(context, label="" if is_idle else f"step {steps}",
                                         cuttable=True)
            if assistant is None:
                # somebody in the call spoke while she was only thinking: the
                # step is dropped and the next one starts with their words in it
                continue
            last = assistant
            spent = spent + assistant.usage
            if self._gave_way:
                # what she had to say was about half of it: the rest is on its way
                break
            if not self._turn_is_over(assistant):
                continue
            undone = self._left_undone()
            if undone is not None:
                # a world still waiting on her (a game she only talked about
                # playing) gets one more step, and only one
                context.append({"role": "user", "content": undone})
                continue
            # she is done, but the room may not be: what arrived while she was
            # deciding to stop is read now, in this turn, rather than queued
            # behind it as a turn of its own
            if self.bus.has_waiting():
                continue
            break

        self._held_back = set()
        # nobody heard her: either she only wrote plain text, which is
        # private thinking, or every tool she reached for failed. Both
        # end the same way and both get the same one rescue — the
        # question is whether anything landed, never whether she tried
        owed = self._still_owed(last)
        waiting = dict(self._waiting)
        mute = self._needs_answer(batch) and not self._reached_someone()
        if mute or owed or waiting:
            # said out loud on the way in: a turn that ends mute must read as
            # a failure in the log, never as her choice to stay quiet
            self._rescued = True
            if mute or owed:
                reason = (self._silence_reason() if not owed else
                          f"unanswered since her reply: {', '.join(sorted(owed))}")
                nudge = self._no_tool_nudge()
                if waiting:
                    nudge += "\n" + self._waiting_note(waiting, ending=True)
            else:
                reason = f"spoken to and never answered: {', '.join(sorted(waiting))}"
                nudge = self._waiting_note(waiting, ending=True)
            logger.warning(f"A turn reached nobody ({reason}) - asking once more.")
            context.append({"role": "user", "content": nudge})
            steps += 1
            # never cuttable: the rescue always comes back with a message
            rescue = await self._step(context)
            if rescue is not None:
                spent = spent + rescue.usage
            if not self._reached_someone() or self._still_owed(rescue):
                logger.error(
                    "Still unheard after the rescue: this turn ends with nobody there.")
                self.events.publish(
                    EventCategory.ERROR, "consciousness",
                    "A turn ended with words nobody heard, even after the one rescue.",
                    metadata={"thought": (self._thought or [""])[-1][:300],
                              "tools": [c["tool"] for c in self._acted],
                              "page": self._answering_page()},
                )
            elif self._waiting:
                logger.warning("Still unanswered after the reminder: "
                               f"{', '.join(sorted(self._waiting))}.")

        self._tally = {"steps": steps, "tokens": spent.total}
        if not is_idle:
            elapsed_ms = (time.perf_counter() - t_turn) * 1000
            logger.info(f"turn done: {steps} llm call(s), {spent.total} tokens, "
                        f"in {elapsed_ms:.0f}ms")
            self._publish_cost(steps, spent, elapsed_ms)
            self._write_down(context, self._batch, steps, spent, elapsed_ms,
                             rescued=self._rescued)
            self._profile_background(self._batch)
        # she said nothing out loud: there is no first sound to wait for. Only
        # this turn's own stopwatch, never one a later turn has since started
        if latency and self._said is None and latency.turn is clocked:
            latency.abandon()
        self._record_window()
        self._schedule_persist()
        self._schedule_handoff()

    def _clear_the_turn(self) -> None:
        """Everything that is true of one turn only, as it is before the turn."""
        self._thought, self._acted, self._said, self._sent = [], [], None, []
        self._typed = []
        self._spoken = []
        self._read_out = None
        self._wrote_page = False
        self._journal = []
        self._owed = set()
        self._waiting, self._reminded = {}, set()
        self._unheard_words = False
        self._rescued = False
        self._gave_way = False
        # somebody who hears her said something she has not answered out loud yet
        self._owes_a_line = False
        # how many times she had been stopped when she last read what they said
        self._stops_seen = getattr(self.expression, "stops", 0)
        # left set it was one push for the whole run: she stood still for an hour
        self._pushed = False
        self._held_back = set()
        # the reply tools already sent back once for the wrong room, this turn
        self._room_checked: Set[str] = set()
        # the chats one message too many was already held back from once, this turn
        self._chatty: Set[str] = set()
        self._heard_at: Dict[Tuple[str, str], Tuple[int, int]] = {}
        # the rooms answered with a skill's own tool or with an emoji, this turn
        self._otherwise_answered: Set[str] = set()
        self._plan_id += 1

    def _note(self, what: str, detail: Any) -> None:
        """One line of the turn's journal, in the order it happened."""
        self._journal.append((what, time.time(), detail))

    @staticmethod
    def _job_of(batch: List[Perception]) -> Job:
        """What this turn is spent on, and on whose words."""
        if not batch:
            return Job()
        about = batch[0].kept if batch[0].is_memorable else ""
        more = f" (+{len(batch) - 1})" if about and len(batch) > 1 else ""
        return job_for(purpose_of(batch[0]), about + more)

    @staticmethod
    def _from_the_call(batch: List[Perception]) -> bool:
        """Whether somebody in the voice call is waiting on this turn."""
        return any(p.kind == PerceptionKind.VOICE and p.surface == "voice:discord"
                   for p in batch)

    async def _step(self, context: List[Dict[str, Any]], label: str = "",
                    cuttable: bool = False) -> Optional[AssistantMessage]:
        """One model call, and every tool it asked for. `label` names it in the log.

        A `cuttable` step in a live call is dropped — and None returned — when
        somebody in the call says something while it is still only thinking:
        nothing has been said or run yet, so all it costs is the thinking, and
        waiting for it to finish before reading them was up to a whole model
        call of dead air in front of her answer.
        """
        self._steps_taken += 1
        self._backgrounded = set()
        self._line_opened = False
        t_llm = time.perf_counter()
        with spending_on(self._job):
            if cuttable and self._cuttable():
                assistant = await self._think_unless_spoken_to(context)
                if assistant is None:
                    logger.info("Somebody in the call spoke while she was thinking: "
                                "dropping the step and reading them first.")
                    return None
            else:
                assistant = await self._think(context)
        if label:
            tools = (" (tools: " + ", ".join(c.name for c in assistant.tool_calls) + ")"
                     if assistant.tool_calls else " (final)")
            logger.info(f"llm {label} took {(time.perf_counter() - t_llm) * 1000:.0f}ms{tools}")
        context.append(assistant_to_message(assistant))
        self._think_aloud(assistant.content)
        # a final answer written as plain text is words nobody heard: the
        # think-aloud before a tool call is thinking, not an answer, so only
        # the final message counts - otherwise every action turn with a lively
        # inner monologue would earn a rescue it does not need
        if assistant.is_final and assistant.content and str(assistant.content).strip():
            self._unheard_words = True
        # a line waits for the floor on its own, and says when it does; anything
        # else she decided on waits here, while calling it off is still free
        if any(call.name != "speak" for call in assistant.tool_calls) or assistant.is_final:
            await self._until_certain()
        if assistant.is_final:
            return assistant

        for call in assistant.tool_calls:
            obs = await self._dispatch(call)
            context.append(tool_result_message(call, obs))
        # she started a line and then did something else with the
        # turn: nobody is going to finish it
        await self._drop_unspoken()
        return assistant

    def _cuttable(self) -> bool:
        """Whether a step may be dropped for a line heard in the call.

        Only once she has already said or done something this turn: before
        that, the call's own start-over owns the half-heard sentence.
        """
        if not getattr(self.expression, "call_is_live", False):
            return False
        return bool(self._said or self._sent or self._acted)

    async def _think_unless_spoken_to(self, context: List[Dict[str, Any]]
                                      ) -> Optional[AssistantMessage]:
        """The model step, or None when the call spoke first and nothing is lost."""
        heard = self.bus.arrival(lambda p: self._cuts_in_on_her(p, self._batch))
        think = asyncio.ensure_future(self._think(context))
        try:
            while True:
                await asyncio.wait({think, heard}, return_when=asyncio.FIRST_COMPLETED)
                if think.done():
                    return think.result()
                if self._line_opened:
                    # she is already saying something: let the step finish
                    return await think
                think.cancel()
                await asyncio.gather(think, return_exceptions=True)
                await self._drop_unspoken()
                return None
        finally:
            heard.cancel()
            if not think.done():
                think.cancel()
                await asyncio.gather(think, return_exceptions=True)

    # --- who is still waiting on her ----------------------------------------

    def _wait_for(self, annotated: List[Tuple[Perception, float]], step: int) -> None:
        """Notes everyone who spoke to her directly in what she was just shown."""
        for p, priority in annotated:
            if priority < 1.0 or p.author is None or not p.is_memorable or p.is_partial:
                continue
            key = self._room(p)
            if self._out_of_reach(key):
                continue  # a chat she only reads, and no voice: nobody waits on an answer that cannot come
            if key not in self._waiting:
                self._waiting[key] = (p.author.display_name or "someone", step)

    def _answered_in(self, key: str) -> None:
        """She answered this conversation: nobody there is waiting any more."""
        self._owed.discard(key)
        self._waiting.pop(key, None)

    def _reminder(self, steps: int) -> Optional[str]:
        """A note for people kept waiting while she stays busy, once each."""
        due = {key: who for key, who in self._waiting.items()
               if key not in self._reminded and steps - who[1] >= self._WAITING_STEPS}
        if not due:
            return None
        self._reminded |= set(due)
        logger.info(f"Still waiting on her mid-turn: {', '.join(sorted(due))}")
        return self._waiting_note(due)

    def _door(self, room: str) -> str:
        """How somebody in that room is answered, with what she has right now."""
        registry = self.tools.registry()
        for tool in registry.tools():
            if tool.room == room:
                return f"in the game: {tool.name}"
        if room != STAGE:
            writes = platform_of(room) in self.tools.platforms()
            if self._watching(room):
                return f"out loud: speak{f', or send_message to {room}' if writes else ''}"
            return f"send_message to {room}"
        if self.expression.voice_route is not None:
            return "voice/stage: speak"
        return "here: twitch_say" if registry.get("twitch_say") else "here"

    def _waiting_note(self, waiting: Dict[str, Tuple[str, int]], ending: bool = False) -> str:
        where = "; ".join(
            f"{who} ({self._door(key)})"
            for key, (who, _) in sorted(waiting.items()))
        if ending:
            return (f"[STILL WAITING ON YOU — you are ending the turn, but these people "
                    f"spoke to you and got no answer: {where}. Answer them now, or "
                    f"say_nothing / stay_silent if it truly needs none.]")
        return (f"[STILL WAITING ON YOU — {where} spoke to you and you have not answered "
                f"yet. Say something to them now — a word is enough — then carry on with "
                f"what you were doing; or say_nothing / stay_silent if it needs no answer.]")

    # --- one model step -----------------------------------------------------

    async def _think(self, messages: List[Dict[str, Any]]) -> AssistantMessage:
        """One model step, with the line already on its way out as it is written.

        A spoken turn used to exist all at once: the model finished the whole
        tool call, and only then did anything reach the engine. The words are
        there long before that — sitting inside a JSON string with no closing
        quote — so the first sentence leaves as soon as it is a whole sentence.

        Everything here is best-effort. A provider that cannot stream, a model
        that writes the message before the mood, an engine that is busy: any of
        those simply means no line was opened, and the turn is spoken by
        `_speak` exactly as it was before.
        """
        try:
            return await self._think_once(messages)
        except Exception as e:
            # never a turn lost to a picture: a model that cannot see reads it all the same.
            # With a line already out of her mouth, asking again would say it twice
            if self._line_opened or not (looks_like_no_eyes(e) and without_pictures(messages)):
                raise
            self.surfaces.went_blind()
            self.events.publish(
                EventCategory.ERROR, "consciousness",
                "The model cannot see images, so vision was turned off. Pick a model that "
                "accepts images to use it.", metadata={"error": str(e)[:300]})
            return await self._think_once(messages)

    async def _think_once(self, messages: List[Dict[str, Any]]) -> AssistantMessage:
        self._asked_at = time.monotonic()
        if not self.stream_speech:
            return await self.llm.complete(
                messages, tools=self.tools.schemas(without=self._held_back))

        # one reader per tool call, because a provider may write two of them at
        # once. Sharing one meant a second call's arguments were read as more of
        # the first's message — she said the brace and lost the rest of the line.
        readers: Dict[int, Optional[SpokenCall]] = {}
        line: Optional[LiveLine] = None
        spoken: Optional[int] = None
        page = DASHBOARD_PLATFORM if self._reads_page_aloud() and (
            not self._off_the_page() or DASHBOARD in self._room_checked) else ""

        def on_delta(index: int, name: str, delta: str) -> None:
            nonlocal line, spoken
            if index not in readers:
                # a history full of `speak` can have it called without being offered
                readers[index] = (None if name in self._held_back
                                  else spoken_call(name, page=page))
            reader = readers[index]
            # only one line can be on its way out at a time: a second `speak` in
            # the same turn is said the ordinary way, once this one has finished
            if reader is None or (spoken is not None and spoken != index):
                return

            words = reader.push(delta)
            if words:
                if line is None:
                    line = self._open_line(reader.mood)
                    if line is None:
                        readers[index] = None
                        return
                    spoken = index
                    self._line_opened = True
                    self._live_to_page = name == "send_message" or self._speaks_to_page()
                line.say(words)
                shown = talk.live_text(line.written)
                # behind a line still being heard, what she adds appears when she gets to it
                if shown and self._live_to_page and (
                        self._owes_a_line or self._voice_is_free(line)):
                    talk.publish_talk(self.events, "writing", line_id=line.line_id,
                                      text=shown, mood=line.mood)
            # the closing quote is the end of the line. Waiting for the response
            # to finish as well held her last sentence — on a one-sentence
            # answer, all of it — behind the usage block and any tool after it
            if line is not None and spoken == index and reader.finished:
                line.close_input()

        try:
            return await self.llm.stream_complete(
                messages, tools=self.tools.schemas(without=self._held_back),
                on_tool_delta=on_delta)
        finally:
            self._live = line

    def _open_line(self, mood: str) -> Optional[LiveLine]:
        """A line to start speaking into, or None when speaking early cannot work."""
        try:
            route = self.expression.voice_route
            if route is None:
                return None
            feeling = self.affect.current if self.affect else None
            if route != "call":
                if self._was_stopped():
                    # thought up before she was stopped: `_speak` says why it is not said
                    return None
                self._make_way(None)
            return self.expression.open_line(
                normalize_mood(mood), route=route, feeling=feeling)
        except Exception as e:
            logger.error(f"Could not start speaking early: {e}")
            return None

    # --- one line after another, out loud ------------------------------------

    def _talks_to_her(self, p: Perception) -> bool:
        """Whether this is somebody who hears her, saying something to her here."""
        return (p.kind in (PerceptionKind.CHAT, PerceptionKind.VOICE)
                and p.is_memorable and not p.is_partial
                and ((conversation_key(p) == STAGE and self._hears_her(p))
                     or (p.surface == DASHBOARD_SURFACE and self._reads_page_aloud())))

    def _voice_is_free(self, line: Optional[LiveLine]) -> bool:
        """Whether a line would be heard now. In a call the channel keeps the order."""
        free = getattr(self.expression, "is_free", None)
        if free is None or (line is not None and line.route == "call"):
            return True
        return free(line.line_id if line is not None else None)

    def _was_stopped(self) -> bool:
        """Whether she was told to stop, and nobody has said anything to her since."""
        return (not self._owes_a_line
                and getattr(self.expression, "stops", 0) != self._stops_seen)

    def _make_way(self, line: Optional[LiveLine]) -> None:
        """An answer does not wait for a whole speech: she ends at the sentence she is on."""
        finish = getattr(self.expression, "finish_sentence", None)
        if self._owes_a_line and finish is not None:
            finish(line.line_id if line is not None else None)

    async def _my_turn_to_talk(self, line: Optional[LiveLine]) -> Optional[str]:
        """Holds a local line until the one being heard is about to end.

        She writes in a second what takes ten to say. Answers why the line must
        not be said after all, or None: she was stopped, or somebody said
        something while it was waiting, and it was written before reading them.
        An answer to them is never held back that way, only kept in order.
        """
        until_free = getattr(self.expression, "until_free", None)
        route = line.route if line is not None else self.expression.voice_route
        if until_free is None or route == "call":
            return None
        self._make_way(line)
        if not self._voice_is_free(line):
            line_id = line.line_id if line is not None else None
            free = asyncio.ensure_future(until_free(line_id))
            waits = {free}
            if not self._owes_a_line:
                if self.bus.has_queued(self._talks_to_her):
                    free.cancel()
                    return UNSAID_NEWS
                waits.add(self.bus.arrival(self._talks_to_her))
            try:
                await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
                spoken_to = any(w.done() for w in waits if w is not free)
            finally:
                for wait in waits:
                    wait.cancel()
            if spoken_to:
                return UNSAID_NEWS
        # one that was already sounding was said, as far as it got
        begun = line is not None and line.voiced
        if self._was_stopped() and not begun:
            return UNSAID_STOPPED
        return None

    async def _drop_unspoken(self) -> None:
        """Throws away a line she started and then decided against."""
        line, self._live = self._live, None
        if line is None:
            return
        logger.info("A line was started and never spoken; dropping it.")
        try:
            await self._discard(line)
        except Exception as e:
            logger.error(f"Could not drop the unspoken line: {e}")

    async def _discard(self, line: LiveLine) -> None:
        """Calls off a line that will never be said, and takes it back off the dashboard."""
        await line.cancel()
        # an interruption that knew how far she got has already said so
        if line.cut_reported:
            return
        heard = tags.strip(line.spoken)
        if heard:
            # part of it did reach the room: it stays, as far as it got
            talk.publish_talk(self.events, "cut", line_id=line.line_id, heard=heard)
        else:
            talk.publish_talk(self.events, "dropped", line_id=line.line_id)

    def _steering(self) -> List[Perception]:
        """Everything that arrived since her last step, taken without waiting.

        Messages are added to her context; they do not interrupt her. Whatever
        landed while she was thinking or acting is there at her next step —
        from anyone, anywhere, voice or text, whether or not she has already
        answered that conversation — and she decides what to do with it.

        It used to wait between steps for whoever was typing to stop, up to
        `max_window`. With one person that was a second; with a busy chat it
        was the whole ceiling at every single step, and a turn with something
        to do sat frozen while the room talked. What a typist adds after this
        step is simply there at the next one.
        """
        return [p for p in self.bus.drain_nowait() if not p.is_withdrawn]

    def _turn_is_over(self, assistant: AssistantMessage) -> bool:
        """Whether this step ended the turn, before any skill has had its say.

        The turn is a loop: it goes on until she stops calling tools. Talking
        is not stopping — "ok, I'll do it" is followed by the step that does
        it. Two things do end it early: choosing silence and nothing else, and
        a step that only answered and set things going in the background once
        she has already reached someone, where another step could learn nothing
        until those things report back (and they come back as a perception).
        """
        if assistant.is_final:
            return True
        calls = assistant.tool_calls
        if not calls:
            return False
        if all(c.name in self._ENDING_TOOLS for c in calls):
            return True
        if not any(c.id in self._backgrounded for c in calls):
            return False
        answered = self._said is not None or bool(self._sent) or bool(self._typed)
        answers = {"send_message", "react", *self._ANSWER_TOOLS,
                   *(t["tool"] for t in self._typed)}
        return answered and all(
            c.name in answers or c.id in self._backgrounded for c in calls)

    def _left_undone(self) -> Optional[str]:
        """What the active skills say is still waiting on her, once per turn."""
        if self._pushed:
            return None
        said = self.surfaces.left_undone(self._batch, self._acted)
        if not said:
            return None
        self._pushed = True
        logger.info("The turn was ending with a skill's world left waiting: one more step.")
        return "\n".join(said)

    def _still_owed(self, last: Optional[AssistantMessage]) -> set:
        """Conversations shown a line after her reply whose answer nobody got.

        Letting a line pass is hers to decide: ending the turn without a word
        for it is a choice, like `say_nothing`. What is not a choice is an
        answer written as plain text — her thinking, which nobody hears.
        """
        if not self._owed or last is None or not self._unheard_words:
            return set()
        if any(c.name in self._ENDING_TOOLS for c in last.tool_calls):
            return set()
        return set(self._owed)

    @property
    def turn_batch(self) -> List[Perception]:
        """What the turn in progress is answering.

        For a tool that finishes after its turn is over: its result has to come
        back to the conversation that asked, not to wherever she is by then.
        """
        return list(self._batch)

    @staticmethod
    def _room(p: Perception) -> str:
        """Where a line would be answered: its conversation, or a room inside it.

        The game chat shares the stage's window and rhythm, but typing into it
        is no answer to somebody in the call.
        """
        return str((p.meta or {}).get("room") or conversation_key(p))

    def _answered(self) -> set:
        """The rooms she has already replied in, this turn."""
        keys = {f"{sent['platform']}:{sent['channel']}" for sent in self._sent}
        keys |= {t["room"] for t in self._typed}
        if self._said:
            keys.add(STAGE)
        return keys

    def _is_answered(self, p: Perception, rooms: set) -> bool:
        # what she says out loud is taken as said to whoever can hear it
        return (bool(self._said) and self._hears_her(p)) or self._room(p) in rooms

    def _hears_her(self, p: Perception) -> bool:
        """Whether her voice reaches the room this line was written in.

        Typed into a game, it was written by somebody looking at the game: they
        hear her only from inside the same call. A stream chat is written by
        people watching her; any other platform is somewhere else entirely.
        """
        if conversation_key(p) != STAGE:
            return self._watching(conversation_key(p))
        return not (p.meta or {}).get("room") or self.expression.voice_route == "call"

    def _audience_of(self, room: str) -> Any:
        """The stream chat this room is, or None when it is anything else."""
        platform = platform_of(room)
        return next((s for s in self.surfaces.active()
                     if getattr(s, "audience", False) and s.platform == platform), None)

    def _watching(self, room: str) -> bool:
        """Whether this is the chat of a stream her voice is on right now."""
        return (self._audience_of(room) is not None and outlets.aloud(self.config)
                and self.expression.voice_route is not None)

    def _out_of_reach(self, room: str) -> bool:
        """A stream chat she can read, with neither a voice nor an account to answer it."""
        chat = self._audience_of(room)
        return chat is not None and not chat.can_write and not self._watching(room)

    # --- attention: order, never filter -------------------------------------

    @staticmethod
    def _needs_mind(batch: List[Perception]) -> bool:
        """Does this batch deserve a reasoning cycle at all.

        Texture the loop already sees elsewhere (a game snapshot flagged as
        noise, already carried by the live state) does not wake the model.
        Everything else — chat from anywhere, voice, events, idle, system —
        enters the one frame.
        """
        return any(not p.is_noise for p in batch)

    @staticmethod
    def _spoken_to(batch: List[Perception]) -> bool:
        """Is there a person behind any of this."""
        return any(p.author and p.is_memorable and not p.is_partial for p in batch)

    def _end_light_sleep(self) -> None:
        """A dream that a word can end is over the moment somebody speaks to her."""
        dream = self.surfaces.get("dream")
        if getattr(dream, "light", False) is True:
            dream.wake_up()
            self.wake()

    @staticmethod
    def _needs_answer(batch: List[Perception]) -> bool:
        """Could someone be waiting on words, as opposed to texture or time."""
        return any(p.is_memorable and not p.is_partial for p in batch)

    def _silence_reason(self) -> str:
        """What went wrong with the turn, in the words the log should carry."""
        tools = ", ".join(str(c["tool"]) for c in self._acted) or "no tool"
        if self._unheard_words:
            return f"plain text nobody heard (tools: {tools})"
        if self._acted and all(_tool_failed(c) for c in self._acted):
            return f"every tool failed ({tools})"
        failed_audience = [str(c["tool"]) for c in self._acted
                           if bool(c.get("reaches")) and _tool_failed(c)]
        if failed_audience:
            return f"audience tool failed ({', '.join(failed_audience)}; tools: {tools})"
        return f"nothing landed (tools: {tools})"

    def _reached_someone(self) -> bool:
        """Did anything she did this turn actually get to somebody.

        Landing means output: she said or wrote it, or a tool that declares it
        reaches an audience (a react, `mc_chat`, `discord_send_message`) did.
        Everything else she can reach for - a plan objective, a body action,
        a recall - is something she *did*, and must never stand in for the
        answer she has not given yet.
        """
        if self._said or self._sent or self._typed:
            return True
        if any(bool(c.get("reaches")) and not _tool_failed(c) for c in self._acted):
            return True
        if self._unheard_words:
            return False
        if any(bool(c.get("reaches")) and _tool_failed(c) for c in self._acted):
            return False
        # side effects only: she acted and kept quiet, which is her right -
        # nothing of hers is waiting to be delivered, so there is no rescue
        return any(not _tool_failed(c) for c in self._acted)

    def _annotate(self, batch: List[Perception]) -> List["tuple[Perception, float]"]:
        """Priority per perception, highest first. Nothing is ever dropped."""
        if not self.attention:
            return [(p, 0.5) for p in batch]
        return self.attention.annotate(batch)

    def _publish_cost(self, steps: int, spent: Usage, elapsed_ms: float) -> None:
        """What the turn cost, for the dashboard: the gate cannot be tuned blind."""
        self.total_tokens += spent.total
        self.total_calls += steps
        cached = f", {round(spent.cache_hit * 100)}% cached" if spent.cached_tokens else ""
        # what she thought rather than said, when the provider reports it: it is
        # the difference between a long answer and a long silence before one
        thought = f", {spent.reasoning_tokens} reasoning" if spent.reasoning_tokens else ""
        self.events.publish(
            EventCategory.SYSTEM, "cost",
            f"turn: {steps} call(s), {spent.total} tokens, {elapsed_ms:.0f}ms{cached}{thought}",
            metadata={
                "steps": steps,
                "prompt_tokens": spent.prompt_tokens,
                "completion_tokens": spent.completion_tokens,
                "cached_tokens": spent.cached_tokens,
                "reasoning_tokens": spent.reasoning_tokens,
                "tokens": spent.total,
                "ms": round(elapsed_ms),
                "session_tokens": self.total_tokens,
                "session_calls": self.total_calls,
            },
        )

    def _think_aloud(self, content: Optional[str]) -> None:
        """Her inner monologue: shown live, and kept for the record.

        Plain text is private thinking — nobody hears it, and every token of it
        is a token of delay before she says anything. Keeping it is what makes
        "why did she go quiet" and "why was that turn slow" answerable after
        the fact instead of the following stream.
        """
        if not content:
            return
        self._thought.append(content)
        self.events.publish(EventCategory.THOUGHT, "consciousness", content)

    def _write_down(self, context: List[Dict[str, Any]], batch: List[Perception],
                    steps: int, spent: Usage, elapsed_ms: float,
                    rescued: bool = False) -> None:
        """Files the turn away, for the questions that only come up afterwards."""
        if self.turns is None or not self.turns.enabled:
            return
        try:
            self.turns.write(turn_record(
                context=context,
                perceptions=[p.render() for p in batch],
                thought=self._thought,
                calls=self._acted,
                spoke=self._heard(),
                usage=spent,
                steps=steps,
                ms=elapsed_ms,
                model=getattr(self.llm, "model_name", "") or "",
                rescued=rescued,
            ))
        except Exception as e:
            # writing down is for later, and must never cost the turn it describes
            logger.warning(f"Could not write the turn down: {e}")

    def _heard(self) -> Optional[Dict[str, Any]]:
        """What the room actually heard, not what the whole sentence was.

        An interruption from the call is proof the tail never reached the room:
        the log claiming it did is how she ends up referred to a second half
        nobody heard. `_interruption_note` reads the same record next turn.
        """
        said = self._said or self._read_out
        heard = dict(said) if said else None
        if not heard or "message" not in heard:
            return heard
        utterance = getattr(self.expression, "interrupted", None)
        if utterance is None or getattr(utterance, "complete", True):
            return heard
        if getattr(utterance, "text", None) != heard["message"]:
            return heard
        cut = spoken_prefix(utterance.text, utterance.played_ms, utterance.sent_ms)
        if cut:
            heard["message"] = cut
        else:
            # the sentence was cut off before a single word of it landed
            heard.pop("message", None)
            heard["cut_off"] = True
        return heard

    # --- context building ---------------------------------------------------

    async def _build_briefing(self, batch: List[Perception],
                              is_idle: bool = False) -> Optional[Dict[str, Any]]:
        """Builds it off the loop: a slow retrieval must not stall speech.

        Bounded, not just background: if the disk hangs, the turn goes on
        without the retrieved block rather than late with it.
        """
        dynamic: List[str] = []
        if batch:
            try:
                dynamic = await aio.wait_for(
                    asyncio.to_thread(self.surfaces.dynamic_context, batch),
                    timeout=self._dynamic_timeout)
            except asyncio.TimeoutError:
                logger.warning("Dynamic context timed out; answering without it.")
            except Exception as e:
                logger.warning(f"Dynamic context failed; answering without it: {e}")
        return self._briefing(batch, is_idle=is_idle, dynamic=dynamic)

    def _system_message(self) -> Dict[str, Any]:
        """Who she is and how she works: the half that does not move.

        Everything a provider can cache lives here, and it is worth keeping it
        that way. Caching matches on the longest common prefix of a request, so
        one volatile line at the top — the date, a retrieved memory, how she
        happens to feel — costs the whole prompt on every single turn. That is
        why the rest of it is a separate message further down: see `_briefing`.
        """
        # the monologue rules are only true on an idle turn, so they belong to
        # the briefing rather than in here
        sections = self.surfaces.context_sections(exclude=("idle",))
        self._check_promises(sections)
        # right after who she is, and in the cached half on purpose: which
        # language to answer in is true for the whole session, and a Japanese
        # line came back in English 5 times out of 8 without it — the prompt
        # around it is ~16k characters of English and outweighed one message
        language = directive(getattr(self.config, "language", ""))
        return {"role": "system",
                "content": compose(self._get_soul(), role_section(self.config), language,
                                   self._get_operating(), *sections,
                                   self.surfaces.owner_rules(exclude=("idle",)),
                                   self._outlets_note())}

    def _outlets_note(self) -> str:
        """Where she can be heard, when that is not simply everywhere.

        Last in the prompt and written from the switches: the files above it
        are the owner's to edit, and may still describe a voice she no longer has.
        """
        route = self.expression.voice_route
        if route is None:
            return (
                "## YOU HAVE NO VOICE RIGHT NOW\n"
                "Nobody can hear you: there is no stream, no audience and no speaker. "
                "Anything above about talking out loud or being listened to does not "
                f"apply. You act, and you write: {self._doors()}. When there is nobody "
                "to write to, `stay_silent` and go on with what you were doing."
            )
        if route == "call" and not outlets.aloud(self.config):
            return (
                "## WHERE YOU ARE HEARD\n"
                "Your voice only reaches the Discord call you are in. Nobody else can "
                f"hear you: everywhere else you write. {self._doors()}."
            )
        return ""

    def _doors(self) -> str:
        """How each kind of line is answered, with what she has right now."""
        doors = []
        route = self.expression.voice_route
        if route is not None:
            doors.append("`speak` for voice/stage")
        if route is None and "mc_chat" in self.tools.names():
            doors.append("`mc_chat` for the people in the game")
        if self.tools.platforms():
            doors.append("`send_message(platform, channel, text, reply_to)` for the rest")
        return ", ".join(doors) or "nowhere to write right now"

    def _no_tool_nudge(self) -> str:
        armed = set(self.tools.names())
        doors = [t for t in ("speak", "send_message", "mc_chat", "react")
                 if t in armed]
        return self._NO_TOOL_NUDGE.format(doors="/".join(doors))

    def _check_promises(self, sections: List[str]) -> None:
        """Complains when a skill offers her a tool the schema does not carry.

        Only the code-generated sections, never the soul or the manual: those
        are files somebody edits, and naming a tool from a capability that is
        switched off is their business. A skill describing a door she is not
        given is always a bug, and it is the kind that only shows up once the
        world moves — she joins a call, the owner writes the plan.
        """
        promised = "\n".join(sections)
        if promised == self._promised:
            return
        self._promised = promised
        # prose backticks an argument the same way it backticks a tool
        missing = unarmed(promised, [*self.tools.names(), *self.tools.argument_names()])
        if missing:
            logger.error(
                f"The prompt offers tools the mind has not been given: "
                f"{', '.join(missing)}. She will call them and be told they do not exist.")

    def _briefing(self, batch: List[Perception], is_idle: bool = False,
                  dynamic: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        """Everything that is only true right now, as one block she is told once.

        It sits directly above the perceptions it describes and is taken back out
        at the end of the turn: what she was told about this moment is not part
        of the conversation, and leaving it in would have her answering a memory
        retrieved for a question somebody asked ten minutes ago.

        The clock lives in exactly one place — `ClockSkill.live_state()`, which
        already carries the day, the time and the configured zone. A second date
        line here used the machine clock instead, so the two disagreed around
        midnight in a UTC container.
        """
        parts: List[str] = []

        # whether anyone has written to her is something the loop knows, so it
        # is told rather than inferred: the system prompt only ever says to
        # mirror, and this is the turn where there is nobody to mirror
        if not any(p.author for p in batch):
            opening = speaks_first(getattr(self.config, "language", ""))
            if opening:
                parts.append(opening)

        if is_idle:
            idle = self.surfaces.get("idle")
            if idle is not None and idle.active and idle.context_section:
                parts.append(idle.context_section)

        parts.extend(self.surfaces.live_states())

        if dynamic is None:
            dynamic = self.surfaces.dynamic_context(batch) if batch else []

        feeling = _block("how she feels", lambda: self.affect.render() if self.affect else "")
        if feeling:
            parts.append(feeling)
        parts.extend(dynamic)
        # near the end, close to what she answers: her own old lines are nearer to it
        # than the soul is, and what is near wins
        habits = _block("what she repeats", lambda: repeated(
            self.sliding_window.said_lately("assistant", RECENT),
            self.sliding_window.said_lately("user", 3 * RECENT)))
        if habits:
            parts.append(habits)
        core = _block("who she is, in short", lambda: anchor(self._get_soul()))
        if core:
            parts.append(f"[STILL YOU — whatever is above, this is who answers]\n{core}")
        length = _block("how long she writes", lambda: self._pace(batch))
        if length:
            parts.append(length)
        return {"role": "system", "content": compose(*parts)}

    def _pace(self, batch: List[Perception]) -> str:
        """How her length compares in each written chat she is about to answer."""
        rooms: Dict[str, List[str]] = {}
        for p in batch:
            if p.kind is PerceptionKind.CHAT and p.author and p.is_memorable:
                line = pace.written(f"(CHAT) [{self._provenance(p)}] {p.render()}")
                rooms.setdefault(conversation_key(p), []).append(line)
        several = len({conversation_key(p) for p in batch if p.is_memorable}) > 1
        notes = []
        for key, now in rooms.items():
            # the stage is many rooms under one key, and a stream chat is answered out loud
            if key == STAGE or self._audience_of(key) is not None:
                continue
            before = self.sliding_window.said_lately("user", 3 * pace.LATELY, key=key)
            notes.append(pace.note(
                self.sliding_window.said_lately("assistant", pace.LATELY, key=key),
                [pace.written(line) for line in before], now,
                where=key.replace(":", " ", 1) if several else ""))
        return "\n".join(n for n in notes if n)

    def _frame(self, annotated: List[Tuple[Perception, float]],
               steering: bool = False, after_reply: bool = False) -> Dict[str, Any]:
        """The one frame: everything that arrived, tagged with where it came from.

        One turn, one frame per batch: a telegram DM and a minecraft death are
        read together, ordered by priority. The `[via ...]` tag is the
        transplanted `place_header` — deterministic self-awareness of where she
        is and with whom, injected from code rather than hoped from prose — and
        the destination a `send_message` must name back.
        """
        if after_reply:
            header = ("[NEW MESSAGE — arrived after you already replied in this "
                      "conversation: it is the next thing they said. Answer it where "
                      "it arrived if it needs an answer, once, or let it pass; do not "
                      "repeat what you already said. Then carry on with what you were "
                      "doing — it does not cancel it.]")
        elif steering:
            header = ("[STILL COMING IN — this arrived while you were mid-action, "
                      "and you have not answered it yet. Fold it into the answer you "
                      "are about to give; do not send a separate reply for it, unless "
                      "it is from somebody else in a shared channel: they get their own. "
                      "It does not cancel what you were doing: carry on with it.]")
        else:
            header = f"[PERCEPTIONS — answer where each arrived: {self._doors()}]"
        orientation = self._orientation(annotated)
        now = time.time()
        lines = []
        for p, _ in annotated:
            stopped = unsent_note(p)
            if stopped:
                lines.append(stopped)
            answering = (" (no name or mention, but it reads as their answer to you)"
                         if self.attention and self.attention.why(p) == ["followup"] else "")
            lines.append(f"({p.kind.value.upper()}) [{self._provenance(p)}] "
                         f"{p.render(now=now)}{answering}")
        body = "\n".join(lines)
        if orientation:
            body = f"{orientation}\n{body}"
        cut_off = self._interruption_note()
        if cut_off:
            body = f"{cut_off}\n{body}"
        return {"role": "user", "content": header + "\n" + body}

    def _provenance(self, p: Perception) -> str:
        """Where this line arrived, in the words the tools need back."""
        key = conversation_key(p)
        name = p.author.display_name if p.author else ""
        meta = p.meta or {}
        if key == STAGE:
            if p.kind is PerceptionKind.VOICE:
                return "via voice call"
            if p.kind is PerceptionKind.GAME or p.surface == "game:mc":
                return "via minecraft"
            if meta.get("room"):
                if meta.get("whisper") and name:
                    # answered in the open, a whisper is read by the whole server
                    return (f"via a whisper in the game chat: only you read it; answer "
                            f"with mc_chat to={name!r} to keep it between you")
                if not self._hears_her(p):
                    return "via the game chat: they READ, they cannot hear you"
                return "via the game chat"
            if p.kind is PerceptionKind.IDLE:
                return "via silence"
            if meta.get("amount") or (p.author and p.author.extra.get("amount")):
                return "via donation"
            return f"via {p.surface}"
        platform = platform_of(key)
        channel = channel_of(key) or "?"
        who = f" da {name}" if name else ""
        message = f", message={meta['message_id']}" if meta.get("message_id") else ""
        if meta.get("is_dm") or key == DASHBOARD:
            return f"via {platform} DM{who} (channel={channel}{message})"
        return f"via {platform} {channel}{who} (channel={channel}{message})"

    def _orientation(self, annotated: List[Tuple[Perception, float]]) -> str:
        """Deterministic grounding: where she is, with whom, on what.

        The transplanted `place_header`, generalized from one channel to the
        whole batch: with several destinations in one frame, hoping the model
        infers them from key formats is how she ends up claiming she has no
        telegram while answering on it.
        """
        seen: Dict[str, str] = {}
        people: Dict[str, Dict[str, str]] = {}
        for p, _ in annotated:
            key = conversation_key(p)
            if key == STAGE:
                continue
            if p.author and (p.meta or {}).get("message_id"):
                people.setdefault(key, {})[p.author.identity] = p.author.display_name
            if key in seen:
                continue
            name = p.author.display_name if p.author else "someone"
            dm = " (DM)" if (p.meta or {}).get("is_dm") or key == DASHBOARD else ""
            writing = (f"send_message(platform={platform_of(key)!r}, "
                       f"channel={channel_of(key) or '?'!r})")
            if self._out_of_reach(key):
                how = "You can read it and have no way to answer it right now"
            elif self._watching(key):
                can_write = platform_of(key) in self.tools.platforms()
                how = ("They are watching your stream and hear you: answer them out loud with "
                       f"speak{f', or in the chat with {writing}' if can_write else ''}")
            else:
                how = f"Answer here with {writing}"
                if key == DASHBOARD and self._reads_page_aloud():
                    how += ": it is written to them and read out loud at once"
            seen[key] = (f"You are on {platform_of(key)} in conversation "
                         f"{channel_of(key) or '?'} with {name}{dm}. {how} — never claim otherwise.")
        if not seen:
            return ""
        for key, names in people.items():
            if len(names) > 1 and self._audience_of(key) is None:
                seen[key] += (f" {len(names)} people wrote here ({', '.join(names.values())}): "
                              f"answer each one you answer with a send_message of their own, "
                              f"reply_to set to the message id on their line.")
        return "[WHERE YOU ARE]\n" + "\n".join(seen.values())

    def _addressee_for(self, key: str, reply_to: str = "") -> str:
        """Who she was answering in this conversation.

        A turn can answer several conversations at once; stamping every reply
        with the batch-dominant author misattributes all but one and blinds
        the follow-up gate on the rest. The message she quoted says it outright.
        """
        for p in self._batch:
            if (reply_to and p.author is not None and conversation_key(p) == key
                    and str((p.meta or {}).get("message_id") or "") == reply_to):
                return p.author.identity
        for p in self._batch:
            if p.author is not None and conversation_key(p) == key:
                return p.author.identity
        return ""

    def _quoted_for(self, key: str, reply_to: str) -> str:
        """The message this answer quotes, or nothing.

        The one she named; or, when she named none and only one person in a
        shared channel is waiting, theirs. With several waiting there is no
        telling whose it was, and a wrong quote is worse than none.
        """
        asked = str(reply_to or "").strip()
        if asked:
            return asked
        if any(f"{s['platform']}:{s['channel']}" == key for s in self._sent):
            return ""
        lines = [p for p in self._batch
                 if p.author is not None and conversation_key(p) == key
                 and (p.meta or {}).get("message_id")]
        if not lines or any(p.meta.get("is_dm") for p in lines):
            return ""
        waiting = {p.author.identity for p in lines if p.author is not None}
        crowd = waiting | self.sliding_window.recent_authors(key)
        if len(waiting) != 1 or len(crowd) < 2:
            return ""
        return str(lines[-1].meta["message_id"])

    def _interruption_note(self) -> Optional[str]:
        """Tells her where a barge-in actually cut her off, once.

        Her history records the whole line she asked for, always. When someone
        talks over her, the room heard the first half — and she goes on referring
        to the second half as if it had been said. That, more than any latency,
        is what breaks the illusion that there is a person there.
        """
        utterance = getattr(self.expression, "interrupted", None)
        if utterance is None:
            return None
        self.expression.interrupted = None
        if getattr(utterance, "complete", True):
            return None

        heard = spoken_prefix(utterance.text, utterance.played_ms, utterance.sent_ms)
        if not heard:
            return "[YOU WERE CUT OFF] You were talked over before a word of that landed. Nobody heard any of it."
        return (f'[YOU WERE CUT OFF] You got as far as "{heard}" and stopped there. '
                "Nobody heard the rest, so do not talk as if they did.")

    # --- tools --------------------------------------------------------------

    async def _dispatch(self, call: ToolCall) -> str:
        """Runs one tool and says, on the record, how it went.

        The call and its outcome are one event, published once the outcome is
        known. Published on the way in, a tool that came back
        `ERROR: unknown tool` looked on the dashboard exactly like one that
        worked, which is the worst possible thing for the log to be doing while
        a capability is quietly missing.
        """
        registry = self.tools.registry()
        self._dispatching = call.name
        try:
            result = await self._run_tool(call, registry)
        finally:
            self._dispatching = None
        tool = registry.get(call.name)
        if getattr(tool, "frees_hands", False):
            # queued behind what it stopped, the next action would be dropped with it
            self._plan_id += 1
        self._acted.append({"tool": call.name, "arguments": call.arguments,
                            "result": result,
                            # whether this could stand in for an answer: a tool
                            # that talks to an audience declares it, a tool that
                            # merely does something does not
                            "reaches": bool(getattr(tool, "reaches", False))})
        said = getattr(tool, "says", "")
        if said and not _went_wrong(result):
            self._typed_in_game(tool, str(call.arguments.get(said) or ""),
                                to=str(call.arguments.get("to") or ""))
        elif tool is not None and (call.name not in self._MIND_TOOLS or call.name == "react"):
            # what she says is kept as her lines; everything else she does, as what it is.
            # a tool that does not exist is left out: kept, it would be called again
            self._note("did", {"tool": call.name, "arguments": call.arguments,
                               "result": tool.keep_as or result})
        failed = result.startswith(("ERROR", "FAILED"))
        if not failed and getattr(tool, "reaches", False) and call.name not in self._MIND_TOOLS:
            self._answered_by_skill(tool, call.arguments)
        # sent back on purpose it is still not done, but it is no error of anybody's
        held = result.startswith(_HELD)
        self.events.publish(
            EventCategory.ERROR if failed and not held else EventCategory.TOOL, "consciousness",
            f"{call.name}({call.arguments}) → {result.removeprefix('FAILED: ') if held else result}"
            if failed or held else f"{call.name}({call.arguments})",
            metadata={"tool": call.name, "arguments": call.arguments, "result": result,
                      "page": self._answering_page(), **({"held": True} if held else {})},
        )
        # something she typed is something she said: the turn goes on after it too
        return f"{result} {GO_ON}" if said and not _went_wrong(result) else result

    # the mind's own tools settle who is waiting themselves, with the destination
    _MIND_TOOLS = {"speak", "stay_silent", "send_message", "react", "say_nothing"}

    def _answered_by_skill(self, tool: Any, arguments: Dict[str, Any]) -> None:
        """A skill's own way of answering: the game chat, a channel it names."""
        rooms = {self._room(p) for p in self._batch}
        if getattr(tool, "room", ""):
            self._otherwise_answered.add(tool.room)
            self._answered_in(tool.room)
            return
        chat = self.surfaces.get(tool.surface) if getattr(tool, "surface", "") else None
        if chat is not None and getattr(chat, "audience", False):
            self._otherwise_answered |= {k for k in rooms if platform_of(k) == chat.platform}
            for key in [k for k in self._waiting if platform_of(k) == chat.platform]:
                self._answered_in(key)
            return
        channel = str((arguments or {}).get("channel") or (arguments or {}).get("channel_id") or "")
        self._otherwise_answered |= {k for k in rooms
                                     if (k.endswith(f":{channel}") if channel else k == STAGE)}
        for key in list(self._waiting):
            # a message to a channel is no answer to somebody on the stage
            if key.endswith(f":{channel}") if channel else key == STAGE:
                self._answered_in(key)

    def _answering_page(self) -> bool:
        """Whether this turn has something of the owner's chat on the dashboard in it."""
        return any(conversation_key(p) == DASHBOARD for p in self._batch)

    async def _run_tool(self, call: ToolCall, registry=None) -> str:
        registry = registry if registry is not None else self.tools.registry()
        tool = registry.get(call.name)
        if tool is None:
            return f"ERROR: unknown tool '{call.name}'."
        if call.name in self._held_back:
            return f"{NOT_YET}, {call.name} has to wait: do something first, then talk about it."
        wrong = self._wrong_room(call.name, tool)
        if wrong:
            return wrong

        if tool.long_running:
            self._backgrounded.add(call.id)
            return self._start_action(tool, call.arguments)

        return await registry.dispatch(call)

    @staticmethod
    def _written_elsewhere(p: Perception) -> bool:
        """A line written on a platform of its own: discord, telegram, a DM."""
        return p.kind is PerceptionKind.CHAT and conversation_key(p) != STAGE

    def _wrong_room(self, name: str, tool: Any) -> Optional[str]:
        """A reply aimed at a room that nothing in this turn came from.

        Measured on a real evening: she answered a joke made on discord by
        typing in the game, where nobody had read it. The room was where she
        happened to be, not where she was spoken to. The first such call is
        sent back with where the turn did come from; asked again, it goes,
        because "tell tommy in the game" is a real thing to be asked on
        discord. `_write_page` holds the owner's chat to the same rule.
        """
        batch = [p for p in self._batch if p.kind not in (PerceptionKind.IDLE, PerceptionKind.SYSTEM)]
        if not batch or name in self._room_checked:
            return None
        room = "the game chat"
        if not getattr(tool, "room", "") or not all(self._written_elsewhere(p) for p in batch):
            return None
        self._room_checked.add(name)
        came = "; ".join(dict.fromkeys(self._provenance(p) for p in batch))
        logger.info(f"{name} held once: nothing in this turn came from {room} ({came}).")
        return (f"{NOT_SENT}, nobody wrote to you in {room} this turn. What you are answering "
                f"came {came}: answer it there ({self._doors()}). Only if you really mean "
                f"to write in {room} as well, call {name} again.")

    def _start_action(self, tool: Tool, args: Dict[str, Any]) -> str:
        """Starts an action that takes time, beside her.

        One pair of hands: what she asks for within one turn is one plan, done
        in that order, however many steps she takes to ask for it. A decision
        taken in a later turn, or after something new reached her in this one,
        replaces whatever is still going, with two exceptions: the very action
        she is already doing, asked again, goes on instead of starting over
        (she restarted one build five times in three minutes), and an action
        that cut short would leave things half done finishes first.
        """
        running = self._action_task is not None and not self._action_task.done()
        if running and self._action_plan == self._plan_id:
            # twice in one breath is meant; again a step later is her forgetting she asked
            if any(step != self._steps_taken and name == tool.name and _same_args(given, args)
                   for step, name, given in self._unfinished):
                return (f"You are already on that {tool.name}: it was not asked for twice. "
                        "Its result will reach you as a perception.")
            return self._queue_action(tool, args)
        if running and self._unfinished:
            _, name, given = self._unfinished[0]
            if name == tool.name and _same_args(given, args):
                # a later turn asking for what her hands are already on: it goes on
                return (f"You are already doing that {tool.name}: it goes on, it was not "
                        "started again. Its result will reach you as a perception.")
            current = self._action_queue[0][0] if self._action_queue else None
            if getattr(current, "finish_first", False) and not tool.finish_first:
                return self._queue_action(
                    tool, args,
                    f"{tool.name} queued: you do it once the {name} you are on is over "
                    f"(cut short, a {name} leaves things half done). To drop it now, stop first.")
        if running and self._action_task is not None:
            self._action_task.cancel()
        self._action_plan = self._plan_id
        self._action_queue = [(tool, args)]
        self._unfinished = [(self._steps_taken, tool.name, args)]
        self._action_task = asyncio.create_task(self._run_actions(self._action_queue))
        if tool.ongoing:
            return (f"{tool.name} started: you hear back only if it fails; from then on it "
                    "goes on by itself and your state shows it.")
        return f"{tool.name} started (running in the background; its result will reach you as a perception)."

    def _queue_action(self, tool: Tool, args: Dict[str, Any], answer: str = "") -> str:
        """After whatever her hands are on now, in the same report."""
        self._action_queue.append((tool, args))
        self._unfinished.append((self._steps_taken, tool.name, args))
        return answer or (f"{tool.name} queued: you do it right after the one before. To drop "
                          "what you are on and do it now, stop first.")

    async def _run_actions(self, queue: List[Tuple[Tool, Dict[str, Any]]]):
        """Does each queued action in turn and reports them together once over.

        One report, not one per action: each would wake her mid-sequence, and a
        new decision there would cancel the rest of what she had just asked for.
        """
        lines: List[str] = []
        surface = queue[0][0].surface if queue else ""
        # whether all that happened is something that began and goes on
        news = False
        index = 0
        while index < len(queue):
            tool, args = queue[index]
            index += 1
            try:
                result = tool.handler(**args)
                if asyncio.iscoroutine(result):
                    result = await result
            except asyncio.CancelledError:
                return
            except Exception as e:
                result = f"ERROR: {e}"
            # a replaced run may still be closing: only the newest owns the list
            if queue is self._action_queue and self._unfinished:
                self._unfinished.pop(0)
            lines.append(f"[{tool.name}] result: {result}")
            # following someone answers the moment she sets off: woken by that,
            # she said something about it and asked to follow again, every 3 s
            news = news or not tool.ongoing or _went_wrong(str(result))
            if _went_wrong(str(result)) and index < len(queue):
                rest = ", ".join(t.name for t, _ in queue[index:])
                lines.append(f"not done: {rest} (after the failure above)")
                break
        if not news:
            return
        # attributed to the surface that owns the tool, not to minecraft
        self.bus.put(Perception(
            PerceptionKind.ACTION, surface or "body", "\n".join(lines), salience=0.7,
        ))

    # --- speaking (non-blocking) -------------------------------------------

    async def _speak(self, mood: str, message: str) -> str:
        to_page = self._live_to_page if self._live is not None else self._speaks_to_page()
        return await self._say(mood, message, page=to_page)

    async def _say(self, mood: str, message: str, *, page: bool) -> str:
        """One line out loud. With `page`, it is a message in the owner's chat as well."""
        # whatever of this line is already on its way out. Taken here rather than
        # in the loop so the two can never both own it.
        line, self._live = self._live, None
        kept_heard: Optional[str] = None
        if line is None and self.expression.voice_route is None:
            return "FAILED: you have no voice right now, nobody can hear you. Write instead."
        if line is not None and line.spoiled:
            # she met her own scaffolding before a word was heard: throw the
            # line away and say the finished message, which cleans whole
            await self._discard(line)
            line = None
        if line is not None and not line.tainted and line.written != message:
            # a model that died mid-line was answered for by another; a tainted line is short on purpose.
            # the two texts are logged because this path pays for the line twice, and a
            # drift between what streamed and what settled is otherwise invisible
            if line.spoken:
                # something of the dead model's line is already in the room. Saying
                # the settled answer whole now would have the room hear half of one
                # sentence and then all of another; the line it heard stands, and the
                # drift is an error because the mind will believe it said the other
                logger.error(
                    "The line on its way out is not the one she settled on, and it was "
                    f"already heard; keeping what streamed (streamed {line.written[:60]!r}, "
                    f"settled {message[:60]!r}).")
                kept_heard = line.spoken or line.written
            else:
                logger.warning(
                    "The line on its way out is not the one she settled on; saying hers "
                    f"(streamed {line.written[:60]!r}, settled {message[:60]!r}).")
                await self._discard(line)
                line = None

        # nothing of it has reached the room yet: while somebody is still
        # talking it waits, before it becomes something she said — so the turn
        # can still be started over with the rest of their sentence, and there
        # is nothing to take back from her history when it is
        if not self._line_heard(line):
            try:
                unsaid = await self._my_turn_to_talk(line)
                if unsaid:
                    logger.info(unsaid)
                    if line is not None:
                        await self._discard(line)
                    # stopped is stopped: she does not go on with something else
                    self._gave_way = self._gave_way or unsaid == UNSAID_STOPPED
                    return unsaid
                await self.expression.wait_for_floor()
                await self._until_certain()
            except asyncio.CancelledError:
                if line is not None:
                    await self._discard(line)
                raise

        # the model invents moods; an avatar that silently fails to change is
        # worse than landing on the nearest one she actually has
        mood = normalize_mood(mood)
        # redundant with the client-side clean: last gate before the audience
        message = clean_model_output(message)
        if kept_heard:
            # the room heard the streamed line, not the fallback's answer: the
            # history, the window and the turn log must believe what was heard
            heard = clean_model_output(kept_heard) or kept_heard.strip()
            if heard:
                message = heard
        if not message:
            logger.warning("speak() had nothing left after sanitizing; staying silent.")
            if line is not None:
                await self._discard(line)
            return await self._stay_silent("nothing sayable")
        if self.attention:
            self.attention.mark_spoke()
        # what is read or remembered carries no direction; the window keeps it, so she goes on writing it
        shown = tags.strip(message)
        line_id = line.line_id if line is not None else uuid.uuid4().hex
        if page and shown:
            self._on_the_page(shown, line_id, route="local", mood=mood, written=message)
        elif shown:
            self.history.add_message("assistant", shown, mood=mood, source="consciousness")
            self._remember_spoken(shown)
            self.events.publish(EventCategory.OUTPUT, "consciousness", shown, metadata={"mood": mood})
        self._owes_a_line = False
        if page:
            self._read_out = {"mood": mood, "message": message}
        else:
            self._said = {"mood": mood, "message": message}
            self._spoken.append(self._said)
            self._note("said", self._said)
            for room in {STAGE} | {self._room(p) for p in self._batch
                                   if self._hears_her(p)}:
                self._answered_in(room)

        # how she felt when she decided on this line, before it moves her
        feeling = self.affect.current if self.affect else None

        if line is not None:
            # she is already saying it: all that is left is the end of the line
            if line.route == "call":
                await line.close()
                await self.expression.until_mostly_heard(line_id)
            else:
                # fire-and-forget so reasoning keeps going
                self._in_background(self._finish_line(line))
        elif self.expression.voice_route == "call":
            # every sentence of a turn goes to the room, not just the first: the
            # call is a sink she pushes into, not one reply she hands back
            await self.expression.speak(mood, message, route="call", feeling=feeling, line_id=line_id)
            await self.expression.until_mostly_heard(line_id)
        else:
            # fire-and-forget so reasoning keeps going
            self._in_background(self._speak_local_safe(mood, message, feeling, line_id))

        # after the voice, not before: this line is already coloured by its own
        # mood, and counting it twice would make the first sharp remark shout
        if self.affect:
            self.affect.spoke(mood, self._batch)

        return VOICE_LOST if self._voice_lost else SPOKEN_GO_ON

    def _line_over(self, said: str, route: str, voiced: bool) -> None:
        """A line has ended: when nothing of it was heard, she has to know.

        `speak` told her they heard it, because it does not wait to find out.
        Told once and not at every line: told each time, she would speak again
        to say so, and that would make no sound either.
        """
        was, self._voice_lost = self._voice_lost, not voiced
        if voiced or was:
            return
        self.events.publish(
            EventCategory.ERROR, "consciousness",
            "Her voice made no sound: nobody heard the line.",
            metadata={"text": said, "route": route})
        self.bus.put(Perception(
            PerceptionKind.ACTION, "voice",
            f"[speak] result: FAILED: your voice made no sound. Nobody heard: \"{said}\". "
            "It is only written on the dashboard.",
            salience=0.7, meta={"undelivered": "call" if route == "call" else "dashboard"},
        ))

    # --- the owner's chat on the dashboard ----------------------------------

    def _about_the_page(self) -> bool:
        """Whether this turn is about the owner's chat, and about nobody else.

        Something she did for them, or meant to do there, is about it as well:
        it carries the conversation it belongs to.
        """
        theirs = [p for p in self._batch if conversation_key(p) == DASHBOARD]
        others = [p for p in self._batch if p.author is not None and p.is_memorable
                  and conversation_key(p) != DASHBOARD]
        return bool(theirs) and not others

    def _reads_page_aloud(self) -> bool:
        """Whether what she writes on the dashboard is said out loud as well.

        In the room and nowhere else: her voice may be in a call, and what the
        owner writes to her is not for the people in it. Said into the page's
        microphone, it is answered out loud whatever was chosen for typed lines.
        """
        if self.expression.voice_route != "local" or not outlets.aloud(self.config):
            return False
        return not outlets.dashboard_written(self.config) or any(
            p.kind is PerceptionKind.VOICE and p.surface == DASHBOARD_SURFACE for p in self._batch)

    def _speaks_to_page(self) -> bool:
        """Whether a plain `speak` is her answer to the owner on the dashboard.

        With nobody else in the turn there is nobody else it can be for, so it
        belongs in their chat. Once she has written there herself, what she
        says after it is meant for the room.
        """
        return (not self._wrote_page and self._reads_page_aloud() and self._about_the_page())

    def _off_the_page(self) -> bool:
        """Whether nothing in this turn gives her a reason to write on the dashboard.

        A thought of her own, a line from telegram, something in the game: none
        of it happened in the owner's chat.
        """
        # what the engine tells her may be a reason (something she meant to do); a poke is not
        batch = [p for p in self._batch if p.kind is not PerceptionKind.SYSTEM or p.is_poke]
        return bool(batch) and all(
            conversation_key(p) != DASHBOARD
            and (p.kind in (PerceptionKind.IDLE, PerceptionKind.GAME, PerceptionKind.VOICE)
                 or p.is_poke or self._written_elsewhere(p) or bool((p.meta or {}).get("room")))
            for p in batch)

    async def _drop_page_line(self) -> None:
        """Calls off what was already being said of a message that will not be sent."""
        if self._live is not None and self._live_to_page:
            await self._drop_unspoken()

    async def _write_page(self, text: str, mood: str = "") -> str:
        """One message in the owner's chat: there at once, and nowhere else."""
        if self._off_the_page() and DASHBOARD not in self._room_checked:
            self._room_checked.add(DASHBOARD)
            await self._drop_page_line()
            came = "; ".join(dict.fromkeys(self._provenance(p) for p in self._batch))
            logger.info(f"A message to the dashboard held once: this turn came {came}.")
            return (f"{NOT_SENT}, your owner did not write to you on the dashboard this turn: what "
                    f"you have in front of you came {came}. Their chat is not where you think out "
                    "loud. Only if you have something to tell them yourself, call send_message again.")
        again = self._said_enough(DASHBOARD, "")
        if again:
            await self._drop_page_line()
            return again
        if self._reads_page_aloud():
            result = await self._say(mood, text, page=True)
            # without a sound it is still in their chat, where they read it
            if result not in (SPOKEN_GO_ON, VOICE_LOST):
                return result
        else:
            shown = tags.strip(clean_model_output(text)).strip()
            if not shown:
                return "FAILED: there was nothing to send."
            self._on_the_page(shown, uuid.uuid4().hex, route="written")
        self._wrote_page = True
        return f"Sent. {SENT_GO_ON}"

    def show_on_page(self, text: str) -> None:
        """A line for the owner's chat that no turn of hers wrote: a reminder of hers coming due."""
        self._on_the_page(text, uuid.uuid4().hex, route="written")

    def _on_the_page(self, shown: str, line_id: str, *, route: str,
                     mood: str = DEFAULT_MOOD, written: str = "") -> None:
        """A line of hers in the owner's chat: remembered, shown, and handed to whoever waits.

        `written` is the same line with its direction still in it, for the window.
        """
        key, quoted = DASHBOARD, ""
        self._heard_at[(key, quoted)] = (self._heard_from(key), self._in_a_row(key, quoted) + 1)
        self.history.add_message("assistant", shown, mood=mood, source="consciousness")
        row = self._log_outgoing(key, DASHBOARD_PLATFORM, DASHBOARD_CHANNEL, shown,
                                 surface=DASHBOARD_SURFACE,
                                 kind="chat" if route == "written" else "voice")
        talk.publish_talk(self.events, "said", line_id=line_id, id=row, text=shown, mood=mood,
                          route=route, ts=time.time())
        self.events.publish(EventCategory.OUTPUT, "consciousness", shown, metadata={
            "mood": mood, "platform": DASHBOARD_PLATFORM, "written": route == "written"})
        self._sent.append({"platform": DASHBOARD_PLATFORM, "channel": DASHBOARD_CHANNEL,
                           "text": written or shown,
                           **({} if route == "written" else {"mood": mood})})
        self._note("sent", self._sent[-1])
        if self.attention:
            self.attention.mark_spoke(key)
        self._answered_in(key)
        self.correlations.resolve(lambda r: True, {"mood": mood, "message": shown,
                                                "line": {"line_id": line_id, "id": row}})

    def _typed_in_game(self, tool: Any, text: str, to: str = "") -> None:
        """What she typed into the game is something she said, not just a thing she did."""
        text = text.strip()
        if not text:
            return
        self._typed.append({"tool": tool.name, "text": text, "room": tool.room})
        self._note("typed", self._typed[-1])
        self._answered_in(tool.room)
        if self.attention:
            self.attention.mark_spoke()
        self._remember_spoken(text, kind=WHISPER if to.strip() else "chat",
                              surface="chat:minecraft")

    @property
    def _voice_latency(self):
        """The stopwatch of the voice turn in flight, when there is a call."""
        return getattr(self.surfaces.get("voice:discord"), "latency", None)

    async def _finish_line(self, line: LiveLine) -> None:
        """Waits out a line that is already being heard, without holding the mind."""
        try:
            await line.close()
        except Exception as e:
            logger.error(f"Local speech failed: {e}")

    async def _speak_local_safe(self, mood: str, message: str, feeling=None,
                                line_id: Optional[str] = None) -> None:
        """Local speech in a task: a playback error must not go unretrieved."""
        try:
            await self.expression.speak(mood, message, route="local", feeling=feeling, line_id=line_id)
        except Exception as e:
            logger.error(f"Local speech failed: {e}")

    async def _stay_silent(self, reason: str = "") -> str:
        # she said nothing: there is no time-to-first-sound to report
        latency = self._voice_latency
        if latency:
            latency.abandon()
        self.correlations.resolve(lambda r: True, {"mood": DEFAULT_MOOD, "message": ""})
        # silence chosen is an answer, for everyone still waiting
        self._waiting.clear()
        return "Staying silent."

    # --- unified text tools -------------------------------------------------

    def _skill_for_platform(self, platform: str):
        return self.tools.writer(platform)

    async def _send_text(self, platform: str, channel: str, text: str,
                         reply_to: str = "", mood: str = "") -> str:
        """Writes where it arrived. The destination rides in the arguments.

        Handed to the platform and not waited on. Every line is sent with a
        typing pause in front of it — up to four seconds each, on purpose, so
        it reads like somebody writing — and waiting for that inside the tool
        call held the whole mind for as long as the answer was long. A turn
        answering three lines sat there for ten seconds while everything that
        arrived in the meantime piled up behind it. Her voice has worked this
        way since it existed; this is the written half catching up.
        """
        skill = self._skill_for_platform(platform)
        # there is one chat on the dashboard, so any channel of it is that one; and a
        # "dashboard" on another platform is a destination that exists nowhere else
        if (DASHBOARD_PLATFORM in (platform, str(channel))
                and self._skill_for_platform(DASHBOARD_PLATFORM) is not None):
            return await self._write_page(text, mood)
        if skill is None:
            return (f"FAILED: no active skill for platform '{platform}'. "
                    f"Answer with {self._doors()}.")
        messages = skill.message_count(text)
        if not messages:
            return "FAILED: there was nothing to send."

        wrong = skill.not_a_channel(str(channel))
        if wrong:
            return f"FAILED: nothing was sent, {wrong}. Answer with {self._doors()}."

        key = f"{platform}:{channel}"
        lost, last = self._lost_in.get(key, (0, 0.0))
        if lost >= LOST_IN_A_ROW and time.monotonic() - last < LOST_REST_S:
            return (f"FAILED: nothing was sent. Your last {lost} messages to {key} never "
                    "arrived: it is not working right now, so leave it for later.")
        quoted = self._quoted_for(key, reply_to)
        again = self._said_enough(key, quoted)
        if again:
            return again
        sent = {"platform": platform, "channel": str(channel), "text": text}
        self._heard_at[(key, quoted)] = (self._heard_from(key), self._in_a_row(key, quoted) + 1)
        self._sent.append({**sent, "reply_to": quoted} if quoted else sent)
        self._note("sent", self._sent[-1])
        self._answered_in(key)
        if self.attention:
            self.attention.mark_spoke(key, to=self._addressee_for(key, quoted))
        self._log_outgoing(key, platform, str(channel), text, quoted)
        backlog = getattr(skill, "backlog", None)
        ahead = backlog(str(channel)) if callable(backlog) else 0
        task = self._in_background(self._deliver(skill, platform, str(channel), text,
                                                  quoted or None, self._heard_at))
        self._deliveries.add(task)
        task.add_done_callback(self._deliveries.discard)
        if ahead:
            # she writes in seconds what takes half a minute to type: without
            # this she adds "still waiting?" to lines they have not read yet
            return (f"Sending ({messages} message(s)) — behind {ahead} line(s) of "
                    "yours still being typed in this chat: they have not read "
                    f"those yet. {SENT_GO_ON}")
        return f"Sending ({messages} message(s)). {SENT_GO_ON}"

    def _heard_from(self, key: str) -> int:
        """How many lines of this turn came from that chat."""
        return sum(1 for p in self._batch if conversation_key(p) == key)

    def _in_a_row(self, key: str, quoted: str) -> int:
        """How many messages she sent this person since anybody there last wrote."""
        heard, sent = self._heard_at.get((key, quoted), (0, 0))
        return sent if heard == self._heard_from(key) else 0

    def _said_enough(self, key: str, quoted: str) -> Optional[str]:
        """A third message into the same chat, with nothing new from there.

        Measured on discord: two to five messages for every one received,
        each one answering the result of the one before it rather than
        anybody in the chat. A person adds a second thought, then waits for
        the other side. So the third message to the same person, when nobody
        there has written since the first, is sent back once; called again, it
        goes. Answering somebody else in the same chat is not held.
        """
        heard = self._heard_from(key)
        # a message she starts on her own is hers to shape; this is about answers
        if not heard or key in self._chatty or self._in_a_row(key, quoted) < IN_A_ROW:
            return None
        self._chatty.add(key)
        logger.info(f"One message too many to {key} held once: nobody there wrote since her last.")
        return (f"{NOT_SENT}. You already wrote here {IN_A_ROW} times this turn and nobody has "
                "written back since: they are reading you, not waiting for more. "
                "Wait for their answer, and end the turn by calling nothing. Only if "
                "this is something new that cannot wait, call send_message again.")

    async def _deliver(self, skill, platform: str, channel: str, text: str,
                       reply_to: Optional[str],
                       counted: Dict[Tuple[str, str], Tuple[int, int]]) -> None:
        """One written answer, out at a human pace, off the mind's clock.

        She was told it was on its way, so a loss has to come back to her: it
        arrives as a perception, like the result of any action that outlived
        its call. `counted` is that turn's tally of messages in a row.
        """
        key = f"{platform}:{channel}"
        why = ""
        try:
            sent = await skill.deliver(channel, text, reply_to=reply_to)
        except Exception as e:
            sent = Sent(lost=[text])
            why = f" ({e})"
            logger.warning(f"send_message to {key} failed: {e}")
        if not sent.lost:
            # stopped because they wrote meanwhile is not lost: she is told
            # which lines in the frame of the message that stopped her
            if sent:
                self._lost_in.pop(key, None)
            return
        self._lost_in[key] = (self._lost_in.get(key, (0, 0.0))[0] + 1, time.monotonic())
        if not sent and (key, reply_to or "") in counted:
            # nobody read it, so it is not one of the messages they have not answered
            heard, row = counted[(key, reply_to or "")]
            counted[(key, reply_to or "")] = (heard, max(0, row - 1))
        lost = " / ".join(" ".join(line.split()) for line in sent.lost)
        self.events.publish(
            EventCategory.ERROR, "consciousness",
            f"Only part of a message reached {key} — the rest was lost." if sent else
            f"Nothing reached {key} — the message was lost.",
            metadata={"platform": platform, "channel": channel, "text": text,
                      "lost": sent.lost, "page": False},
        )
        self.bus.put(Perception(
            PerceptionKind.ACTION, skill.name,
            f"[send_message] result: FAILED{why}. "
            f"{'Only the start of your message' if sent else 'Your message never'} "
            f"reached {key}. They never read: \"{lost}\". Do not talk as if they had.",
            salience=0.7, meta={"undelivered": key},
        ))

    async def _react_to(self, platform: str, channel: str, message_id: str,
                        emoji: str) -> str:
        skill = self._skill_for_platform(platform)
        if skill is None:
            return f"FAILED: no active skill for platform '{platform}'."
        if not skill.supports_reactions:
            return f"FAILED: reactions are switched off on {platform}; write instead."
        try:
            ok = await skill.react(str(channel), str(message_id), emoji)
        except Exception as e:
            return f"FAILED: {e}"
        if ok:
            self._otherwise_answered.add(f"{platform}:{channel}")
            self._answered_in(f"{platform}:{channel}")
        if ok and self.attention:
            self.attention.mark_spoke(f"{platform}:{channel}")
        return "Reacted." if ok else "FAILED: could not react."

    async def _say_nothing(self, reason: str = "") -> str:
        self._waiting.clear()
        return "Said nothing."

    # --- the window is the context ------------------------------------------

    def _record_window(self) -> None:
        """Mirrors the turn into the one sliding window, in the order it went.

        Like the transcript of any agent: what she was shown, what she did and
        what came of it, what she said. The perceptions go in as individual
        user entries tagged with their conversation keys; what she sent back
        goes in as assistant entries with the addressee she was answering — the
        follow-up gate reads exactly this. Boilerplate, idle turns, heartbeats
        and nudges are not stored: a poke is an instruction for this turn, not
        someone speaking, and a hundred of them kept, each with the line it got
        for an answer, taught her that a poke is answered with a line.
        """
        try:
            for what, at, detail in self._journal:
                if what == "shown":
                    for p, _ in detail:
                        self._record_perception(p, at)
                elif what == "did":
                    self.sliding_window.append_action(
                        detail["tool"], detail["arguments"], detail["result"],
                        ts=at, key=self._where())
                elif what == "sent":
                    key = f"{detail['platform']}:{detail['channel']}"
                    quoted = detail.get("reply_to", "")
                    self.sliding_window.append("assistant", detail["text"], ts=at, key=key,
                                               addressee=self._addressee_for(key, quoted),
                                               reply_to=quoted, mood=detail.get("mood", ""))
                elif what == "typed":
                    self.sliding_window.append("assistant", detail["text"], ts=at, key=STAGE,
                                               addressee=self._addressee_for(STAGE),
                                               tool=detail["tool"])
                elif what == "said" and detail.get("message"):
                    self.sliding_window.append("assistant", str(detail["message"]), ts=at,
                                               key=STAGE, mood=str(detail.get("mood", "")))
        except Exception as e:
            logger.warning(f"Could not mirror the turn into the window: {e}")

    def _record_perception(self, p: Perception, at: float) -> None:
        if p.kind in (PerceptionKind.IDLE, PerceptionKind.SYSTEM) or p.is_noise or p.is_poke:
            return
        author = p.author.identity if p.author else ""
        content = (f"({p.kind.value.upper()}) [{self._provenance(p)}] "
                   f"{p.render(now=at, kept=True)}")
        # kept next to the message that stopped her, so the window
        # does not go on claiming lines that never went out
        stopped = unsent_note(p)
        if stopped:
            content = f"{stopped}\n{content}"
        self.sliding_window.append("user", content, ts=at, key=conversation_key(p),
                                   author=author)

    def _where(self) -> str:
        """The conversation this turn is mostly about."""
        return conversation_key(self._batch[0]) if self._batch else STAGE

    @property
    def _session_id(self) -> str:
        """The sitting this all belongs to, for the consolidation to read back."""
        return str(getattr(self.history, "session_id", "") or "")

    def _remember(self, batch: List[Perception]) -> None:
        """The stream, written down as it leaves the bus.

        Append-only and durable: the dream, recall and the dashboard read it,
        and no context is ever built from it. One transaction per drain, not
        one per row: N small commits would serialize the conversation behind
        fsyncs, and the dream reads this minutes later — never mid-turn.
        """
        session = self._session_id
        fresh = [p for p in batch
                 if p.is_memorable and not p.is_guess and p.id not in self._stream_ids]
        # the dashboard's activity feed sees the same stream, whatever the
        # database does with it
        self._show_perceived(fresh)
        try:
            entries = []
            for p in fresh:
                author = p.author
                entries.append({
                    "conversation_key": conversation_key(p),
                    "role": "user" if author else "world",
                    "kind": WHISPER if (p.meta or {}).get("whisper") else p.kind.value,
                    "surface": p.surface, "content": p.kept,
                    "platform": author.platform if author else "",
                    "channel_id": str((p.meta or {}).get("channel_id", "")),
                    "author_identity": author.identity if author else None,
                    "display_name": author.display_name if author else "",
                    "session_id": session, "ts": p.ts,
                })
            self.memory.conversations.add_many(entries)
            for p in fresh:
                self._stream_ids[p.id] = None
        except Exception as e:
            logger.warning(f"Could not write the stream down: {e}")
        else:
            self._keep_in_session(fresh)
        if len(self._stream_ids) > _STREAM_ID_CAP:
            for old in list(self._stream_ids)[: len(self._stream_ids) - _STREAM_ID_CAP]:
                del self._stream_ids[old]

    def _show_perceived(self, batch: List[Perception]) -> None:
        """Every perception on the activity feed, as it leaves the bus.

        Chat from every platform, voice, game events, donations: the feed is
        where the owner checks what actually reached her, so it shows all of
        it, not only what she chose to answer.
        """
        for p in batch:
            author = p.author
            meta = p.meta or {}
            metadata: Dict[str, Any] = {"kind": p.kind.value, "surface": p.surface,
                                        "perception": p.id}
            if author is not None:
                metadata["author"] = author.display_name
                metadata["identity"] = author.identity
            if meta.get("channel_id"):
                metadata["channel"] = str(meta["channel_id"])
            try:
                self.events.publish(EventCategory.INPUT, p.surface, p.kept, metadata=metadata)
            except Exception as e:
                logger.debug(f"Could not show a perception on the feed: {e}")

    # --- what she made of it, for the dashboard -----------------------------

    def _show_reading(self, annotated: List[Tuple[Perception, float]]) -> None:
        """What she is reading right now, how hard each line pulls, and what makes it."""
        why = getattr(self.attention, "why", None)
        read = [shown(p, priority, why(p) if why else ())
                for p, priority in annotated if p.is_memorable and not p.is_guess]
        self._show_attention(f"reading {len(read)} perception(s)", {
            "phase": "reading", "purpose": self._purpose_of(annotated), "read": read})

    @staticmethod
    def _purpose_of(annotated: List[Tuple[Perception, float]]) -> str:
        return purpose_of(annotated[0][0]) if annotated else ""

    def _show_over(self, began: float, outcome: str = "") -> None:
        """How the turn ended, and what became of everything in it."""
        read = [pair for what, _, detail in self._journal if what == "shown"
                for pair in detail if pair[0].is_memorable and not pair[0].is_withdrawn]
        if outcome == "restarted":
            read = []   # it all comes back in the next one
        elif outcome == "failed":
            # broken before it was noted as shown, the batch was lost all the same
            known = {p.id for p, _ in read}
            read += [(p, 0.0) for p in self._batch
                     if p.id not in known and p.is_memorable and not p.is_withdrawn]
        rooms = self._answered() | self._otherwise_answered
        did = Did(
            rooms=rooms | {self._room(p) for p, _ in read if self._is_answered(p, rooms)},
            acted=any(c["tool"] not in self._MIND_TOOLS and not _tool_failed(c)
                      for c in self._acted),
            failed=outcome == "failed",
        )
        quiet = next((c for c in reversed(self._acted)
                      if c["tool"] in ("stay_silent", "say_nothing")), None)
        if not outcome:
            if rooms:
                outcome = "answered"
            elif did.acted:
                outcome = "acted"
            else:
                outcome = "silent" if quiet or not self._needs_answer(self._batch) else "unheard"
        why = getattr(self.attention, "why", None)
        verdicts = [
            {**shown(p, priority, why(p) if why else ()), "reaction": reaction, "how": how}
            for (p, priority), (reaction, how) in zip(
                read, judge(read, did, self._room), strict=True)]
        with during_turn(self._turn_id):
            self._show_attention(self._verdict_line(outcome, verdicts), {
                "phase": "over", "outcome": outcome,
                "ms": round((time.perf_counter() - began) * 1000), **self._tally,
                "reason": str((quiet or {}).get("arguments", {}).get("reason") or ""),
                "verdicts": verdicts})

    def _show_slept_through(self, batch: List[Perception]) -> None:
        """What arrived while she slept: kept for the dream, and never read by her."""
        missed = [{**shown(p, 0.0), "reaction": DROP, "how": "asleep"}
                  for p in batch if p.is_memorable and not p.is_guess]
        if missed:
            self._show_attention(self._verdict_line("asleep", missed), {
                "phase": "over", "outcome": "asleep", "verdicts": missed})

    @staticmethod
    def _verdict_line(outcome: str, verdicts: List[Dict[str, Any]]) -> str:
        tally = [sum(v["reaction"] == kind for v in verdicts) for kind in (REACT, NOTE, DROP)]
        return "turn {}: {} reacted to, {} let pass, {} missed".format(outcome, *tally)

    def _show_attention(self, message: str, metadata: Dict[str, Any]) -> None:
        try:
            self.events.publish(EventCategory.SYSTEM, "attention", message, metadata=metadata)
        except Exception as e:  # what the dashboard draws must never cost a turn
            logger.debug(f"Could not show what she made of a turn: {e}")

    def _keep_in_session(self, batch: List[Perception]) -> None:
        """The owner's side of the session file, which is what titles and counts a conversation."""
        try:
            for p in batch:
                if p.surface == DASHBOARD_SURFACE and p.meta.get("text"):
                    self.history.add_message("user", p.meta["text"], source=DASHBOARD_SURFACE)
        except Exception as e:
            logger.warning(f"Could not add the owner's line to the session: {e}")

    def _remember_spoken(self, message: str, kind: str = "voice",
                         surface: str = "stage") -> Optional[int]:
        """Her voice belongs in the same stream as everything she heard. Returns its row."""
        try:
            return self.memory.conversations.add(
                conversation_key=STAGE, role="bea", kind=kind, surface=surface,
                content=message, display_name="bea",
                addressee_identity=self._addressee_for(STAGE),
                session_id=self._session_id,
            )
        except Exception as e:
            logger.warning(f"Could not write down what she said: {e}")
            return None

    def _log_outgoing(self, key: str, platform: str, channel: str, text: str,
                      reply_to: str = "", *, surface: str = "",
                      kind: str = "chat") -> Optional[int]:
        """Her written lines, next to what she was answering. Returns the row."""
        try:
            return self.memory.conversations.add(
                conversation_key=key, role="bea", kind=kind,
                surface=surface or f"chat:{platform}",
                content=text, platform=platform, channel_id=channel, display_name="bea",
                addressee_identity=self._addressee_for(key, reply_to),
                session_id=self._session_id,
            )
        except Exception as e:
            logger.warning(f"Could not log her reply to memory: {e}")
            return None

    def _profile_background(self, batch: List[Perception]) -> None:
        """Keeps person cards fresh after answering, never in the way of it."""
        if self.profiler is None:
            return
        identities = {p.author.identity for p in batch if p.author}
        if not identities:
            return
        profiler = self.profiler

        async def work():
            for identity in identities:
                try:
                    await profiler.maybe_profile(identity)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    logger.warning(f"Background profiling failed: {e}")

        self._in_background(work())

    async def _drain_deliveries(self) -> None:
        """Lets the messages still on their way out finish, within reason."""
        pending = [t for t in self._deliveries if not t.done()]
        if not pending:
            return
        logger.info(f"Waiting for {len(pending)} message(s) still being sent.")
        done, late = await asyncio.wait(pending, timeout=self._DELIVERY_GRACE)
        del done
        for task in late:
            task.cancel()
        if late:
            logger.warning(f"{len(late)} message(s) were still being sent at shutdown.")

    def _in_background(self, coroutine) -> "asyncio.Task":
        """Runs something the turn should not wait for, and keeps a reference.

        Without the reference the task is only referred to by the event loop
        and may be collected mid-flight, which is a message that silently
        never goes out.
        """
        task = asyncio.create_task(coroutine)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
        return task

    def _schedule_persist(self) -> None:
        """Carries the ram window over to the disk, behind the turn.

        The snapshot is built on the loop thread — plain data, no io — and
        the single transaction runs elsewhere. Each snapshot takes a rising
        write seq as it is built, so one that was overtaken — by a swap, by a
        later turn, by the shutdown flush — is dropped by the store instead of
        landing on top of what overtook it.
        """
        if not self._persist_after_turn or not self.sliding_window.needs_flush:
            return
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return  # not now; shutdown flushes what is left
        snapshot = self.sliding_window.flush_snapshot()
        if snapshot is None:
            return
        rows, version, write_seq = snapshot

        async def work() -> None:
            try:
                written = await asyncio.to_thread(
                    self.memory.window.replace, rows, version, write_seq=write_seq)
                if not written:
                    self.sliding_window.mark_dirty()
            except asyncio.CancelledError:
                self.sliding_window.mark_dirty()
                raise
            except Exception as e:
                logger.warning(f"Background window persist failed: {e}")
                self.sliding_window.mark_dirty()

        task = self._in_background(work())
        self._persist_tasks.add(task)
        task.add_done_callback(self._persist_tasks.discard)

    def _save_bridge(self) -> None:
        """Mirrors the handoff recap to disk. A restart restores it in start()."""
        try:
            prose = self._handoff.last_prose or ""
            if prose:
                self.memory.db.put_setting(HANDOFF_PROSE_KEY, prose)
            else:
                self.memory.db.drop_setting(HANDOFF_PROSE_KEY)
        except Exception as e:
            logger.warning(f"Could not save the handoff bridge: {e}")

    def _load_bridge(self) -> None:
        """Restores the handoff recap saved by _save_bridge, if any."""
        try:
            prose = self.memory.db.get_setting(HANDOFF_PROSE_KEY)
            self._handoff.last_prose = str(prose or "")
        except Exception as e:
            logger.warning(f"Could not restore the handoff bridge: {e}")

    def forget_window(self, bridge: str = "") -> None:
        """Empties the one window, leaving the bridge the consolidation wrote.

        The single caller is the dream: sleeping is what starts her over, and
        nothing else in the system is allowed to take the evening away from
        her. A pending handoff is cancelled first — landing a swap onto a
        window that has just been emptied would put the evening back.
        """
        if self._handoff_task and not self._handoff_task.done():
            self._handoff_task.cancel()
            self._handoff_task = None
        self._handoff.last_prose = ""
        self._save_bridge()
        self.sliding_window.clear(bridge)
        logger.info("Window cleared by the consolidation.")

    def apply_budget(self) -> None:
        """Re-reads the live knobs from the config and resizes the window.

        Called on every reload, so a ceiling changed in the dashboard takes
        effect on the next turn rather than at the next restart. Everything
        runs inside `resize` on the loop thread: the resize may evict, and an
        eviction racing an append would lose the running total. A caller on
        another thread has it posted to the loop; with no loop to post to
        (start-up, tests) it runs inline.
        """
        def resize() -> None:
            cc = self.config.consciousness
            budget, hot = budget_from_config(cc)
            self._read_knobs(cc)
            if self.sliding_window.retarget(budget, hot):
                logger.info(
                    f"Window resized: ceiling {budget.max_tokens:,}, handoff at "
                    f"{budget.trigger_tokens:,}, hot {self.sliding_window.hot_tokens:,}."
                )
                # a ceiling raised past the trigger can leave a window that is
                # already due for one: ask now instead of waiting for a turn
                self._schedule_handoff()

        loop = self._loop
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if loop is None or loop.is_closed() or running is loop:
            resize()
            return
        loop.call_soon_threadsafe(resize)

    def window_status(self) -> Dict[str, Any]:
        """Budget state for the dashboard."""
        return {
            **self.sliding_window.status(),
            "handoff_enabled": self._handoff_enabled,
            "handoff_running": self._handoff_task is not None and not self._handoff_task.done(),
            "handoff_swaps": self._handoff.swaps,
            "last_prose": self._handoff.last_prose,
            "continuity_chars": len(self._handoff.last_prose),
        }

    def _schedule_handoff(self) -> None:
        """Hands off in the background: the mind never waits on its own memory.

        When the worker finishes, its prose opens the next window under
        [EARLIER] — the window breathes instead of pinning at the ceiling.
        """
        if not self._handoff_enabled:
            return
        if self._handoff_task and not self._handoff_task.done():
            return
        if not self.sliding_window.status()["needs_handoff"]:
            return
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return  # not now; the window keeps everything and the next turn tries again

        async def work():
            try:
                self._handoff.set_llm(self.background_llm or self.llm)
                await self._handoff.maybe_swap(self.sliding_window)
                self._save_bridge()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.error(f"Window handoff failed: {e}")

        self._handoff_task = asyncio.create_task(work())
