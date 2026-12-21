"""Words nobody said.

Whisper was trained on subtitles, and given breath, a keyboard or room noise it
writes what subtitles end with: a thank you, a credit, a plea to subscribe. In
a crowded call that is one line in ten, each of them handed to her as something
a person said. The credits are never speech. A bare "thanks" can be, so it only
counts as noise when there is nothing it could be answering.
"""

import re

from src.utils.text_match import plain

# nobody says these to anybody, in any call
_CREDITS = re.compile(
    r"(amara\.org|sottotitol[ie] (creati|a cura|e revisione)|subtitles? by|"
    r"thanks? (you )?for watching|grazie per (la visione|aver guardato)|"
    r"iscriviti al canale|subscribe to (my|the) channel|"
    r"sous-titr(es|age) |untertitel (von|der|im auftrag)|"
    r"ご視聴ありがとうございました|字幕by|구독과 좋아요)", re.IGNORECASE)

# what silence is most often written down as, and also real words
_SOFT = frozenset(plain(t) for t in (
    "grazie", "grazie a tutti", "grazie mille", "thank you", "thanks", "you",
    "gracias", "merci", "danke", "obrigado", "ありがとうございました",
))

_CLAUSE = re.compile(r"[.!?…,。！？]+|\s{2,}")


def is_phantom(text: str, *, answering_her: bool) -> bool:
    """Whether a transcript is noise the transcriber dressed up as speech.

    `answering_her` is whether a bare thank you would make sense right now.
    """
    if _CREDITS.search(text or ""):
        return True
    if answering_her:
        return False
    clauses = [plain(c) for c in _CLAUSE.split(text or "")]
    clauses = [c for c in clauses if c]
    return bool(clauses) and all(c in _SOFT for c in clauses)
