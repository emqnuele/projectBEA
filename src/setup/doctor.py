"""`bea --doctor`: find out what is broken, and what to type to fix it.

The wizard runs once. Everything it set up can stop working afterwards — a key
expires, an audio device is unplugged, OBS is not open, a model is renamed by
its provider, someone edits the operating manual and removes the one line that
tells her how to speak. Until now the only thing between that and giving up was
a log file.

So: a fixed sequence of checks, each one small enough to name a single cause,
run in the order the pieces depend on each other and **stopped at the first
blocking failure**. There is no point testing the voice when there is no config
file, and a page of red is a page nobody reads. Every failure carries the exact
thing to do about it.

Checks are ordinary async functions returning a `Finding`, and they take the
config rather than a running brain: what breaks in the field is the machine and
its services, not the wiring — CI already assembles the brain on every push.
That is also what makes every one of them testable without a sound card, a key
or a network.
"""

import asyncio
import json
import os
import re
import shutil
import socket
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple, Union

from src.core import config as config_module
from src.core import language, paths
from src.core.agent.registry import BACKGROUND, MIND, looks_like_missing_tool_support
from src.core.config import SECRET_ENV_VARS, BrainConfig
from src.core.expression import outlets
from src.core.expression.tags import DIRECTIONS
from src.core.mind.operating import missing_tools
from src.core.presets import may_switch_scenes, switches_scenes
from src.core.redact import redact
from src.core.skills.speak import speaking_rules
from src.core.stage import clip_path, installed_clips

# the module itself is cheap; only the builders inside it import a backend
from src.modules.STT.factory import LOCAL as STT_LOCAL
from src.modules.STT.factory import OWN_ENDPOINT as STT_OWN_ENDPOINT
from src.modules.STT.providers import get as transcriber_named
from src.modules.tts.providers import for_config as voice_engine_of
from src.modules.tts.providers import get as voice_engine_named
from src.modules.tts.providers import warnings as voice_warnings
from src.utils import aio
from src.utils.text_match import overlap, plain

if TYPE_CHECKING:
    from src.core.skills.director.helix import Account

ENV_FILE = Path(paths.ENV_FILE)

# the built dashboard, which is also the page her 3D body is drawn on
DASHBOARD = Path(__file__).resolve().parents[1] / "web/frontend/dist/index.html"

# a line short enough to synthesise quickly and distinctive enough that hearing
# it back is evidence rather than a coincidence. Words, not numbers: whisper
# writes "one two three" back as "1, 2, 3" and a working install looked broken
TEST_LINE = "the quick brown fox"

# A line the configured language can actually be heard in. Synthesising English
# proved only that the engine was up: an English voice handed Japanese returns
# no audio at all, so the check that mattered was the one never run.
TEST_LINES = {
    "en": TEST_LINE,
    "it": "una bella giornata",
    "ja": "今日はいい天気ですね",
    "es": "un buen día",
    "fr": "une belle journée",
    "de": "ein schöner Tag",
    "pt": "um belo dia",
    "zh": "今天天气很好",
    "ko": "오늘 날씨가 좋네요",
}


def test_line(config: BrainConfig) -> str:
    """What to make her say, in the language she is configured for."""
    return TEST_LINES.get(language.resolve(config.language), TEST_LINE)

# where the dashboard listens unless it is told otherwise
DEFAULT_PORT = 8000

# how long a network call gets before the check counts it as down. A diagnostic
# that hangs on one cold provider is worse than one that says so.
# how much of what came back has to be the line she was made to say. Not all of
# it: a transcriber adding a comma or dropping a final vowel is not a fault.
EARS_HEARD_ENOUGH = 0.5

PROVIDER_CALL_TIMEOUT = 30.0
EARS_ROUND_TRIP_TIMEOUT = 60.0
# twitch, youtube and telegram are only asked who a token belongs to
SERVICE_TIMEOUT = 10.0
# a local transcriber's first run downloads a few hundred MB before it hears
# anything, and calling that a failure would be a lie about a working install
LOCAL_EARS_ROUND_TRIP_TIMEOUT = 900.0


@dataclass(frozen=True)
class Finding:
    """What one check found, and what to do if it is bad news.

    `blocking` is the difference between "nothing below this can work" and
    "this one thing will not". A missing config file stops the run; a missing
    Twitch channel does not.
    """

    ok: bool
    detail: str = ""
    fix: str = ""
    blocking: bool = True

    @property
    def stops(self) -> bool:
        return not self.ok and self.blocking


def passed(detail: str = "") -> Finding:
    return Finding(True, detail)


def failed(detail: str, fix: str = "", blocking: bool = True) -> Finding:
    return Finding(False, detail, fix, blocking)


def warned(detail: str, fix: str = "") -> Finding:
    return Finding(False, detail, fix, blocking=False)


# --- the checks --------------------------------------------------------------


async def check_python(config: BrainConfig) -> Finding:
    version = sys.version_info
    if not (3, 11) <= (version.major, version.minor) < (3, 14):
        return failed(
            f"Python {version.major}.{version.minor} — she needs >=3.11 and <3.14",
            "uv python install 3.12 && uv sync",
        )
    if not shutil.which("uv"):
        return warned("uv is not on PATH",
                      "Install it from https://docs.astral.sh/uv/ — everything "
                      "else in this project assumes it.")
    return passed(f"Python {version.major}.{version.minor}.{version.micro}")


async def check_config(config: BrainConfig) -> Finding:
    # read off the module rather than imported once: it is the same file the
    # engine reads, and the engine can be pointed at another one
    settings = Path(config_module.CONFIG_FILE)
    if not settings.is_file():
        return failed(f"{settings} is not there", "uv run bea --setup")
    try:
        json.loads(settings.read_text(encoding="utf-8"))
    except Exception as e:
        # the engine swallows a config it cannot read and runs on defaults,
        # which is exactly why it has to be caught here instead
        return failed(f"{settings} is not valid JSON ({e})",
                      "Back it up and run `uv run bea --setup`, or repair the "
                      "file by hand.")
    if not ENV_FILE.is_file():
        return warned(f"{ENV_FILE} is not there — every key is coming from the "
                      "environment instead",
                      "uv run bea --setup")
    return passed(f"{settings} and {ENV_FILE}")


