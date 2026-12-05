"""How long each transcriber takes to hear one turn of a call, and how well.

`stt_bench.py` weighs local whisper against itself. This puts every backend
she can be given side by side, through the same class the brain builds, on
the same clips: so the row that wins is a setting the owner can pick, not a
model loaded some other way.

    uv run python tools/stt_latency.py
    uv run python tools/stt_latency.py --backends faster_whisper:small,openrouter:openai/whisper-large-v3-turbo
    uv run python tools/stt_latency.py --backends openai_compat:gpt-4o-mini-transcribe@https://api.openai.com/v1
    uv run python tools/stt_latency.py --backends "faster_whisper:small|faster_whisper_device=cpu,faster_whisper:small|faster_whisper_device=mlx"

A backend is `provider:model`, with `@base_url` for an openai-compatible
server, whose key is read from `--key-env`, and `|field=value` for any other
config field that row needs. The clips are the lines and voices
of `stt_bench.py`, written as the bot writes a turn: a 48 kHz stereo wav.
"""

import argparse
import asyncio
import os
import statistics
import sys
import tempfile
import time
import wave
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from tools.stt_bench import LINES, RATE, VOICES, _speak, cer  # noqa: E402

# what the bot uploads
BOT_RATE = 48000


def _write_wav(audio: np.ndarray, path: Path) -> None:
    up = np.interp(np.arange(0, len(audio), RATE / BOT_RATE), np.arange(len(audio)), audio)
    pcm = np.clip(np.round(up * 32767), -32768, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(BOT_RATE)
        w.writeframes(np.repeat(pcm, 2).tobytes())


async def clips(langs: List[str], cache: Path, out: Path) -> List[Tuple[str, str, Path]]:
    cache.mkdir(parents=True, exist_ok=True)
    made = []
    for lang in langs:
        for i, line in enumerate(LINES[lang]):
            voice = VOICES[lang][i % len(VOICES[lang])]
            path = out / f"{lang}_{i}.wav"
            _write_wav(await _speak(line, voice, cache), path)
            made.append((lang, line, path))
    return made


def _backend(spec: str, key_env: str) -> Tuple[str, Any]:
    from src.core.config import BrainConfig
    from src.modules.STT.factory import build_stt

    spec_head, *fields_asked = spec.split("|")
    provider, _, rest = spec_head.partition(":")
    model, _, base_url = rest.partition("@")
    base = BrainConfig()
    fields = {k: getattr(base, k) for k in dir(base) if not k.startswith("_")}
    fields.update({"stt_provider": provider, "stt_model": model or base.stt_model})
    if base_url:
        fields.update({"stt_compat_base_url": base_url,
                       "stt_compat_key": os.getenv(key_env, "")})
    fields.update(dict(item.split("=", 1) for item in fields_asked))
    return spec, build_stt(SimpleNamespace(**fields))


def run(stt, made, rounds: int, pin: str) -> List[Dict[str, Any]]:
    rows = []
    # the first call pays for a model load or a handshake no turn of a call pays
    stt.transcribe(str(made[0][2]), pin or made[0][0])
    for _ in range(rounds):
        for lang, line, path in made:
            started = time.perf_counter()
            text = stt.transcribe(str(path), pin or lang)
            ms = (time.perf_counter() - started) * 1000
            rows.append({"lang": lang, "line": line, "text": text, "ms": ms,
                         "cer": cer(line, text)})
    return rows


def _p(values: List[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--backends", default="faster_whisper:small")
    parser.add_argument("--lang", default="it", help="languages spoken, e.g. it,en")
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--pin", default="", help="language to ask for; default the spoken one")
    parser.add_argument("--key-env", default="OPENAI_API_KEY",
                        help="env var holding the key of an @base_url backend")
    parser.add_argument("--cache", default="data/vad_bench/tts")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")

    with tempfile.TemporaryDirectory() as tmp:
        made = await clips([x.strip() for x in args.lang.split(",")], ROOT / args.cache, Path(tmp))
        print(f"{len(made)} clips x {args.rounds} rounds")
        print(f"{'backend':<70} {'p50':>6} {'p90':>6} {'max':>6} {'short p50':>9} {'cer':>5}")
        for spec in [s.strip() for s in args.backends.split(",") if s.strip()]:
            name, stt = _backend(spec, args.key_env)
            if stt is None:
                print(f"{name:<70} could not be built")
                continue
            try:
                rows = run(stt, made, args.rounds, args.pin)
            except Exception as e:
                print(f"{name:<70} failed: {e}")
                continue
            ms = [r["ms"] for r in rows]
            # the last piece of a turn is usually a few words
            short = [r["ms"] for r in rows if len(r["line"]) <= 25] or ms
            print(f"{name:<70} {statistics.median(ms):>6.0f} {_p(ms, 0.9):>6.0f} {max(ms):>6.0f} "
                  f"{statistics.median(short):>9.0f} {statistics.mean(r['cer'] for r in rows):>5.2f}")
            if args.verbose:
                for r in rows:
                    print(f"    {r['ms']:6.0f}  {r['cer']:.2f}  {r['line']!r} -> {r['text']!r}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
