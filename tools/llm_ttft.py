"""How long a real model takes to start writing her line.

The call bench scripts the model on purpose; this is the other half: the
configured provider, asked what the mind asks in a call (a short persona, a
heard line, the `speak` tool), timed from the request to the first piece of
the tool call. A row is one setting changed and nothing else, run in turns so
a provider's slow minute lands on every row alike.

    uv run python tools/llm_ttft.py --provider openrouter --model deepseek/deepseek-v4-flash
    uv run python tools/llm_ttft.py --provider openrouter --sorts ,latency,throughput --rounds 10
"""

import argparse
import asyncio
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

from src.core.config import BrainConfig  # noqa: E402
from src.modules.llm.base import close_sessions  # noqa: E402
from src.modules.llm.factory import build_client  # noqa: E402

SYSTEM = ("You are Bea, a sassy streamer in a voice call. Answer by calling the "
          "speak tool with one or two short sentences.")
HEARD = "[guest] (voice): ehi bea, com'è andata oggi la partita?"
SPEAK = {
    "type": "function",
    "function": {
        "name": "speak",
        "description": "Say something out loud.",
        "parameters": {
            "type": "object",
            "properties": {"message": {"type": "string"}},
            "required": ["message"],
        },
    },
}


def _config(provider: str, model: str, sort: str) -> Any:
    base = BrainConfig()
    models = {**(base.models or {}), "openrouter_sort": sort}
    fields = {k: getattr(base, k) for k in dir(base) if not k.startswith("_")}
    fields.update({"models": models, "llm_provider": provider, f"{provider}_model": model})
    return SimpleNamespace(**fields)


async def one(client) -> Dict[str, float]:
    started = time.perf_counter()
    first: List[float] = []

    def delta(index: int, name: str, chunk: str) -> None:
        if not first:
            first.append(time.perf_counter())

    await client.stream_complete(
        [{"role": "system", "content": SYSTEM}, {"role": "user", "content": HEARD}],
        tools=[SPEAK], on_tool_delta=delta)
    done = time.perf_counter()
    return {"first_ms": ((first[0] if first else done) - started) * 1000,
            "total_ms": (done - started) * 1000}


async def run(args) -> int:
    load_dotenv(ROOT / ".env")
    sorts = [s.strip() for s in args.sorts.split(",")]
    clients = {s: build_client(args.provider, args.model, _config(args.provider, args.model, s))
               for s in sorts}
    rows: Dict[str, List[Dict[str, float]]] = {s: [] for s in sorts}
    # one warm call each, so no row pays for a cold connection the others do not
    for client in clients.values():
        await one(client)
    for _ in range(args.rounds):
        for sort in sorts:
            try:
                rows[sort].append(await one(clients[sort]))
            except Exception as e:
                print(f"  {sort or 'default'}: failed ({e})")

    print(f"{args.provider} {args.model}, {args.rounds} rounds")
    print("sort         first p50  first p90   total p50")
    for sort in sorts:
        firsts = sorted(r["first_ms"] for r in rows[sort])
        totals = sorted(r["total_ms"] for r in rows[sort])
        if not firsts:
            continue
        p90 = firsts[min(len(firsts) - 1, int(0.9 * len(firsts)))]
        print(f"{sort or 'default':<12} {statistics.median(firsts):>8.0f}  {p90:>9.0f}  "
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
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
