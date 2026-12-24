"""The embedding model's tokenizer answers like the library it stands in for."""

import base64
import json
import random
import struct

import numpy as np
import pytest
from tokenizers import Tokenizer

from src.core.memory import pieces
from src.core.memory.pieces import Pieces, Unreadable
from src.utils import ready_model

REPLACED = {"ﬁ": "fi", "é": "é", "Ａ": "A", "\u3000": " ", "\n": " ", "\t": " ", "½": "1⁄2", "\u200b": "", "™": "TM"}
WORDS = ["▁", "▁ciao", "▁come", "▁va", "▁dra", "ghi", "go", "ciao", "co", "me", "fi", "é", "TM", "東京", "は",
         "🎉", "▁drago", "1", "2", "⁄", *"abcdefghilmnopqrstuvzA,.!?'<>"]


def charsmap(replaced):
    """The table sentencepiece ships its replacements in: a double array trie, then the texts."""
    texts, begins = b"", {}
    for seen, said in replaced.items():
        begins[seen.encode()] = len(texts)
        texts += said.encode() + b"\0"
    units, blocks = {}, [0]

    def lay(prefix, at, label):
        blocks[0] += 1
        base = blocks[0] * 256
        ends = prefix in begins
        units[at] = label | (at ^ base) << 10 | ends << 8
        if ends:
            units[base] = begins[prefix] | 0x80000000
        for byte in sorted({word[len(prefix)] for word in begins
                            if word.startswith(prefix) and len(word) > len(prefix)}):
            lay(prefix + bytes([byte]), base ^ byte, byte)

    lay(b"", 0, 0)
    size = (blocks[0] + 1) * 256
    table = struct.pack(f"<{size}I", *(units.get(at, 0) for at in range(size)))
    return base64.b64encode(struct.pack("<I", len(table)) + table + texts).decode()


def description():
    def special(number, name, strips=False):
        return {"id": number, "content": name, "special": True, "normalized": False,
                "lstrip": strips, "rstrip": False, "single_word": False}

    names = ["<s>", "<pad>", "</s>", "<unk>"]
    vocabulary = [[name, 0.0] for name in names]
    vocabulary += [[word, -3.0 - at * 0.37 % 7] for at, word in enumerate(dict.fromkeys(WORDS))]
    vocabulary.append(["<mask>", 0.0])
    return {
        "version": "1.0",
        "truncation": {"direction": "Right", "max_length": 16, "strategy": "LongestFirst", "stride": 0},
        "padding": None,
        "added_tokens": [*(special(at, name) for at, name in enumerate(names)),
                         special(len(vocabulary) - 1, "<mask>", strips=True)],
        "normalizer": {"type": "Precompiled", "precompiled_charsmap": charsmap(REPLACED)},
        "pre_tokenizer": {"type": "Sequence", "pretokenizers": [
            {"type": "WhitespaceSplit"},
            {"type": "Metaspace", "replacement": "▁", "prepend_scheme": "always", "split": True}]},
        "post_processor": {
            "type": "TemplateProcessing",
            "single": [{"SpecialToken": {"id": "<s>", "type_id": 0}}, {"Sequence": {"id": "A", "type_id": 0}},
                       {"SpecialToken": {"id": "</s>", "type_id": 0}}],
            "pair": [{"Sequence": {"id": "A", "type_id": 0}}, {"Sequence": {"id": "B", "type_id": 0}}],
            "special_tokens": {name: {"id": name, "ids": [at], "tokens": [name]}
                               for at, name in enumerate(names)}},
        "decoder": None,
        "model": {"type": "Unigram", "unk_id": 3, "vocab": vocabulary, "byte_fallback": False},
    }


@pytest.fixture
def path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    file = tmp_path / "tokenizer.json"
    file.write_text(json.dumps(description()), encoding="utf-8")
    return str(file)


SENTENCES = [
    "", " ", "ciao", "ciao come va", "  ciao   ciao  ", "draghi e drago", "ﬁné ½ ™", "Ａ\u3000ciao\n\tva",
    "東京は ciao", "🎉🎉", "👨‍👩‍👧 ciao", "e\u0301 ﬁ\u0301", "ciao▁come", "▁", "▁▁ciao", "<s>ciao</s>",
    "ciao  <mask> va", "<mask", "жжж ciao жж", "a\u200bb", "ciao\r\nva", "\u200b", "come " * 40, "c" * 90,
]


@pytest.mark.parametrize("text", SENTENCES)
def test_a_sentence_is_cut_like_the_library_cuts_it(path, text):
    assert Pieces.of(path).encode(text) == Tokenizer.from_file(path).encode(text).ids


def test_whatever_is_typed_is_cut_like_the_library_cuts_it(path):
    mine, theirs = Pieces.of(path), Tokenizer.from_file(path)
    dice = random.Random(7)
    parts = [*WORDS, *REPLACED, " ", " ", "ciao", "e\u0301", "ж", "\u0301", "한", "👍🏽", "<mask>", "<s>", "\u00a0"]
    for _ in range(3000):
        text = "".join(dice.choices(parts, k=dice.randint(1, 12)))
        assert mine.encode(text) == theirs.encode(text).ids, repr(text)


def test_it_is_laid_out_once_and_read_off_the_disk_after(path, monkeypatch):
    first = Pieces.of(path).encode("ciao come va")

    def twice(_):
        raise AssertionError("laid out again")
    monkeypatch.setattr(pieces, "lay_out", twice)
    assert Pieces.of(path).encode("ciao come va") == first
    found = ready_model.arrays(path, f"pieces{pieces.LAYOUT}", lambda: {})
    assert all(isinstance(array, np.memmap) for array in found.values())


def test_a_disk_that_takes_nothing_costs_memory_and_not_the_answer(path, monkeypatch):
    def full(*_):
        raise OSError("no space left")
    monkeypatch.setattr(ready_model.np, "save", full)
    assert Pieces.of(path).encode("ciao") == Tokenizer.from_file(path).encode("ciao").ids


@pytest.mark.parametrize("change", [
    {"model": {"type": "BPE"}}, {"normalizer": None}, {"pre_tokenizer": {"type": "Whitespace"}},
    {"post_processor": None}, {"added_tokens": []}, {"truncation": None},
])
def test_another_kind_of_tokenizer_is_refused(path, change):
    with open(path, "w", encoding="utf-8") as file:
        json.dump({**description(), **change}, file)
    with pytest.raises(Unreadable):
        Pieces.of(path)