async def check_keys(config: BrainConfig) -> Finding:
    """Every provider the pools actually name has what it needs on this machine."""
    from src.modules.llm.providers import PROVIDERS

    wanted = set()
    for role in (MIND, BACKGROUND):
        for entry in config.models.get(role) or []:
            # a bare model name rides on the default provider's key; only
            # `provider:model` names its own
            if ":" in str(entry):
                wanted.add(str(entry).split(":", 1)[0])
            else:
                wanted.add(config.llm_provider)
    if not wanted:
        wanted.add(config.llm_provider)

    unknown = sorted(name for name in wanted if name not in PROVIDERS)
    if unknown:
        return failed(f"unknown provider(s) {', '.join(unknown)}",
                      "Check `models` in config.json: a spec is `provider:model`.")

    speech = _speech_keys(config)
    missing = {name: _env_var(name) for name in wanted
               if PROVIDERS[name].needs_key and not _key_for(config, name)}
    missing.update(_keyless(config, speech))
    if missing:
        return failed(f"no key for {', '.join(sorted(missing))}",
                      f"Put {', '.join(sorted(set(missing.values())))} in {ENV_FILE}, "
                      f"or run `uv run bea --setup`.")

    homeless = [name for name in sorted(wanted)
                if PROVIDERS[name].url_field and not _url_for(config, name)]
    if homeless:
        fields = ", ".join(PROVIDERS[name].url_field for name in homeless)
        return failed(f"no endpoint url for {', '.join(homeless)}",
                      f"Set {fields} in config.json, or run `uv run bea --setup`.")

    spare = _keyless(config, _backup_keys(config))
    if spare:
        return warned(f"no key for {', '.join(sorted(spare))}, chosen as a backup",
                      f"Put {', '.join(sorted(set(spare.values())))} in {ENV_FILE}, or pick "
                      "another backup: this one cannot step in.")
    return passed(", ".join(sorted(wanted | set(speech))))


def _speech_keys(config: BrainConfig) -> Dict[str, str]:
    """What her voice and her ears are set to, when it wants a key: {name: config field}.

    An unknown transcriber is the stt factory's business, not a missing key.
    """
    out = {}
    if outlets.enabled(config):
        engine = voice_engine_of(config)
        if engine.needs_key:
            out[engine.id] = engine.key_field
    ears = transcriber_named(config.stt_provider)
    if ears is not None and ears.key_field and not ears.key_optional:
        out[ears.id] = ears.key_field
    return out


def _backup_keys(config: BrainConfig) -> Dict[str, str]:
    out = {}
    engine = voice_engine_named((config.voice or {}).get("backup"))
    if outlets.enabled(config) and engine is not None and engine.needs_key:
        out[engine.id] = engine.key_field
    ears = transcriber_named((config.hearing or {}).get("backup"))
    if config.stt_provider and ears is not None and ears.key_field and not ears.key_optional:
        out[ears.id] = ears.key_field
    return out


def _keyless(config: BrainConfig, wanted: Dict[str, str]) -> Dict[str, str]:
    """{name: environment variable} of those whose key is not set."""
    return {name: SECRET_ENV_VARS[field] for name, field in wanted.items()
            if not getattr(config, field, None)}


async def check_mind(config: BrainConfig) -> Finding:
    """She answers, and she can call a tool — which is how she speaks at all."""
    from src.core.agent.registry import ModelPoolError, ModelRegistry

    try:
        client = ModelRegistry(config).get(MIND)
    except ModelPoolError as e:
        return failed(str(e), "Check `models.mind` in config.json.")

    tool = [{"type": "function", "function": {
        "name": "answer", "description": "Answer the question.",
        "parameters": {"type": "object",
                       "properties": {"text": {"type": "string"}},
                       "required": ["text"]}}}]
    try:
        reply = await aio.wait_for(
            client.complete(
                [{"role": "user", "content": "Call answer with the text 'ok'."}],
                tools=tool),
            timeout=PROVIDER_CALL_TIMEOUT)
    except asyncio.TimeoutError:
        return failed("the mind did not answer in time",
                      "Check the key, the model id and whether the provider is up.")
    except Exception as e:
        if looks_like_missing_tool_support(e):
            return failed(
                f"{_model_of(client)} cannot call tools, so she can never speak",
                "Every model in `models.mind` needs tool calling. Swap it for one "
                "that has it — the docs list what works.")
        return failed(f"the mind did not answer ({e})",
                      "Check the key, the model id and whether the provider is up.")

    if not reply.tool_calls:
        return warned(
            f"{_model_of(client)} answered, but ignored the tool it was handed",
            "She speaks by calling `speak`. A model that will not call tools "
            "reliably will stand there in silence.")
    return passed(f"{_model_of(client)} answered and called a tool")


async def check_manual(config: BrainConfig) -> Finding:
    """The manual in force still explains the two things it has to."""
    from src.utils.prompts import load_text

    rules = load_text(config.operating_prompt_path) or load_text(config.system_prompt_path)
    if not rules:
        return warned(f"{config.operating_prompt_path} is empty or missing",
                      "She falls back to the built-in manual, which works — but "
                      "anything you wrote in that file is not being used.")

    speaks = outlets.enabled(config)
    expected = ["stay_silent"]
    if speaks:
        rules = f"{rules}\n{speaking_rules(config)}"
        expected.append("speak")
    missing = missing_tools(rules, expected)
    if missing:
        return failed(
            f"the operating manual never mentions {', '.join(missing)}",
            f"Add them back to {config.operating_prompt_path}, or delete the file "
            f"to fall back to the built-in manual.")

    if speaks and not any(f"<{kind}:" in rules for kind in DIRECTIONS):
        return warned(
            "the manual does not explain the direction she can write inline",
            f"Without it she never writes <{DIRECTIONS[0]}:…> or "
            f"<{DIRECTIONS[1]}:…>, so her face only changes once per line.")
    return passed("the manual names her tools and her direction")


