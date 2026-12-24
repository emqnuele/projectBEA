"""How long her messages are next to the ones she is answering.

People write a few words at a time. She writes three times as many, and a rule
in the manual does not change that: told to be short, she wrote as much as
before. Told how many words they write and how many she does, she came down.

Pure: the last lines of one conversation in, a short note out.
"""

import re
from statistics import median
from typing import Iterable, List, Sequence

from src.core.expression import tags
from src.utils.text_utils import CJK

# how many of the last messages on each side say what the pace is
LATELY = 6
# fewer than this on either side and there is no pace yet
ENOUGH = 4
# hers may be this many times longer than theirs before she is told
RATIO = 1.6

# japanese and chinese put no spaces between words: two characters are about one
_WORD = re.compile(rf"[{CJK}]{{1,2}}|[^\s{CJK}、。！？]+")

_QUOTE = r'replying to (?:[^"\n]*: ".*?"|[^"\n]*?)'
# what stands in front of somebody's words in the window, up to their name
_WHERE = re.compile(r"\(CHAT\) \[via .*? da (?P<who>.*?) \(channel=[^()]*\)\] "
                    r"(?:\([^()]*\) )?\[(?P=who)\] ?", re.S)
_ROUTE = re.compile(r"\(discord (?:dm|text), channel_id=[^,()]*(?:, message_id=[^,()]*)?"
                    rf"(?:, {_QUOTE})?\): |\({_QUOTE}\) ")
_ATTACHED = re.compile(r"\[(?:photo|image|\d+ images|gif|video|video message|audio"
                       r"|sticker[^\]\n]*|file[^\]\n]*)\]")
_VOICE_NOTE = "[voice note]"

# somebody asking for something that takes more than a line to tell
_TELL_ME = re.compile(
    r"\b(?:raccont\w*|spieg\w*|descriv\w*|dimmi (?:tutto|di più)|come funziona\w*|come si fa"
    r"|com(?:e )?['’ ]?[eè]['’]? andat[ao]|(?:cosa|che|cos['’]?) ?[eè]['’]? success\w*"
    r"|explain\w*|describe|tell (?:me|us) (?:about|how|why|what|more|everything|a story|the story)"
    r"|what happened|how (?:does|do|did) .{1,40} work|how (?:was|did) (?:it|your|the)|walk me through"
    r"|cu[eé]nta(?:me|nos)|expl[ií]ca\w*|raconte\w*|expliqu\w*|erz[aä]hl\w*|erkl[aä]r\w*|conta[- ]me|me conta)\b"
    r"|教えて|説明して|話して|讲讲|解释|설명해|얘기해"
    r"|^\W*(?:e poi|vai avanti|continua|and then|go on|keep going)\W*$",
    re.I | re.M)


def words(line: str) -> int:
    """How many words one message is."""
    return len(_WORD.findall(line))


def _messages(text: str) -> List[str]:
    """One line is one message, on the way in and on the way out."""
    return [line for line in text.splitlines() if words(line)]


def written(entry: str) -> str:
    """What somebody typed, out of the line the window keeps of it.

    Where it came from is most of a line like `(CHAT) [via ...] [marco] ei`, and
    counted as his it would make everybody look as wordy as she is. Anything
    that was not typed (a voice note, a result) is nothing here.
    """
    head = _WHERE.search(entry)
    if head is None:
        return ""
    body = entry[head.end():]
    route = _ROUTE.match(body)
    if route:
        body = body[route.end():]
    if body.startswith(_VOICE_NOTE):
        return ""
    return _ATTACHED.sub("", body).strip()


def wants_a_long_one(texts: Iterable[str]) -> bool:
    """Whether they asked for a story or an explanation: there a long answer is right."""
    return any(_TELL_ME.search(text) for text in texts)


def note(hers: Sequence[str], theirs: Sequence[str], now: Sequence[str],
         where: str = "") -> str:
    """The note about her length in one conversation, or nothing when it is fine.

    `hers` and `theirs` are what was said there before, oldest first, and `now`
    is what she is about to answer. `where` names the conversation when
    the turn has more than one.
    """
    if not now or wants_a_long_one(now):
        return ""
    mine = [words(m) for text in hers for m in _messages(tags.strip(text))][-LATELY:]
    others = [words(m) for text in [*theirs, *now] for m in _messages(text)][-LATELY:]
    if len(mine) < ENOUGH or len(others) < ENOUGH:
        return ""
    m, n = median(mine), median(others)
    if m <= RATIO * n:
        return ""
    place = f"[THE PACE IN {where}]" if where else "[THE PACE HERE]"
    return (f"{place}\nTheir last messages are about {_said(n)} long, yours {_count(m)}. "
            "You are the one who talks too much: come down to their length.")


def _count(n: float) -> int:
    return max(1, int(n + 0.5))


def _said(n: float) -> str:
    return "1 word" if _count(n) == 1 else f"{_count(n)} words"
