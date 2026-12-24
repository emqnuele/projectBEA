"""Every voice engine as data: what it can say, and in which language.

The same shape as `llm/providers.py`, and for the same reason. Each engine used
to carry its own idea of language: EdgeTTS inferred one from the voice id,
Kokoro had a whole separate `kokoro_lang` field nobody kept in step, and
Orpheus had no concept of one at all. Switching engine silently threw the
language away, and no single place could answer "can this setup say this".

So the engines stopped deciding. A wrapper is handed a voice and synthesises
it; which voice that is, whether it can speak the language, and what to do when
it cannot, is decided here — once, for all of them. Adding an engine is one
entry in `PROVIDERS` plus a builder in `factory.py`.

What deliberately does *not* happen here: nothing silently replaces a voice
somebody chose. `voice_for` reports what the config actually means, and
`plan_for_language` returns what *would* change, for the settings layer to
apply where the owner can see it.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, Mapping, Optional, Tuple

from src.core import language as language_module
from src.core.language import AUTO
from src.modules.tts import blend
from src.modules.tts.piper_catalogue import VOICES as PIPER_VOICES


@dataclass(frozen=True)
class Voice:
    """One voice an engine offers, and the language it speaks."""

    id: str        # what the engine is handed: `it-IT-IsabellaNeural`, `if_sara`, `zoe`
    label: str     # what a person picking one reads
    language: str  # a code from `core.language`, or AUTO when it speaks anything


@dataclass(frozen=True)
class Knob:
    """One config field of an engine, and how a page should draw it."""

    field: str
    label: str
    kind: str              # text | number | slider | secret | select
    help: str = ""
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    step: Optional[float] = None
    options: Tuple[str, ...] = ()


@dataclass(frozen=True)
class VoiceProvider:
    """One row per engine id.

    `voice_field` is the config field holding the chosen voice, which is the
    only per-engine knob this module needs to know about. `open_catalogue`
    means the listed voices are a curated subset and the engine will accept
    ids that are not in the table — EdgeTTS has thousands, and refusing one
    somebody pasted in would be a regression, not a safety net.
    """

    id: str
    label: str
    blurb: str
    voice_field: str
    voices: Tuple[Voice, ...]
    local: bool
    needs_key: bool = False
    key_field: str = ""
    url_field: str = ""
    open_catalogue: bool = False
    # engines that phonemise per language rather than per voice have to be told
    # which one, in their own spelling. Empty means the voice already says it.
    language_field: str = ""
    engine_languages: Mapping[str, str] = field(default_factory=dict)
    # the voices are the owner's server's business: nothing here knows what
    # they speak, so no language is refused and no voice is swapped
    any_language: bool = False
    # what every one of its voices speaks, when the line decides and not the voice
    multilingual: Tuple[str, ...] = ()
    # voices that can be mixed into one: `af_heart:60+af_bella:40`
    blends: bool = False
    # whether the account holds voices that have to be asked for
    has_catalogue: bool = False
    model_field: str = ""
    # everything else it can be set to, beyond the voice
    knobs: Tuple[Knob, ...] = ()
    # what somebody choosing between engines wants to know
    quality: str = ""      # basic | good | great
    megabytes: int = 0     # downloaded the first time
    licence: str = ""


def _voices(code: str, *pairs: Tuple[str, str]) -> Tuple[Voice, ...]:
    return tuple(Voice(voice_id, label, code) for voice_id, label in pairs)


# A curated shortlist per language, not the full catalogue: EdgeTTS alone has
# thousands, and a menu nobody can read is worse than four good names. Every id
# here was checked against `edge_tts.list_voices()`.
EDGE_VOICES: Tuple[Voice, ...] = (
    *_voices("en", ("en-US-AvaNeural", "Ava (US)"), ("en-US-AndrewNeural", "Andrew (US)"),
           ("en-GB-SoniaNeural", "Sonia (UK)"), ("en-GB-RyanNeural", "Ryan (UK)")),
    *_voices("it", ("it-IT-IsabellaNeural", "Isabella"), ("it-IT-ElsaNeural", "Elsa"),
           ("it-IT-DiegoNeural", "Diego")),
    *_voices("ja", ("ja-JP-NanamiNeural", "Nanami"), ("ja-JP-KeitaNeural", "Keita")),
    *_voices("es", ("es-ES-ElviraNeural", "Elvira"), ("es-ES-AlvaroNeural", "Álvaro")),
    *_voices("fr", ("fr-FR-DeniseNeural", "Denise"), ("fr-FR-HenriNeural", "Henri")),
    *_voices("de", ("de-DE-KatjaNeural", "Katja"), ("de-DE-ConradNeural", "Conrad")),
    *_voices("pt", ("pt-BR-FranciscaNeural", "Francisca"), ("pt-BR-AntonioNeural", "Antônio")),
    *_voices("zh", ("zh-CN-XiaoxiaoNeural", "Xiaoxiao"), ("zh-CN-YunxiNeural", "Yunxi")),
    *_voices("ko", ("ko-KR-SunHiNeural", "SunHi"), ("ko-KR-InJoonNeural", "InJoon")),
)

# Kokoro v1.0. The first letter is the accent (a American, b British, i Italian,
# e Spanish, f French, p Brazilian) and the second the gender; the best graded
# ones of each language come first, so the first is a good default.
#
# The pack also has Japanese, Chinese and Hindi voices, left out on purpose: the
# phonemiser is espeak-ng, which reads a kanji out as the words "chinese
# letter" and gets Mandarin tones wrong. Heard back through a transcriber, the
# five languages below came out word for word and those did not.
KOKORO_VOICES: Tuple[Voice, ...] = (
    *_voices("en", ("af_heart", "Heart (US)"), ("af_bella", "Bella (US)"),
             ("af_nicole", "Nicole (US)"), ("af_aoede", "Aoede (US)"), ("af_kore", "Kore (US)"),
             ("af_sarah", "Sarah (US)"), ("af_nova", "Nova (US)"), ("af_sky", "Sky (US)"),
             ("af_alloy", "Alloy (US)"), ("af_jessica", "Jessica (US)"),
             ("af_river", "River (US)"), ("am_fenrir", "Fenrir (US)"),
             ("am_michael", "Michael (US)"), ("am_puck", "Puck (US)"), ("am_echo", "Echo (US)"),
             ("am_eric", "Eric (US)"), ("am_liam", "Liam (US)"), ("am_onyx", "Onyx (US)"),
             ("am_santa", "Santa (US)"), ("am_adam", "Adam (US)")),
    *_voices("en", ("bf_emma", "Emma (UK)"), ("bf_isabella", "Isabella (UK)"),
             ("bf_alice", "Alice (UK)"), ("bf_lily", "Lily (UK)"), ("bm_george", "George (UK)"),
             ("bm_fable", "Fable (UK)"), ("bm_lewis", "Lewis (UK)"),
             ("bm_daniel", "Daniel (UK)")),
    *_voices("it", ("if_sara", "Sara"), ("im_nicola", "Nicola")),
    *_voices("es", ("ef_dora", "Dora"), ("em_alex", "Alex"), ("em_santa", "Santa")),
    *_voices("fr", ("ff_siwis", "Siwis")),
    *_voices("pt", ("pf_dora", "Dora"), ("pm_alex", "Alex"), ("pm_santa", "Santa")),
)

# what Kokoro calls each language when it phonemises: espeak-ng's names, not ours
KOKORO_LANGUAGES: Mapping[str, str] = {
    "en": "en-us", "it": "it", "es": "es", "fr": "fr-fr", "pt": "pt-br",
}

# Orpheus ships English voices only. Listed so the wizard and the settings can
# say so out loud instead of letting somebody pick Italian and go mute.
ORPHEUS_VOICES: Tuple[Voice, ...] = (
    Voice("zoe", "Zoe", "en"),
    Voice("tara", "Tara", "en"),
    Voice("leo", "Leo", "en"),
    Voice("leah", "Leah", "en"),
)


# Ten voices, and each of them speaks all eight languages.
SUPERTONIC_VOICES: Tuple[Voice, ...] = tuple(
    Voice(f"{letter}{n}", f"{kind} {n}", AUTO)
    for letter, kind in (("F", "Female"), ("M", "Male")) for n in range(1, 6))
SUPERTONIC_LANGUAGES = ("en", "it", "es", "fr", "de", "pt", "ja", "ko")

PIPER_VOICE_ROWS: Tuple[Voice, ...] = tuple(
    Voice(voice.id, voice.label, voice.language) for voice in PIPER_VOICES)

# the featured ones; any other id of theirs works too
DEEPGRAM_VOICES: Tuple[Voice, ...] = (
    *_voices("en", ("aura-2-thalia-en", "Thalia"), ("aura-2-andromeda-en", "Andromeda"),
             ("aura-2-helena-en", "Helena"), ("aura-2-apollo-en", "Apollo"),
             ("aura-2-arcas-en", "Arcas"), ("aura-2-aries-en", "Aries")),
    *_voices("it", ("aura-2-livia-it", "Livia"), ("aura-2-dionisio-it", "Dionisio")),
    *_voices("ja", ("aura-2-izanami-ja", "Izanami"), ("aura-2-fujin-ja", "Fujin")),
    *_voices("es", ("aura-2-celeste-es", "Celeste"), ("aura-2-estrella-es", "Estrella"),
             ("aura-2-nestor-es", "Nestor")),
    *_voices("fr", ("aura-2-agathe-fr", "Agathe"), ("aura-2-hector-fr", "Hector")),
    *_voices("de", ("aura-2-viktoria-de", "Viktoria"), ("aura-2-julius-de", "Julius")),
)

GEMINI_VOICES: Tuple[Voice, ...] = tuple(Voice(name, name, AUTO) for name in (
    "Kore", "Zephyr", "Puck", "Charon", "Fenrir", "Leda", "Orus", "Aoede", "Callirrhoe",
    "Autonoe", "Enceladus", "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome", "Algenib",
    "Rasalgethi", "Laomedeia", "Achernar", "Alnilam", "Schedar", "Gacrux", "Pulcherrima",
    "Achird", "Zubenelgenubi", "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat"))

ALL_LANGUAGES = tuple(language_module.LANGUAGES)


PROVIDERS: Dict[str, VoiceProvider] = {
    "edge": VoiceProvider(
        id="edge", label="EdgeTTS",
        blurb="Free, no key, every language. Needs internet.",
        voice_field="tts_voice", voices=EDGE_VOICES, local=False,
        open_catalogue=True, quality="great",
        knobs=(Knob("tts_pitch", "Pitch", "text", "Like +5Hz."),
               Knob("tts_rate", "Rate", "text", "Like +10%."),
               Knob("tts_volume", "Volume", "text", "Like +33%."))),
    "supertonic": VoiceProvider(
        id="supertonic", label="Supertonic",
        blurb="Runs on this machine at 44.1 kHz. The same voice in eight languages, whichever "
              "she answers in.",
        voice_field="supertonic_voice", voices=SUPERTONIC_VOICES, local=True,
        open_catalogue=True, multilingual=SUPERTONIC_LANGUAGES, blends=True,
        quality="great", megabytes=145, licence="OpenRAIL-M",
        knobs=(Knob("supertonic_steps", "Quality", "slider",
                    "How many times each line is refined. Each step takes as long as the last; "
                    "under 5 she starts to mumble.", 2, 12, 1),)),
    "kokoro": VoiceProvider(
        id="kokoro", label="Kokoro",
        blurb="Runs on this machine, in five languages. No key, and nothing leaves the room.",
        voice_field="kokoro_voice", voices=KOKORO_VOICES, local=True,
        language_field="kokoro_lang", engine_languages=KOKORO_LANGUAGES, blends=True,
        quality="great", megabytes=205, licence="Apache-2.0",
        knobs=(Knob("kokoro_speed", "Speed", "slider", "", 0.5, 2.0, 0.05),)),
    "piper": VoiceProvider(
        id="piper", label="Piper",
        blurb="Runs on this machine, and on far lesser ones: the lightest and the quickest to "
              "start.",
        voice_field="piper_voice", voices=PIPER_VOICE_ROWS, local=True,
        quality="good", megabytes=63, licence="one per voice"),
    "elevenlabs": VoiceProvider(
        id="elevenlabs", label="ElevenLabs",
        blurb="Your ElevenLabs voices, cloned ones included. Paid, by the character.",
        voice_field="elevenlabs_voice", voices=(), local=False,
        needs_key=True, key_field="elevenlabs_key", open_catalogue=True, any_language=True,
        has_catalogue=True, model_field="elevenlabs_model", quality="great",
        knobs=(Knob("elevenlabs_model", "Model", "select",
                    "Turbo and Flash answer soonest, v4 sounds best.",
                    options=("eleven_v4_turbo", "eleven_v4", "eleven_flash_v2_5",
                             "eleven_multilingual_v2")),
               Knob("elevenlabs_stability", "Stability", "slider",
                    "Low is more emotional and less predictable.", 0, 1, 0.05),
               Knob("elevenlabs_similarity", "Likeness", "slider",
                    "How closely it sticks to the original voice.", 0, 1, 0.05),
               Knob("elevenlabs_style", "Style", "slider",
                    "Exaggerates the voice's manner. Above 0 it answers later.", 0, 1, 0.05))),
    "cartesia": VoiceProvider(
        id="cartesia", label="Cartesia",
        blurb="Built for live conversation, and it acts out her mood. Paid.",
        voice_field="cartesia_voice", voices=(), local=False,
        needs_key=True, key_field="cartesia_key", open_catalogue=True, any_language=True,
        has_catalogue=True, model_field="cartesia_model", quality="great",
        knobs=(Knob("cartesia_model", "Model", "text", "sonic-3.6 follows its own updates."),)),
    "deepgram": VoiceProvider(
        id="deepgram", label="Deepgram",
        blurb="Quick and plain-spoken, in six languages. Paid; the key also works for her ears.",
        voice_field="deepgram_voice", voices=DEEPGRAM_VOICES, local=False,
        needs_key=True, key_field="deepgram_key", open_catalogue=True, quality="good"),
    "gemini": VoiceProvider(
        id="gemini", label="Gemini",
        blurb="Directed in words, like an actor, and it follows her mood. Uses your Google AI "
              "Studio key. Starts later: it sends a piece only once it is whole.",
        voice_field="gemini_tts_voice", voices=GEMINI_VOICES, local=False,
        needs_key=True, key_field="google_key", multilingual=ALL_LANGUAGES,
        model_field="gemini_tts_model", quality="great",
        knobs=(Knob("gemini_tts_model", "Model", "select",
                    "Lite answers sooner.",
                    options=("gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts")),
               Knob("gemini_tts_style", "Direction", "text",
                    "How she should sound, in your words: playful, a little breathless."))),
    "orpheus": VoiceProvider(
        id="orpheus", label="Orpheus",
        blurb="Very expressive. English only, and needs a Baseten endpoint.",
        voice_field="orpheus_voice", voices=ORPHEUS_VOICES, local=False,
        needs_key=True, key_field="orpheus_key", url_field="orpheus_endpoint", quality="great"),
    "openai_compat": VoiceProvider(
        id="openai_compat", label="Custom OpenAI",
        blurb="Any server speaking OpenAI's speech API. You bring the URL, model and voice.",
        voice_field="tts_compat_voice", voices=(), local=False,
        key_field="tts_compat_key", url_field="tts_compat_base_url",
        open_catalogue=True, any_language=True, model_field="tts_compat_model",
        knobs=(Knob("tts_compat_model", "Model", "text"),
               Knob("tts_compat_speed", "Speed", "slider", "", 0.25, 4.0, 0.05))),
}

DEFAULT_PROVIDER = "edge"


def get(provider_id: Optional[str]) -> Optional[VoiceProvider]:
    return PROVIDERS.get((provider_id or "").strip().lower())


def for_config(config: Any) -> VoiceProvider:
    """The engine this config selects, falling back rather than failing.

    A typo in `tts_provider` used to be caught in the factory and turned into
    EdgeTTS there. It is the same answer here, so that everything asking "what
    can this setup say" agrees with what will actually be built.
    """
    return get(getattr(config, "tts_provider", "")) or PROVIDERS[DEFAULT_PROVIDER]


# --- what an engine can say -------------------------------------------------


def languages(provider: VoiceProvider) -> Tuple[str, ...]:
    """Every language this engine has a voice for, in declaration order."""
    if provider.multilingual:
        return provider.multilingual
    seen: Dict[str, None] = {}
    for voice in provider.voices:
        if voice.language != AUTO:
            seen.setdefault(voice.language, None)
    return tuple(seen)


def speaks(provider: VoiceProvider, code: Optional[str]) -> bool:
    """Can this engine say anything in that language?

    `AUTO` is always true: nothing has been asked for yet.
    """
    if provider.any_language:
        return True
    resolved = language_module.resolve(code)
    return resolved == AUTO or resolved in languages(provider)


def for_language(code: Optional[str]) -> Tuple[VoiceProvider, ...]:
    """The engines that can speak it. What the setup wizard offers."""
    return tuple(p for p in PROVIDERS.values() if speaks(p, code))


def voices_for(provider: VoiceProvider, code: Optional[str]) -> Tuple[Voice, ...]:
    """The voices to offer for a language. Everything, when nothing is pinned."""
    resolved = language_module.resolve(code)
    if resolved == AUTO or resolved in provider.multilingual:
        return provider.voices
    return tuple(v for v in provider.voices if v.language == resolved)


def language_of(provider: VoiceProvider, voice_id: str) -> str:
    """Which language a voice speaks, or `AUTO` when the engine will not say.

    A voice that is not in the table is only unknown on an open catalogue —
    EdgeTTS ids carry their own locale, so `it-IT-GiuseppeMultilingualNeural`
    answers for itself without being listed.
    """
    if provider.any_language or provider.multilingual:
        return AUTO
    wanted = (voice_id or "").strip()
    if provider.blends:
        # a blend has the accent of the voice there is most of
        wanted = blend.main_voice(wanted)
    for voice in provider.voices:
        if voice.id == wanted:
            return voice.language
    if provider.open_catalogue:
        return language_module.resolve(wanted)
    return AUTO


def default_voice(provider: VoiceProvider, code: Optional[str]) -> Optional[Voice]:
    """The voice to reach for in a language, or None when it has none."""
    available = voices_for(provider, code)
    return available[0] if available else None


def engine_language(provider: VoiceProvider, code: Optional[str]) -> str:
    """The language in the engine's own spelling, for engines that want one."""
    resolved = language_module.resolve(code)
    if resolved == AUTO:
        return ""
    return provider.engine_languages.get(resolved, resolved)


