"""What happens to her voice after the engine and before anybody hears it.

The same chain for every engine, so a character survives switching between
them. It works on a line that arrives in parts: nothing here needs the whole
of it, and a part comes out about as long as it went in.

Her pitch is not made by a pitch shifter. One needs a second of audio before
it returns any, and leaves its own artefacts. The engine is asked to speak
slower by as much as the voice is about to be raised, and the samples are then
played back faster: the pace comes out where it was, with nothing guessed. The
real shifter is only for what an engine's own pace cannot cover.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, fields
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Tuple

from src.utils.late import late

if TYPE_CHECKING:
    import numpy as np
else:
    np = late("numpy")


SEMITONES = 12.0
# the pitch a mood's offset in Hz is measured against: an ordinary speaking voice
SPEAKING_HZ = 200.0

ROBOT_HZ = 55.0
RADIO_LOW_HZ, RADIO_HIGH_HZ = 380.0, 3200.0
BASS_HZ, TREBLE_HZ = 180.0, 4500.0

# how much of a room or an echo is let ring once she has stopped, and its fade
TAIL_S, FADE_S = 0.45, 0.2

# how many samples the chain works on at a time
BLOCK = 1024


@dataclass(frozen=True)
class Mix:
    """How the voice is treated. The defaults are the engine's own sound, untouched."""

    speed: float = 1.0     # on top of the engine's own pace
    pitch: float = 0.0     # semitones
    bass: float = 0.0      # dB
    treble: float = 0.0    # dB
    warmth: float = 0.0    # the rest are 0 to 1
    evenness: float = 0.0
    room: float = 0.0
    echo: float = 0.0
    chorus: float = 0.0
    robot: float = 0.0
    radio: float = 0.0
    gain: float = 0.0      # dB
    # whether a mood moves the pitch of an engine that has no knob for it
    mood_pitch: bool = False

    @property
    def dry(self) -> bool:
        """Nothing to do to the samples. Speed and pitch are not the chain's."""
        return not any((self.bass, self.treble, self.warmth, self.evenness, self.room,
                        self.echo, self.chorus, self.robot, self.radio, self.gain))

    @property
    def rings(self) -> bool:
        """Whether something is still sounding after the last sample went in."""
        return self.room > 0 or self.echo > 0


LIMITS: Dict[str, Tuple[float, float]] = {
    "speed": (0.5, 2.0), "pitch": (-12.0, 12.0), "bass": (-12.0, 12.0),
    "treble": (-12.0, 12.0), "gain": (-12.0, 12.0),
    **{name: (0.0, 1.0) for name in
       ("warmth", "evenness", "room", "echo", "chorus", "robot", "radio")},
}

# starting points, for somebody who would rather pick than mix
PRESETS: Dict[str, Dict[str, Any]] = {
    "natural": {},
    "studio": {"bass": 2.0, "treble": 1.5, "evenness": 0.5},
    "warm": {"bass": 3.5, "treble": -1.5, "warmth": 0.35, "evenness": 0.3},
    "bright": {"pitch": 1.5, "treble": 3.0, "evenness": 0.3},
    "tiny": {"pitch": 5.0, "speed": 1.08, "treble": 2.0},
    "deep": {"pitch": -3.5, "bass": 3.0, "evenness": 0.3},
    "radio": {"radio": 1.0, "evenness": 0.7, "gain": 2.0},
    "robot": {"robot": 0.6, "chorus": 0.25, "evenness": 0.4},
    "dream": {"pitch": 1.0, "speed": 0.95, "room": 0.55, "chorus": 0.35, "treble": 1.5},
    "ghost": {"pitch": -2.0, "speed": 0.9, "room": 0.8, "echo": 0.35, "chorus": 0.4},
    "arena": {"room": 0.45, "echo": 0.4, "bass": 3.0, "evenness": 0.6, "gain": 2.0},
}


def mix_from(settings: Optional[Mapping[str, Any]]) -> Mix:
    """The mix a config describes. An unreadable knob is simply not turned."""
    settings = settings or {}
    values: Dict[str, Any] = {}
    for field in fields(Mix):
        raw = settings.get(field.name)
        if raw is None:
            continue
        if field.name == "mood_pitch":
            values[field.name] = bool(raw)
            continue
        try:
            number = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            low, high = LIMITS[field.name]
            values[field.name] = min(high, max(low, number))
    return Mix(**values)


def ratio_of(semitones: float) -> float:
    return 2.0 ** (semitones / SEMITONES)


def ratio_for_hz(offset: float) -> float:
    """What a mood's offset is worth as a ratio, for a voice that has no Hz knob."""
    return max(0.5, (SPEAKING_HZ + offset) / SPEAKING_HZ)