async def check_speakers(config: BrainConfig) -> Finding:
    if not outlets.aloud(config):
        return passed("not used: she does not talk out loud on this machine")
    try:
        from src.core.expression.player import output_devices, resolve, selector_of
        devices = output_devices()
    except ImportError as e:
        return failed(f"no audio library on this machine ({e})",
                      "uv sync — and on Linux, install libportaudio2.")
    except Exception as e:
        return failed(f"no audio device could be listed ({e})",
                      "On Linux check that PulseAudio or PipeWire is running.")

    if not devices:
        return failed("this machine has no audio output at all",
                      "Plug something in, or run her with the stage backends only.")

    selector = selector_of(config)
    device = resolve(selector, devices)
    names = ", ".join(sorted({d["name"] for d in devices}))
    if device is None:
        fallback = resolve(None, devices)
        return warned(
            f"the audio output {selector!r} is not there; she speaks on "
            f"{fallback['name'] if fallback else 'another output'} instead",
            f"Plug it in, or pick one in Settings → Voice. Outputs now: {names}.")
    latency = f", about {device['latency_ms']} ms to the speaker" if device["latency_ms"] else ""
    if isinstance(selector, int):
        return warned(
            f"the audio output is picked by position ({selector}: {device['name']}{latency}); "
            "positions move whenever a monitor or a headset is plugged in",
            "Pick it by name in Settings → Voice, or set `audio_device` in config.json "
            "to the name (empty follows the system default).")
    how = "the system default" if selector is None else "by name"
    return passed(f"{device['name']} ({how}{latency})")


async def check_voice(config: BrainConfig) -> Finding:
    """She makes a sound. Nothing is played — this is about the engine."""
    if not outlets.enabled(config):
        return passed("not used: her voice is switched off")
    from src.modules.tts.factory import build_tts

    try:
        tts = await aio.wait_for(asyncio.to_thread(build_tts, config),
                                     timeout=PROVIDER_CALL_TIMEOUT)
    except asyncio.TimeoutError:
        return failed(f"the {config.tts_provider} voice could not be built in time",
                      _voice_fix(config))
    except Exception as e:
        return failed(f"the {config.tts_provider} voice could not be built ({e})",
                      "Check `tts_provider` and its settings in config.json.")

    line = test_line(config)
    try:
        audio, rate = await aio.wait_for(
            tts.generate_audio(line), timeout=PROVIDER_CALL_TIMEOUT)
    except asyncio.TimeoutError:
        return failed(f"{config.tts_provider} produced nothing in time", _voice_fix(config))
    except Exception as e:
        return failed(f"{config.tts_provider} produced nothing ({e})",
                      _voice_fix(config))

    seconds = (getattr(audio, "size", 0) or 0) / max(1, rate)
    trouble = _trouble(tts)
    if trouble:
        # a backup that spoke in its place would otherwise pass for it
        return failed(f"{config.tts_provider} {trouble}"
                      + ("; the backup voice spoke instead" if seconds > 0 else ""),
                      _voice_fix(config), blocking=seconds <= 0)
    if seconds <= 0:
        return failed(f"{config.tts_provider} answered with silence "
                      f"for {line!r}", _voice_fix(config))

    # built and audible, but not necessarily in the language she is set to
    mismatch = voice_warnings(config)
    if mismatch:
        return warned(f"{config.tts_provider} said {line!r} in {seconds:.1f}s, "
                      f"but {mismatch[0]}",
                      "Pick a voice in that language in Settings → Her voice.")
    return passed(f"{config.tts_provider} said {line!r} in {seconds:.1f}s")


async def check_weights(config: BrainConfig) -> Finding:
    """What she still has to download, and what she downloaded twice.

    Never blocking: every one of these arrives on first use anyway. It is here
    because "first use" means in the middle of a conversation, and because a
    wizard run before the cache layout was fixed left a few hundred megabytes
    in a folder nothing reads.
    """
    from src.modules.STT.faster_whisper_stt import stale_weights
    from src.setup.prefetch import DEFAULT_WHISPER_ROOT, plan

    root = config.faster_whisper_download_root or DEFAULT_WHISPER_ROOT
    stale = stale_weights(root)
    if stale:
        return warned(f"{root} holds {stale // 1_000_000} MB of whisper weights in a "
                      f"layout the engine does not read",
                      f"An earlier setup downloaded them beside the cache instead of "
                      f"into it, so they were fetched again. Delete the loose files "
                      f"directly in {root} — keep the models--* folder — and the space "
                      f"comes back.")

    waiting = plan(config)
    if waiting:
        return warned(f"{', '.join(job.label for job in waiting)} not downloaded yet "
                      f"(~{sum(job.megabytes for job in waiting)} MB)",
                      "uv run bea --setup fetches them with a progress bar. Otherwise "
                      "they arrive the first time she needs them, which is mid-sentence.")
    return passed("every model she loads from disk is already here")


async def check_ears(config: BrainConfig) -> Finding:
    """The round trip: she says a line, and the transcriber hears it back."""
    if not config.stt_provider:
        return warned("no transcriber is configured",
                      "She cannot hear voice input. Set `stt_provider` if you "
                      "want to talk to her rather than type.")

    budget = (LOCAL_EARS_ROUND_TRIP_TIMEOUT if config.stt_provider in STT_LOCAL
              else EARS_ROUND_TRIP_TIMEOUT)
    try:
        # one thread for the whole journey: build_stt can download a model and
        # the transcriber can hang, and either must be counted down, not waited on
        heard, trouble = await aio.wait_for(asyncio.to_thread(_round_trip, config),
                                       timeout=budget)
    except asyncio.TimeoutError:
        return failed(f"{config.stt_provider} did not answer in time",
                      _ears_fix(config))
    except Exception as e:
        return failed(f"{config.stt_provider} could not transcribe ({e})",
                      _ears_fix(config))

    line = test_line(config)
    if trouble:
        return failed(f"{config.stt_provider} {trouble}"
                      + ("; the backup transcriber heard it instead" if heard else ""),
                      _ears_fix(config), blocking=not heard)
    if not heard:
        return failed(f"{config.stt_provider} heard nothing at all",
                      _ears_fix(config))
    # compared as text rather than as words: half the languages this line comes
    # in are written without spaces, and the old word-set comparison scored
    # every one of them zero
    if overlap(plain(heard), plain(line)) < EARS_HEARD_ENOUGH:
        return warned(f"it heard {heard!r} instead of {line!r}",
                      "Not necessarily wrong — but a different STT model may "
                      "serve you better.")
    return passed(f"{config.stt_provider} heard {heard.strip()!r}")


