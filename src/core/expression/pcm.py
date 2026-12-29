"""Turning whatever the TTS produced into what a voice call wants to be fed.

Discord plays 48 kHz stereo signed-16 little-endian and nothing else, while every
engine hands back something different — Kokoro 24 kHz float mono, Edge whatever
the mp3 decoded to, Orpheus 24 kHz PCM. Somebody has to bridge that, and it is
cheaper to do it here, where numpy already lives, than in the bot: node would
need a resampler, and the bot's job is to move bytes, not to do DSP.

Pure functions on arrays: no engine, no socket, no config.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, List, Optional, Tuple

from src.utils.late import late
from src.utils.logger import get_logger

if TYPE_CHECKING:
    import numpy as np
else:
    np = late("numpy")

logger = get_logger("bea.expression.pcm")

# what discord's opus encoder expects, and the only thing it expects
CALL_SAMPLE_RATE = 48000
CALL_CHANNELS = 2
BYTES_PER_SAMPLE = 2
CALL_BYTES_PER_MS = CALL_SAMPLE_RATE * CALL_CHANNELS * BYTES_PER_SAMPLE // 1000


def to_mono(audio: np.ndarray) -> np.ndarray:
    """Averages a stereo (or wider) buffer down to one channel."""
    if audio.ndim == 1:
        return audio
    return audio.mean(axis=1)


def resample(audio: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    """Linear resampling of a mono buffer.

    Linear is enough here: TTS output is band-limited speech going *up* to 48 kHz,
    where the artefacts of interpolation sit above anything the voice contains.
    Downsampling would deserve a real filter — we never do it on this path.
    """
    if source_rate == target_rate or audio.size == 0:
        return audio
    duration = audio.size / float(source_rate)
    target_size = int(round(duration * target_rate))
    if target_size <= 0:
        return np.zeros(0, dtype=np.float32)
    source_t = np.arange(audio.size, dtype=np.float64) / float(source_rate)
    target_t = np.arange(target_size, dtype=np.float64) / float(target_rate)
    return np.interp(target_t, source_t, audio).astype(np.float32)


def to_int16(audio: np.ndarray) -> np.ndarray:
    """Floats in [-1, 1] to signed 16-bit, clipped rather than wrapped.

    Wrapping is what turns a slightly hot sample into a click, and a click in the
    middle of a sentence sounds like a broken bot, not like a loud one.
    """
    if audio.dtype == np.int16:
        return audio
    return (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16)


def to_call_pcm(audio: np.ndarray, sample_rate: int) -> bytes:
    """Whatever the engine produced -> 48 kHz stereo s16le bytes, ready for the call."""
    if audio is None or getattr(audio, "size", 0) == 0:
        return b""
    mono = to_mono(np.asarray(audio))
    if mono.dtype == np.int16:
        mono = mono.astype(np.float32) / 32768.0
    mono = resample(mono.astype(np.float32), sample_rate, CALL_SAMPLE_RATE)
    stereo = np.repeat(to_int16(mono)[:, None], CALL_CHANNELS, axis=1)
    return stereo.astype("<i2").tobytes()


# what counts as the voice having started: this loud on its own, and this loud
# beside the loudest moment heard so far
VOICE_FLOOR = 0.008
VOICE_SHARE = 0.05
# how much of what comes before it stays, so a soft first consonant is not cut
RUN_UP_S = 0.02
# a voice quieter than all that is still a voice: past this nothing more is taken off
LONGEST_OPENING_S = 1.0


class Opening:
    """Takes the silence off the front of a line.

    Every engine starts a sentence with a tenth to a third of a second of
    nothing. Inside a line it is the breath between two sentences; in front of
    the first it is only more waiting for whoever is listening. Fed the parts
    in order, it holds them back until the voice starts.
    """

    def __init__(self) -> None:
        self._held: List[np.ndarray] = []
        self.found = False

    def take(self, audio: np.ndarray, sample_rate: int) -> np.ndarray:
        """What of this part is worth hearing; empty while it is all silence."""
        if self.found or audio is None or getattr(audio, "size", 0) == 0:
            return audio
        self._held.append(audio)
        whole = self.rest()
        start = self._voice_at(whole, sample_rate)
        if start is None and len(whole) < LONGEST_OPENING_S * sample_rate:
            self._held = [whole]
            return whole[:0]
        self.found = True
        return whole[max(0, (start or 0) - int(RUN_UP_S * sample_rate)):]

    def all_of(self, audio: np.ndarray, sample_rate: int) -> np.ndarray:
        """`take` for a piece that comes whole."""
        taken = self.take(audio, sample_rate)
        return taken if self.found else self.rest() if self._held else audio

    def rest(self) -> np.ndarray:
        """What is still held back, as it came. All of it, when no voice ever started."""
        held, self._held = self._held, []
        if not held:
            return np.zeros(0, dtype=np.float32)
        return held[0] if len(held) == 1 else np.concatenate(held)

    @staticmethod
    def _voice_at(audio: np.ndarray, sample_rate: int) -> Optional[int]:
        """The first sample of the first ten milliseconds with a voice in them."""
        mono = _float_mono(audio)
        size = max(1, sample_rate // 100)
        frames = mono[:mono.size // size * size].reshape(-1, size)
        if not frames.size:
            return None
        loud = np.sqrt(np.mean(frames ** 2, axis=1))
        voiced = np.flatnonzero(loud > max(VOICE_FLOOR, VOICE_SHARE * float(loud.max())))
        return int(voiced[0]) * size if voiced.size else None


class CallResampler:
    """`to_call_pcm` for one piece that arrives in parts.

    Each part converted on its own ends on a held sample instead of the one
    interpolated towards the start of the next part. This carries the seam over
    — the last source sample, and the one target sample it cannot settle yet —
    so the parts add up to exactly what the whole piece converts to.
    """

    def __init__(self) -> None:
        self._rate = 0
        self._seen = 0      # source samples taken so far
        self._made = 0      # target samples settled so far
        self._last: Optional[np.ndarray] = None   # the source sample before this part
        self._held: Optional[np.ndarray] = None   # a target sample not yet sent

    def push(self, audio: np.ndarray, sample_rate: int, last: bool = False) -> bytes:
        """The call-format bytes this part settles; with `last`, the rest too."""
        mono = _float_mono(audio)
        if self._rate and sample_rate != self._rate:
            # never happens within a piece, but a new rate is a new stream
            logger.warning(f"sample rate changed mid-piece ({self._rate} -> {sample_rate}); "
                           "restarting the resampler")
            return self.flush() + self._restart().push(audio, sample_rate, last)
        self._rate = int(sample_rate)
        out = self._take(mono)
        return out + self.flush() if last else out

    def flush(self) -> bytes:
        """Everything still held back: the piece is over."""
        if not self._rate:
            return b""
        total = self._seen if self._rate == CALL_SAMPLE_RATE else \
            int(round(self._seen / float(self._rate) * CALL_SAMPLE_RATE))
        held, self._held = self._held, None
        settled = self._made - (0 if held is None else held.size)
        tail = [] if held is None or settled >= total else [held]
        # past the last source sample the interpolation holds it, as np.interp does
        missing = total - settled - len(tail)
        if missing > 0 and self._last is not None:
            tail.append(np.repeat(self._last, missing))
        self._made = settled + sum(part.size for part in tail)
        return _call_bytes(np.concatenate(tail)) if tail else b""

    def _restart(self) -> "CallResampler":
        self.__init__()
        return self

    def _take(self, mono: np.ndarray) -> bytes:
        if mono.size == 0:
            return b""
        if self._rate == CALL_SAMPLE_RATE:
            self._seen += mono.size
            self._made += mono.size
            self._last = mono[-1:]
            return _call_bytes(mono)

        start = self._seen
        if self._last is not None:
            source = np.concatenate([self._last, mono])
            first = start - 1
        else:
            source = mono
            first = start
        self._seen += mono.size
        self._last = source[-1:]

        # the same float arithmetic `resample` does over the whole piece, so
        # every target sample lands on exactly the value it would have there
        source_t = np.arange(first, first + source.size, dtype=np.float64) / float(self._rate)
        upto = int(np.floor(source_t[-1] * CALL_SAMPLE_RATE)) + 2
        target_t = np.arange(self._made, max(self._made, upto), dtype=np.float64) \
            / float(CALL_SAMPLE_RATE)
        target_t = target_t[target_t <= source_t[-1]]
        made = np.interp(target_t, source_t, source).astype(np.float32)

        pending = [] if self._held is None else [self._held]
        self._made += made.size
        ready = np.concatenate(pending + [made]) if pending else made
        if ready.size == 0:
            return b""
        # the newest one waits: whether it belongs to the piece at all is only
        # known once the piece's length is
        self._held = ready[-1:]
        return _call_bytes(ready[:-1])


def _float_mono(audio: np.ndarray) -> np.ndarray:
    if audio is None or getattr(audio, "size", 0) == 0:
        return np.zeros(0, dtype=np.float32)
    mono = to_mono(np.asarray(audio))
    if mono.dtype == np.int16:
        mono = mono.astype(np.float32) / 32768.0
    return mono.astype(np.float32)


def _call_bytes(mono: np.ndarray) -> bytes:
    if mono.size == 0:
        return b""
    stereo = np.repeat(to_int16(mono)[:, None], CALL_CHANNELS, axis=1)
    return stereo.astype("<i2").tobytes()


def duration_ms(pcm: bytes) -> int:
    """How long a call-format buffer lasts."""
    return len(pcm) // CALL_BYTES_PER_MS if CALL_BYTES_PER_MS else 0


def split_at_ms(pcm: bytes, played_ms: int) -> Tuple[bytes, bytes]:
    """Splits a call-format buffer into (heard, unheard) at a playback position.

    This is how she finds out where she was cut off: the bot reports how many
    milliseconds actually reached the room, and the tail is the part nobody got.
    """
    cut = max(0, min(len(pcm), played_ms * CALL_BYTES_PER_MS))
    # never split mid-frame: half a sample is a click
    cut -= cut % (CALL_CHANNELS * BYTES_PER_SAMPLE)
    return pcm[:cut], pcm[cut:]


# how often the mouth is told what to do. 30 is well under a stream's frame rate
# and already smoother than a mouth can move.
ENVELOPE_FPS = 30

# the quietest line that still opens her mouth all the way. The envelope is
# normalised so that any engine's output moves a mouth at all, but normalising a
# whisper against its own peak draws it exactly like a shout.
MOUTH_FLOOR_RMS = 0.05

# Where a mouth sits on the vowel axis, as one number in [0, 1] — dark to
# bright. One number rather than a class per frame because that is what a
# spectrum actually gives you, and because a blend between two neighbours moves
# like a mouth where a hard choice between five flickers.
#
# The band is speech: under the first bound is a hum with no vowel in it, over
# the second is an "s", and neither is a shape worth drawing.
DARKEST_HZ = 350.0
BRIGHTEST_HZ = 2600.0

# a frame this quiet has no vowel to measure, only the noise floor's own colour
_SHAPE_FLOOR_RMS = 0.01

# what a frame falls back to when there is nothing to measure: the middle of the
# axis, which is an open `aa` — the shape a mouth already had before any of this
NEUTRAL_SHAPE = 0.5


def envelope(audio: np.ndarray, sample_rate: int, fps: int = ENVELOPE_FPS) -> list:
    """What the mouth does, per frame: `[how open, what shape]`.

    Not a phoneme model. How open comes from the RMS of the audio she is about
    to say; what shape comes from where that frame's energy sits in the
    spectrum, which is what separates an "oo" from an "ee" without knowing a
    single word. Both are computed here rather than in the browser because the
    audio is played on this machine and the page never hears it — and here they
    are testable without one.
    """
    if audio is None or getattr(audio, "size", 0) == 0:
        return []
    mono = to_mono(np.asarray(audio))
    if mono.dtype == np.int16:
        mono = mono.astype(np.float32) / 32768.0

    hop = max(1, int(sample_rate) // max(1, int(fps)))
    frames = mono.size // hop
    if frames == 0:
        return []

    blocks = mono[: frames * hop].reshape(frames, hop).astype(np.float64)
    rms = np.sqrt(np.mean(np.square(blocks), axis=1))
    shapes = _shapes(blocks, rms, sample_rate)

    peak = rms.max()
    open_by_frame = (rms / max(peak, MOUTH_FLOOR_RMS)) if peak > 0 else np.zeros(frames)

    # rounded because this crosses the wire: three decimals is finer than a
    # mouth can be seen to move, and halves the payload
    return [[round(float(how_open), 3), round(float(shape), 3)]
            for how_open, shape in zip(open_by_frame, shapes, strict=True)]


def _shapes(blocks: np.ndarray, rms: np.ndarray, sample_rate: int) -> np.ndarray:
    """Each frame's place on the vowel axis, from the centre of its spectrum.

    The spectral centroid is the frequency the frame's energy balances around.
    It rises for the bright vowels and falls for the dark ones, which is the
    whole of what a mouth has to show — and it is one FFT per frame of a fifth
    of a second, so it costs nothing worth measuring.
    """
    spectrum = np.abs(np.fft.rfft(blocks * np.hanning(blocks.shape[1]), axis=1))
    hertz = np.fft.rfftfreq(blocks.shape[1], d=1.0 / max(1, int(sample_rate)))

    energy = spectrum.sum(axis=1)
    # a frame with no energy would divide by zero; it also has no vowel
    quiet = (energy <= 0) | (rms < _SHAPE_FLOOR_RMS)
    centroid = (spectrum @ hertz) / np.where(energy > 0, energy, 1.0)

    # logarithmic, because pitch is: the distance from 350 to 700 Hz is heard as
    # the same step as the one from 700 to 1400
    span = np.log(BRIGHTEST_HZ / DARKEST_HZ)
    placed = np.log(np.clip(centroid, DARKEST_HZ, BRIGHTEST_HZ) / DARKEST_HZ) / span
    return np.where(quiet, NEUTRAL_SHAPE, placed)
