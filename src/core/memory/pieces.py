"""The embedding model's tokenizer, read off the disk instead of held in memory.

The model knows a quarter of a million pieces of words, and the library that reads
them builds every one as an object: 280 MB and most of a second at every start, to cut
a sentence into twenty numbers. Here the same vocabulary is laid out once as a few flat
arrays, and later starts map that file: only the pages a sentence touches are read.

It answers exactly like the `tokenizers` library does for the one model it knows how to
read, sentencepiece's unigram with its NFKC table, and refuses any other with `Unreadable`,
which sends the caller back to the library. `tests/test_pieces.py` holds the two together.
"""

from __future__ import annotations

import base64
import json
import re
from functools import lru_cache
from typing import TYPE_CHECKING, Dict, List, Optional, Sequence, Tuple

from src.utils import ready_model
from src.utils.late import late

if TYPE_CHECKING:
    import numpy as np
else:
    np = late("numpy")

# raised when the layout below changes, so a file written by an older one is made again
LAYOUT = "1"

# how much worse than the worst piece a character nobody knows is
UNKNOWN_PENALTY = 10.0

# words remembered with their pieces: a sentence is mostly words already seen
WORDS_KEPT = 4096

MARK = "▁"
START, END, UNKNOWN, PAD = "<s>", "</s>", "<unk>", "<pad>"

# unicode's white space, which is not quite what `str.split` splits on
_SPACE = "\\t-\\r \\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000"
_WORDS = re.compile(f"[^{_SPACE}]+")
_ENDS_IN_SPACE = re.compile(f"[{_SPACE}]+$")

# anything outside of these may join the character before it into one that is seen
_ALONE = re.compile(
    "[^\\x00-\\u02ff\\u0370-\\u0482\\u048a-\\u058f\\u2010-\\u2027\\u3000-\\u3029\\u3040-\\u3096"
    "\\u30a0-\\u30ff\\u4e00-\\u9fff\\uac00-\\ud7a3\\uff00-\\uff9d]|\\r\\n")

# a joined character longer than this is read one part at a time
JOINED_BYTES = 6

# spreads (node, character) over the table: the golden ratio in 64 bits
_SPREAD = 0x9E3779B97F4A7C15
_ALL = 0xFFFFFFFFFFFFFFFF
_CHARACTER_BITS = 21
_EMPTY = _ALL


class Unreadable(ValueError):
    """A tokenizer this module does not know how to read."""


# --- laying it out --------------------------------------------------------------


def lay_out(path: str) -> Dict[str, np.ndarray]:
    """A `tokenizer.json` as flat arrays. Raises `Unreadable` for any other kind."""
    with open(path, encoding="utf-8") as file:
        data = json.load(file)
    _check(data)
    model = data["model"]
    vocabulary = model["vocab"]
    ids = {piece: index for index, (piece, _) in enumerate(vocabulary)}
    scores = np.array([score for _, score in vocabulary], dtype=np.float64)

    table = base64.b64decode(data["normalizer"]["precompiled_charsmap"])
    size = int.from_bytes(table[:4], "little")
    units = np.frombuffer(table[4:4 + size], dtype="<u4")
    replacements = np.frombuffer(table[4 + size:], dtype=np.uint8)

    keys, values, shift = _tree(ids)
    added = {token["content"]: token for token in data["added_tokens"]}
    facts = {
        "layout": LAYOUT, "shift": shift, "unknown": int(model["unk_id"]),
        "unknown_score": float(scores.min()) - UNKNOWN_PENALTY,
        "start": added[START]["id"], "end": added[END]["id"], "pad": added[PAD]["id"],
        "special": {name: [token["id"], bool(token["lstrip"])] for name, token in added.items()},
        "most": int(data["truncation"]["max_length"]),
    }
    return {"keys": keys, "values": values, "scores": scores, "units": units,
            "replacements": replacements,
            "facts": np.frombuffer(json.dumps(facts).encode(), dtype=np.uint8)}


