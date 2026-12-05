"""How long a real model takes to start writing her line.

The call bench scripts the model on purpose; this is the other half: the
configured provider, asked what the mind asks in a call (a short persona, a
heard line, the `speak` tool), timed from the request to the first piece of
the tool call. A row is one setting changed and nothing else, run in turns so
a provider's slow minute lands on every row alike.

    uv run python tools/llm_ttft.py --provider openrouter --model deepseek/deepseek-v4-flash
    uv run python tools/llm_ttft.py --provider openrouter --sorts ,latency,throughput --rounds 10
    uv run python tools/llm_ttft.py --sorts latency --context 8000 --cache warm,cold

`--context` puts that many tokens of earlier conversation in front of the
heard line, as a call several minutes in has. `--cache cold` changes the first
line of the prompt on every request, so nothing of it can come from the
provider's prompt cache; `warm` sends the same prefix every time.
"""

import argparse
import asyncio
import itertools
import statistics
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from src.core.agent.streaming import spoken_call  # noqa: E402
from src.core.config import BrainConfig  # noqa: E402
from src.core.expression.chunking import SpeechChunker  # noqa: E402
from src.modules.llm.base import close_sessions  # noqa: E402
from src.modules.llm.factory import build_client  # noqa: E402

SYSTEM = ("You are Bea, a sassy streamer in a voice call. Answer by calling the "
          "speak tool with one or two short sentences.")
HEARD = "[guest] (voice): ehi bea, com'è andata oggi la partita?"
# the mind's own schema: the mood comes first, so the words wait behind it
SPEAK = {
    "type": "function",
    "function": {
        "name": "speak",
        "description": "Say something out loud (with a facial expression).",
        "parameters": {
            "type": "object",
            "properties": {
                "mood": {"type": "string", "enum": ["neutral", "happy", "sad", "angry",
                                                   "surprised", "disgusted", "bored"]},
                "message": {"type": "string"},
            },
            "required": ["mood", "message"],
        },
    },
}


def _config(provider: str, model: str, sort: str) -> Any:
    base = BrainConfig()
    models = {**(base.models or {}), "openrouter_sort": sort}
    fields = {k: getattr(base, k) for k in dir(base) if not k.startswith("_")}
    fields.update({"models": models, "llm_provider": provider, f"{provider}_model": model})
    return SimpleNamespace(**fields)


# what a minute of a call looks like in her history, repeated to the length asked
EXCHANGE = [
    ("user", "[guest] (voice): no ma dai, davvero hai perso contro quello lì? racconta."),
    ("assistant", "Perso è una parola grossa. Diciamo che il lag ha deciso per me, come sempre."),
    ("user", "[guest] (voice): sì sì, il lag. E la partita di ieri sera allora?"),
    ("assistant", "Quella l'ho vinta io, ovviamente. Tre a zero, senza nemmeno sudare."),
]
CHARS_PER_TOKEN = 4


def conversation(context_tokens: int, cold: bool) -> List[Dict[str, str]]:
    """The mind's request: persona, `context_tokens` of history, the heard line."""
    head = f"[request {time.time_ns()}]\n" if cold else ""
    messages = [{"role": "system", "content": head + SYSTEM}]
    budget = context_tokens * CHARS_PER_TOKEN
    for role, content in itertools.cycle(EXCHANGE):
        if budget <= 0:
            break
        messages.append({"role": role, "content": content})
        budget -= len(content)
    if messages[-1]["role"] == "user":
        messages.append({"role": "assistant", "content": EXCHANGE[-1][1]})
    messages.append({"role": "user", "content": HEARD})
    return messages


async def one(client, context_tokens: int = 0, cold: bool = False) -> Dict[str, float]:
    started = time.perf_counter()
    first: List[float] = []
    piece: List[float] = []
    reader = spoken_call("speak")
    chunker = SpeechChunker()

    def delta(index: int, name: str, chunk: str) -> None:
        if not first:
            first.append(time.perf_counter())
        words = reader.push(chunk) if reader is not None else ""
        if words and not piece and chunker.push(words):
            piece.append(time.perf_counter())

    await client.stream_complete(conversation(context_tokens, cold), tools=[SPEAK],
                                 on_tool_delta=delta)
    done = time.perf_counter()
    # a line shorter than one piece is spoken whole, once the call is over
    return {"first_ms": ((first[0] if first else done) - started) * 1000,
            "piece_ms": ((piece[0] if piece else done) - started) * 1000,
            "total_ms": (done - started) * 1000}


def _p90(values: List[float]) -> float:
    return values[min(len(values) - 1, int(0.9 * len(values)))]


async def run(args) -> int:
    load_dotenv(ROOT / ".env")
    sorts = [s.strip() for s in args.sorts.split(",")]
    clients = {s: build_client(args.provider, args.model, _config(args.provider, args.model, s))
               for s in sorts}
    caches = [c.strip() for c in args.cache.split(",")]
    combos = [(s, c) for s in sorts for c in caches]
    rows: Dict[tuple, List[Dict[str, float]]] = {combo: [] for combo in combos}
    # one call each first, so no row pays for a cold connection, or an unprimed
    # cache, that the others do not
    for sort, cache in combos:
        await one(clients[sort], args.context, cache == "cold")
    for _ in range(args.rounds):
        for sort, cache in combos:
            try:
                rows[(sort, cache)].append(await one(clients[sort], args.context, cache == "cold"))
            except Exception as e:
                print(f"  {sort or 'default'} {cache}: failed ({e})")

    print(f"{args.provider} {args.model}, {args.rounds} rounds, {args.context} tokens of context")
    print("sort         cache  first p50  first p90  piece p50  piece p90   total p50")
    for sort, cache in combos:
        firsts = sorted(r["first_ms"] for r in rows[(sort, cache)])
        pieces = sorted(r["piece_ms"] for r in rows[(sort, cache)])
        totals = sorted(r["total_ms"] for r in rows[(sort, cache)])
        if not firsts:
            continue
        print(f"{sort or 'default':<12} {cache:<5} {statistics.median(firsts):>9.0f}  "
              f"{_p90(firsts):>9.0f}  {statistics.median(pieces):>9.0f}  {_p90(pieces):>9.0f}  "
              f"{statistics.median(totals):>10.0f}")
    await close_sessions()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--provider", default="openrouter")
    parser.add_argument("--model", default="deepseek/deepseek-v4-flash")
    parser.add_argument("--sorts", default=",latency,throughput",
                        help="openrouter host preference per row; empty is the default")
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--context", type=int, default=0,
                        help="tokens of earlier conversation in front of the heard line")
    parser.add_argument("--cache", default="warm", help="warm, cold, or both")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
