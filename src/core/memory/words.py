"""Words, the way memory looks for them: the half of recall that is not meaning.

A vector says two sentences are about the same thing. It is much worse at the one
word that settles which memory is meant: a name, a town, a game. So recall asks both
(`rag.py`), and this module is what "the same word" means here: no case, no accents,
and an ending may differ, because "torta" and "torte" are one cake.

Japanese, Chinese and Korean do not put spaces where a word ends, so a run of them is
read as its overlapping pairs of characters.
"""

import re
import unicodedata
from functools import lru_cache
from typing import FrozenSet, List

from src.core.language import common_words

# bumped when `indexed` starts writing something else, so every store is filled again
WORDS_SCHEMA = "1"

# most words of one line that are looked for
WORDS_ASKED = 16

_CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f\uac00-\ud7a3"
_TOKEN = re.compile(f"[{_CJK}]+|[^\\W_{_CJK}]+")
_IS_CJK = re.compile(f"[{_CJK}]")
_LAUGH = re.compile(r"(?:[hae]{3,}|[jae]{3,}|x+d+|k{3,}|w{3,}|(?:lo)+l+|rs(?:rs)+|(?:ㅋ|ㅎ)+)")

# said to somebody rather than about anything
_NOTHINGS = """
hi hey hei hello yo sup bye goodbye morning night evening thanks thank thx welcome please sorry okay
wow lol lmao yeah yep nope hmm ugh wait nice cool
ciao ehi salve arrivederci buongiorno buonasera buonanotte notte grazie prego scusa vabbe boh mah
uffa aspetta attimo senti ascolta capito mille
hola buenas buenos adios gracias perdona vale vaya espera
salut coucou bonjour bonsoir merci pardon attends ouais
hallo servus moin tschuss morgen abend danke bitte warte
ola tchau obrigado obrigada valeu espera nossa
こんにちは こんばんは おはよう おはようございます おやすみ ありがとう ありがとうございます ごめん なるほど
你好 您好 早上好 晚上好 晚安 谢谢 再见 哈哈 哈哈哈
안녕 안녕하세요 감사합니다 고마워 잘자
"""


def fold(text: str) -> str:
    """Lowercase and without accents, so "PERCHÉ" and "perche" are the same word."""
    text = str(text or "")
    if text.isascii():
        return text.lower()
    # ideographs and kana stay whole: only the marks on latin letters are dropped
    parted = unicodedata.normalize("NFD", text.lower())
    kept = "".join(c for c in parted if not "\u0300" <= c <= "\u036f")
    return unicodedata.normalize("NFC", kept)


@lru_cache(maxsize=1)
def _empty() -> FrozenSet[str]:
    return frozenset(fold(word) for word in (*common_words(), *_NOTHINGS.split()))


def _pairs(run: str) -> List[str]:
    return [run[i:i + 2] for i in range(len(run) - 1)] or [run]


def indexed(*texts: str) -> str:
    """What is written in the word index for one memory."""
    out: List[str] = []
    for text in texts:
        for token in _TOKEN.findall(fold(text)):
            out += _pairs(token) if _IS_CJK.match(token) else [token]
    return " ".join(out)


def stem(word: str) -> str:
    """A word without the part that changes: enough of it to find its other forms."""
    if len(word) <= 4:
        return word
    return word[:max(4, len(word) - (2 if len(word) >= 7 else 1))]


def telling(text: str) -> List[str]:
    """The words of a line that say what it is about, each once. Empty for "ciao, ahahah"."""
    empty = _empty()
    out: List[str] = []
    for token in _TOKEN.findall(fold(text)):
        if token in empty:
            continue
        if _IS_CJK.match(token):
            out += _pairs(token)
        elif (len(token) > 2 or token.isdigit()) and not _LAUGH.fullmatch(token):
            out.append(token)
    return list(dict.fromkeys(out))


def asked(text: str) -> List[str]:
    """What to look for in the word index for a line, one full text query per word."""
    out = []
    for word in telling(text)[:WORDS_ASKED]:
        # tokens hold letters and digits only, so there is nothing in them to escape
        out.append(f'"{word}"' if _IS_CJK.match(word) or word.isdigit() else f'"{stem(word)}"*')
    return list(dict.fromkeys(out))