def _board(mix: Mix, rate: int) -> List[Any]:
    import pedalboard as pb

    # a filter tuned past half the sample rate does not filter: it blows up
    highest = 0.45 * rate

    chain: List[Any] = []
    if mix.radio:
        # closing in from both sides, so half a radio is a phone and not a crossfade
        chain += [pb.HighpassFilter(60 + (RADIO_LOW_HZ - 60) * mix.radio),
                  pb.HighpassFilter(60 + (RADIO_LOW_HZ - 60) * mix.radio),
                  pb.LowpassFilter(min(highest, 9000 - (9000 - RADIO_HIGH_HZ) * mix.radio)),
                  pb.LowpassFilter(min(highest, 9000 - (9000 - RADIO_HIGH_HZ) * mix.radio)),
                  pb.Distortion(drive_db=14 * mix.radio), pb.Gain(-7 * mix.radio)]
    if mix.bass:
        chain.append(pb.LowShelfFilter(BASS_HZ, gain_db=mix.bass))
    if mix.treble:
        chain.append(pb.HighShelfFilter(min(highest, TREBLE_HZ), gain_db=mix.treble))
    if mix.warmth:
        chain += [pb.Distortion(drive_db=12 * mix.warmth), pb.Gain(-6 * mix.warmth),
                  pb.LowpassFilter(min(highest, 14000 - 5000 * mix.warmth))]
    if mix.evenness:
        chain += [pb.Compressor(threshold_db=-14 - 12 * mix.evenness, ratio=1.5 + 3 * mix.evenness,
                                attack_ms=5, release_ms=120),
                  pb.Gain(7 * mix.evenness)]
    if mix.chorus:
        chain.append(pb.Chorus(rate_hz=1.1, depth=0.2 + 0.2 * mix.chorus, centre_delay_ms=8,
                               mix=0.5 * mix.chorus))
    if mix.echo:
        chain.append(pb.Delay(delay_seconds=0.19, feedback=0.4 * mix.echo, mix=0.45 * mix.echo))
    if mix.room:
        chain.append(pb.Reverb(room_size=0.15 + 0.6 * mix.room, damping=0.5,
                               wet_level=0.35 * mix.room, dry_level=1.0 - 0.35 * mix.room, width=0.0))
    if mix.gain:
        chain.append(pb.Gain(mix.gain))
    return chain


class Treatment:
    """One piece of a line on its way through the chain, in as many parts as it comes.

    `speedup` is how much faster it is played back, `shift` what is left for
    the pitch shifter, as a ratio. A `Treatment` is used once: what it holds
    is this piece's own echo.
    """

    def __init__(self, mix: Mix, rate: int, speedup: float = 1.0, shift: float = 1.0):
        self.mix = mix
        self.rate = int(rate)
        self._samples = 0
        self._faster = None
        if abs(speedup - 1.0) > 1e-3:
            from pedalboard.io import StreamResampler

            self._faster = StreamResampler(self.rate * speedup, self.rate, 1)
        self._shift = shift
        self._chain = None
        if not mix.dry:
            from pedalboard import Pedalboard  # pyright: ignore[reportPrivateImportUsage]

            self._chain = Pedalboard(_board(mix, self.rate))
            # a part larger than any before it makes the plugins start over, and
            # the echo of everything said so far is gone. A silent block of the
            # largest size, first, means none ever is
            self._through(np.zeros(BLOCK, dtype=np.float32))

    def push(self, audio: np.ndarray, last: bool = False) -> np.ndarray:
        """The part, treated. With `last`, whatever was still sounding comes with it."""
        audio = as_mono(audio)
        if abs(self._shift - 1.0) > 1e-3 and audio.size:
            import pedalboard as pb

            audio = pb.PitchShift(SEMITONES * math.log2(self._shift))(audio, self.rate)
        if self._faster is not None:
            parts = [self._faster.process(audio[None, :])] if audio.size else []
            if last:
                parts.append(self._faster.process(None))
            audio = np.concatenate(parts, axis=1)[0] if parts else audio
        if self._chain is None:
            return np.clip(audio, -1.0, 1.0).astype(np.float32)

        if last and self.mix.rings:
            audio = np.concatenate([audio, np.zeros(int(TAIL_S * self.rate), dtype=np.float32)])
        if not audio.size:
            return np.zeros(0, dtype=np.float32)
        if self.mix.robot:
            audio = self._robotic(audio)
        out = self._through(audio)
        if last and self.mix.rings:
            fade = min(out.size, int(FADE_S * self.rate))
            out = out.copy()
            out[out.size - fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        return soft_ceiling(out).astype(np.float32)

    def _through(self, audio: np.ndarray) -> np.ndarray:
        assert self._chain is not None
        return self._chain.process(audio, self.rate, buffer_size=BLOCK, reset=False)

    def _robotic(self, audio: np.ndarray) -> np.ndarray:
        """A ring modulator, whose phase runs on from one part to the next."""
        at = np.arange(self._samples, self._samples + audio.size, dtype=np.float64)
        self._samples += audio.size
        carrier = np.sin(2 * np.pi * ROBOT_HZ * at / self.rate).astype(np.float32)
        depth = np.float32(self.mix.robot)
        return audio * (1 - depth) + audio * carrier * depth * np.float32(1.4)


def soft_ceiling(audio: np.ndarray, knee: float = 0.8) -> np.ndarray:
    """Rounds off what the chain pushed over the top, where a clip would crackle.

    Sample by sample, with nothing remembered: a limiter that looks ahead
    would hold back the end of every part.
    """
    loud = np.abs(audio) > knee
    if not loud.any():
        return audio
    out = audio.copy()
    over = np.abs(audio[loud]) - knee
    room = 0.99 - knee
    out[loud] = np.sign(audio[loud]) * (knee + room * np.tanh(over / room))
    return out


def as_mono(audio: Any) -> np.ndarray:
    samples = np.asarray(audio)
    if samples.size == 0:
        return np.zeros(0, dtype=np.float32)
    if samples.dtype == np.int16:
        samples = samples.astype(np.float32) / 32768.0
    if samples.ndim > 1:
        samples = samples.mean(axis=1)
    return np.ascontiguousarray(samples, dtype=np.float32)
