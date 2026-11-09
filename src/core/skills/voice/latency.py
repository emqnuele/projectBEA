"""Where the milliseconds of a voice turn go.

One number decides whether any of the voice work was worth doing: how long
between someone stopping talking and Bea's first sound. Everything else — a
streaming TTS, a push channel, a reflex — is a bet on moving that number, and a
bet nobody can read is a bet nobody can settle.

So the turn carries a stopwatch from the moment the speaker went quiet to the
moment the room hears her, and the breakdown says which stage to blame.

The clock starts where the person stopped, not where the audio landed: the
detector waits out a silence before it sends a turn at all, and that wait is the
first thing they sit through. It stops at her first sound, so a stage is only
ever counted once — whatever she synthesises after the room is already hearing
her is not time anybody waited.
"""

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Deque, Dict, List, Optional

from src.core.events import EventCategory
from src.utils.logger import get_logger

logger = get_logger("bea.skills.voice.latency")

# the stages of one turn, in the order they happen
HEARD = "heard"          # they stopped -> the turn reached the brain
STT = "stt"              # -> transcribed
GATHER = "gather"        # -> the batch closed and the turn began
CONTEXT = "context"      # -> the briefing was built and the model asked
MIND = "mind"            # -> the first piece of her line was written
TTS = "tts"              # -> the first sound of it was made
FLOOR = "floor"          # -> nobody was talking any more
TRANSPORT = "transport"  # -> the room heard it
STAGES = (HEARD, STT, GATHER, CONTEXT, MIND, TTS, FLOOR, TRANSPORT)

# how many finished turns stay readable, for the dashboard and the harness
RECENT = 200


@dataclass
class VoiceTurn:
    """One turn's stopwatch. Pure bookkeeping: it publishes nothing itself."""

    speaker: str
    started: float
    stages: Dict[str, float] = field(default_factory=dict)
    order: List[str] = field(default_factory=list)
    _last: float = 0.0

    def __post_init__(self) -> None:
        self._last = self.started

    def mark(self, stage: str, now: float) -> None:
        """Closes `stage` at `now`. Only the first time: the clock is to her first sound."""
        if stage in self.stages:
            return
        self.order.append(stage)
        self.stages[stage] = max(0.0, (now - self._last) * 1000.0)
        self._last = max(self._last, now)

    @property
    def first_sound_ms(self) -> float:
        """They stopped, she is heard. The whole point."""
        return sum(self.stages.values())

    # the name the first version of this metric was published under
    ttft_ms = first_sound_ms

    def breakdown(self) -> Dict[str, int]:
        return {stage: round(self.stages[stage]) for stage in self.order}

    def render(self) -> str:
        parts = ", ".join(f"{s} {ms}" for s, ms in self.breakdown().items())
        return f"first sound {round(self.first_sound_ms)}ms after they stopped ({parts})"


class VoiceLatency:
    """The stopwatch of the voice turn currently in flight.

    A single slot, on purpose: the mind is serial, so there is never more than
    one voice turn being reasoned about. A turn nobody closed is simply replaced
    by the next one — the metric is a diagnostic, and a diagnostic that leaks
    memory or throws is worse than no diagnostic.
    """

    def __init__(self, events=None, clock: Callable[[], float] = time.monotonic):
        self.events = events
        self.clock = clock
        self.turn: Optional[VoiceTurn] = None
        self.recent: Deque[VoiceTurn] = deque(maxlen=RECENT)

    def open(self, speaker: str, ended_ms_ago: Optional[float] = None) -> VoiceTurn:
        """Audio from the call just landed: start counting from where they stopped.

        `ended_ms_ago` is the bot's own count of the silence it waited out. A
        bot that does not say starts the clock here, as it always did.
        """
        now = self.clock()
        ago = max(0.0, float(ended_ms_ago or 0.0)) / 1000.0
        self.turn = VoiceTurn(speaker=speaker, started=now - ago)
        if ended_ms_ago is not None:
            self.turn.mark(HEARD, now)
        return self.turn

    def mark(self, stage: str) -> None:
        """Closes a stage of the open turn; a no-op when none is open."""
        if self.turn is None:
            return
        self.turn.mark(stage, self.clock())

    def close(self) -> Optional[VoiceTurn]:
        """The room hears her: publish the breakdown and clear."""
        turn = self.turn
        self.turn = None
        if turn is None or not turn.stages:
            return None
        self.recent.append(turn)
        logger.info(f"voice {turn.render()}")
        self._publish(turn)
        return turn

    def abandon(self) -> None:
        """She said nothing. There is no time-to-first-sound to report."""
        self.turn = None

    def _publish(self, turn: VoiceTurn) -> None:
        if self.events is None:
            return
        try:
            total = round(turn.first_sound_ms)
            self.events.publish(
                EventCategory.SYSTEM, "voice.latency", turn.render(),
                metadata={"first_sound_ms": total, "ttft_ms": total,
                          "speaker": turn.speaker, **turn.breakdown()},
            )
        except Exception as e:  # a metric must never break a turn
            logger.debug(f"could not publish the voice latency: {e}")