def _round_trip(config: BrainConfig) -> Tuple[str, str]:
    """The ears check's sync body: build both sides, say a line, hear it back.

    What was heard, and what went wrong with the transcriber if anything did.

    In the language she is configured for, which is the whole point of the
    check. Saying an english line and hearing it back proved only that the two
    engines were alive: an install pinned to the wrong language passed this
    exactly as cleanly as a working one, which is how a transcriber that turned
    every italian sentence into english went unnoticed.
    """
    from src.modules.STT.factory import build_stt
    from src.modules.tts.factory import build_tts

    stt = build_stt(config)
    audio, rate = asyncio.run(build_tts(config).generate_audio(test_line(config)))
    heard = _transcribe(stt, audio, rate, _heard_as(config))
    # a local one keeps the reason it moved to the cpu, where it hears perfectly well
    works = bool(heard) and config.stt_provider in STT_LOCAL
    return heard, "" if works else _trouble(stt)


def _trouble(speech: Any) -> str:
    """Why the engine inside her voice or her ears failed the last line, or empty.

    The engines swallow their errors so that she carries on, which makes a
    refused key and a cable that is out look like the same silence.
    """
    why = str(getattr(getattr(speech, "engine", None), "last_error", "") or "")
    if not why:
        return ""
    status = re.match(r"(\d{3}): ", why)
    if status is None:
        if re.search(r"ConnectionPool|Connection aborted|timed out", why):
            return "could not be reached: this is the network, not the key"
        return f"failed ({redact(why)[:200]})"
    code = status.group(1)
    # elevenlabs says 401 for an empty account too, and google 400 for a bad key
    if code in ("402", "429") or "quota_exceeded" in why:
        return f"is out of credit or over its limit (HTTP {code})"
    if code in ("401", "403") or "API key not valid" in why:
        return f"refused the key (HTTP {code})"
    return f"refused the request ({redact(why)[:200]})"


def _heard_as(config: BrainConfig) -> Optional[str]:
    """The language to transcribe the test line in, when the pin would lie.

    The line is in the language she speaks; hearing can be pinned to another.
    Transcribing it under that pin fails a transcriber that works.
    """
    pinned = language.whisper_code(config.stt_language)
    spoken = language.resolve(config.language)
    if pinned is None or pinned == spoken:
        return None
    # an unpinned voice says the english line
    return spoken if spoken != language.AUTO else "en"


async def check_memory(config: BrainConfig) -> Finding:
    """The database opens, and the embedding model is actually on disk."""
    from src.core.memory.store import MemoryStore

    cfg = config.skills.get("memory", {})
    try:
        store = MemoryStore(cfg.get("db_path", "data/bea.db"))
    except Exception as e:
        return failed(f"her memory will not open ({e})",
                      "Check that `skills.memory.db_path` is writable.")
    store.close()

    try:
        from src.core.memory.embedder import FastEmbedEmbedder
        embedder = FastEmbedEmbedder(cfg.get("embedding_model"),
                                     cfg.get("embedding_cache_dir"))
        await aio.wait_for(
            asyncio.to_thread(embedder.embed, ["a line to embed"]),
            timeout=PROVIDER_CALL_TIMEOUT)
    except asyncio.TimeoutError:
        return warned("the embedding model did not answer in time",
                      "An offline model that hangs will cost her recall. Check "
                      "`skills.memory.embedding_model` and its cache.")
    except Exception as e:
        return warned(f"the embedding model is not usable ({e})",
                      "She keeps her people and her hot facts; she loses recall "
                      "and lands every invented mood on `neutral`.")
    return passed("the database opens and the embedder answers")


async def check_perf(config: BrainConfig) -> Finding:
    """What the hot paths run on, and what one recall costs here.

    Pure visibility: it never blocks the run, it just says the numbers out
    loud. Everything slow happens on a worker thread — opening the store,
    loading the embedder and the timed recall itself.
    """
    try:
        detail = await aio.wait_for(
            asyncio.to_thread(_collect_perf, config),
            timeout=PROVIDER_CALL_TIMEOUT)
    except asyncio.TimeoutError:
        return warned("measuring recall took too long",
                      "Recall may be slow on this machine. See docs/performance.md.")
    if detail is None:
        return warned("her memory will not open, so there is nothing to measure",
                      "Check that `skills.memory.db_path` is writable.")
    return passed(detail)


def _collect_perf(config: BrainConfig) -> Optional[str]:
    """The perf line, built off the loop. None when the store will not open."""
    from src.core import perf as perf_module
    from src.core.memory.store import MemoryStore

    cfg = config.skills.get("memory", {}) or {}
    try:
        store = MemoryStore(cfg.get("db_path", "data/bea.db"))
    except Exception:
        return None
    try:
        if store.db.vec_enabled:
            row = store.db.query_one(
                "SELECT value FROM memory_meta WHERE key = 'vec_schema'")
            schema = (row["value"] if row else "?").split(":")[0]
            vec = f"on(schema={schema})"
        else:
            vec = "off"
        try:
            memories = store.db.scalar("SELECT COUNT(*) FROM memories")
        except Exception:
            memories = "?"
        recall = _time_recall(store, cfg)
        whisper = (f"{config.faster_whisper_device or 'auto'}"
                   f"/{config.faster_whisper_compute_type or 'auto'}")
        line = perf_module.describe(
            vec=vec, providers=perf_module.onnx_providers(),
            threads=perf_module.physical_cores(),
            whisper=whisper, memories=memories)
        if not perf_module.perf_enabled():
            line += " perf=off"
        return line + (f" recall={recall:.1f}ms" if recall is not None
                       else " recall=n/a")
    finally:
        store.close()


def _time_recall(store, cfg) -> Optional[float]:
    """One recall, timed. None when there is no embedder to recall with."""
    import time

    try:
        from src.core.memory.embedder import FastEmbedEmbedder
        from src.core.memory.rag import Rag

        rag = Rag(store.db, FastEmbedEmbedder(cfg.get("embedding_model"),
                                             cfg.get("embedding_cache_dir")))
        start = time.perf_counter()
        rag.recall_split("the quick brown fox", scope="diary", k=5)
        return (time.perf_counter() - start) * 1e3
    except Exception:
        return None


