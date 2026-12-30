import copy
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.core import language as language_module
from src.core import redact
from src.core.mind.moods import default_avatar_map, rename_legacy
from src.core.paths import CONFIG_FILE
from src.core.persona import DEFAULT_NAME, DEFAULT_PRONOUNS
from src.utils.files import atomic_write_text, read_text
from src.utils.logger import get_logger

logger = get_logger("bea.config")


MASK = redact.MASK

# every secret in the config, and the environment variable the engine reads it
# from. `save_to_file` strips all of them on the way to config.json, so this is
# the map that says where one typed into the dashboard is actually written.
# Keyed the way `GET /secrets` reports them: a bare field, or `skill.field`.
SECRET_ENV_VARS: Dict[str, str] = {
    "openrouter_key": "OPENROUTER_API_KEY",
    "openai_key": "OPENAI_API_KEY",
    "groq_key": "GROQ_API_KEY",
    "google_key": "GOOGLE_API_KEY",
    "claude_key": "ANTHROPIC_API_KEY",
    "openai_compat_key": "OPENAI_COMPAT_API_KEY",
    "anthropic_compat_key": "ANTHROPIC_COMPAT_API_KEY",
    "local_key": "LOCAL_API_KEY",
    "orpheus_key": "ORPHEUS_API_KEY",
    "orpheus_endpoint": "ORPHEUS_ENDPOINT",
    "tts_compat_key": "TTS_COMPAT_API_KEY",
    "elevenlabs_key": "ELEVENLABS_API_KEY",
    "cartesia_key": "CARTESIA_API_KEY",
    "deepgram_key": "DEEPGRAM_API_KEY",
    "mistral_key": "MISTRAL_API_KEY",
    "stt_compat_key": "STT_COMPAT_API_KEY",
    "discord.token": "DISCORD_TOKEN",
    "telegram.token": "TELEGRAM_TOKEN",
    "twitch.oauth_token": "TWITCH_OAUTH_TOKEN",
    "director.broadcaster_token": "TWITCH_BROADCASTER_TOKEN",
    "youtube.client_secret": "YOUTUBE_CLIENT_SECRET",
    "youtube.refresh_token": "YOUTUBE_REFRESH_TOKEN",
    "web.brave_api_key": "BRAVE_API_KEY",
    "web.tavily_api_key": "TAVILY_API_KEY",
    "obs_password": "OBS_PASSWORD",
    "donations.secret": "DONATION_SECRET",
}

# these two used to be saved in config.json: a save moves them to `.env`
MOVED_TO_ENV = ("obs_password", "donations.secret")

# derived, so a new secret is declared once: the ones nested inside the
# `skills` dict as (skill key, field). Top-level ones are BrainConfig.SECRET_KEYS
SECRET_SKILL_FIELDS: List[Tuple[str, str]] = [
    (skill, field_name) for skill, _, field_name in
    (key.partition(".") for key in SECRET_ENV_VARS if "." in key)
]


