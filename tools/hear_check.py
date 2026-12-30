"""Whether the ears she comes with really hear on this machine, and how fast.

    uv run python tools/hear_check.py

The tests never download a model, so a library that loads and then writes nonsense
on one system would pass all of them. This hears a recorded line with the real one.
"""

import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.core import perf  # noqa: E402
from src.modules.STT import audio  # noqa: E402
from src.modules.STT.local_stt import MOST_THREADS  # noqa: E402
from src.modules.STT.tinyasr import TinyASR, library_path  # noqa: E402

CLIP = ROOT / "tests" / "data" / "heard_it.wav"
SAID = "ieri sera stavo giocando"


def main() -> int:
    clip = audio.read(str(CLIP))
    started = time.monotonic()
    hers = TinyASR(min(MOST_THREADS, perf.physical_cores()), "it")
    hers.settle()
    print(f"{library_path()}: ready in {time.monotonic() - started:.1f} s")
    for pin in ("it", None):
        took = []
        for _ in range(10):
            started = time.perf_counter()
            text, language = hers.hear(clip, pin)
            took.append(1000 * (time.perf_counter() - started))
        print(f"{clip.size / audio.SAMPLE_RATE:.1f} s of speech, "
              f"{pin or 'detected as ' + (language or '?')}: {statistics.median(took):.0f} ms  {text!r}")
        if SAID not in text.lower():
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