async def check_stage(config: BrainConfig) -> Finding:
    """Whatever backend she is set to, the things it needs are there."""
    stage = config.stage or {}
    backend = stage.get("avatar_backend", "png")

    if backend == "png":
        missing = [f"{mood}/{state}"
                   for mood, slots in (config.avatar_map or {}).items()
                   for state, path in (slots or {}).items()
                   if path and not Path(path).is_file()]
        if missing:
            return failed(f"{len(missing)} avatar image(s) are not on disk: "
                          f"{', '.join(missing[:4])}",
                          "Fix the paths in `avatar_map`, or point `png_dir` at "
                          "the folder they are actually in.")
        return passed("every configured avatar image is on disk")

    if backend == "model":
        raw = stage.get("model_path") or ""
        if not raw:
            return failed("the 3D body has no model",
                          "uv run python tools/fetch_model.py — or download one in the dashboard "
                          "(Settings → Stream → Library), or set `stage.model_path` to your own .vrm.")
        if not Path(raw).is_file():
            return failed(f"{raw} is not on disk",
                          "uv run python tools/fetch_model.py — or pick another model in the "
                          "dashboard's library, or correct `stage.model_path`.")
        clips = installed_clips(config)
        from src.modules.avatar.vrm_file import describe
        try:
            info = describe(Path(raw))
        except (OSError, ValueError) as e:
            return failed(f"{Path(raw).name} cannot be read: {e}", "Export it again as VRM 1.0 or 0.x.")
        if "aa" not in info.get("visemes", []):
            return warned(f"{Path(raw).name} has no 'aa' mouth shape: her mouth will not move",
                          "Use a model with the standard visemes, or add them in VRoid Studio or Blender.")
        idle = str(stage.get("idle_clip") or "").strip()
        if idle and clip_path(config, idle) is None:
            return warned(f"the idle clip {idle!r} is not installed: she stands in a still pose instead",
                          "uv run python tools/fetch_model.py fetches idle_loop, or pick another "
                          "idle motion in the dashboard.")
        return passed(f"{Path(raw).name}, {len(clips)} behaviour(s) installed")

    if backend == "vtube_studio":
        host = stage.get("vts_host") or "127.0.0.1"
        port = int(stage.get("vts_port") or 8001)
        if not _reachable(host, port):
            return failed(f"nothing is listening on {host}:{port}",
                          "Open VTube Studio and turn on its plugin API "
                          "(Settings → the plug icon).")
        return passed(f"VTube Studio answers on {host}:{port}")

    return warned(f"unknown avatar backend {backend!r}",
                  "Set `stage.avatar_backend` to png, model or vtube_studio.")


async def check_discord(config: BrainConfig) -> Finding:
    """The bot she talks through: node, its packages, and a token to log in with.

    Checked because it is where her voice is mostly used and because it is the
    one part of her that is not python — so it fails in ways nothing else does,
    and it fails silently: the capability simply never comes up.
    """
    discord = config.skills.get("discord", {}) or {}
    if not discord.get("enabled", False):
        return passed("not enabled")

    if not os.environ.get("DISCORD_TOKEN"):
        return failed("the discord skill is on and DISCORD_TOKEN is not set",
                      "Put DISCORD_TOKEN=… in .env — the bot's token from "
                      "discord.com/developers, not an application id.",
                      blocking=False)

    if shutil.which("node") is None:
        return failed("the bot is a node program and node is not installed",
                      "Install node 20 or newer from https://nodejs.org, then "
                      "`uv run bea --install-node`.", blocking=False)

    bot = Path("src/core/skills/voice/bot")
    if not (bot / "node_modules" / "@discordjs" / "voice").is_dir():
        return failed("the bot's packages have never been installed",
                      "uv run bea --install-node", blocking=False)

    return passed("node, the bot's packages and a token are all in place")


async def check_twitch(config: BrainConfig) -> Finding:
    """The chat she reads, and the account she writes in it with if there is one."""
    twitch = config.skills.get("twitch", {}) or {}
    if not twitch.get("enabled", False):
        return passed("not enabled")

    channel = str(twitch.get("channel", "") or "").lstrip("#").lower()
    if not re.fullmatch(r"[a-z0-9_]+", channel):
        return warned(f"{channel!r} is not a channel name" if channel
                      else "the twitch skill is on and no channel is set",
                      "Set `skills.twitch.channel` to the name at the end of the channel's "
                      "address: `bea` for twitch.tv/bea.")

    token = _skill_secret(config, "twitch.oauth_token")
    if not token:
        return passed(f"#{channel}, only to read: writing needs TWITCH_OAUTH_TOKEN")

    again = ("Make a new one signed in as the account she writes with, and put it in .env as "
             "TWITCH_OAUTH_TOKEN: docs/skills/twitch.md says how. Leave it empty and she still reads.")
    account = await _twitch_account(token, "TWITCH_OAUTH_TOKEN", again)
    if isinstance(account, Finding):
        return account

    nick = str(twitch.get("nick", "") or "").strip().lower()
    if nick != account.login.lower():
        return warned(f"TWITCH_OAUTH_TOKEN belongs to {account.login}, and `nick` is "
                      f"{nick or 'empty'}",
                      f"Set `skills.twitch.nick` to {account.login}, or make a token signed in "
                      "as the account you meant: docs/skills/twitch.md says how.")
    missing = sorted({"chat:read", "chat:edit"} - account.scopes)
    if missing:
        return warned(f"TWITCH_OAUTH_TOKEN was made without {' and '.join(missing)}", again)
    return passed(f"#{channel}, writing as {account.login}")


async def check_youtube(config: BrainConfig) -> Finding:
    """The channel is there, and the account she writes with still lets her in."""
    from src.core.skills.youtube import parse

    youtube = config.skills.get("youtube", {}) or {}
    if not youtube.get("enabled", False):
        return passed("not enabled")

    channel = str(youtube.get("channel", "") or "").strip()
    kind = parse.locate(channel)[0]
    if not kind:
        return warned(f"{channel!r} is not a channel or a link to a stream" if channel
                      else "the youtube skill is on and no channel is set",
                      "Set `skills.youtube.channel` to a handle like @bea, or to a link to the "
                      "channel or the stream.")

    found = await _youtube_channel(channel, kind)
    if not found.ok:
        return found

    credentials = {"skills.youtube.client_id": str(youtube.get("client_id", "") or "").strip(),
                   "YOUTUBE_CLIENT_SECRET": _skill_secret(config, "youtube.client_secret"),
                   "YOUTUBE_REFRESH_TOKEN": _skill_secret(config, "youtube.refresh_token")}
    if not any(credentials.values()):
        return passed(f"{found.detail}, only to read: writing needs a Google account")
    missing = [name for name, value in credentials.items() if not value]
    if missing:
        return warned(f"writing needs {' and '.join(missing)} too",
                      "The client id goes in config.json and the other two in .env: "
                      "docs/skills/youtube.md says where each comes from. With none of them "
                      "she only reads.")
    refused = await _youtube_account(*credentials.values())
    return refused or passed(f"{found.detail}, and she can write there")


