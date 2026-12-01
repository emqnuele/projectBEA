"""The stopwatch of a voice turn, and what the call puts on a perception.

The latency number is the only thing that settles whether the voice work paid
off, so it gets tested like a feature, not like a log line.
"""

import pytest

from src.core.perception.bus import PerceptionBus
from src.core.skills.voice.latency import HEARD, MIND, STT, TRANSPORT, TTS, VoiceLatency
from src.core.skills.voice.surface import VoiceSurface


class Clock:
    """A hand-cranked monotonic clock: no sleeps in a timing test."""

    def __init__(self):
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def advance(self, ms: float) -> None:
        self.t += ms / 1000.0


class Events:
    def __init__(self):
        self.published = []

    def publish(self, category, source, message, metadata=None):
        self.published.append((source, message, metadata or {}))


# --- the stopwatch -----------------------------------------------------------


def test_the_breakdown_says_which_stage_to_blame():
    clock, events = Clock(), Events()
    latency = VoiceLatency(events=events, clock=clock)

    latency.open("ema")
    clock.advance(400)
    latency.mark(STT)
    clock.advance(900)
    latency.mark(MIND)
    clock.advance(700)
    latency.mark(TTS)

    turn = latency.close()
    assert turn.breakdown() == {STT: 400, MIND: 900, TTS: 700}
    assert turn.first_sound_ms == pytest.approx(2000)


def test_the_clock_starts_where_they_stopped_not_where_the_audio_landed():
    """The detector waits out a silence before it sends anything, and whoever
    spoke sat through that too. A stopwatch started at the upload left it out."""
    clock = Clock()
    clock.advance(5000)
    latency = VoiceLatency(clock=clock)

    latency.open("ema", ended_ms_ago=480)
    clock.advance(300)
    latency.mark(STT)

    turn = latency.close()
    assert turn.breakdown() == {HEARD: 480, STT: 300}
    assert turn.first_sound_ms == pytest.approx(780)


def test_a_bot_that_does_not_say_when_they_stopped_starts_the_clock_at_the_upload():
    clock = Clock()
    latency = VoiceLatency(clock=clock)

    latency.open("ema")
    clock.advance(300)
    latency.mark(STT)

    assert latency.close().breakdown() == {STT: 300}


def test_the_number_reaches_the_dashboard():
    clock, events = Clock(), Events()
    latency = VoiceLatency(events=events, clock=clock)

    latency.open("ema")
    clock.advance(250)
    latency.mark(STT)
    latency.close()

    source, message, metadata = events.published[0]
    assert source == "voice.latency"
    assert "first sound 250ms" in message
    assert metadata["first_sound_ms"] == 250
    assert metadata["ttft_ms"] == 250
    assert metadata["speaker"] == "ema"


def test_what_she_makes_after_her_first_piece_is_not_time_anybody_waited():
    """The clock is to her first sound. The second sentence is synthesised
    while the room is already hearing the first, and adding it in made a long
    answer look like a slow one."""
    clock = Clock()
    latency = VoiceLatency(clock=clock)

    latency.open("ema")
    clock.advance(100)
    latency.mark(TTS)
    clock.advance(300)
    latency.mark(TTS)

    assert latency.close().breakdown() == {TTS: 100}


def test_finished_turns_stay_readable():
    clock = Clock()
    latency = VoiceLatency(clock=clock)
    for speaker in ("ema", "luca"):
        latency.open(speaker)
        clock.advance(100)
        latency.mark(STT)
        latency.close()

    assert [turn.speaker for turn in latency.recent] == ["ema", "luca"]


def test_staying_silent_reports_no_time_to_first_sound():
    latency = VoiceLatency(events=Events(), clock=Clock())
    latency.open("ema")
    latency.mark(STT)
    latency.abandon()

    assert latency.turn is None
    assert latency.close() is None
    assert not latency.recent


def test_marking_without_an_open_turn_is_harmless():
    """She can speak with nobody in a call; the metric must not care."""
    latency = VoiceLatency(clock=Clock())
    latency.mark(TRANSPORT)
    assert latency.close() is None


