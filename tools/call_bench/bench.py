"""A whole voice turn, measured: somebody stops talking, she is heard.

`vad_bench` measures the detector on its own. This runs everything a call
runs — the real bot (detector, player, socket), the real brain (routes, bus,
mind, expression, push channel) — with a person out of the `vad_bench` corpus
on one end. What it reports is the number a call is judged by: the time from
the true end of their speech, taken from the corpus and not from any detector,
to her first packet leaving for the room.

The three things outside this machine are scripted by default: transcription,
the model and the voice each take a fixed, stated time. That is on purpose. A
provider varies by a second from one request to the next, and a change to the
pipeline worth 300 ms cannot be read through that. With them fixed, a
difference between two runs is the pipeline and nothing else. `--stt real`,
`--llm real` and `--tts real` put the configured transcriber, model and voice
back in, for the numbers that depend on them; their keys come from `.env`.

    uv run python tools/vad_bench/corpus.py           # once: the people
    uv run python tools/call_bench/bench.py
    uv run python tools/call_bench/bench.py --set consciousness.window=0 --label no-window
    uv run python tools/call_bench/bench.py --turns 1,3,5 --stt real --json out.json
    uv run python tools/call_bench/bench.py --stt real --llm real --tts real \
        --set llm_provider=openrouter --set openrouter_model=deepseek/deepseek-v4-flash

Besides the latency it counts what a faster turn must not cost: turns she
never answered, turns she started answering while they were still talking, and
sentences she answered twice because a pause split them.
"""

import argparse
import asyncio
import contextlib
import json
import os
import shutil
import socket
import statistics
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.core.agent.llm_client import LLMClient  # noqa: E402
from src.core.agent.types import AssistantMessage, ToolCall, Usage  # noqa: E402
from src.interfaces.base_interfaces import OBSInterface, STTInterface, TTSInterface  # noqa: E402

# how much of a line can have been heard for it to count as dropped at once
GAVE_WAY_MS = 1000

CALLER = Path(__file__).with_name("caller.js")

# what she answers with: a short opener and a second sentence, like most of her
# real lines. The opener is what the first sound is made of.
REPLIES = [
    "Ah, ecco. Dimmi tutto allora, ti ascolto volentieri.",
    "Ma certo. Aspetta che ci penso un attimo e te lo dico.",
    "Oh, davvero? Questa non me la aspettavo proprio, raccontami.",
    "Va bene, va bene. Facciamo come dici tu, per una volta.",
]

# the scripted providers, with where each default was measured. See
# docs/performance.md for the runs behind them.
DEFAULTS = {
    "stt_ms": 1100.0,        # local whisper `small` on a short turn
    "llm_first_ms": 1200.0,  # request sent -> first token of the tool call
    "llm_tps": 60.0,         # tokens a second once it is writing
    "tts_first_ms": 1050.0,  # piece asked -> first third of a second of audio
    "tts_rtf": 0.25,         # seconds of synthesis per second of voice after that
}

# roughly what a token is worth, in characters of json arguments
CHARS_PER_TOKEN = 4
# how long a character of text is once spoken
SECONDS_PER_CHAR = 0.065


class ScriptedSTT(STTInterface):
    """Returns what the person in the corpus said, after a fixed time.

    A turn that arrives in pieces is transcribed in pieces: a clip shorter than
    the turn it was cut from gets that share of its words, carrying on from
    where the piece before it stopped.
    """

    def __init__(self, ms: float, parallel: bool = False):
        self.ms = ms
        self.text = ""
        self.seconds = 0.0
        self.said = 0
        self.calls = 0
        # local whisper runs one transcription at a time and queues the rest;
        # a remote transcriber takes them side by side
        self._one_at_a_time = contextlib.nullcontext() if parallel else threading.Lock()

    def expect(self, text: str, seconds: float) -> None:
        self.text, self.seconds = text, seconds
        self.said = 0

    def transcribe(self, audio_path: str, language: Optional[str] = None) -> str:
        self.calls += 1
        with wave.open(audio_path) as clip:
            heard = clip.getnframes() / float(clip.getframerate())
        with self._one_at_a_time:
            time.sleep(self.ms / 1000.0)
        words = self.text.split()
        share = min(1.0, heard / self.seconds) if self.seconds else 1.0
        if share >= 0.85:
            return self.text
        start = min(self.said, len(words) - 1)
        piece = words[start:start + max(1, round(len(words) * share))]
        self.said = start + len(piece)
        return " ".join(piece)

    def reload_config(self, config) -> None:
        pass