async def _youtube_channel(channel: str, kind: str) -> Finding:
    import aiohttp

    from src.core.skills.youtube.live import LiveChat, NoChat

    async def ignore(_item) -> None:
        return None

    try:
        video = await aio.wait_for(LiveChat(lambda: channel, ignore).look(), SERVICE_TIMEOUT)
    except NoChat as e:
        return warned(str(e).rstrip("."),
                      "This link is good for one stream only: set `skills.youtube.channel` to "
                      "the channel, or to the link of the next stream." if kind == "video" else
                      "Copy the handle from the channel's page into `skills.youtube.channel`. "
                      "If the stream is on, check that its chat is too.")
    except (aiohttp.ClientError, TimeoutError):
        return _unreachable("YouTube")
    except ConnectionError as e:
        return warned(f"YouTube would not show the channel ({e})",
                      "It is busy, or it is turning this address away: try again later.")
    return passed(f"{channel} is live" if video else f"{channel} is there, not live right now")


async def _youtube_account(client_id: str, secret: str, refresh_token: str) -> Optional[Finding]:
    """What is wrong with the account she writes with, or None."""
    import aiohttp

    from src.core.skills.youtube.api import ChatWriter, Refused

    writer = ChatWriter(client_id, secret, refresh_token)
    try:
        await aio.wait_for(writer.sign_in(), SERVICE_TIMEOUT)
    except Refused as e:
        if e.reason == "invalid_client":
            fix = ("Copy `skills.youtube.client_id` and YOUTUBE_CLIENT_SECRET again, from the "
                   "same client in the Google Cloud console.")
        elif e.reason.startswith("HTTP 5"):
            fix = "This is Google's trouble, not the token's: try again later."
        else:
            fix = ("Make a new YOUTUBE_REFRESH_TOKEN and put it in .env: docs/skills/youtube.md "
                   "says how. Without one she only reads.")
        return warned(f"Google refused the account she writes with: {redact(str(e))}", fix)
    except (aiohttp.ClientError, TimeoutError):
        return _unreachable("Google")
    except ValueError:
        return warned("Google's answer about the account she writes with made no sense",
                      "Try again later, and check that no proxy is answering in its place.")
    finally:
        await writer.close()
    return None


async def check_director(config: BrainConfig) -> Finding:
    """The broadcaster's token, and what it lets her do of what is switched on."""
    director = config.skills.get("director", {}) or {}
    if not director.get("enabled", False):
        return passed("not enabled")

    from src.core.skills.director.helix import CLIPS, POLLS, PREDICTIONS
    from src.core.skills.director.surface import EXPIRES_SOON

    wanted = {scope: name for scope, name in
              ((POLLS, "polls"), (PREDICTIONS, "predictions"), (CLIPS, "clips"))
              if director.get(name, True)}
    affiliates_only = [name for scope, name in wanted.items() if scope != CLIPS]
    token = _skill_secret(config, "director.broadcaster_token")
    if not token:
        left = [what for on, what in ((switches_scenes(config), "changes scene"),
                                      (director.get("clips", True),
                                       "saves clips with its replay buffer")) if on]
        obs = (f"With OBS connected she still {' and '.join(left)}." if left
               else "Nothing that works with OBS alone is switched on.")
        if not affiliates_only:
            return _no_scene(config) or passed(f"no Twitch token. {obs}")
        return warned(f"no TWITCH_BROADCASTER_TOKEN, so no {' and no '.join(affiliates_only)}",
                      f"{obs} For the rest put TWITCH_BROADCASTER_TOKEN=… in .env "
                      f"(docs/skills/director.md says how to make it), or switch "
                      f"{' and '.join(affiliates_only)} off.")

    again = ("Make a new one signed in as the account that streams, and put it in .env as "
             "TWITCH_BROADCASTER_TOKEN: docs/skills/director.md says how.")
    account = await _twitch_account(token, "TWITCH_BROADCASTER_TOKEN", again)
    if isinstance(account, Finding):
        return account

    if 0 < account.expires_in < EXPIRES_SOON:
        days = account.expires_in / 86400
        return warned("TWITCH_BROADCASTER_TOKEN stops working in "
                      + (f"{days:.0f} day(s)" if days >= 1 else "less than a day"), again)
    # a scope for what the channel cannot have anyway is not worth a new token
    missing = [scope for scope in wanted
               if scope not in account.scopes and (scope == CLIPS or account.monetized)]
    if missing:
        return warned(f"TWITCH_BROADCASTER_TOKEN was made without {', '.join(missing)}, so "
                      f"{', '.join(wanted[scope] for scope in missing)} will not work on Twitch",
                      f"{again} Or switch off what you do not want.")
    if affiliates_only and not account.monetized:
        return warned(f"{account.login} is not an affiliate or a partner, and Twitch gives "
                      f"{' and '.join(affiliates_only)} to nobody else",
                      f"Switch {' and '.join(affiliates_only)} off until it is. The rest works.")
    return _no_scene(config) or passed(
        f"signed in as {account.login}, for "
        f"{', '.join(wanted.values()) or 'nothing that is switched on'}")


def _no_scene(config: BrainConfig) -> Optional[Finding]:
    if (not getattr(config, "obs_enabled", True) or not may_switch_scenes(config)
            or switches_scenes(config)):
        return None
    return warned("no scene is chosen, so she cannot change scene",
                  "Choose the ones she may put on air in Settings, Director, or switch "
                  "`switch_scenes` off.")


async def check_telegram(config: BrainConfig) -> Finding:
    """The bot's token is there, and Telegram knows the bot."""
    telegram = config.skills.get("telegram", {}) or {}
    if not telegram.get("enabled", False):
        return passed("not enabled")

    token = _skill_secret(config, "telegram.token")
    if not token:
        return warned("the telegram skill is on and TELEGRAM_TOKEN is not set",
                      "Put TELEGRAM_TOKEN=… in .env: the token @BotFather gave you with the bot.")

    from telegram import Bot
    from telegram.error import InvalidToken, NetworkError, TelegramError

    async def sign_in() -> str:
        async with Bot(token) as bot:
            return bot.username

    # none of these errors is repeated: the library writes the token inside them
    try:
        name = await aio.wait_for(sign_in(), SERVICE_TIMEOUT)
    except InvalidToken:
        return warned("Telegram refused TELEGRAM_TOKEN",
                      "Open @BotFather, /mybots, pick the bot, API Token, and put that one in .env.")
    except (NetworkError, TimeoutError):
        return _unreachable("Telegram")
    except TelegramError as e:
        return warned(f"Telegram would not say whose token this is ({type(e).__name__})",
                      "Try again in a few minutes.")
    return passed(f"signed in as @{name}")


