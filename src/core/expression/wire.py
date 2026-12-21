"""What her voice looks like on a socket, and what is remembered about each line.

Two listeners get her audio pushed to them instead of played here: the bot in a
voice call and a dashboard page. Both take self-contained binary frames and
answer with how far they actually got, so the frame and the record of a line
live beside the code that renders it rather than inside either one.

Binary frame: [uint32 header length][header json][pcm payload].
The header travels with its payload in one frame on purpose: a reconnect in the
middle of an utterance then loses that utterance, not the parser's mind.
"""

import asyncio
import json
import struct
import time
from dataclasses import dataclass, field
from typing import Any, Dict

# how far back to look when asking what she has just said. Longer than the
# longest turn a microphone sends, so a line still counts as recent while
# its own echo is still being gathered up and transcribed.
RECENT_SECONDS = 25.0


def frame(header: Dict[str, Any], payload: bytes = b"") -> bytes:
    """One self-contained binary frame. Pure: the socket is somebody else's job."""
    blob = json.dumps(header, separators=(",", ":")).encode("utf-8")
    return struct.pack(">I", len(blob)) + blob + payload


def unframe(data: bytes) -> "tuple[Dict[str, Any], bytes]":
    """The inverse, for the tests and for anyone reading a capture."""
    if len(data) < 4:
        raise ValueError("frame too short to hold a header length")
    (size,) = struct.unpack(">I", data[:4])
    if len(data) < 4 + size:
        raise ValueError("frame shorter than its declared header")
    return json.loads(data[4:4 + size].decode("utf-8")), data[4 + size:]


@dataclass
class Utterance:
    """One thing she said out loud, and how much of it was actually heard."""

    id: str
    text: str = ""
    sent_ms: int = 0
    played_ms: int = 0
    # how many times the bot had to resume this line on a fresh stream. Purely
    # for the record: a resume is when the player ran dry and the count could
    # have started over, so it is worth seeing in production
    resumed: int = 0
    # started on purpose over people who were talking
    over: bool = False
    state: str = "pending"  # pending | playing | done | stopped
    done: asyncio.Event = field(default_factory=asyncio.Event)
    # monotonic: this is only ever used to ask "how long ago", and a wall clock
    # that steps backwards would answer that with a negative number
    at: float = field(default_factory=time.monotonic)
    # when the bot last said how far it got: the clock a lost report is timed out by
    heard_at: float = 0.0

    @property
    def complete(self) -> bool:
        """Whether the room heard essentially all of it.

        The tolerance is one player frame: the bot reports what it has pushed,
        and demanding an exact match would report a clean finish as a cut-off.
        """
        return self.state == "done" or self.played_ms >= self.sent_ms - 60
