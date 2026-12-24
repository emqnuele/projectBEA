from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional, Sequence, Tuple, Union


class TTSInterface(ABC):
    # how many pieces of one line this engine may be making at once. One for an
    # engine on this machine, where a second synthesis takes the cores the first
    # needs; a remote one spends most of a request waiting, and can overlap
    pieces_in_flight: int = 1

    # the paces it can speak at, as multiples of its own; None when it has no
    # knob for one. Her pitch is made out of this: see tts/effects.py
    rates: Optional[Tuple[float, float]] = None

    # whether it moves the pitch by itself when the prosody asks for it
    has_pitch: bool = False

    @abstractmethod
    async def generate_audio(self, text: str, prosody=None) -> Tuple[Any, int]:
        """
        Generates audio from text.
        Returns (audio_data, sample_rate).
        audio_data: numpy array or valid sounddevice input.
        `prosody` is a deviation from the configured voice; None is no change,
        and an engine with no knobs for it may ignore it.
        """
        pass

    async def generate_stream(self, text: str, prosody=None) -> AsyncIterator[Tuple[Any, int]]:
        """Yields (audio_data, sample_rate) as it becomes available.

        Deliberately not abstract. The default is one chunk — the whole thing,
        exactly as `generate_audio` produced it — so every existing engine keeps
        working untouched, and an engine whose source is already chunked (a
        streaming HTTP response) overrides this and starts sounding sooner.
        """
        yield await self.generate_audio(text, prosody)

    @abstractmethod
    def reload_config(self, config) -> None:
        """
        Reloads configuration (e.g. voice, API keys) without restarting.
        """
        pass

class OBSUnavailable(Exception):
    """OBS is not there, did not answer in time, or said no. The message says which."""


class OBSInterface(ABC):
    # which OBS source her body is drawn into. The brain sets it from config
    # before connecting, so renaming the source in the UI takes effect without
    # a restart — which is why it is an attribute and not a constructor argument.
    source_name: str = ""

    @abstractmethod
    def connect(self):
        pass

    @abstractmethod
    def disconnect(self):
        pass

    @abstractmethod
    def reload_config(self, config) -> None:
        """
        Reloads configuration (e.g. host, port) without restarting.
        """
        pass

    @abstractmethod
    def set_image(self, image_path: Union[str, Path]) -> None:
        """
        Updates the image source in OBS.
        """
        pass

    @abstractmethod
    def set_media(self, media_path: Union[str, Path]) -> None:
        """
        Updates the media source in OBS.
        """
        pass

    @abstractmethod
    async def type_text(self, text: str, source_name: str, **kwargs) -> int:
        """
        Types text into the OBS text source with animation.
        Returns the final font size used.
        """
        pass

    async def ask(self, question: Callable[[Any], Any], timeout: Optional[float] = None) -> Any:
        """
        Asks OBS something and returns what it answered. Raises OBSUnavailable
        when there is no answer to be had.
        """
        raise OBSUnavailable("this OBS cannot be asked anything")

    @abstractmethod
    def set_text(self, text: str, source_name: str, font_size: Optional[int] = None) -> None:
        """
        Sets text immediately without animation.
        """
        pass

# what a mouth is told, per frame: how open it is and what shape it is in
MouthFrames = Sequence[Sequence[float]]


class AvatarInterface(ABC):
    """How Bea looks. Knows nothing about files, OBS or three.js.

    The engine hands down what she *is* — a mood and a state — and each backend
    decides what that means: a PNG swap, a blend of VRM expressions, a VTube
    Studio hotkey. Every method is synchronous, so a backend that needs the
    network queues the work instead of holding up the turn she is speaking in.
    """

    @abstractmethod
    def show(self, mood: str, state: str) -> None:
        """Her mood, and what she is doing: idle, talking, listening, sleeping."""
        pass

    @abstractmethod
    def perform(self, clip: str) -> None:
        """Play a named behaviour. A backend without behaviours ignores it."""
        pass

    @abstractmethod
    def mouth(self, envelope: MouthFrames, fps: int) -> None:
        """What her mouth does over the line about to be heard.

        One `[how open, what shape]` pair per frame, both in [0, 1]: how open
        comes from loudness, what shape from where the sound sits between a
        dark vowel and a bright one. A backend with one mouth parameter uses
        the first and ignores the second.

        Deliberately the whole utterance at once rather than a value per frame:
        a page can replay it against its own clock, and a backend that needs a
        stream (VTube Studio wants one message per frame) can pace it itself.
        A backend with no mouth ignores it entirely.
        """
        pass

    # whether this backend can place the pieces of a call line on the room's own clock
    supports_timeline: bool = False

    def mouth_at(self, envelope: MouthFrames, fps: int, utterance_id: str, offset_ms: int) -> None:
        """One piece of a call line, `offset_ms` into it, published as soon as the piece is sent.

        Only asked of a backend with `supports_timeline`; the others get the
        whole line through `mouth()` when it closes.
        """
        return None

    def mouth_sync(self, utterance_id: str, played_ms: int) -> None:
        """The call reports `played_ms` of this utterance heard: the mouth runs from there."""
        return None

    @abstractmethod
    def reload_config(self, config) -> None:
        pass

    @abstractmethod
    def close(self) -> None:
        """Release whatever the backend holds.

        Abstract rather than a no-op default: a backend that opens a socket and
        forgets to close it leaks a task for the life of the process, and every
        backend saying out loud whether it holds anything is cheaper than
        finding that out on a stream.
        """
        pass


class CaptionInterface(ABC):
    """The words on screen while she talks, if the setup shows them at all."""

    @abstractmethod
    async def say(self, text: str) -> None:
        """Put a line on screen, with whatever animation the backend has.

        Awaitable because the OBS backend animates over time and barge-in
        cancels the task mid-sentence.
        """
        pass

    @abstractmethod
    def clear(self) -> None:
        """Take the words away. Safe to call when there are none."""
        pass

    @abstractmethod
    def reload_config(self, config) -> None:
        pass


class STTInterface(ABC):
    @abstractmethod
    def transcribe(self, audio_path: str, language: Optional[str] = None) -> str:
        """
        Transcribes audio file to text.
        audio_path: Absolute path to the audio file.
        language: a pin for this one call; None falls back to `config.stt_language`.
        Returns the transcribed text.
        """
        pass

    @abstractmethod
    def reload_config(self, config) -> None:
        """
        Reloads configuration (e.g. API key, model) without restarting.
        """
        pass