def test_a_turn_nobody_closed_is_replaced_by_the_next_one():
    clock = Clock()
    latency = VoiceLatency(clock=clock)

    latency.open("ema")
    clock.advance(500)
    latency.open("luca")
    clock.advance(100)
    latency.mark(STT)

    turn = latency.close()
    assert turn.speaker == "luca"
    assert turn.breakdown() == {STT: 100}


# --- what the call puts on a voice perception --------------------------------


def _surface():
    class Cfg:
        skills = {"discord": {"enabled": True}}
        attention = {}

    s = VoiceSurface(Cfg(), bus=PerceptionBus(window=0.0), expression=None)
    s.initialize()
    s.active = True
    return s


def test_a_call_of_two_is_all_addressed_to_her():
    from src.core.attention.rules import is_addressed

    p = _surface().perceive("come va", "Ema", user_id="1", listeners=1)
    assert p.meta["alone_with_speaker"] is True
    assert is_addressed(p) == "addressed:voice-1on1"


def test_in_a_group_call_nothing_is_addressed_to_her_by_default():
    from src.core.attention.rules import is_addressed

    p = _surface().perceive("come va", "Ema", user_id="1", listeners=3)
    assert p.meta["alone_with_speaker"] is False
    assert is_addressed(p) is None


def test_a_bot_that_does_not_say_how_many_leaves_the_rule_alone():
    p = _surface().perceive("come va", "Ema", user_id="1")
    assert "alone_with_speaker" not in p.meta


def test_a_stranger_in_the_call_is_heard_more_faintly():
    """Same reasoning as the text path: heard, just not loudly."""
    known = _surface().perceive("ciao", "Ema", user_id="1", whitelisted=True)
    stranger = _surface().perceive("ciao", "Tizio", user_id="9", whitelisted=False)

    assert known.salience == 0.85
    assert 0 < stranger.salience < known.salience
    assert stranger.meta["whitelisted"] is False


# --- the stages of a real line ------------------------------------------------


class Socket:
    def __init__(self):
        self.sent = []

    async def send_bytes(self, data):
        self.sent.append(data)

    async def send_text(self, data):
        self.sent.append(data)


class OnePiece:
    """A voice that makes a quarter of a second of sound per piece."""

    async def generate_audio(self, text, prosody=None):
        import numpy as np

        return (np.sin(np.arange(6000) / 7) * 0.2).astype(np.float32), 24000

    async def generate_stream(self, text, prosody=None):
        yield await self.generate_audio(text, prosody)

    def reload_config(self, config):
        pass


async def test_a_line_in_the_call_is_clocked_from_its_first_piece_to_the_room():
    """Mind, voice, floor, room: each ends where the next one starts, and the
    report that the room hears her is what stops the clock."""
    from src.core.expression.voice import Expression
    from src.core.skills.voice.latency import FLOOR
    from tests.fakes import FakeAvatar, FakeCaption

    class Config:
        typing_delay = 0.0
        text_min_duration = 0.0
        audio_device_id = None

    surface = _surface()
    expression = Expression(Config(), OnePiece(), FakeAvatar(), FakeCaption(), Events())
    expression.set_call(surface.channel)
    expression.latency = surface.latency
    surface.channel.attach(Socket())
    surface.channel.on_message({"type": "joined", "channel_id": "c", "listeners": 1})

    surface.latency.open("ema", ended_ms_ago=500)
    surface.latency.mark(STT)
    line = expression.open_line("neutral", route="call")
    line.say("Una frase sola, abbastanza lunga.")
    utterance = await line.close()
    assert surface.latency.turn is not None, "the clock stopped before the room heard her"

    surface.channel.on_message({"type": "playback", "utterance_id": utterance.id,
                                "played_ms": 0, "state": "playing"})

    assert surface.latency.turn is None
    turn = surface.latency.recent[-1]
    assert turn.order == [HEARD, STT, MIND, TTS, FLOOR, TRANSPORT]
