"""The sound a local transcriber is given: 16 kHz, mono, and only when somebody speaks."""

import wave
from typing import Any, List, Optional

import numpy as np

SAMPLE_RATE = 16000

# a turn is seconds; a voice note can be minutes, and the encoders' memory
# grows with the square of what they read at once
LONGEST_S = 40.0
# where a long one may be cut: the quietest point of its last few seconds
SEARCH_S = 8.0


def plain_wav(path: str) -> Optional[np.ndarray]:
    """The samples of a wav already in the right format, or None.

    What the discord bot sends is exactly that (16 kHz, mono, 16-bit) and
    reading it is a copy, where opening it through ffmpeg costs ~5ms of every
    turn to produce the very same array. Anything else goes through ffmpeg.
    """
    try:
        with wave.open(path) as clip:
            if (clip.getframerate(), clip.getnchannels(), clip.getsampwidth(),
                    clip.getcomptype()) != (SAMPLE_RATE, 1, 2, "NONE"):
                return None
            frames = clip.readframes(clip.getnframes())
    except Exception:
        return None
    return np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0


def read(path: str) -> np.ndarray:
    """Any audio file, as samples."""
    audio = plain_wav(path)
    if audio is not None:
        return audio
    from faster_whisper.audio import decode_audio

    decoded = decode_audio(path, sampling_rate=SAMPLE_RATE)
    # it only ever answers with a pair when asked to split stereo
    return decoded[0] if isinstance(decoded, tuple) else decoded


def has_speech(audio: np.ndarray) -> bool:
    """Whether anybody is talking in there: a transcriber finds words in a fan."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    # `sì` is 150 ms, and the filter's own default would drop it
    options: Any = VadOptions(min_speech_duration_ms=60, threshold=0.4)
    return bool(get_speech_timestamps(audio, options))


def windows(audio: np.ndarray) -> List[np.ndarray]:
    """The audio in stretches a model can take, cut where it is quietest."""
    longest, search = int(LONGEST_S * SAMPLE_RATE), int(SEARCH_S * SAMPLE_RATE)
    frame = SAMPLE_RATE // 50
    out = []
    while audio.size > longest:
        tail = audio[longest - search:longest]
        energy = (tail[:tail.size // frame * frame].reshape(-1, frame) ** 2).mean(axis=1)
        # five frames, so a cut is in a pause and not in a consonant
        smooth = np.convolve(energy, np.ones(5) / 5, mode="same")
        cut = longest - search + int(smooth.argmin()) * frame + frame // 2
        out.append(audio[:cut])
        audio = audio[cut:]
    return [*out, audio]