class ScriptedLLM(LLMClient):
    """Writes a `speak` call the way a provider does: a wait, then tokens."""

    model_name = "scripted"

    def __init__(self, first_ms: float, tps: float, atomic: bool):
        self.first_ms, self.tps, self.atomic = first_ms, tps, atomic
        self.calls = 0

    def _reply(self) -> str:
        reply = REPLIES[self.calls % len(REPLIES)]
        self.calls += 1
        return reply

    async def complete(self, messages, tools=None, response_format=None) -> AssistantMessage:
        if not tools:
            return AssistantMessage(content="ok")
        return await self.stream_complete(messages, tools=tools)

    async def complete_json(self, user_input, system_prompt=None, history=None):
        return {}

    async def stream_complete(self, messages, tools=None, *, on_tool_delta=None):
        if messages and messages[-1].get("role") == "tool":
            # her line is out: a turn goes on until a step that asks for nothing
            return AssistantMessage(content="", usage=Usage(), model=self.model_name)
        message = self._reply()
        raw = json.dumps({"mood": "neutral", "message": message}, ensure_ascii=False)
        pieces = [raw[at:at + CHARS_PER_TOKEN] for at in range(0, len(raw), CHARS_PER_TOKEN)]
        await asyncio.sleep(self.first_ms / 1000.0)
        if self.atomic:
            # a provider that holds the whole call back and hands it over at once
            await asyncio.sleep(len(pieces) / self.tps)
            if on_tool_delta is not None:
                on_tool_delta(0, "speak", raw)
        else:
            for piece in pieces:
                if on_tool_delta is not None:
                    on_tool_delta(0, "speak", piece)
                await asyncio.sleep(1.0 / self.tps)
        return AssistantMessage(
            tool_calls=[ToolCall(id=f"c{self.calls}", name="speak",
                                 arguments={"mood": "neutral", "message": message})],
            usage=Usage(), model=self.model_name)

    def reload_config(self, config) -> None:
        pass


class ScriptedTTS(TTSInterface):
    """A remote voice: a wait for the first part, then faster than real time."""

    pieces_in_flight = 2
    RATE = 24000

    def __init__(self, first_ms: float, rtf: float):
        self.first_ms, self.rtf = first_ms, rtf

    def _voice(self, seconds: float) -> np.ndarray:
        t = np.arange(int(seconds * self.RATE)) / self.RATE
        return (np.sin(2 * np.pi * 220 * t) * 0.2).astype(np.float32)

    async def generate_audio(self, text: str, prosody=None):
        parts = [audio async for audio, _ in self.generate_stream(text, prosody)]
        return (np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)), self.RATE

    async def generate_stream(self, text: str, prosody=None):
        total = max(0.4, len(text) * SECONDS_PER_CHAR)
        first = min(total, 1 / 3)
        await asyncio.sleep(self.first_ms / 1000.0)
        yield self._voice(first), self.RATE
        rest = total - first
        if rest > 0:
            await asyncio.sleep(rest * self.rtf)
            yield self._voice(rest), self.RATE

    def reload_config(self, config) -> None:
        pass


class NoOBS(OBSInterface):
    def connect(self):
        pass

    def disconnect(self):
        pass

    def reload_config(self, config) -> None:
        pass

    def set_image(self, image_path) -> None:
        pass

    def set_media(self, media_path) -> None:
        pass

    async def type_text(self, text: str, source_name: str, **kwargs) -> int:
        return 0

    def set_text(self, text: str, source_name: str, font_size=None) -> None:
        pass


class OneModel:
    """A registry with one client in it, whatever the role."""

    def __init__(self, client: LLMClient):
        self.client = client

    def get(self, role: str = "mind") -> LLMClient:
        return self.client

    def reload_config(self, config) -> None:
        pass


# --- the brain ------------------------------------------------------------------