def _check(data: dict) -> None:
    def needs(true: object, what: str) -> None:
        if not true:
            raise Unreadable(what)

    model, before = data.get("model") or {}, data.get("pre_tokenizer") or {}
    needs(model.get("type") == "Unigram" and model.get("unk_id") is not None
          and not model.get("byte_fallback"), "not a unigram model")
    needs((data.get("normalizer") or {}).get("type") == "Precompiled", "another normalizer")
    steps = before.get("pretokenizers") or []
    needs(before.get("type") == "Sequence" and [step["type"] for step in steps]
          == ["WhitespaceSplit", "Metaspace"], "words are cut another way")
    mark = steps[1]
    needs(mark["replacement"] == MARK and mark.get("prepend_scheme", "always") == "always"
          and mark.get("split", True), "words are marked another way")
    after = data.get("post_processor") or {}
    needs(after.get("type") == "TemplateProcessing" and [
        next(iter(part.values()))["id"] for part in after["single"]] == [START, "A", END],
        "sentences are wrapped another way")
    added = data.get("added_tokens") or []
    needs({START, END, PAD} <= {token["content"] for token in added}, "no start, end or padding")
    needs(all(token["special"] and not token["normalized"] and not token["rstrip"]
              and not token["single_word"] for token in added), "added words of another kind")
    needs((data.get("truncation") or {}).get("direction") == "Right", "cut from the other side")


def _tree(ids: Dict[str, int]) -> Tuple[np.ndarray, np.ndarray, int]:
    """Every beginning of every piece, as one hash table: (node, character) -> next node.

    A node that ends a piece carries the piece's id beside it. Built a letter at a time
    over all the pieces at once: a loop over a quarter of a million of them takes seconds.
    """
    pieces = list(ids)
    lengths = np.fromiter(map(len, pieces), dtype=np.int64, count=len(pieces))
    letters = np.frombuffer("".join(pieces).encode("utf-32-le", "surrogatepass"), dtype="<u4")
    starts = np.concatenate(([0], np.cumsum(lengths)[:-1]))
    numbers = np.fromiter(ids.values(), dtype=np.int64, count=len(pieces))

    node = np.zeros(len(pieces), dtype=np.uint64)
    alive = np.flatnonzero(lengths > 0)
    all_keys, all_nodes, ends = [], [], []
    made = 1
    for depth in range(int(lengths.max())):
        alive = alive[lengths[alive] > depth]
        edge = (node[alive] << np.uint64(_CHARACTER_BITS)) | letters[starts[alive] + depth]
        edges, where = np.unique(edge, return_inverse=True)
        node[alive] = where.astype(np.uint64) + np.uint64(made)
        all_keys.append(edges)
        all_nodes.append(np.arange(made, made + len(edges), dtype=np.uint32))
        made += len(edges)
        done = alive[lengths[alive] == depth + 1]
        ends.append((node[done].astype(np.int64), numbers[done]))

    piece = np.full(made, -1, dtype=np.int32)
    for nodes, found in ends:
        piece[nodes] = found
    edges, nodes = np.concatenate(all_keys), np.concatenate(all_nodes)

    bits = int(len(edges) * 1.5).bit_length()
    shift, mask = 64 - bits, (1 << bits) - 1
    keys = np.full(1 << bits, _EMPTY, dtype=np.uint64)
    values = np.zeros((1 << bits, 2), dtype=np.int32)
    with np.errstate(over="ignore"):
        slot = ((edges * np.uint64(_SPREAD)) >> np.uint64(shift)).astype(np.int64)
    left = np.arange(len(edges))
    while left.size:
        free = left[keys[slot[left]] == _EMPTY]
        # of those that want the same slot the last one written has it, the rest move on
        keys[slot[free]] = edges[free]
        placed = keys[slot[left]] == edges[left]
        won = left[placed]
        values[slot[won], 0] = nodes[won]
        values[slot[won], 1] = piece[nodes[won]]
        left = left[~placed]
        slot[left] = (slot[left] + 1) & mask
    return keys, values.reshape(-1), shift


# --- reading it -------------------------------------------------------------------


class _Replaced(dict):
    """What each character is read as, looked up in the model's table the first time."""

    def __init__(self, units: memoryview, replacements: bytes):
        super().__init__()
        self._units, self._replacements = units, replacements

    def __missing__(self, point: int):
        found = self.read(chr(point))
        self[point] = answer = chr(point) if found is None else found
        return answer

    def read(self, text: str) -> Optional[str]:
        """The replacement of the shortest beginning of `text` the table has, or None."""
        units = self._units
        at, unit = 0, units[0]
        at ^= _offset(unit)
        for byte in text.encode("utf-8", "surrogatepass"):
            at ^= byte
            unit = units[at]
            if unit & 0x800000FF != byte:
                return None
            at ^= _offset(unit)
            if (unit >> 8) & 1:
                begin = units[at] & 0x7FFFFFFF
                return self._replacements[begin:self._replacements.index(0, begin)].decode()
        return None


def _offset(unit: int) -> int:
    return (unit >> 10) << ((unit & (1 << 9)) >> 6)


