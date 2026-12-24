"""What she costs the game beside her, and what the game costs her voice.

One process per core does a frame of work sixty times a second, as a game or an encoder
does, and counts the frames that come late. Meanwhile a line of six sentences is said by
the configured voice, through the same path a real one takes, with playback replaced by
waiting for as long as the sound lasts. Reported: how long until her first word, the
silences inside the line, her cpu, the late frames. No key and no sound card; the config and
the models are those of the folder it is run from.

    uv run python tools/game_bench.py                          # the voice in config.json
    uv run python tools/game_bench.py --tts kokoro --game 0.4  # the game takes 40% of every core
    ../old/.venv/bin/python tools/game_bench.py --repo ../old  # another checkout, same machine
"""

import argparse
import asyncio
import logging
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List
from unittest.mock import AsyncMock, MagicMock

GAME = """
import hashlib, signal, sys, time
share, frames, late, block = float(sys.argv[1]), 0, 0, b"x" * 65536
def stop(*_):
    print(frames, late, flush=True)
    sys.exit()
signal.signal(signal.SIGTERM, stop)
due = time.perf_counter()
while True:
    until = time.process_time() + share / 60
    while time.process_time() < until:
        hashlib.sha256(block).digest()
    frames += 1
    due += 1 / 60
    early = due - time.perf_counter()
    if early > 0:
        time.sleep(early)
    else:
        late += early < -0.004
        if early < -0.05:
            due = time.perf_counter()
"""

LINE = " ".join([
    "Allora, vediamo un po' che succede.",
    "Oggi si parla di draghi, e poi magari costruiamo un castello.",
    "Occhio che dietro di te c'è qualcosa che si muove!",
    "Io non ci andrei là dentro, ma fai come vuoi.",
    "Va bene, allora ti copro le spalle con l'arco.",
    "Se muori ti prendo in giro fino a domani.",
])


async def measure(repo: Path, provider: str, shares: List[float], lines: int) -> None:
    sys.path.insert(0, str(repo))
    logging.disable(logging.CRITICAL)
    from src.core.config import BrainConfig
    from src.core.expression.voice import Expression
    from src.modules.tts.factory import build_tts

    config = BrainConfig()
    if provider:
        config.tts_provider = provider
    voice = build_tts(config)
    caption = MagicMock(say=AsyncMock())
    she = Expression(config, voice, MagicMock(), caption, MagicMock())
    heard = SimpleNamespace(asked=0.0, over=None, first=[], silences=[])

    async def play(audio: Any, rate: int, *_, **__) -> None:
        now = time.perf_counter()
        if heard.over is None:
            heard.first.append(now - heard.asked)
        elif now - heard.over > 0.02:
            heard.silences.append(now - heard.over)
        await asyncio.sleep(len(audio) / rate)
        heard.over = time.perf_counter()

    she._play_audio = play  # type: ignore[method-assign]

    async def say() -> None:
        heard.over, heard.asked = None, time.perf_counter()
        await she.speak("neutral", LINE)

    # once to load what a first line loads, which is measured elsewhere
    await say()
    print(f"{type(voice).__name__}, {provider or config.tts_provider}, {os.cpu_count()} cpus, {lines} lines each")
    for share in shares:
        heard.first, heard.silences = [], []
        game = [subprocess.Popen([sys.executable, "-c", GAME, str(share)], stdout=subprocess.PIPE, text=True)
                for _ in range(os.cpu_count() or 1)]
        try:
            await asyncio.sleep(1.0)
            cpu = time.process_time()
            for _ in range(lines):
                await say()
            cpu = time.process_time() - cpu
        finally:
            for each in game:
                each.terminate()
        counts = [[int(n) for n in each.communicate()[0].split()] for each in game]
        frames, late = sum(c[0] for c in counts), sum(c[1] for c in counts)
        print(f"  game {share:.0%} of every core: first word {statistics.median(heard.first) * 1000:5.0f} ms, "
              f"silences {len(heard.silences)} ({sum(heard.silences) * 1000:.0f} ms), "
              f"her cpu {cpu / lines:.1f} s a line, late frames {100 * late / max(1, frames):.2f}%", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tts", default="", help="a voice that runs here: kokoro, supertonic, piper")
    parser.add_argument("--game", type=float, action="append", help="the share of every core the game takes")
    parser.add_argument("--lines", type=int, default=2)
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    asyncio.run(measure(Path(args.repo).resolve(), args.tts, args.game or [0.25, 0.4, 0.55], args.lines))


if __name__ == "__main__":
    main()