# --- what a config actually means -------------------------------------------


def voice_for(config: Any) -> Voice:
    """The voice this config will really be spoken in.

    Deliberately not "the voice the language implies": a chosen voice is a
    choice, and an owner who set an Italian voice while `language` still said
    English must not have it swapped underneath them on upgrade. When nothing
    usable is configured this falls back to the language's default voice, and
    failing that to the engine's first one, so there is always a voice.
    """
    return voice_for_provider(config, for_config(config))


def voice_for_provider(config: Any, provider: VoiceProvider) -> Voice:
    """`voice_for`, for an engine that is not the configured one."""
    configured = str(getattr(config, provider.voice_field, "") or "").strip()
    if configured:
        return Voice(configured, configured, language_of(provider, configured))

    fallback = default_voice(provider, getattr(config, "language", "")) \
        or (provider.voices[0] if provider.voices else None)
    return fallback or Voice("", "", AUTO)


def plan_for_language(config: Any, code: Optional[str]) -> Dict[str, Any]:
    """The config fields that should change to move this setup to a language.

    Returned rather than applied: the settings layer writes it where the owner
    can see it, and the wizard writes it as part of an answer they gave. Empty
    when the engine cannot speak the language at all — `speaks` is the question
    to ask first, and `warnings` is what to say about it.
    """
    provider = for_config(config)
    resolved = language_module.resolve(code)
    changes: Dict[str, Any] = {}

    # nothing to plan for a language this engine has no voice in: pointing its
    # phonemiser at one it cannot say would be worse than leaving it alone
    if not speaks(provider, resolved):
        return changes

    voice = default_voice(provider, resolved)
    if voice is not None and getattr(config, provider.voice_field, "") != voice.id:
        # only when the configured voice cannot speak it: replacing a voice that
        # already can would undo a preference for no reason
        current = str(getattr(config, provider.voice_field, "") or "")
        if not (current and provider.multilingual) and language_of(provider, current) != resolved:
            changes[provider.voice_field] = voice.id

    if provider.language_field:
        spelling = engine_language(provider, resolved)
        if spelling and getattr(config, provider.language_field, "") != spelling:
            changes[provider.language_field] = spelling

    return changes