class Pieces:
    """Text in, the model's numbers out."""

    def __init__(self, arrays: Dict[str, np.ndarray]):
        facts = json.loads(arrays["facts"].tobytes())
        self.pad: int = facts["pad"]
        self.most: int = facts["most"]
        self._start, self._end = facts["start"], facts["end"]
        self._unknown, self._unknown_score = facts["unknown"], facts["unknown_score"]
        self._shift = facts["shift"]
        self._mask = len(arrays["keys"]) - 1
        # a memoryview hands back a plain int, several times quicker than numpy does
        self._keys = memoryview(arrays["keys"])
        self._values = memoryview(arrays["values"])
        self._scores = memoryview(arrays["scores"])
        self._replaced = _Replaced(memoryview(arrays["units"]), arrays["replacements"].tobytes())
        self._special: Dict[str, Tuple[int, bool]] = {
            name: (number, strips) for name, (number, strips) in facts["special"].items()}
        self._specials = re.compile("(" + "|".join(
            re.escape(name) for name in sorted(self._special, key=len, reverse=True)) + ")")
        self._word = lru_cache(maxsize=WORDS_KEPT)(self._cut)

    @classmethod
    def of(cls, path: str) -> "Pieces":
        """The tokenizer at `path`, from the laid out file when there can be one."""
        arrays = ready_model.arrays(path, f"pieces{LAYOUT}", lambda: lay_out(path))
        return cls(arrays)

    def encode(self, text: str) -> List[int]:
        """The numbers of one sentence, wrapped and cut to what the model reads."""
        out: List[int] = []
        if "<" in text:
            parts = self._specials.split(text)
            for i, part in enumerate(parts):
                if i % 2:
                    out.append(self._special[part][0])
                    continue
                if i + 1 < len(parts) and self._special[parts[i + 1]][1]:
                    part = _ENDS_IN_SPACE.sub("", part)
                self._add(part, out)
        else:
            self._add(text, out)
        return [self._start, *out[:self.most - 2], self._end]

    def _add(self, text: str, out: List[int]) -> None:
        for word in _WORDS.findall(self.normal(text)):
            for part in _marked(word):
                out += self._word(part)

    def normal(self, text: str) -> str:
        """The text the way the model was shown it: one form for each character."""
        if _ALONE.search(text) is None:
            return text.translate(self._replaced)
        import regex

        out = []
        for seen in regex.findall(r"\X", text):
            if len(seen) > 1 and len(seen.encode("utf-8", "surrogatepass")) < JOINED_BYTES:
                whole = self._replaced.read(seen)
                if whole is not None:
                    out.append(whole)
                    continue
            out.append(seen.translate(self._replaced))
        return "".join(out)

    def _cut(self, word: str) -> Tuple[int, ...]:
        """One word as its likeliest pieces."""
        keys, values, scores = self._keys, self._values, self._scores
        shift, mask = self._shift, self._mask
        size = len(word)
        letters = [ord(letter) for letter in word]
        best: List[Optional[float]] = [None] * (size + 1)
        best[0] = 0.0
        came: List[Tuple[int, int]] = [(0, 0)] * (size + 1)
        for start in range(size):
            so_far = best[start]
            # every place is reached: a character nobody knows still moves on by one
            assert so_far is not None
            node, alone = 0, False
            for end in range(start, size):
                key = (node << _CHARACTER_BITS) | letters[end]
                slot = ((key * _SPREAD) & _ALL) >> shift
                there = keys[slot]
                while there != key and there != _EMPTY:
                    slot = (slot + 1) & mask
                    there = keys[slot]
                if there != key:
                    break
                node, piece = values[2 * slot], values[2 * slot + 1]
                if piece < 0:
                    continue
                if end == start:
                    alone = True
                score = scores[piece] + so_far
                known = best[end + 1]
                if known is None or score > known:
                    best[end + 1], came[end + 1] = score, (start, piece)
            if not alone:
                score = self._unknown_score + so_far
                known = best[start + 1]
                if known is None or score > known:
                    best[start + 1], came[start + 1] = score, (start, self._unknown)

        out: List[int] = []
        at = size
        while at > 0:
            at, piece = came[at]
            # unknown characters in a row are one unknown thing
            if piece != self._unknown or not out or out[-1] != piece:
                out.append(piece)
        return tuple(reversed(out))


def _marked(word: str) -> Sequence[str]:
    """A word with the mark that says one begins, cut again where it holds more of them."""
    if MARK not in word:
        return (MARK + word,)
    if not word.startswith(MARK):
        word = MARK + word
    return [MARK + part for part in word[1:].split(MARK)]