async def _twitch_account(token: str, variable: str, again: str) -> "Union[Account, Finding]":
    """Whose token it is, or what is wrong with it."""
    from src.core.skills.director.helix import Helix, HelixError

    helix = Helix(token)
    try:
        return await aio.wait_for(helix.sign_in(), SERVICE_TIMEOUT)
    except TimeoutError:
        return _unreachable("Twitch")
    except HelixError as e:
        if e.status == 0:
            return _unreachable("Twitch")
        if e.status == 401:
            return warned(f"Twitch refused {variable}: it expired, was revoked, or is not "
                          "an account's token", again)
        return warned(f"Twitch would not say whose {variable} is (HTTP {e.status})",
                      "This is Twitch's trouble, not the token's: try again later.")
    finally:
        await helix.close()


def _unreachable(service: str) -> Finding:
    return warned(f"{service} did not answer: this is the network, not what you configured",
                  "Check this machine's connection, and any firewall or proxy, then run this again.")


def _skill_secret(config: BrainConfig, path: str) -> str:
    """A skill's secret, from where the skill itself reads it."""
    skill, _, name = path.partition(".")
    return (os.getenv(SECRET_ENV_VARS[path], "")
            or str((config.skills.get(skill) or {}).get(name, "") or ""))


async def check_obs(config: BrainConfig) -> Finding:
    """Only asked when a backend she is actually using needs it."""
    from src.setup.wizard import needs_obs

    stage = config.stage or {}
    if not needs_obs(stage.get("avatar_backend", "png"),
                     stage.get("caption_backend", "obs"),
                     stage.get("png_render", "obs")):
        return passed("not needed by the backends she is set to")

    if not _reachable(config.obs_host, config.obs_port):
        return failed(f"nothing is listening on {config.obs_host}:{config.obs_port}",
                      "Open OBS, then Tools → WebSocket Server Settings → Enable.")
    return passed(f"OBS answers on {config.obs_host}:{config.obs_port}")


async def check_dashboard(config: BrainConfig, serving: bool = False) -> Finding:
    """The page is built, and something is not already sitting on her port."""
    stage = config.stage or {}
    needs_page = (stage.get("avatar_backend") == "model"
                  or (stage.get("avatar_backend") == "png" and stage.get("png_render") == "stage")
                  or stage.get("caption_backend") == "stage")

    if not DASHBOARD.is_file():
        if needs_page:
            return failed("the dashboard has never been built, and her stage needs it",
                          "uv run bea --install-node")
        return warned("the dashboard has never been built",
                      "uv run bea --install-node — the engine runs without it, the web "
                      "interface does not.")

    if serving:
        return passed("built, and being served right now")
    if _reachable("127.0.0.1", DEFAULT_PORT):
        return warned(f"something is already listening on {DEFAULT_PORT}",
                      "Either that is her, already running, or something else "
                      "has the port. `uv run bea --web --port <other>` moves her.")
    return passed(f"built, and port {DEFAULT_PORT} is free")


async def check_updates(config: BrainConfig) -> Finding:
    """Whether `bea --update` will work here, which is not whether she will.

    Nothing in the engine shells out to git — she runs perfectly without it —
    so this can never block. It exists because the failure is otherwise
    invisible: the update button is simply absent, and a missing button
    explains nothing.
    """
    from src.core.update import supported

    reason = supported()
    if not reason:
        return passed("`uv run bea --update` will work here")

    if "Docker" in reason:
        return passed("in Docker: `make docker-update` on the host updates her")

    if "git is not installed" in reason:
        return warned(reason, "Install git, then `uv run bea --update` keeps your "
                              "prompts, "
                              "config and memory across a new version:\n" + _git_install_hint())

    return warned(reason, "She runs fine. `uv run bea --update` will not work — "
                          "reinstall with "
                          "`git clone` if you want in-place updates.")


def _git_install_hint() -> str:
    if sys.platform == "darwin":
        return "  brew install git   (or: xcode-select --install)"
    if sys.platform == "win32":
        return "  winget install --id Git.Git -e"
    return "  sudo apt install git   (or your distribution's package manager)"


CHECKS: List[Tuple[str, Callable]] = [
    ("Python and uv", check_python),
    ("Config and secrets", check_config),
    ("API keys", check_keys),
    ("The mind", check_mind),
    ("The operating manual", check_manual),
    ("Audio output", check_speakers),
    ("Her voice", check_voice),
    ("Local weights", check_weights),
    ("Her ears", check_ears),
    ("Her memory", check_memory),
    ("Performance", check_perf),
    ("Her body", check_stage),
    ("OBS", check_obs),
    ("Discord", check_discord),
    ("Telegram", check_telegram),
    ("Twitch chat", check_twitch),
    ("YouTube chat", check_youtube),
    ("Stream director", check_director),
    ("The dashboard", check_dashboard),
    ("Updates", check_updates),
]


# --- running them ------------------------------------------------------------


async def diagnose(config: BrainConfig, report=None,
                   serving: bool = False) -> List[Tuple[str, Finding]]:
    """Runs the checks in order, stopping at the first blocking failure.

    `report` is called with each `(title, finding)` as it lands, so a terminal
    shows progress instead of nothing for the twenty seconds this takes. It is
    optional so the whole thing can be run and asserted on without one.
    `serving` says the dashboard itself asked, so her port is taken by her.
    """
    found: List[Tuple[str, Finding]] = []
    for title, check in CHECKS:
        try:
            finding = await (check(config, serving=True) if serving and check is check_dashboard
                             else check(config))
        except Exception as e:
            # a check that falls over is itself a finding, and never the end of
            # the run: the one after it may be the one that explains why
            finding = warned(f"this check could not run ({e})")
        # a provider may quote the key back in its error
        finding = replace(finding, detail=redact(finding.detail), fix=redact(finding.fix))
        found.append((title, finding))
        if report:
            report(title, finding)
        if finding.stops:
            break
    return found


