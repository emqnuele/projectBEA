"""How long each voice takes to make the first sound of a line.

The call is waiting on the first piece of her line and nothing after it, so
the number here is the first chunk `generate_stream` hands over, through the
same factory the brain builds the voice with. Rounds alternate between the
backends, so a slow minute on the network lands on every row alike.

    uv run python tools/tts_latency.py
    uv run python tools/tts_latency.py --backends edge,kokoro --rounds 10
    uv run python tools/tts_latency.py --backends edge --set tts_voice=it-IT-ElsaNeural
    uv run python tools/tts_latency.py --warm-ms 0,700

`--set` changes one config field for every backend, as `call_bench` does.
`--warm-ms` does what a turn does: the voice is warmed when the turn starts,
and the line is asked for that many ms later, once the mind has written it.
Each value is its own row; empty is no warming at all.
"""

import argparse
import asyncio
import statistics
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

# first pieces of the kind the chunker hands over: short, then a sentence
LINES = [
    "Ah, ecco.",
    "Ma certo, dimmi pure.",
    "Oh, davvero? Questa non me la aspettavo.",
    "Perso è una parola grossa, diciamo che il lag ha deciso per me.",
]


def _config(provider: str, overrides: Dict[str, str]) -> Any:
    from src.core.config import BrainConfig

    base = BrainConfig()
    fields = {k: getattr(base, k) for k in dir(base) if not k.startswith("_")}
    fields.update(overrides)
    fields["tts_provider"] = provider
    return SimpleNamespace(**fields)


async def first_sound(tts, text: str, warm_ms: Optional[float] = None) -> Dict[str, float]:
    if warm_ms is not None:
        bind = getattr(tts, "bind_loop", None)
        if bind is not None:
            bind(asyncio.get_running_loop())
        warm = getattr(tts, "warm", None)
        if warm is not None:
            warm()
        await asyncio.sleep(warm_ms / 1000.0)
    started = time.perf_counter()
    first = None
    samples = 0
    rates = [24000]
    async for chunk, chunk_rate in tts.generate_stream(text):
        if first is None and len(chunk):
            first = time.perf_counter()
        samples += len(chunk)
        rates.append(chunk_rate)
    done = time.perf_counter()
    rate = rates[-1]
    return {"first_ms": ((first or done) - started) * 1000,
            "total_ms": (done - started) * 1000,
            "audio_ms": samples / max(1, rate) * 1000}


def _p90(values: List[float]) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(0.9 * len(ordered)))]


async def main() -> int:
    from src.modules.tts.factory import build_tts

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--backends", default="edge")
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("--warm-ms", default="", help="ms between warming and asking, per row")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    overrides = dict(item.split("=", 1) for item in args.set)

    warms: List[Optional[float]] = [float(w) if w.strip() else None
                                    for w in args.warm_ms.split(",")] if args.warm_ms else [None]
    # an engine of its own per row: a socket one row opened must not serve another
    voices: Dict[str, Any] = {}
    plan: Dict[str, Optional[float]] = {}
    for name in [b.strip() for b in args.backends.split(",") if b.strip()]:
        for warm_ms in warms:
            row = name if warm_ms is None else f"{name} warm {warm_ms:.0f}"
            tts = build_tts(_config(name, overrides))
            if tts is None:
                print(f"{row}: could not be built")
                continue
            # a model load or a handshake is paid once, not on a turn
            try:
                await first_sound(tts, LINES[0])
            except Exception as e:
                print(f"{row}: failed ({e})")
                continue
            voices[row], plan[row] = tts, warm_ms

    rows: Dict[str, List[Dict[str, float]]] = {row: [] for row in voices}
    for _ in range(args.rounds):
        for line in LINES:
            for row, tts in voices.items():
                rows[row].append(await first_sound(tts, line, plan[row]))

    print(f"{len(LINES)} lines x {args.rounds} rounds")
    print(f"{'backend':<20} {'first p50':>9} {'first p90':>9} {'max':>6} {'rtf':>5}")
    for name, measured in rows.items():
        firsts = [r["first_ms"] for r in measured]
        if not firsts:
            continue
        rtf = statistics.median(r["total_ms"] / max(1.0, r["audio_ms"]) for r in measured)
        print(f"{name:<20} {statistics.median(firsts):>9.0f} {_p90(firsts):>9.0f} "
              f"{max(firsts):>6.0f} {rtf:>5.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