def cast_of(entries: Any) -> Dict[str, Tuple[str, str]]:
    """`["en=kokoro/af_heart"]` as {language: (engine, voice)}.

    What cannot be read, or names nobody, is left out: the voice she has says
    those lines, as it did before anybody wrote the entry.
    """
    cast: Dict[str, Tuple[str, str]] = {}
    for entry in entries if isinstance(entries, (list, tuple)) else ():
        spoken, _, who = str(entry).partition("=")
        engine, _, voice = who.strip().partition("/")
        code = language_module.resolve(spoken)
        if code != AUTO and engine in PROVIDERS:
            cast[code] = (engine, voice.strip())
    return cast


def _cast_warnings(config: Any) -> Iterator[str]:
    style = getattr(config, "voice", None) or {}
    for code, (engine, voice) in cast_of(style.get("languages")).items():
        provider, name = PROVIDERS[engine], language_module.endonym(code)
        spoken = language_of(provider, voice) if voice else AUTO
        if not speaks(provider, code):
            yield f"{provider.label} has no {name} voice, so it cannot be the one she answers in."
        elif spoken not in (AUTO, code) and not provider.multilingual:
            yield (f"The voice {voice!r} chosen for {name} speaks "
                   f"{language_module.endonym(spoken) or 'another language'}.")
        if provider.needs_key and not getattr(config, provider.key_field, None):
            yield f"{provider.label} needs {provider.key_field} for the {name} voice and it is not set."