def _config_file(overrides: List[str]) -> Dict[str, Any]:
    """A config with only the call switched on, and whatever `--set` asks for."""
    skills = {name: {"enabled": False} for name in
              ("monologue", "minecraft", "twitch", "donations", "web", "telegram")}
    skills["memory"] = {"enabled": True, "db_path": "data/bea.db",
                        "embedding_cache_dir": str(ROOT / "data" / "embeddings_cache")}
    skills["social_memory"] = {"enabled": True}
    skills["dream"] = {"enabled": True}
    skills["discord"] = {"enabled": True, "fill_silences": False, "auto_leave_seconds": 0}
    config: Dict[str, Any] = {
        "language": "it",
        "stt_language": "it",
        "skills": skills,
        "consciousness": {"idle_after": 3600.0, "turn_log": False},
        "rhythm": {"enabled": False},
        "stage": {"avatar_backend": "model", "caption_backend": "stage"},
        "updates": {"check": False},
    }
    for item in overrides:
        key, _, raw = item.partition("=")
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        node = config
        parts = key.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
    return config


def build_brain(args, workdir: Path):
    """The real brain, in a directory of its own, with the providers asked for."""
    (workdir / "data").mkdir()
    shutil.copytree(ROOT / "data" / "prompts", workdir / "data" / "prompts")
    (workdir / "config.json").write_text(json.dumps(_config_file(args.set)), encoding="utf-8")
    os.chdir(workdir)

    from src.core.brain import AIVtuberBrain
    from src.core.config import BrainConfig

    config = BrainConfig()
    if args.stt == "real":
        from src.modules.STT.factory import build_stt

        stt = build_stt(config)
    else:
        stt = ScriptedSTT(args.stt_ms, parallel=args.stt_parallel)
    if args.llm == "real":
        from src.core.agent.registry import ModelRegistry

        models: Any = ModelRegistry(config)
    else:
        models = OneModel(ScriptedLLM(args.llm_first_ms, args.llm_tps, args.llm_atomic))
    if args.tts == "real":
        from src.modules.tts.factory import build_tts

        tts: TTSInterface = build_tts(config)
    else:
        tts = ScriptedTTS(args.tts_first_ms, args.tts_rtf)
    brain = AIVtuberBrain(config, models, tts, stt, NoOBS())
    brain.initialize()

    # the call without discord: the bot is started by this harness, not by the skill
    voice = brain.skill_registry.get("voice:discord")
    voice.transport.start = lambda: True
    voice.transport.poll_exit = lambda: None
    voice.transport.terminate = lambda: None
    voice.transport.stop = lambda: None
    return brain, voice, stt


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.asynccontextmanager
async def serving(brain):
    import uvicorn

    from src.web import deps
    from src.web.app import app

    deps.set_brain(brain)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    served = asyncio.create_task(server.serve())
    try:
        yield port
    finally:
        server.should_exit = True
        await served
        deps.set_brain(None)


class Caller:
    """The node half: commands in, events out."""

    def __init__(self, process: asyncio.subprocess.Process):
        self.process = process
        self.events: List[Dict[str, Any]] = []
        self.changed = asyncio.Event()
        self._reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        assert self.process.stdout is not None
        async for line in self.process.stdout:
            text = line.decode("utf-8", "replace").strip()
            if not text.startswith("{"):
                continue
            try:
                self.events.append(json.loads(text))
            except json.JSONDecodeError:
                continue
            self.changed.set()

    def send(self, command: Dict[str, Any]) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write((json.dumps(command) + "\n").encode())

    async def wait_for(self, match, since: int = 0, timeout: float = 20.0) -> Optional[Dict[str, Any]]:
        """The first event from index `since` on that `match` accepts, or None."""
        deadline = time.monotonic() + timeout
        seen = since
        while True:
            for event in self.events[seen:]:
                if match(event):
                    return event
            seen = len(self.events)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            self.changed.clear()
            if len(self.events) > seen:
                continue
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self.changed.wait(), remaining)

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            self.send({"cmd": "quit"})
            await asyncio.wait_for(self.process.wait(), 5)
        if self.process.returncode is None:
            self.process.kill()
        self._reader.cancel()