def run_doctor(config=None, console=None) -> int:
    """The command. Returns a shell exit code: 0 when nothing is blocking."""
    import warnings

    from rich.console import Console

    from src.utils.logger import quieten

    # the findings are the output; the engine's own commentary is not
    quieten()
    warnings.filterwarnings("ignore")

    console = console or Console()
    config = config or BrainConfig()

    from src.setup import banner

    banner.show(console, "Checking this machine.")
    console.rule(style="dim")
    console.print()

    found = asyncio.run(_diagnose_alone(config, report=lambda t, f: _print(console, t, f)))
    return _verdict(console, found)


async def _diagnose_alone(config: BrainConfig, report=None) -> List[Tuple[str, Finding]]:
    """`diagnose` on a loop of its own, which takes its model connections with it."""
    from src.modules.llm.base import close_sessions

    try:
        return await diagnose(config, report=report)
    finally:
        await close_sessions()


def _print(console, title: str, finding: Finding) -> None:
    mark = "[green]✓[/green]" if finding.ok else (
        "[red]✗[/red]" if finding.blocking else "[yellow]![/yellow]")
    console.print(f"  {mark} [bold]{title}[/bold]"
                  + (f"  [dim]{finding.detail}[/dim]" if finding.detail else ""))
    if not finding.ok and finding.fix:
        for line in finding.fix.splitlines():
            console.print(f"      [cyan]{line}[/cyan]")


def _verdict(console, found: List[Tuple[str, Finding]]) -> int:
    console.print()
    blocking = [title for title, finding in found if finding.stops]
    warnings = [title for title, finding in found
                if not finding.ok and not finding.blocking]

    if blocking:
        skipped = len(CHECKS) - len(found)
        console.print(f"  [red]{blocking[0]} is in the way.[/red] Fix it and run "
                      f"this again"
                      + (f" — {skipped} check(s) below it never ran." if skipped else "."))
        return 1
    if warnings:
        console.print(f"  [yellow]She will run.[/yellow] {len(warnings)} thing(s) "
                      f"will not work as well as they could: "
                      f"{', '.join(warnings).lower()}.")
        return 0
    console.print("  [green]Everything checks out.[/green]")
    return 0


# --- small helpers -----------------------------------------------------------


def _env_var(provider: str) -> str:
    from src.modules.llm.providers import PROVIDERS

    preset = PROVIDERS.get(provider)
    if preset is not None:
        return preset.env_var
    return f"{provider.upper()}_API_KEY"


def _key_for(config: BrainConfig, provider: str) -> Optional[str]:
    from src.modules.llm.providers import PROVIDERS

    preset = PROVIDERS.get(provider)
    field = preset.key_field if preset is not None else f"{provider}_key"
    return getattr(config, field, None) or os.getenv(_env_var(provider))


def _url_for(config: BrainConfig, provider: str) -> str:
    """The endpoint url a provider resolves to, mirroring the factory.

    A configured url wins; otherwise the fixed one. Empty exactly when the
    factory would refuse to build the client.
    """
    from src.modules.llm.providers import PROVIDERS

    preset = PROVIDERS.get(provider)
    if preset is None:
        return ""
    if preset.url_field:
        configured = (getattr(config, preset.url_field, None) or "").strip()
        return configured or preset.base_url
    return preset.base_url


def _model_of(client) -> str:
    name = getattr(client, "model_name", "")
    if name:
        return name
    pool = getattr(client, "clients", None)
    return getattr(pool[0], "model_name", "the mind") if pool else "the mind"


def _ears_fix(config: BrainConfig) -> str:
    if config.stt_provider in STT_LOCAL and config.stt_provider != "faster_whisper":
        return ("Check that data/models is writable and huggingface.co is reachable: the first run "
                "downloads the weights.")
    if config.stt_provider in STT_LOCAL:
        from src.modules.STT.faster_whisper_stt import device_advice

        return (f"Check `stt_model` in config.json is a whisper size it knows "
                f"(tiny, base, small, medium, large-v3, large-v3-turbo), and that "
                f"{config.faster_whisper_download_root or 'the model cache'} is "
                f"writable — the first run downloads the weights. "
                f"{device_advice()}")
    if config.stt_provider in STT_OWN_ENDPOINT:
        return ("Check `stt_compat_base_url` (it ends in /v1), `stt_model` and "
                "STT_COMPAT_API_KEY if the server wants one.")
    row = transcriber_named(config.stt_provider)
    key = SECRET_ENV_VARS[row.key_field] if row is not None and row.key_field else "its key"
    return (f"Check {key} in .env, the credit left on it, `stt_model` in config.json, and "
            "this machine's connection.")


def _voice_fix(config: BrainConfig) -> str:
    if config.tts_provider == "kokoro":
        from src.modules.tts.kokoro_tts_wrapper import placed

        return (f"Delete {placed(config.kokoro_model)} and {placed(config.kokoro_voices_file)} "
                "and check internet access to github releases — kokoro downloads "
                "them on first run, and silence means the download or the load failed.")
    if config.tts_provider == "orpheus":
        return "Check ORPHEUS_API_KEY and `orpheus_endpoint`; the endpoint may be cold."
    if config.tts_provider == "openai_compat":
        return ("Check `tts_compat_base_url` (it ends in /v1), `tts_compat_model`, "
                "`tts_compat_voice` and TTS_COMPAT_API_KEY if the server wants one.")
    if config.tts_provider in ("supertonic", "piper"):
        return ("Check internet access to huggingface.co: the voice is downloaded into data/models "
                "the first time. If a file there is broken, delete its folder.")
    provider = voice_engine_of(config)
    if provider.needs_key:
        return f"Check {SECRET_ENV_VARS[provider.key_field]}, the voice and the credit left on it."
    return "EdgeTTS needs internet and no key. If you are online, the service may be down."


def _reachable(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _transcribe(stt, audio, rate, heard_as: Optional[str] = None) -> str:
    """Writes the synthesised line to a temp wav and hands it to the transcriber."""
    import tempfile

    import soundfile as sf

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
        path = handle.name
    try:
        sf.write(path, audio, rate)
        return stt.transcribe(path, language=heard_as) or ""
    finally:
        Path(path).unlink(missing_ok=True)


__all__ = ["CHECKS", "Finding", "diagnose", "run_doctor", "failed", "passed", "warned"]
