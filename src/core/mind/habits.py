"""What she has been saying too often, so she can hear it herself.

Her own lines are the strongest example in her context of how she talks: one
joke that landed is replayed to her for hours, and the next line leans on it
again. Nobody notices their own refrain, so it is counted and said out loud.

Pure: her recent lines in, a short note out.
"""

import re
from collections import Counter
from itertools import combinations
from typing import Iterable, List, Sequence, Set, Tuple

from src.core.expression import tags

# how many of her last lines count as lately
RECENT = 30
# fewer than this and nothing is a habit yet
ENOUGH = 8
# the same first word on this share of them
OPENER_SHARE = 0.25
# lines a phrase or a subject has to come back in
PHRASE_LINES = 3
THEME_LINES = 4
# how many of each are worth telling her
SHOWN = 3

_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")


def _words(line: str) -> List[str]:
    return _WORD.findall(tags.strip(line).lower())


def _openers(lines: Sequence[List[str]]) -> List[str]:
    counts = Counter(w[0] for w in lines if w)
    least = max(3, OPENER_SHARE * len(lines))
    return [word for word, n in counts.most_common(SHOWN) if n >= least]


def _phrases(lines: Sequence[List[str]]) -> List[str]:
    """Runs of four words or more that came back, the longest of each."""
    seen: Counter = Counter()
    for words in lines:
        runs = {tuple(words[i:i + size]) for size in (4, 5, 6)
                for i in range(len(words) - size + 1)}
        seen.update(runs)
    found: List[Tuple[str, ...]] = []
    for run, n in sorted(seen.items(), key=lambda kv: (-len(kv[0]), -kv[1])):
        if n >= PHRASE_LINES and not any(_overlap(run, kept) for kept in found):
            found.append(run)
    return [" ".join(run) for run in found[:SHOWN]]


def _overlap(run: Sequence[str], kept: Sequence[str]) -> bool:
    return any(tuple(run[i:i + 3]) == tuple(kept[j:j + 3])
               for i in range(len(run) - 2) for j in range(len(kept) - 2))


def _themes(lines: Sequence[List[str]], common: Set[str]) -> List[str]:
    """Pairs of words that keep turning up together: a subject, not a habit of speech."""
    sets = [{w for w in words if len(w) >= 4 and w not in common} for words in lines]
    alone = Counter(w for words in sets for w in words)
    pairs = Counter(pair for words in sets for pair in combinations(sorted(words), 2))
    found: List[Tuple[str, str]] = []
    for pair, n in pairs.most_common():
        if n < THEME_LINES:
            break
        # words that mostly travel together, not two that are simply frequent
        if n / max(alone[pair[0]], alone[pair[1]]) < 0.6:
            continue
        if not any(set(pair) & set(kept) for kept in found):
            found.append(pair)
    return [" / ".join(pair) for pair in found[:SHOWN]]


def repeated(hers: Sequence[str], theirs: Iterable[str] = ()) -> str:
    """The note about her own refrains, or nothing when she has none.

    `theirs` is what other people said lately: a word everybody is using is
    the conversation, not a habit of hers.
    """
    lines = [w for w in (_words(line) for line in list(hers)[-RECENT:]) if w]
    if len(lines) < ENOUGH:
        return ""
    others = [set(_words(line)) for line in theirs]
    spread = Counter(w for words in others for w in words)
    common = {w for w, n in spread.items() if n >= max(3, 0.05 * len(others))}

    notes = []
    openers, phrases, themes = _openers(lines), _phrases(lines), _themes(lines, common)
    if openers:
        notes.append("you keep opening with " + ", ".join(f'"{o}"' for o in openers))
    if phrases:
        notes.append("you keep saying " + ", ".join(f'"{p}"' for p in phrases))
    if themes:
        notes.append("you keep going back to " + ", ".join(themes))
    if not notes:
        return ""
    return ("[YOU ARE REPEATING YOURSELF] Lately " + "; ".join(notes)
            + ". They have heard it. Leave it out unless somebody brings it up.")