# the bot's tuning, as the engine would start it with this config: `--set
# skills.discord.early_stt_ms=0` then means what it does in a real call
BOT_TUNING = ("DUCK_THRESHOLD_MS", "INTERRUPT_THRESHOLD_MS", "EARLY_STT_MS")


async def start_caller(args, port: int, voice, workdir: Path) -> Caller:
    engine = voice.transport.subprocess_env("bench")
    env = dict(os.environ, BRAIN_API_URL=f"http://127.0.0.1:{port}",
               API_TOKEN=voice.transport.api_token, BEA_DATA_DIR=str(workdir / "data"))
    env.update({key: engine[key] for key in BOT_TUNING if key in engine})
    for key, value in (item.partition("=")[::2] for item in args.bot_env):
        env[key] = value
    process = await asyncio.create_subprocess_exec(
        "node", str(CALLER), "--corpus", str(args.corpus), "--scenario", args.scenario,
        "--mic", args.mic,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL if not args.verbose else None, env=env)
    return Caller(process)


# --- one run --------------------------------------------------------------------


def _percentile(values: List[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))]


async def run(args) -> Dict[str, Any]:
    meta = json.loads((args.corpus / f"{args.scenario}.json").read_text(encoding="utf-8"))
    wanted = (list(range(len(meta["turns"]))) if args.turns == "all"
              else [int(n) for n in args.turns.split(",")])
    workdir = Path(tempfile.mkdtemp(prefix="bea-call-bench-"))
    home = Path.cwd()
    rows: List[Dict[str, Any]] = []
    try:
        brain, voice, stt = build_brain(args, workdir)
        async with serving(brain) as port:
            await brain.start_skills()
            caller = await start_caller(args, port, voice, workdir)
            try:
                ready = await caller.wait_for(lambda e: e["e"] == "ready", timeout=20)
                if ready is None:
                    raise RuntimeError("the bot never reached the brain")
                # the room, for long enough that the detector knows what it sounds like
                await asyncio.sleep(1.5)
                for round_ in range(args.rounds):
                    for index in wanted:
                        rows.append(await one_turn(args, caller, voice, stt, meta, index, round_))
            finally:
                await caller.close()
                await brain.stop_skills()
                brain.shutdown()
    finally:
        os.chdir(home)
        shutil.rmtree(workdir, ignore_errors=True)
    return {"label": args.label, "scenario": args.scenario, "mic": args.mic,
            "providers": providers(args), "set": args.set, "rows": rows,
            "summary": summarize(rows)}


