"""Every pair of ears as data: where it runs, what it understands, what it needs.

The twin of `modules/tts/providers.py`. The wizard, the dashboard, the doctor
and the warnings on a save all read this one table, so a transcriber is one row
here and a builder in `factory.py`.
"""

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from src.core import language as language_module
from src.core.language import AUTO


@dataclass(frozen=True)
class Transcriber:
    id: str
    label: str
    blurb: str
    local: bool = False
    # empty: whatever language there is
    languages: Tuple[str, ...] = ()
    key_field: str = ""
    # a key that may be left out, on somebody's own server
    key_optional: bool = False
    url_field: str = ""
    # its models, the default first. Empty when there is nothing to choose
    models: Tuple[str, ...] = ()
    # any other model id is accepted too
    open_models: bool = False
    # whether it leans towards the words in her vocabulary while it listens
    vocabulary: bool = False
    megabytes: int = 0
    licence: str = ""


PROVIDERS: Dict[str, Transcriber] = {row.id: row for row in (
    Transcriber(
        id="tinyasr", label="TinyASR",
        blurb="Runs on this machine, in all her languages, and is the quickest there is. Light "
              "enough for any computer.",
        local=True, languages=("en", "it", "es", "fr", "de", "pt", "ja", "zh", "ko"),
        vocabulary=True, megabytes=38, licence="Apache-2.0"),
    Transcriber(
        id="parakeet", label="Parakeet",
        blurb="Runs on this machine, heavier and slower, with fewer mistakes. Best pick for "
              "European languages when a word matters more than a moment.",
        local=True, languages=("en", "it", "es", "fr", "de", "pt"), vocabulary=True,
        megabytes=672, licence="CC-BY-4.0"),
    Transcriber(
        id="sensevoice", label="SenseVoice",
        blurb="Runs on this machine. An alternative for Japanese, Chinese and Korean.",
        local=True, languages=("en", "ja", "zh", "ko"), megabytes=240,
        licence="FunASR Model License"),
    Transcriber(
        id="faster_whisper", label="Local Whisper",
        blurb="Runs on this machine, in every language, in the size you pick. Wants a GPU for "
              "the good ones.",
        local=True, models=("small", "tiny", "base", "medium", "large-v3-turbo", "large-v3"),
        open_models=True, licence="MIT"),
    Transcriber(
        id="groq", label="Groq Whisper", blurb="Whisper, hosted and very fast.",
        key_field="groq_key", models=("whisper-large-v3-turbo", "whisper-large-v3"),
        open_models=True),
    Transcriber(
        id="openrouter", label="OpenRouter", blurb="Whisper on the key her mind may already use.",
        key_field="openrouter_key", models=("openai/whisper-large-v3-turbo",), open_models=True),
    Transcriber(
        id="openai", label="OpenAI", blurb="OpenAI's own transcriber, with her vocabulary.",
        key_field="openai_key", models=("gpt-transcribe",), open_models=True, vocabulary=True),
    Transcriber(
        id="deepgram", label="Deepgram",
        blurb="Built for live conversation, and it takes her vocabulary. The same key as the "
              "voice.",
        key_field="deepgram_key", models=("nova-3",), open_models=True, vocabulary=True),
    Transcriber(
        id="elevenlabs", label="ElevenLabs Scribe",
        blurb="Ninety languages. Her vocabulary costs a fifth more. The same key as the voice.",
        key_field="elevenlabs_key", models=("scribe_v2",), open_models=True, vocabulary=True),
    Transcriber(
        id="mistral", label="Mistral Voxtral",
        blurb="A European service, and it takes her vocabulary.",
        key_field="mistral_key",
        models=("voxtral-mini-transcribe-3", "voxtral-small-transcribe-3"),
        open_models=True, vocabulary=True),
    Transcriber(
        id="openai_compat", label="Custom OpenAI",
        blurb="Any server speaking OpenAI's transcription API: speaches, LocalAI, whisper.cpp.",
        key_field="stt_compat_key", key_optional=True, url_field="stt_compat_base_url",
        models=("whisper-1",), open_models=True),
)}


WHISPERS = frozenset({"faster_whisper", "groq", "openrouter", "openai_compat"})


def get(name: Optional[str]) -> Optional[Transcriber]:
    return PROVIDERS.get((name or "").strip().lower())


def model_for(row: Transcriber, configured: Optional[str]) -> str:
    """The model to ask this one for.

    `stt_model` is one field for all of them, so right after a change of
    provider it still names a model of the last one. That is not a choice made
    about this one, and asking for it would only be refused.
    """
    wanted = (configured or "").strip()
    default = row.models[0] if row.models else ""
    if not wanted or wanted in row.models:
        return wanted or default
    if "whisper" in wanted.lower():
        # one family under many spellings, and each engine of it reads the others'
        return wanted if row.id in WHISPERS else default
    elsewhere = any(wanted in other.models for other in PROVIDERS.values() if other is not row)
    return default if elsewhere else wanted


def hears(row: Transcriber, code: Optional[str]) -> bool:
    resolved = language_module.resolve(code)
    return resolved == AUTO or not row.languages or resolved in row.languages


def warnings(config: Any) -> Tuple[str, ...]:
    """What will not work about her ears as configured, in words to act on."""
    row = get(getattr(config, "stt_provider", ""))
    if row is None:
        return ()
    out = []
    pinned = language_module.resolve(getattr(config, "stt_language", ""))
    spoken = pinned if pinned != AUTO else language_module.resolve(getattr(config, "language", ""))
    if not hears(row, spoken):
        better = ", ".join(other.label for other in PROVIDERS.values()
                           if other.local and hears(other, spoken))
        out.append(f"{row.label} does not understand {language_module.endonym(spoken)}: it would "
                   f"write nonsense. On this machine, {better} does.")
    if row.key_field and not row.key_optional and not getattr(config, row.key_field, None):
        out.append(f"{row.label} needs {row.key_field} and it is not set.")
    if row.url_field and not str(getattr(config, row.url_field, "") or "").strip():
        out.append(f"{row.label} needs {row.url_field} and it is not set.")
    return tuple(out)
