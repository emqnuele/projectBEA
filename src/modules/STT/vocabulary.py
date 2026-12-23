"""The names she should get right: hers, the people's, the games'.

Two uses. A transcriber that can listen for them is told (`know`). And what
any transcriber wrote is read once more against them, because `kaelthas`,
`Calthas` and `Kalthas` are one person to everybody but the computer.
"""

import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Tuple

# a longer list makes every word a candidate for something, and the services
# that take one charge for it
MOST = 100

# a name shorter than this is only ever fixed letter for letter: at three
# letters, everything sounds like everything
SHORTEST_BY_SOUND = 5
# one sound in six, so that Marco and Mirco stay two people
ALIKE = 0.83

_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")

# how a name is misheard: letters that make one sound, written as one letter
_SOUNDS = (("ph", "f"), ("ch", "k"), ("ck", "k"), ("qu", "k"), ("th", "t"), ("x", "ks"),
           ("ae", "e"), ("c", "k"), ("q", "k"), ("y", "i"), ("w", "v"), ("z", "s"), ("h", ""))


def of(config: Any) -> List[str]:
    """Every word worth knowing: the owner's list, her own name, who she cares about."""
    from src.core.persona import persona_of

    hearing = getattr(config, "hearing", None) or {}
    attention = getattr(config, "attention", None) or {}
    words = [*(hearing.get("vocabulary") or ()), persona_of(config).name,
             *(attention.get("hot_names") or ())]
    kept: Dict[str, str] = {}
    for word in words:
        word = " ".join(str(word or "").split())
        if word:
            kept.setdefault(word.lower(), word)
    return list(kept.values())[:MOST]


def sound(word: str) -> str:
    """How a word sounds, roughly, whatever it is written like."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", word.lower()) if c.isalnum())
    for written, heard in _SOUNDS:
        plain = plain.replace(written, heard)
    return re.sub(r"(.)\1+", r"\1", plain)


def alike(one: str, other: str) -> float:
    """The share of sounds two names of the same length have in the same place."""
    return sum(a == b for a, b in zip(one, other, strict=True)) / len(one)


def corrections(entries: Any) -> Dict[str, str]:
    """`["bae=Bea"]` as a table: what is heard, and what it should have been."""
    table: Dict[str, str] = {}
    for entry in entries if isinstance(entries, (list, tuple)) else ():
        heard, found, meant = str(entry).partition("=")
        if found and heard.strip():
            table[heard.strip().lower()] = meant.strip()
    return table


class Speller:
    """Puts the known names back in what was heard."""

    def __init__(self, words: Iterable[str] = (), fixes: Any = ()):
        words = list(words)
        self._exact = {word.lower(): word for word in words}
        self._sounds: List[Tuple[str, str]] = [
            (sound(word), word) for word in words
            if " " not in word and len(sound(word)) >= SHORTEST_BY_SOUND]
        self._fixes = corrections(fixes)
        self._fix = re.compile(
            r"(?<!\w)(?:" + "|".join(re.escape(h) for h in sorted(self._fixes, key=len, reverse=True))
            + r")(?!\w)", re.IGNORECASE) if self._fixes else None

    def read(self, text: str) -> str:
        if not text:
            return text
        if self._exact:
            text = _WORD.sub(lambda match: self._spell(match.group(0)), self._rejoin(text))
        if self._fix is not None:
            # the owner's own word is the last one
            text = self._fix.sub(lambda match: self._fixes[match.group(0).lower()], text)
        return text

    def _rejoin(self, text: str) -> str:
        """`Calth has` is a name cut in two, for want of knowing it is one."""
        words = list(_WORD.finditer(text))
        out, at, i = [], 0, 0
        while i < len(words) - 1:
            one, two = words[i], words[i + 1]
            name = (self._by_sound(sound(one.group(0) + two.group(0)))
                    if text[one.end():two.start()] == " " else None)
            if name is None or name.lower() in (one.group(0).lower(), two.group(0).lower()):
                i += 1
                continue
            out += [text[at:one.start()], name]
            at, i = two.end(), i + 2
        return "".join(out) + text[at:]

    def _spell(self, heard: str) -> str:
        known = self._exact.get(heard.lower())
        return known if known is not None else self._by_sound(sound(heard)) or heard

    def _by_sound(self, spoken: str) -> Optional[str]:
        if not spoken:
            return None
        for name, word in self._sounds:
            # one sound wrong, and in the middle. The ends are what tells one
            # name from another: Manuele, Emanuela, Emanuele
            if (len(spoken) == len(name) and spoken[0] == name[0] and spoken[-1] == name[-1]
                    and alike(spoken, name) >= ALIKE):
                return word
        return None