def warnings(config: Any) -> Tuple[str, ...]:
    """Everything wrong with this combination, in plain words.

    Read by the settings API on save and by `--doctor`. It never blocks: the
    owner is told, and stays in charge of their own config.
    """
    provider = for_config(config)
    wanted = language_module.resolve(getattr(config, "language", ""))
    out = []

    if wanted != AUTO and not speaks(provider, wanted):
        out.append(
            f"{provider.label} has no {language_module.endonym(wanted)} voice, and "
            f"`language` is set to {wanted!r}. She will be silent whenever she "
            f"answers in it. EdgeTTS speaks every language she supports."
        )

    voice = voice_for(config)
    spoken = voice.language
    if wanted != AUTO and spoken != AUTO and spoken != wanted and speaks(provider, wanted):
        out.append(
            f"The voice {voice.id!r} speaks {language_module.endonym(spoken) or 'another language'}, "
            f"but `language` is set to {wanted!r}. Pick a voice that matches, or she "
            f"will read one language in another one's accent."
        )

    if provider.needs_key and not getattr(config, provider.key_field, None):
        out.append(f"{provider.label} needs {provider.key_field} and it is not set.")

    if provider.url_field and not str(getattr(config, provider.url_field, "") or "").strip():
        out.append(f"{provider.label} needs {provider.url_field} and it is not set.")

    return (*out, *_cast_warnings(config))


__all__ = [
    "AUTO", "DEFAULT_PROVIDER", "PROVIDERS", "Knob", "Voice", "VoiceProvider", "cast_of",
    "default_voice", "engine_language", "for_config", "for_language", "get",
    "language_of", "languages", "plan_for_language", "speaks", "voice_for",
    "voice_for_provider", "voices_for", "warnings",
]
