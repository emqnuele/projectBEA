"""Pulling the weights down while someone is still watching.

The models arrive from Hugging Face on a fresh install: whisper, the first time
she hears anything, the embedder, the first time she remembers anything, and a
local voice, the first time she speaks. They are lazy on purpose — startup should not wait for a download — but on a
fresh clone that means her first sentence, or her first memory, silently taking
a minute. Doing it here costs the same minute in the one place where it looks
like progress rather than a hang.

Nothing here is required. Every failure is a warning: the engine fetches what
is missing on first use exactly as it did before.

The whisper half lives in the transcriber, next to the code that reads the same
folder — the wizard and the engine disagreeing about where the weights go is
precisely the bug this module used to have.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, List, Optional

from src.core.language import whisper_code
from src.core.memory.embedder import DEFAULT_CACHE_DIR, FastEmbedEmbedder, resolve_model
from src.modules.STT.faster_whisper_stt import (
    WEIGHTS_MB,
    device_for,
    fetch_weights,
    normalize_model,
    weights_downloader,
    weights_here,
)
from src.modules.tts.piper_catalogue import find
from src.modules.tts.providers import PROVIDERS, voice_for_provider
from src.utils.huggingface import watched
from src.utils.onnx_model import ModelFiles

EMBEDDER_FALLBACK_MB = 220

DEFAULT_WHISPER_ROOT = "data/models/whisper"


# --- the embedder -----------------------------------------------------------


def embedder_mb(model: Optional[str] = None) -> int:
    """What the embedding model weighs, asked of fastembed's own catalogue."""
    wanted = resolve_model(model)
    try:
        from fastembed import TextEmbedding

        for known in TextEmbedding.list_supported_models():
            if known["model"] == wanted:
                return round(float(known["size_in_GB"]) * 1000)
    except Exception:
        pass
    return EMBEDDER_FALLBACK_MB


def embedder_here(cache_dir: str = DEFAULT_CACHE_DIR) -> bool:
    """Whether an ONNX model is already cached.

    fastembed has no offline probe and the layout of its cache is its own
    business — but nothing else puts an .onnx file in there.
    """
    return any(Path(cache_dir).rglob("*.onnx")) if Path(cache_dir).is_dir() else False


def fetch_embedder(model: Optional[str] = None, cache_dir: str = DEFAULT_CACHE_DIR,
                   loader: Optional[Callable[[], Any]] = None,
                   on_progress: Optional[Callable[[int], None]] = None,
                   tick: float = 0.3) -> Optional[Exception]:
    """Embeds one throwaway sentence, which is what downloads the model.

    Going through `embed` rather than the loader alone means a model that
    arrived but cannot run is found here, not at her first memory.
    """
    load = loader or (lambda: FastEmbedEmbedder(model, cache_dir).embed(["warm-up"]))
    return watched(load, cache_dir, on_progress, tick)


# --- her voice --------------------------------------------------------------


def voice_files(engine: str, voice: str, config: Any) -> Optional[ModelFiles]:
    """What a local voice needs on disk, or None for one that fetches its own way."""
    if engine == "supertonic":
        from src.modules.tts.supertonic_tts import MODEL

        return MODEL
    if engine == "piper":
        chosen = voice or voice_for_provider(config, PROVIDERS["piper"]).id
        return find(chosen).files
    return None


# --- what this machine is missing --------------------------------------------


@dataclass(frozen=True)
class Job:
    """One download the wizard is about to offer, and how to run it."""

    label: str
    root: str
    megabytes: int
    fetch: Callable[[Callable[[int], None]], Optional[Exception]]


def ear_files(engine: str, language: Optional[str] = None) -> Optional[ModelFiles]:
    """What a transcriber of ours downloads. Whisper has its own way of doing it."""
    if engine == "tinyasr":
        from src.modules.STT.tinyasr import files_for
        return files_for(whisper_code(language))
    if engine == "parakeet":
        from src.modules.STT.parakeet import FILES
        return FILES
    if engine == "sensevoice":
        from src.modules.STT.sense_voice import FILES
        return FILES
    return None


def plan(config, answers: Optional[dict] = None) -> List[Job]:
    """The weights this machine does not have yet, given what was just chosen.

    Pure enough to test: it reads the config and the answers and touches the
    disk only to ask whether each model is already there. Her memory needs the
    embedder whether or not anything else was armed, so that one is not tied to
    any answer.
    """
    answers = answers or {}
    jobs: List[Job] = []

    ears = answers.get("stt_provider", config.stt_provider)
    # a transcriber in packs downloads the one of the language it will hear
    spoken = next((code for code in (answers.get("stt_language"), config.stt_language,
                                     answers.get("language"), config.language)
                   if whisper_code(code)), None)
    graphs = ear_files(ears, spoken)
    if graphs is not None and not graphs.here:
        jobs.append(Job(
            f"her ears ({ears})", graphs.folder, graphs.megabytes,
            lambda report, graphs=graphs: watched(graphs.fetch, graphs.folder, report)))

    model = normalize_model(answers.get("stt_model") or config.stt_model)
    root = config.faster_whisper_download_root or DEFAULT_WHISPER_ROOT
    # the weights of the device it will run on: the gpu of a mac reads its own
    downloader = weights_downloader(device_for(config, model)) if ears == "faster_whisper" else None
    if ears == "faster_whisper" and not weights_here(model, root, downloader):
        jobs.append(Job(
            f"whisper {model}", root, WEIGHTS_MB.get(model, 0),
            lambda report, model=model, root=root, downloader=downloader: fetch_weights(
                model, root, downloader=downloader, on_progress=report),
        ))

    voice = voice_files(answers.get("tts_provider") or config.tts_provider,
                        answers.get("voice_id") or "", config)
    if voice is not None and answers.get("voice") != "none" and not voice.here:
        jobs.append(Job(
            "her voice", voice.folder, voice.megabytes,
            lambda report, voice=voice: watched(voice.fetch, voice.folder, report)))

    memory = config.skills.get("memory", {})
    cache = memory.get("embedding_cache_dir") or DEFAULT_CACHE_DIR
    embedder = memory.get("embedding_model")
    if memory.get("enabled", True) and not embedder_here(cache):
        jobs.append(Job(
            "her memory's embedder", cache, embedder_mb(embedder),
            lambda report, embedder=embedder, cache=cache: fetch_embedder(
                embedder, cache, on_progress=report),
        ))

    return jobs
