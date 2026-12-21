"""How long she takes to get a word in, in a call full of people.

No Discord, no model, no audio: the real mind, bus and voice surface, with
people who talk over each other on a seeded script and a model that takes a
second. What it measures is manners alone, so two versions of the code can be
compared on the same evening.

    uv run python tools/call_bench/crowd.py --people 8 --seconds 45
"""

import argparse
import asyncio
import logging
import random
import statistics
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.core.agent.types import AssistantMessage  # noqa: E402
from src.core.skills.voice.surface import VoiceSurface  # noqa: E402
from tests.fakes import FakeLLMClient, speaks  # noqa: E402
from tests.test_voice_hearing import Socket, mind_in_a_call, running, stopped  # noqa: E402

THINKS_S = 1.0
TRANSCRIBES_S = 0.7
SAYS_S = 2.5


async def person(s, who, rng, until, asked):
    name, uid = f"p{who}", f"u{who}"
    ch = s.channel
    while time.monotonic() < until:
        await asyncio.sleep(rng.uniform(0.3, 5.0))
        ch.on_message({"type": "hearing", "state": "start", "user_id": uid})
        await asyncio.sleep(rng.uniform(1.0, 5.0))
        ch.on_message({"type": "hearing", "state": "sent", "user_id": uid})
        ch.on_message({"type": "hearing", "state": "end", "user_id": uid})
        await asyncio.sleep(TRANSCRIBES_S)
        # one line in six is for her
        to_her = rng.random() < 1 / 6
        s.perceive("bea tu che dici" if to_her else "comunque ieri sera", name,
                   user_id=uid, listeners=ch.listeners)
        ch.transcribed(uid)
        if to_her:
            asked.append(time.monotonic())


async def run(people, seconds, seed):
    class Llm(FakeLLMClient):
        async def complete(self, messages, tools=None, response_format=None):
            self.calls.append([])
            await asyncio.sleep(THINKS_S)
            # one line per turn, then done
            spoke = messages[-1].get("role") == "tool"
            return AssistantMessage(content="") if spoke else speaks("la mia")

    llm = Llm()
    c, _ = mind_in_a_call(llm)
    c.bus.holds.clear()
    c.bus.max_window = 8.0
    s = VoiceSurface(SimpleNamespace(skills={"discord": {"enabled": True}}, consciousness={}),
                     bus=c.bus, expression=None)
    s.initialize()
    s.active = True
    s.channel.attach(Socket())
    s.channel.on_message({"type": "joined", "channel_id": "c", "listeners": people})
    c.surfaces.register(s)
    c.expression.set_call(s.channel)
    s.channel.on_hearing = c._on_hearing

    spoke = []

    async def speak(mood, message, **_):
        # the second wait, in front of the first sound
        await c.expression.wait_for_floor()
        spoke.append(time.monotonic())
        await asyncio.sleep(SAYS_S)

    c.expression.speak = speak
    began = time.monotonic()
    asked = []
    loop = await running(c)
    rng = random.Random(seed)
    await asyncio.gather(*(person(s, i, random.Random(rng.random()), began + seconds, asked)
                           for i in range(people)))
    await stopped(c, loop)

    waits = [min((t - a for t in spoke if t >= a), default=None) for a in asked]
    answered = [w for w in waits if w is not None]
    marks = [began, *spoke, time.monotonic()]
    return {"lines": len(spoke), "asked": len(asked), "answered": len(answered),
            "waits": answered, "silence": max(b - a for a, b in zip(marks, marks[1:], strict=False)),
            "calls": llm.call_count, "seconds": time.monotonic() - began}


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--people", type=int, default=8)
    parser.add_argument("--seconds", type=float, default=45)
    parser.add_argument("--rooms", type=int, default=6)
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    rooms = await asyncio.gather(*(run(args.people, args.seconds, seed)
                                   for seed in range(args.rooms)))
    waits = sorted(w for r in rooms for w in r["waits"])
    minutes = sum(r["seconds"] for r in rooms) / 60
    print(f"{args.people} people, {args.rooms} rooms, {minutes:.1f} minutes in all")
    print(f"she spoke {sum(r['lines'] for r in rooms) / minutes:.1f} times a minute, "
          f"{sum(r['calls'] for r in rooms) / minutes:.1f} model calls a minute")
    print(f"asked {sum(r['asked'] for r in rooms)} times, "
          f"followed by a line of hers {sum(r['answered'] for r in rooms)}")
    if waits:
        print(f"wait after being asked: median {statistics.median(waits):.1f}s, "
              f"worst {waits[-1]:.1f}s")
    print(f"longest silence of hers: {max(r['silence'] for r in rooms):.1f}s")


if __name__ == "__main__":
    asyncio.run(main())
