"""Which part of her answer in a call is slow, said where the owner looks.

Every call turn already carries a stopwatch (`latency.py`). Read one at a time
it is a log line; read together, the last turns say which provider is the one
to change. This turns them into that sentence, and nothing here measures
anything itself.

A stage is called slow past `SLOW_MS`. Each limit is what a faster choice
measured on 2026-12-05 does comfortably (docs/performance.md): whisper
large-v3-turbo on an Apple GPU heard a turn in 577-582 ms, Edge with its
socket opened ahead made its first sound in 192-264 ms, and the quickest
OpenRouter model tried started its line in 576-708 ms. Past these, there is a
known way to be faster.
"""

import statistics
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional

from src.core.skills.voice.latency import MIND, STT, TTS, VoiceTurn
from src.modules.STT import mlx_engine
from src.modules.STT.factory import LOCAL

# how many of the latest turns are read: a call's worth, not the whole day
WINDOW = 20

SLOW_MS = {STT: 700, MIND: 1000, TTS: 500}

LABELS = {
    "heard": "end of turn",
    STT: "hearing",
    "gather": "gathering",
    "context": "briefing",
    MIND: "thinking",
    TTS: "voice",
    "floor": "waiting her turn",
    "transport": "to the call",
}


@dataclass(frozen=True)
class Engine:
    """What she is running on, as far as the advice needs to know."""

    stt_provider: str = ""
    stt_model: str = ""
    stt_device: str = ""
    gpu_whisper_here: bool = False
    llm_provider: str = ""
    model: str = ""
    reasoning: str = "off"
    openrouter_sort: str = ""
    tts_provider: str = ""


def _hearing(engine: Engine, ms: int) -> str:
    if engine.stt_provider == "faster_whisper":
        if engine.stt_device == "cpu" and engine.gpu_whisper_here:
            if engine.stt_model in mlx_engine.AUTO_MODELS:
                return ("Local whisper is running on the CPU. This Mac's GPU runs the same model "
                        "several times faster: set Device to Auto or Apple GPU in Settings → Engine.")
            return (f"Local whisper {engine.stt_model} takes {ms} ms on the CPU. On this Mac's GPU, "
                    "large-v3-turbo hears a turn in about 0.6 s with fewer mistakes: pick it as the "
                    "model in Settings → Engine, with Device on Auto.")
        if engine.stt_device == "cpu":
            return (f"Local whisper {engine.stt_model} takes {ms} ms on this CPU. A smaller model "
                    "(base) or a GPU hears faster.")
        return (f"Local whisper {engine.stt_model} takes {ms} ms on the {engine.stt_device}. "
                "A smaller model hears faster.")
    if engine.stt_provider in LOCAL:
        return (f"{engine.stt_provider} takes {ms} ms on this CPU: the machine is busy, or the turns "
                "are long.")
    return (f"The {engine.stt_provider} transcriber takes {ms} ms to answer: the delay is the "
            "service's, not this machine's.")


def _thinking(engine: Engine, ms: int) -> str:
    if (engine.reasoning or "off") != "off":
        return (f"Reasoning is {engine.reasoning}: the model thinks before every line. "
                "Set it to off in Settings → Engine.")
    if engine.llm_provider == "openrouter" and engine.openrouter_sort != "latency":
        return ("OpenRouter picks the host for this model by price. Set the OpenRouter host "
                "to Latency in Settings → Engine.")
    return (f"{engine.model or 'The model'} takes {ms} ms to start her line. A faster model "
            "or host would cut this.")


def _voice(engine: Engine, ms: int) -> str:
    if engine.tts_provider == "edge":
        return (f"Edge took {ms} ms to make her first sound: its service is slow right now, "
                "not this machine.")
    if engine.tts_provider in ("kokoro", "supertonic", "piper"):
        lighter = "" if engine.tts_provider == "piper" else " Piper is the lightest of the local voices."
        return (f"{engine.tts_provider.capitalize()} takes {ms} ms on this machine's CPU for her "
                f"first sound.{lighter}")
    return (f"The {engine.tts_provider} voice takes {ms} ms to answer: the delay is the "
            "server's, not this machine's.")


ADVICE = {STT: _hearing, MIND: _thinking, TTS: _voice}


def _p50(values: List[float]) -> int:
    return round(statistics.median(values)) if values else 0


def summary(turns: Iterable[VoiceTurn], engine: Engine) -> Dict[str, Any]:
    """The last call turns: their first sound, where it went, and what is slow."""
    recent = list(turns)[-WINDOW:]
    if not recent:
        return {"turns": 0}
    stages: List[Dict[str, Any]] = []
    order: List[str] = []
    for turn in recent:
        order.extend(stage for stage in turn.order if stage not in order)
    for stage in order:
        ms = _p50([turn.stages[stage] for turn in recent if stage in turn.stages])
        limit: Optional[int] = SLOW_MS.get(stage)
        stages.append({"stage": stage, "label": LABELS.get(stage, stage), "ms": ms,
                       "slow": limit is not None and ms > limit})
    slow = [{"stage": s["stage"], "label": s["label"], "ms": s["ms"],
             "advice": ADVICE[s["stage"]](engine, s["ms"])}
            for s in stages if s["slow"]]
    return {
        "turns": len(recent),
        "first_sound_ms": _p50([turn.first_sound_ms for turn in recent]),
        "stages": stages,
        "slow": slow,
    }