def deep_merge(base: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    """`incoming` over `base`, recursing into dicts. Lists replace wholesale.

    Every dict-valued setting is a block of named knobs, so a config.json
    written before a knob existed must not delete it. A list, on the other
    hand, is one value: merging trigger_words would make them impossible to
    shorten.
    """
    merged = dict(base)
    for key, value in incoming.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = deep_merge(current, value)
        else:
            merged[key] = value
    return merged

# What the shape of config.json is understood to mean, so that a default which
# changed can be told from a value somebody chose. Bumped only when a *meaning*
# changes; a new field needs nothing, because an absent field already has one.
#
#   1  `language` became a policy rather than a pin, and its default became
#      `auto`. Before it, every install carried `"language": "en"` whether or
#      not anybody had ever wanted english.
CONFIG_VERSION = 1


@dataclass
class BrainConfig:
    # which meaning of this file to read it with. See CONFIG_VERSION.
    config_version: int = CONFIG_VERSION

    # what she reaches for when she speaks first. `auto` leaves her mirroring
    # whoever is talking. What she hears is `stt_language`. See core/language.py
    language: str = "auto"
    soul_path: str = "data/prompts/soul.md"  # shared persona, prepended to every context
    system_prompt_path: str = "data/prompts/chat.md"  # deprecated: fallback when operating manual is absent
    operating_prompt_path: str = "data/prompts/operating.md"  # unified operating manual (speak tool, moods, perception)
    llm_provider: str = "openrouter" # openrouter, openai, groq, google, claude, openai_compat, anthropic_compat, local

    # openrouter (routes to virtually any model via one openai-compatible endpoint)
    openrouter_key: Optional[str] = field(default_factory=lambda: os.getenv("OPENROUTER_API_KEY"))
    openrouter_model: str = "deepseek/deepseek-v4-flash"

    # openai
    openai_key: Optional[str] = field(default_factory=lambda: os.getenv("OPENAI_API_KEY"))
    openai_model: str = "gpt-5"

    # groq
    groq_key: Optional[str] = field(default_factory=lambda: os.getenv("GROQ_API_KEY"))
    groq_model: str = "openai/gpt-oss-20b"

    # google ai studio (gemini through its openai-compatible endpoint)
    google_key: Optional[str] = field(default_factory=lambda: os.getenv("GOOGLE_API_KEY"))
    google_model: str = "gemini-3.8-flash"

    # claude (anthropic messages api)
    claude_key: Optional[str] = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY"))
    claude_model: str = "claude-sonnet-5"

    # any self-hosted openai-compatible server. chat completions is the
    # universal default; flip openai_compat_api when the endpoint speaks
    # the responses protocol instead
    openai_compat_key: Optional[str] = field(default_factory=lambda: os.getenv("OPENAI_COMPAT_API_KEY"))
    openai_compat_base_url: str = field(default_factory=lambda: os.getenv("OPENAI_COMPAT_BASE_URL", ""))
    openai_compat_model: str = ""
    openai_compat_api: str = "chat" # chat or responses

    # any anthropic-compatible endpoint
    anthropic_compat_key: Optional[str] = field(default_factory=lambda: os.getenv("ANTHROPIC_COMPAT_API_KEY"))
    anthropic_compat_base_url: str = field(default_factory=lambda: os.getenv("ANTHROPIC_COMPAT_BASE_URL", ""))
    anthropic_compat_model: str = ""

    # the models on this machine (ollama, lm studio): no key, no account,
    # nothing leaves the room. point the url at lm studio to switch runners
    local_key: Optional[str] = field(default_factory=lambda: os.getenv("LOCAL_API_KEY"))
    local_base_url: str = field(default_factory=lambda: os.getenv("LOCAL_BASE_URL", "http://localhost:11434/v1"))
    local_model: str = "qwen3:8b"

    obs_text_source: Optional[str] = "AIText"
    obs_avatar_source: str = "BeaPNG"
    obs_source_type: str = "image" # image or media
    obs_host: str = "localhost"
    obs_port: int = 4455
    obs_password: str = field(default_factory=lambda: os.getenv("OBS_PASSWORD", ""))
    obs_timeout: float = 2.0  # seconds one request may take before the socket is dropped and reopened
    # the output her voice plays on, by name; empty follows the system default
    audio_device: str = ""
    # the old way to pick it, by position: used only when `audio_device` is empty
    audio_device_id: Optional[int] = None
    # how much of her voice is written ahead of the speaker: more survives a busier machine,
    # less stops sooner when she is talked over
    audio_buffer_ms: int = 100
    # seconds of silence before the sound card is let go; 0 keeps it open
    audio_idle_close_s: float = 30.0
    # the latency asked of portaudio; 0 is its default, the quickest to the speaker
    audio_latency_s: float = 0.0

    # which engine makes her voice: the ids of modules/tts/providers.py
    tts_provider: str = "edge"
    tts_voice: str = "en-US-AvaNeural"
    tts_pitch: str = "+5Hz"
    tts_rate: str = "+10%"
    tts_volume: str = "+33%"

    # orpheus
    orpheus_key: Optional[str] = field(default_factory=lambda: os.getenv("ORPHEUS_API_KEY"))
    orpheus_endpoint: Optional[str] = field(default_factory=lambda: os.getenv("ORPHEUS_ENDPOINT", ""))
    orpheus_voice: str = "zoe"

    # any server speaking openai's /audio/speech. its own url and key, not the
    # mind's: a voice server is rarely the one that thinks
    tts_compat_base_url: str = field(default_factory=lambda: os.getenv("TTS_COMPAT_BASE_URL", ""))
    tts_compat_key: Optional[str] = field(default_factory=lambda: os.getenv("TTS_COMPAT_API_KEY"))
    tts_compat_model: str = "tts-1"
    tts_compat_voice: str = "alloy"
    tts_compat_speed: float = 1.0

    # kokoro tts (onnx)
    kokoro_model: str = "kokoro-v1.0.fp16.onnx"
    kokoro_voices_file: str = "voices-v1.0.bin"
    kokoro_voice: str = "af_bella"
    kokoro_speed: float = 1.0
    kokoro_lang: str = "en-us"

    # supertonic: one local voice for every language. The voice is one of F1-F5
    # and M1-M5, a style of your own in data/voices, or a blend like F1:70+F3:30
    supertonic_voice: str = "F1"
    supertonic_steps: int = 5

    # piper: the lightest local one. Empty takes the first voice of her language
    piper_voice: str = ""

    # the hosted voices. An empty voice takes the first one of the account
    elevenlabs_key: Optional[str] = field(default_factory=lambda: os.getenv("ELEVENLABS_API_KEY"))
    elevenlabs_voice: str = ""
    elevenlabs_model: str = "eleven_v4_turbo"
    elevenlabs_stability: float = 0.5
    elevenlabs_similarity: float = 0.75
    elevenlabs_style: float = 0.0
    cartesia_key: Optional[str] = field(default_factory=lambda: os.getenv("CARTESIA_API_KEY"))
    cartesia_voice: str = ""
    cartesia_model: str = "sonic-3.6"
    deepgram_key: Optional[str] = field(default_factory=lambda: os.getenv("DEEPGRAM_API_KEY"))
    deepgram_voice: str = ""
    # gemini's voice uses google_key, the same as its models
    gemini_tts_voice: str = "Kore"
    gemini_tts_model: str = "gemini-3.8-flash-lite-tts"
    gemini_tts_style: str = ""

    # what happens to her voice after the engine, whichever it is. At these
    # values it is the engine's own sound, sample for sample. See tts/effects.py
    voice: Dict[str, Any] = field(default_factory=lambda: {
        "speed": 1.0,          # on top of the engine's own
        "pitch": 0.0,          # semitones
        "bass": 0.0,           # dB
        "treble": 0.0,         # dB
        "warmth": 0.0,         # from here 0 to 1
        "evenness": 0.0,
        "room": 0.0,
        "echo": 0.0,
        "chorus": 0.0,
        "robot": 0.0,
        "radio": 0.0,
        "gain": 0.0,           # dB
        "mood_pitch": False,   # her mood moves the pitch of engines with no knob for it
        "pronunciations": [],  # "GG=gi gi": said that way, still written the other
        "languages": [],       # "en=kokoro/af_heart": who speaks when she answers in it
        "backup": "off",       # the engine that speaks when hers cannot
    })

    # avatar: one slot per mood, derived so a new mood is never avatar-less.
    # Used by the `png` backend; the others have their own maps under `stage`.
    avatar_map: Dict[str, Dict[str, str]] = field(default_factory=default_avatar_map)

    png_dir: str = "data/pngs"

    # how she is put on screen. Two independent choices, because "PNG avatar with
    # the nicer browser caption" and "3D body with the bubble still in OBS" are
    # both setups people actually want.
    stage: Dict[str, Any] = field(default_factory=lambda: {
        "avatar_backend": "png",       # png | model | vtube_studio
        "png_render": "obs",           # png avatar drawn in an obs source, or in the browser source
        "caption_backend": "obs",      # obs | stage | off
        "lipsync_fps": 30,             # how often the mouth is told what to do

        # the `model` backend
        "model_path": "",              # the .vrm you bring; never shipped with the repo
        "models_dir": "data/models",   # where the dashboard's library keeps and downloads models
        "clips_dir": "data/clips",     # .vrma behaviours, which are portable and are
        "shot": "bust",                # bust | half | full, framed off the head bone
        "mood_clips": {},              # mood -> clip name, all optional
        "idle_clip": "idle_loop",      # the clip always playing under her; empty for a procedural pose
        "state_clips": {},             # state -> clip carrying her in it, instead of idle_clip
        "expression_intensity": 0.7,   # how strongly a mood shows on the face, 0-1
        "face_blend_blink": True,      # a blink softens under a face whose eyes are already shut
        "mouth_under_emotion": 0.5,    # how much lip sync survives under a full emotion, 0-1
        "background": "",              # a colour behind her, or empty for transparent
        "light_preset": "flat",        # flat | soft | studio; flat is the original two-light rig
        "max_fps": 0,                  # cap the browser source; 0 follows the display

        # the `vtube_studio` backend: nothing is bundled, it talks to yours
        "vts_host": "127.0.0.1",
        "vts_port": 8001,
        "vts_expressions": {},         # mood -> expression file in the user's model
        "vts_clips": {},               # clip name -> hotkey id in the user's model
        "vts_mouth_param": "MouthOpen",
        "vts_mouth_form_param": "",    # a mouth that also changes shape, if yours has one
        "vts_life": False,             # head, eyes and blinks injected when there is no webcam
        "vts_life_params": {},         # signal -> vts input parameters, "-" inverts; replaces the default per signal
    })

    # typing animation
    text_line_width: int = 40
    text_lines: Optional[int] = 4
    text_font_size: int = 75
    text_min_font_size: int = 55
    text_font_step: int = 2
    typing_delay: float = 0.03
    text_min_duration: float = 2.0

    # staying current. `check` is the only thing here that reaches the network,
    # and it only ever talks to the remote this copy was cloned from; `apply`
    # is a button that runs `git pull` and a build, so it is separately
    # revocable for anyone who would rather update from a terminal.
    updates: Dict[str, Any] = field(default_factory=lambda: {
        "check": True,
        "allow_web_apply": True,
    })

    # who she is called. The prose lives in soul.md; this is the structured part
    # every other path needs — the gate's trigger words, the prompt placeholders,
    # the name her own messages are filed under, the dashboard chrome.
    persona: Dict[str, Any] = field(default_factory=lambda: {
        "name": DEFAULT_NAME,
        "pronouns": DEFAULT_PRONOUNS,
        "role": "",        # what she is there for, in a sentence; empty = only the soul says
        "owner": "",       # what she calls the person who runs her
    })

    # skills
    skills: Dict[str, Dict[str, Any]] = field(default_factory=lambda: {
        # whether she has a voice at all, and where it may be heard
        "speak": {
            "enabled": True,
            "aloud": True,          # out of this machine: speakers, dashboard page, stream
            "calls": True,          # in discord voice calls
            "dashboard": "voice",   # the dashboard chat: voice (written and read out loud) | written
            "prompt_path": "data/prompts/speak.md"
        },
        # any skill also takes "instructions": the owner's own words, added to its rules
        "monologue": {
            "enabled": False,
            "prompt_path": "data/prompts/monologue.md",
            "interval_seconds": 0,  # 0 = follow consciousness.idle_after
            "in_a_row": 0,          # thoughts to an empty room before she waits; 0 = no limit
            "topics": [],
            "sparks": True          # may start from her self-lore and her open notes
        },
        # everything Bea remembers now lives in one sqlite file; the embedding
        # model is multilingual because her people write in italian
        "memory": {
            "enabled": True,
            "db_path": "data/bea.db",
            "embedding_model": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
            "embedding_cache_dir": "data/embeddings_cache",
            "min_similarity": 0.35,
            "recall_limit": 3,      # of each kind, on every turn
            "notes_shown": 3,
            "diary_pages": 2,
            "during_day": True      # goes over the day while it goes on, not only at night
        },
        "social_memory": {
            "enabled": True
        },
        "dream": {
            "enabled": True,
            "hour": 4,         # she consolidates at night, without being asked
            "catch_up": True,  # off at that hour: she does it the next day, when it is quiet
            "interrupt": "daytime"  # which dreams a word ends: never, daytime, always
        },
        "minecraft": {
            "enabled": False,
            "server_url": "ws://127.0.0.1:8080",
            "idle_nudge_seconds": 30,   # 0 = she only ever reacts, never starts
            "commentary_seconds": 20,   # 0 = nothing asked of her mid-action
            "build_scripts": True,      # she may draw a build with a short script
            "chat_commands": False,     # she may type server commands (/tpa, /home...)
            "vision": False,            # she looks at her screen; needs a model that takes images
            "vision_seconds": 10,       # between two looks
            "system_prompt_path": "data/prompts/minecraft.md"
        },
        # the oauth token is deliberately absent: read from TWITCH_OAUTH_TOKEN.
        # reading chat needs no credentials at all (anonymous irc).
        "twitch": {
            "enabled": False,
            "channel": "",
            "nick": ""
        },
        # reading needs no account. To write: the client id here, and
        # YOUTUBE_CLIENT_SECRET and YOUTUBE_REFRESH_TOKEN in `.env`
        "youtube": {
            "enabled": False,
            "channel": "",      # a handle, or a link to the channel or the stream
            "client_id": ""
        },
        # off by default: what is on the screen goes to the model
        "screen": {
            "enabled": False,
            "source": "auto",       # screen, obs, or whichever of the two works
            "monitor": 1,           # 0 = all of them side by side
            "obs_source": "",       # empty = the scene that is on air
            "look_seconds": 5,      # between two looks, kept here and sent nowhere
            "comment_seconds": 60   # 0 = she never speaks up about it herself
        },
        # the token is read from TWITCH_BROADCASTER_TOKEN: without one she has
        # only what OBS can do
        "director": {
            "enabled": False,
            "switch_scenes": True,
            "scenes": [],           # the ones she may put on air; empty = none
            "polls": True,
            "predictions": True,
            "confirm_payouts": True,    # she names the winner, the owner pays
            "clips": True,
            "auto_clips": True,     # raids, big gifts, dying, chat going off
            "clip_cooldown": 180    # seconds between two of those
        },
        # the shared secret is read from DONATION_SECRET
        "donations": {
            "enabled": False,
            "react_from": 0,        # below this she sees it without having to react
            "big_from": 0,
            "goal": "",
            "goal_amount": 0,       # 0 = no goal
            "goal_currency": "EUR"
        },
        # off by default: pages are written by strangers. The search keys are
        # absent on purpose, read from BRAVE_API_KEY and TAVILY_API_KEY
        "web": {
            "enabled": False,
            "search_provider": "auto",   # keyed providers first, keyless always last
            "searxng_url": "",
            "safesearch": "moderate",
            "max_results": 5,
            "max_chars": 6000,
            "long_pages": "passages",   # "model" has the background model read them
            "wait_seconds": 3.0         # past this a lookup finishes in the background
        },
        # the token is deliberately absent: it is read from TELEGRAM_TOKEN
        "telegram": {
            "enabled": False,
            "owner_id": "",
            "allowed_chats": []   # empty = every chat she is added to
        },
        # the discord token is deliberately absent: it is read from DISCORD_TOKEN
        "discord": {
            "enabled": False,
            "api_port": 3030,
            "brain_api_url": "http://127.0.0.1:8000",
            "admin_id": "",
            # polite | natural | bold: how she takes her turn among people talking
            "talk_over": "natural",
            "duck_threshold_ms": 400,
            "interrupt_threshold_ms": 4000,
            # never | group | always: when a line she has started is said to its end
            "finish_lines": "group",
            # how far into her line the person she answers can take the turn back; 0 never
            "give_way_ms": 700,
            "group_size": 3,                 # from this many people on, a call is a group
            # a turn goes to be transcribed in pieces this far into each silence,
            # while the hangover still decides whether it is over; 0 waits it out,
            # -1 picks by transcriber (see transport.early_stt_ms)
            "early_stt_ms": -1,
            # she starts thinking as soon as they go quiet, and drops it if they go on
            "think_ahead": True,
            # the reflex: when she may open her mouth without being asked
            "fill_silences": True,
            "silence_seconds": 6.0,          # quiet for this long and the door opens
            "silence_jitter_seconds": 2.0,   # a fixed threshold sounds like a timer
            "silence_min_gap_seconds": 25.0,
            "unprompted_per_minute": 1       # the number that sets her character
        }
    })

    # unified consciousness loop (single always-on brain)
    consciousness: Dict[str, Any] = field(default_factory=lambda: {
        "idle_after": 240.0,       # seconds of silence before an IDLE perception (monologue = last resort)
        # the batch closes when the senses go quiet for this long, not this
        # long after the first thing arrived
        "window": 0.3,             # quiet gap for a live sense (voice, game)
        # the same for a line heard in a voice call. Zero, because the call says when
        # somebody is still talking and the batch is held for them; 0.3 is what it was
        "call_window": 0.0,
        "text_window": 1.2,        # quiet gap for written text: a person is still typing
        "max_window": 8.0,         # ceiling on one batch, so a busy chat cannot hold the turn
        "burst_steps": 12,         # max steps in one turn: she loops until she calls nothing
        "correlation_timeout": 90.0,  # how long an HTTP caller waits for Bea to respond
        # the one sliding window. The ceiling is the only number anyone needs:
        # the trigger and the ongoing present follow it, so
        # raising it raises how much she actually keeps rather than just how
        # much the emergency valve tolerates. 0 means "follow the ceiling";
        # pin one to take it out of the owner's hands and into your own.
        "context_max_tokens": 150_000,
        "handoff_trigger_tokens": 0,
        "hot_tokens": 0,
        "context_handoff": True,      # off: the window only grows until the ceiling trims it
        "window_persist_after_turn": True,  # off: the window only reaches disk on shutdown
        "dynamic_context_timeout": 5.0,     # seconds a turn waits for recall before answering without it
        # one jsonl a day of every turn she takes: the prompt in force, what she
        # was shown, what she did and what it cost. Nothing leaves the machine.
        "turn_log": True,
        "turn_log_dir": "data/turns",
        "turn_log_days": 14,          # 0 keeps them forever
    })

    # "provider:model" pools per role: round-robin spreads rate limits, the rest
    # of the pool is the fallback. Empty falls back to llm_provider.
    # every model in "mind" must support tool calling, or she never speaks
    # "reasoning" is a latency setting, not a quality one: she answers in a
    # voice call, and a thinking trace before the first token loses the moment
    models: Dict[str, Any] = field(default_factory=lambda: {
        "mind": [],
        "background": [],
        "reasoning": "off",   # off | low | medium | high | auto
        # which openrouter host serves the request: "default" leaves openrouter's own
        # price balancing, latency halved the slow tail of the first token
        "openrouter_sort": "latency",   # latency | throughput | price | default
    })

    # a day, not an event loop: when she starts something on her own, and when
    # she consolidates what happened
    rhythm: Dict[str, Any] = field(default_factory=lambda: {
        "enabled": True,
        "tick_seconds": 900,             # how often the spontaneous check runs
        "spontaneous_enabled": True,
        "spontaneous_probability": 0.15, # even when eligible, usually she doesn't
        "spontaneous_min_silence": 3600, # she spoke recently: more is noise, not presence
        "spontaneous_min_activity": 3,   # a dead room means talking to nobody
    })

    # attention gate: what wakes the mind vs what she merely notices
    attention: Dict[str, Any] = field(default_factory=lambda: {
        "enabled": True,
        "cooldown_seconds": 20,        # she just spoke: let the room breathe
        "voice_cooldown_seconds": 5,   # in a call 20s is not restraint, it is absence
        "quiet_hours": [3, 9],         # never interjects here (being addressed still does)
        "trigger_words": [],           # empty = worked out from persona.name
        "hot_names": [],               # names that pull her into a conversation
        "self_ids": [],                # her own platform ids, to spot replies to her
        "followup_enabled": True,
        "followup_window_seconds": 180,
        "followup_max_turns": 3,
        "followup_max_interposed": 3,
        "followup_active_bonus": 5,
        "followup_lookback": 30,
    })

    # how she feels, and how long it lasts. The mood colours her voice and her
    # prompt; how she *acts* on it is the soul's business, not this block's.
    affect: Dict[str, Any] = field(default_factory=lambda: {
        "enabled": True,
        "half_life_minutes": 25,       # long enough to survive a few exchanges
        "person_half_life_hours": 60,  # a rancour outlives a mood
    })

    # her clock. Empty follows the machine, which is fine on a laptop and wrong
    # in a UTC container where the quiet hours would silently shift
    timezone: str = ""

    # STT
    stt_provider: str = "tinyasr"
    stt_model: str = "whisper-large-v3-turbo"
    # the language the transcriber is pinned to, on every provider. `auto`
    # detects per turn, which is a coin toss on a turn under a second and a
    # wrong answer transcribes *into* the wrong language: italian speech came
    # back as japanese and korean. A call in one known language wants a pin
    stt_language: str = "auto"

    # any server speaking openai's /audio/transcriptions, when stt_provider is
    # "openai_compat". The model is stt_model, as for every provider
    stt_compat_base_url: str = field(default_factory=lambda: os.getenv("STT_COMPAT_BASE_URL", ""))
    stt_compat_key: Optional[str] = field(default_factory=lambda: os.getenv("STT_COMPAT_API_KEY"))

    # Mistral's transcriber. The other hosted ones ride on a key that already
    # has another use: openai_key, deepgram_key, elevenlabs_key
    mistral_key: Optional[str] = field(default_factory=lambda: os.getenv("MISTRAL_API_KEY"))

    # what is hers about hearing, whichever transcriber it is. See STT/ears.py
    hearing: Dict[str, Any] = field(default_factory=lambda: {
        "vocabulary": [],      # names to get right; hers and attention.hot_names are added
        "corrections": [],     # "bae=Bea": what is heard, and what it should have been
        "backup": "off",       # the transcriber that listens when hers cannot
    })

    # local whisper. Only read when stt_provider is "faster_whisper"; the model
    # id comes from stt_model like everywhere else, hosted spellings included
    faster_whisper_device: str = "auto"       # auto | cpu | cuda | mlx (apple silicon gpu)
    faster_whisper_compute_type: str = "auto" # auto picks int8 on cpu, float16 on cuda
    faster_whisper_download_root: str = "data/models/whisper"
    faster_whisper_vad: bool = True           # drops silence, which whisper otherwise invents words for

    # who may reach the web server and how; read once at start, never writable over http
    server: Dict[str, Any] = field(default_factory=lambda: {
        "auth": "auto",          # auto | on | off. auto asks for sign-in when reachable from outside
        "public_url": "",        # the https address a reverse proxy publishes her on
        "trusted_proxies": [],   # whose X-Forwarded-For is believed
        "allowed_hosts": [],     # extra names she answers to
    })

    def __post_init__(self):
        # not settings: facts about this run, never saved or written over http
        self.load_error: Optional[str] = None
        self.guarded_bind: Optional[str] = None
        self.load_from_file()
        redact.watch(self.secret_values)

    def secret_values(self) -> List[str]:
        """Every secret held in memory, for the redaction of what leaves over http."""
        values = [getattr(self, key, None) for key in self.SECRET_KEYS]
        for skill_key, field_name in SECRET_SKILL_FIELDS:
            block = self.skills.get(skill_key)
            values.append(block.get(field_name) if isinstance(block, dict) else None)
        return [value for value in values if isinstance(value, str) and value]

    # the top-level secrets, derived from the one map
    SECRET_KEYS = [key for key in SECRET_ENV_VARS if "." not in key]

    def load_from_file(self):
        """Loads configuration from config.json if it exists."""
        if os.path.exists(CONFIG_FILE):
            try:
                data = json.loads(read_text(Path(CONFIG_FILE)))

                # migration: a config written before `language` was a policy
                # carries the old default, and the old default is a pin. An
                # install updated from there kept transcribing italian speech
                # as english — whisper does not fail on a wrong pin, it
                # translates — and nothing anywhere said so.
                if data.get("config_version") is None and data.get("language") == "en":
                    data["language"] = "auto"
                    logger.warning(
                        "config.json predates the language setting and pins her ears "
                        "to english, which is what it defaulted to rather than "
                        "something anybody chose. Detecting instead. To keep "
                        "english, set it in Settings -> Language, which writes the "
                        "choice down as one."
                    )

                # migration: `language` used to pin the transcriber too. A file
                # from before `stt_language` existed and that pinned one keeps
                # hearing in it, rather than silently going back to detection
                if "stt_language" not in data and "language" in data:
                    pinned = language_module.resolve(data.get("language"))
                    if pinned != language_module.AUTO:
                        data["stt_language"] = pinned

                # migration: the window used to be three independent numbers,
                # and every install carries the three defaults written out. Now
                # they follow the ceiling, so leaving them pinned would make
                # the ceiling a placebo — moved to 0 unless somebody chose
                # something of their own, which stays chosen.
                consciousness = data.get("consciousness")
                if isinstance(consciousness, dict):
                    for key, legacy in (("handoff_trigger_tokens", 120_000),
                                        ("hot_tokens", 30_000)):
                        if consciousness.get(key) == legacy:
                            consciousness[key] = 0
                    # gone: the present is the newest hot_tokens whatever their
                    # age, and a handoff keeps everything after its cut, so
                    # neither an age limit nor a resting size is left to set
                    for key in ("hot_seconds", "handoff_target_tokens"):
                        consciousness.pop(key, None)

                # migration: `consciousness.enabled` is gone — the mind is the
                # only path and is always on. A stored `false` used to leave her
                # mute with every dashboard chat waiting out the 90s correlation
                # timeout, which read as her choosing silence. Drop it so an old
                # file cannot keep that state.
                if isinstance(consciousness, dict):
                    if consciousness.pop("enabled", None) is not None:
                        logger.warning(
                            "config.json carries consciousness.enabled, which no longer "
                            "means anything — the mind is always on. Dropping it."
                        )

                # migration: `group_salience` was declared at 0.6 but never read,
                # so every group message actually pulled at 0.8. A stored 0.6 is
                # the old default somebody saved, not a choice — drop it so the
                # wired default (0.8) keeps the historical behaviour. Anything
                # else was chosen on purpose and stays.
                skills = data.get("skills")
                if isinstance(skills, dict):
                    telegram = skills.get("telegram")
                    if isinstance(telegram, dict) and telegram.get("group_salience") == 0.6:
                        telegram.pop("group_salience", None)
                        logger.warning(
                            "config.json carries telegram.group_salience 0.6, which was "
                            "the displayed default of a setting that was never read — "
                            "group messages always pulled at 0.8. Dropping it so the "
                            "behaviour stays what it was. Set Group pull explicitly "
                            "to keep 0.6."
                        )

                # migration: image to avatar source
                if "obs_image_source" in data and "obs_avatar_source" not in data:
                    data["obs_avatar_source"] = data.pop("obs_image_source")

                # migration: the moods were renamed to the plain names of the
                # feelings, and every one of these dicts is keyed by mood
                if "avatar_map" in data:
                    data["avatar_map"] = rename_legacy(data["avatar_map"])
                stage = data.get("stage")
                if isinstance(stage, dict):
                    for key in ("mood_clips", "vts_expressions", "vts_clips"):
                        if key in stage:
                            stage[key] = rename_legacy(stage[key])

                # update fields
                for key, value in data.items():
                    if key == "config_version":
                        # what this build understands, not what was written by
                        # whatever wrote the file last
                        continue
                    if hasattr(self, key):
                        # env always wins for secrets; config.json only fills a
                        # var that is not set
                        if key in self.SECRET_KEYS:
                            current_val = getattr(self, key, None)
                            if current_val:
                                continue  # env var is set → it always wins
                            if value is None or value == "":
                                continue  # env var not set and config.json empty → nothing to apply
                            # env var not set but config.json has a value → use it

                        current = getattr(self, key, None)
                        if isinstance(current, dict) and isinstance(value, dict):
                            setattr(self, key, deep_merge(current, value))
                        else:
                            setattr(self, key, value)

            except Exception as e:
                # a file that may have asked for sign-in and cannot be read must not open her up
                self.load_error = str(e)
                logger.error(f"Error loading config.json: {e}")

    def save_to_file(self):
        """Saves current configuration to config.json, EXCLUDING secrets."""
        data = asdict(self)
        kept = self._move_to_env()

        # security: strip secrets
        for secret in self.SECRET_KEYS:
            if secret not in kept:
                data.pop(secret, None)

        skills = data.get("skills", {})
        for skill_key, field_name in SECRET_SKILL_FIELDS:
            if f"{skill_key}.{field_name}" in kept:
                continue
            if skills.get(skill_key, {}).pop(field_name, None):
                logger.warning(
                    f"Not persisting skills.{skill_key}.{field_name} to {CONFIG_FILE}. "
                    f"Set it via the environment instead."
                )

        try:
            # atomic: a torn config.json is read back as defaults on the next start
            atomic_write_text(Path(CONFIG_FILE), json.dumps(data, indent=4))
            logger.info(f"Configuration saved to {CONFIG_FILE} (secrets excluded)")
        except Exception as e:
            logger.error(f"Error saving config.json: {e}")

    def _move_to_env(self) -> List[str]:
        """Writes to `.env` the secrets an older config.json carried.

        Returns the ones that could not be moved and so must stay where they are.
        """
        # imported late: the secrets module reads the map declared above
        from src.core import secrets as secret_store

        kept = []
        for path in MOVED_TO_ENV:
            skill, field_name = secret_store.split(path)
            value = (self.skills.get(skill, {}).get(field_name) if skill
                     else getattr(self, field_name, ""))
            if not value or os.environ.get(SECRET_ENV_VARS[path]):
                continue
            try:
                secret_store.persist({path: str(value)})
            except (OSError, ValueError):
                kept.append(path)
        return kept

    def public_dict(self) -> Dict[str, Any]:
        """The config as the UI may see it: every secret removed or masked.

        Masked (rather than removed) nested secrets so the UI can still show
        'a token is set'.
        """
        data = asdict(self)

        for secret in self.SECRET_KEYS:
            data.pop(secret, None)

        data["skills"] = self.public_skills()
        return data

    def public_skills(self) -> Dict[str, Dict[str, Any]]:
        """Every skill block as the UI may see it, with its secrets masked.

        A key typed into the dashboard lives in the block in memory until the
        next start, so any endpoint handing a block out must go through here.
        """
        skills = copy.deepcopy(self.skills)
        for skill_key, field_name in SECRET_SKILL_FIELDS:
            block = skills.get(skill_key)
            if not isinstance(block, dict):
                continue
            # from the next start on it is in the environment and no longer in the block
            kept = block.get(field_name) or os.environ.get(SECRET_ENV_VARS[f"{skill_key}.{field_name}"])
            if kept or field_name in block:
                block[field_name] = MASK if kept else ""
        return skills
