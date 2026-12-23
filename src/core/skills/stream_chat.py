"""What every live stream chat has in common, whatever site it is on.

Twitch and YouTube differ in how a line arrives. What it means is the same: a
room rather than a conversation, too fast to answer line by line, read by
people who are watching her and can hear her. So every line is tallied, the
crowd becomes one "chat is doing N messages a minute" line, and money and
arrivals always reach her.
"""

import time
from collections import Counter, deque
from typing import Any, Deque, Dict, List, Optional, Tuple

from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills.platform import PlatformSkill
from src.utils.logger import get_logger

logger = get_logger("bea.skills.stream_chat")

# window over which "how busy is chat" is measured
PULSE_WINDOW = 60.0

# words too common to say anything about what chat is on about
STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "but", "is", "are", "was", "to", "of", "in", "on",
    "it", "this", "that", "you", "your", "for", "with", "not", "so", "just", "like",
    "che", "non", "per", "con", "una", "uno", "del", "della", "come", "sono", "hai",
    "ma", "poi", "solo", "anche", "quando", "cosa", "questo", "quella", "sei",
    "lol", "lmao", "xd", "omg",
})

MIN_TERM_LEN = 4
TOP_TERMS = 3


class StreamChatSkill(PlatformSkill):
    """A chat scrolling beside her stream: mostly texture, sometimes for her."""

    # they are watching the stream, so what she says out loud reaches them
    audience = True

    def initialize(self) -> None:
        super().initialize()
        # (timestamp, text) of everything seen recently, for the pulse line
        self._recent: Deque[Tuple[float, str]] = deque(maxlen=500)

    @property
    def supports_reactions(self) -> bool:
        """No stream chat lets a bot react to somebody's line."""
        return False

    # --- senses -------------------------------------------------------------

    def _seen(self, author: Author, text: str) -> None:
        """Counts a line, whether or not it ever reaches the mind: that is what
        makes a regular a regular."""
        self._recent.append((time.time(), text))
        self._tally(author)

    def _happened(self, kind: str, text: str, *, author: Author, channel: str,
                  meta: Optional[Dict[str, Any]] = None) -> None:
        """A sub, a gift, a raid. Not chatter: these always deserve an answer."""
        self._tally(author)
        self.bus.put(Perception(
            kind=PerceptionKind.CHAT,
            surface=self.name,
            content=f"[{kind}] {text}",
            # money and a room full of new people are the two things a streamer
            # never scrolls past
            salience=0.95,
            meta={
                "channel_id": channel,
                "conversation_key": self.conversation_key(channel),
                "tallied": True,
                "event": kind,
                # the gate reads this and skips the cooldown entirely
                "addressed": kind,
                **(meta or {}),
            },
            author=author,
        ))

    def _tally(self, author: Author) -> None:
        memory = getattr(self.context, "memory", None)
        if memory is None:
            return
        try:
            session = getattr(getattr(self.context, "history_manager", None), "session_id", None)
            memory.roster.record(
                identity=author.identity, display_name=author.display_name,
                platform=self.platform, session_id=session,
                donation=float(author.extra.get("amount", 0) or 0),
            )
        except Exception as e:
            logger.warning(f"{self.platform} tally failed: {e}")

    # --- chat as texture ----------------------------------------------------

    def pulse(self) -> str:
        """How chat *feels* right now, in one line. No model call, always current.

        This is the piece that makes a high-volume chat affordable: she is aware
        of it continuously without deliberating over any of it.
        """
        cutoff = time.time() - PULSE_WINDOW
        recent = [text for ts, text in self._recent if ts >= cutoff]
        if not recent:
            return ""
        terms = self._top_terms(recent)
        line = f"chat: {len(recent)} messages in the last minute"
        return f"{line}, mostly about {', '.join(terms)}" if terms else line

    @staticmethod
    def _top_terms(messages: List[str], limit: int = TOP_TERMS) -> List[str]:
        counter: Counter = Counter()
        for text in messages:
            words = [word.strip(".,!?;:\"'()[]") for word in text.lower().split()]
            # once per line: a word one person repeated is not what chat is about
            counter.update(word for word in dict.fromkeys(words)
                           if len(word) >= MIN_TERM_LEN and word not in STOPWORDS)
        return [word for word, count in counter.most_common(limit) if count > 1]

    def live_state(self) -> Optional[str]:
        if not self.active:
            return None
        pulse = self.pulse()
        return f"[{self.platform.upper()} CHAT]\n{pulse}" if pulse else None
