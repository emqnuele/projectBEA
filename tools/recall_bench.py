"""How often she remembers the right thing, on her real recall and a real model.

    uv run python tools/recall_bench.py                       the default model
    uv run python tools/recall_bench.py --big                 the one that takes more space
    uv run python tools/recall_bench.py --model <name>        any other fastembed knows

Every change to how memories are looked for goes through here first: it is easy to
make recall better at the one example in front of you and worse at everything else.
The pages, the lines and the answers are in `tests/data/recall_set.json`. The first
half is what the numbers in the code were chosen on; the second half only checks them.
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.core.memory.db import Database  # noqa: E402
from src.core.memory.embedder import BIG_MODEL, DEFAULT_MODEL, FastEmbedEmbedder  # noqa: E402
from src.core.memory.rag import Rag  # noqa: E402
from src.core.memory.words import telling  # noqa: E402

SET = ROOT / "tests" / "data" / "recall_set.json"
SCOPE = "diary"


def load() -> Dict:
    return json.loads(SET.read_text(encoding="utf-8"))


def store(embedder, pages: List[str]) -> Rag:
    """The pages in a store of their own, dated over the last months in no order."""
    rag = Rag(Database(":memory:").init(), embedder)
    days = random.Random(3).sample(range(len(pages)), len(pages))
    for page, day in zip(pages, days, strict=True):
        rag.remember(scope=SCOPE, text=page, source="bea", created_at=time.time() - day * 6 * 86400)
    return rag


def recalled(rag: Rag, line: str, k: int = 3) -> List[str]:
    if not telling(line):
        return []
    return [r.text for r in rag.recall_split(line, scope=SCOPE, k=k)[1]]


def measure(embedder) -> Dict[str, float]:
    kept = load()
    rag = store(embedder, kept["pages"])
    half = len(kept["pages"]) // 2
    out: Dict[str, float] = {}
    took = time.perf_counter()
    answers = [(right, recalled(rag, line)) for line, right in kept["asked"]]
    out["ms"] = (time.perf_counter() - took) * 1000 / len(answers)
    for name, group in (("chosen on", [a for a in answers if a[0] < half]),
                        ("checked on", [a for a in answers if a[0] >= half])):
        for k in (2, 3):
            hit = sum(kept["pages"][right] in found[:k] for right, found in group)
            out[f"{name}, first {k}"] = hit / len(group)
    out["something for nothing"] = sum(
        bool(recalled(rag, line)) for line in kept["nothing"]) / len(kept["nothing"])
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--big", action="store_true")
    parser.add_argument("--cache", default="data/embeddings_cache")
    args = parser.parse_args()
    embedder = FastEmbedEmbedder(BIG_MODEL if args.big else args.model, args.cache)
    embedder.embed(["warm-up"])
    print(embedder.model_name)
    for name, value in measure(embedder).items():
        print(f"  {name:24} {value:6.1f}" if name == "ms" else f"  {name:24} {value:6.0%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
