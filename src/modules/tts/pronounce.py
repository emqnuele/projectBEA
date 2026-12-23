"""How she says the words an engine gets wrong: a name, an acronym, a nickname.

Only what is handed to the engine changes. The caption, the memory and the
transcript keep the word as it is written.
"""

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple


def parse(entries: Any) -> Dict[str, str]:
    """`["GG=gi gi", ...]` as a table. An entry without both halves is skipped."""
    table: Dict[str, str] = {}
    if not isinstance(entries, (list, tuple)):
        return table
    for entry in entries:
        written, found, said = str(entry).partition("=")
        if found and written.strip() and said.strip():
            table[written.strip()] = said.strip()
    return table


class Pronunciations:
    """The table, compiled once: it runs on every piece she says."""

    def __init__(self, entries: Iterable[Any] = ()):
        self._said = {word.lower(): said for word, said in parse(list(entries or ())).items()}
        self._pattern = self._compile(list(self._said))

    @staticmethod
    def _compile(words: List[str]) -> Optional["re.Pattern[str]"]:
        if not words:
            return None
        # longest first, so `emqnuele gaming` is not eaten by `emqnuele`
        ordered = sorted(words, key=len, reverse=True)
        # a boundary only where the word ends in a letter: `c++` has none after it
        return re.compile("|".join(_whole(word) for word in ordered), re.IGNORECASE)

    def apply(self, text: str) -> str:
        if self._pattern is None or not text:
            return text
        return self._pattern.sub(lambda match: self._said[match.group(0).lower()], text)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Pronunciations) and other._said == self._said

    def __hash__(self) -> int:
        return hash(tuple(sorted(self._said.items())))


def _whole(word: str) -> str:
    before = r"(?<!\w)" if word[:1].isalnum() else ""
    after = r"(?!\w)" if word[-1:].isalnum() else ""
    return f"{before}{re.escape(word)}{after}"


__all__: Tuple[str, ...] = ("Pronunciations", "parse")