async def one_turn(args, caller: Caller, voice, stt, meta, index: int, round_: int) -> Dict[str, Any]:
    turn = meta["turns"][index]
    if isinstance(stt, ScriptedSTT):
        stt.expect(turn["text"], turn["end"] - turn["start"])
    clocked = len(voice.latency.recent)
    more, transcribed = voice.pieces.counts["more"], getattr(stt, "calls", 0)
    since = len(caller.events)
    caller.send({"cmd": "play", "turn": index})
    await caller.process.stdin.drain()

    length = turn["end"] - turn["start"]
    end = await caller.wait_for(lambda e: e["e"] == "speech_end", since, timeout=length + 10)
    if end is None:
        raise RuntimeError(f"turn {index} was never said")
    start = await caller.wait_for(lambda e: e["e"] == "speech_start", since, timeout=1)

    # her answer: the first line that starts playing after they have stopped
    def answers(event) -> bool:
        return event["e"] == "playing" and event["t"] >= end["t"]

    heard = await caller.wait_for(answers, since, timeout=args.patience)
    row: Dict[str, Any] = {
        "turn": index, "round": round_, "text": turn["text"],
        "seconds": round(length, 2), "longest_pause_ms": round(turn["longest_pause"] * 1000),
        "missed": heard is None,
    }
    if heard is not None:
        # a packet of silence is not something anybody hears
        voiced = await caller.wait_for(
            lambda e: e["e"] == "voice" and e.get("id") == heard.get("id"), since, timeout=5)
        row["opening_ms"] = round(voiced["after_ms"]) if voiced else 0
        row["first_sound_ms"] = round(heard["t"] - end["t"]) + row["opening_ms"]
        # she is done when the line she is saying is: only then does the next person talk
        await caller.wait_for(lambda e: e["e"] == "finished" and e["t"] >= heard["t"],
                              since, timeout=30)
    await asyncio.sleep(args.gap)

    events = caller.events[since:]
    started_at = start["t"] if start else end["t"]
    # a line she dropped at once because they went on is a word, not an answer
    gave_way = {e["id"] for e in events if e["e"] == "finished" and e["state"] == "stopped"
                and e["played_ms"] < GAVE_WAY_MS}
    row["gave_way"] = len(gave_way)
    lines = [e for e in events if e["e"] == "playing" and e.get("id") not in gave_way]
    row["talked_over"] = sum(1 for e in lines if started_at < e["t"] < end["t"])
    row["answers"] = len({e.get("id") for e in lines})
    row["turns_sent"] = sum(1 for e in events if e["e"] == "hearing" and e.get("state") == "sent")
    # pieces they went on after: a breath the turn was transcribed across
    row["breaths"] = voice.pieces.counts["more"] - more
    row["transcribed"] = getattr(stt, "calls", 0) - transcribed
    row["ducks"] = sum(1 for e in events if e["e"] == "duck")
    row["interrupts"] = sum(1 for e in events if e["e"] == "interrupt")
    sent = [e for e in events if e["e"] == "hearing" and e.get("state") == "sent"
            and e["t"] >= end["t"]]
    if sent:
        row["endpoint_ms"] = round(sent[0]["t"] - end["t"])
    recent = list(voice.latency.recent)[clocked:]
    if recent:
        row["stages"] = recent[-1].breakdown()
        row["clocked_ms"] = round(recent[-1].first_sound_ms)
    if args.verbose:
        print(json.dumps(row, ensure_ascii=False), file=sys.stderr)
    return row


def providers(args) -> Dict[str, Any]:
    return {"stt": "real" if args.stt == "real"
            else f"{args.stt_ms:.0f} ms, " + ("side by side" if args.stt_parallel else "one at a time"),
            "llm": "real" if args.llm == "real"
            else f"first token {args.llm_first_ms:.0f} ms, {args.llm_tps:.0f} tok/s"
                   + (", whole call at once" if args.llm_atomic else ", streamed"),
            "tts": "real" if args.tts == "real"
            else f"first part {args.tts_first_ms:.0f} ms, rtf {args.tts_rtf}"}


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    from src.core.skills.voice.latency import STAGES

    heard = [r["first_sound_ms"] for r in rows if "first_sound_ms" in r]
    summary: Dict[str, Any] = {
        "turns": len(rows),
        "missed": sum(r["missed"] for r in rows),
        "talked_over": sum(r["talked_over"] for r in rows),
        "answered_twice": sum(1 for r in rows if r["answers"] > 1),
        "turns_sent": sum(r["turns_sent"] for r in rows),
        "breaths": sum(r.get("breaths", 0) for r in rows),
        "transcribed": sum(r.get("transcribed", 0) for r in rows),
        "ducks": sum(r["ducks"] for r in rows),
        "gave_way": sum(r["gave_way"] for r in rows),
        "interrupts": sum(r["interrupts"] for r in rows),
    }
    if heard:
        summary["first_sound_p50"] = round(statistics.median(heard))
        summary["first_sound_p95"] = round(_percentile(heard, 0.95))
        summary["first_sound_max"] = max(heard)
    stages: Dict[str, int] = {}
    for stage in STAGES:
        values = [r["stages"][stage] for r in rows if stage in r.get("stages", {})]
        if values:
            stages[stage] = round(statistics.median(values))
    summary["stages_p50"] = stages
    return summary


def render(result: Dict[str, Any]) -> str:
    lines = [f"scenario {result['scenario']} ({result['mic']} mic)"
             + (f" - {result['label']}" if result["label"] else "")]
    lines += [f"  {name}: {what}" for name, what in result["providers"].items()]
    if result["set"]:
        lines.append(f"  set: {', '.join(result['set'])}")
    lines.append("")
    lines.append(f"{'turn':>4} {'len s':>6} {'pause':>6} | {'first voice':>11} | {'open':>4} | "
                 f"{'sent':>4} {'ans':>3} {'over':>4} | stages (ms)")
    for row in result["rows"]:
        stages = " ".join(f"{k} {v}" for k, v in row.get("stages", {}).items())
        first = f"{row['first_sound_ms']:>8} ms" if "first_sound_ms" in row else "     missed"
        lines.append(f"{row['turn']:>4} {row['seconds']:>6} {row['longest_pause_ms']:>6} | "
                     f"{first} | {row.get('opening_ms', 0):>4} | {row['turns_sent']:>4} {row['answers']:>3} "
                     f"{row['talked_over']:>4} | {stages}")
    s = result["summary"]
    lines.append("")
    if "first_sound_p50" in s:
        lines.append(f"first voice after they stopped: p50 {s['first_sound_p50']} ms, "
                     f"p95 {s['first_sound_p95']} ms, worst {s['first_sound_max']} ms "
                     f"({s['turns'] - s['missed']} of {s['turns']} turns)")
    lines.append(f"missed {s['missed']}, talked over {s['talked_over']}, "
                 f"answered twice {s['answered_twice']}, ducks {s['ducks']}, "
                 f"gave way {s['gave_way']}, interrupts {s['interrupts']}, turns sent {s['turns_sent']}, "
                 f"breaths {s['breaths']}, transcriptions {s['transcribed']}")
    if s["stages_p50"]:
        lines.append("stages p50: " + ", ".join(f"{k} {v}" for k, v in s["stages_p50"].items()))
    return "\n".join(lines)


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--corpus", type=Path, default=ROOT / "data" / "vad_bench")
    parser.add_argument("--scenario", default="clean")
    parser.add_argument("--mic", choices=("open", "gated"), default="open")
    parser.add_argument("--turns", default="all", help="which turns of the scenario, e.g. 1,3,5")
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--stt", choices=("scripted", "real"), default="scripted")
    parser.add_argument("--stt-ms", type=float, default=DEFAULTS["stt_ms"])
    parser.add_argument("--stt-parallel", action="store_true",
                        help="scripted transcriptions run side by side, as a remote one does; "
                             "by default they queue, as local whisper does")
    parser.add_argument("--llm", choices=("scripted", "real"), default="scripted")
    parser.add_argument("--tts", choices=("scripted", "real"), default="scripted")
    parser.add_argument("--llm-first-ms", type=float, default=DEFAULTS["llm_first_ms"])
    parser.add_argument("--llm-tps", type=float, default=DEFAULTS["llm_tps"])
    parser.add_argument("--llm-atomic", action="store_true",
                        help="the model hands the whole tool call over at once")
    parser.add_argument("--tts-first-ms", type=float, default=DEFAULTS["tts_first_ms"])
    parser.add_argument("--tts-rtf", type=float, default=DEFAULTS["tts_rtf"])
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                        help="a config value, dotted, e.g. consciousness.window=0")
    parser.add_argument("--bot-env", action="append", default=[], metavar="NAME=VALUE",
                        help="an environment variable for the bot")
    parser.add_argument("--gap", type=float, default=1.2,
                        help="seconds of quiet after her answer before the next turn")
    parser.add_argument("--patience", type=float, default=15.0,
                        help="seconds without an answer before a turn counts as missed")
    parser.add_argument("--label", default="")
    parser.add_argument("--json", default="", help="write every row here")
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse(argv)
    if not (args.corpus / f"{args.scenario}.pcm").exists():
        print(f"No corpus at {args.corpus}: run `uv run python tools/vad_bench/corpus.py` first.",
              file=sys.stderr)
        return 2
    if shutil.which("node") is None:
        print("The bot half needs node on the path.", file=sys.stderr)
        return 2
    json_path = Path(args.json).resolve() if args.json else None
    if "real" in (args.stt, args.llm, args.tts):
        from dotenv import load_dotenv

        # read before the brain moves into its own directory
        load_dotenv(ROOT / ".env")
    if not args.verbose:
        import logging

        logging.disable(logging.WARNING)
    result = asyncio.run(run(args))
    print(render(result))
    if json_path is not None:
        json_path.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
