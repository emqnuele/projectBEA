# Configuration Reference

← [Back to README](../README.md) | [Setup](setup.md)

---

## Where a value comes from

The engine reads `config.json` from the working directory and `.env` from the
working directory or one of its parents. `BEA_CONFIG_FILE` and `BEA_ENV_FILE`
point at other files (the container sets both).

| Field type | Priority, highest first |
|---|---|
| **secrets** (the list below) | CLI flag → environment variable (`.env` included) → `config.json` → unset |
| **everything else** | CLI flag → `config.json` → default in `src/core/config.py` |

For a secret, a set and non-empty environment variable always beats
`config.json`. A real environment variable also beats the same name in `.env`,
which never overwrites what the process already has.

Some non-secret fields take their **default** from the environment
(`openai_compat_base_url`, `anthropic_compat_base_url`, `local_base_url`,
`tts_compat_base_url`, `stt_compat_base_url`). Here `config.json` wins: once the
key is written there, even as `""`, the variable is no longer read.

Objects are merged key by key over the defaults, so a `config.json` can carry
only the keys it changes. Lists replace the default whole. A `config.json` that
cannot be parsed is reported in the log and the defaults are used.

`config.json` is gitignored. `bea --setup` writes it, or copy
`config.example.json`.

### Secrets

| Field | Environment variable |
|---|---|
| `openrouter_key` | `OPENROUTER_API_KEY` |
| `openai_key` | `OPENAI_API_KEY` |
| `groq_key` | `GROQ_API_KEY` |
| `google_key` | `GOOGLE_API_KEY` |
| `claude_key` | `ANTHROPIC_API_KEY` |
| `openai_compat_key` | `OPENAI_COMPAT_API_KEY` |
| `anthropic_compat_key` | `ANTHROPIC_COMPAT_API_KEY` |
| `local_key` | `LOCAL_API_KEY` |
| `orpheus_key` | `ORPHEUS_API_KEY` |
| `orpheus_endpoint` | `ORPHEUS_ENDPOINT` |
| `tts_compat_key` | `TTS_COMPAT_API_KEY` |
| `stt_compat_key` | `STT_COMPAT_API_KEY` |
| `obs_password` | `OBS_PASSWORD` |
| `skills.discord.token` | `DISCORD_TOKEN` |
| `skills.telegram.token` | `TELEGRAM_TOKEN` |
| `skills.twitch.oauth_token` | `TWITCH_OAUTH_TOKEN` |
| `skills.director.broadcaster_token` | `TWITCH_BROADCASTER_TOKEN` |
| `skills.youtube.client_secret` | `YOUTUBE_CLIENT_SECRET` |
| `skills.youtube.refresh_token` | `YOUTUBE_REFRESH_TOKEN` |
| `skills.web.brave_api_key` | `BRAVE_API_KEY` |
| `skills.web.tavily_api_key` | `TAVILY_API_KEY` |
| `skills.donations.secret` | `DONATION_SECRET` |

No secret is written to `config.json`: a save strips them all. One typed into
the dashboard or set with `bea secrets set` is written to `.env` under the
variable above, and the running process picks it up. Emptying the field clears
the variable. If `.env` cannot be written the whole save is refused.

`GET /config` omits the top-level secrets and returns the skill ones as
`********`; posting the mask back changes nothing. A `config.json` that still
holds `obs_password` or `skills.donations.secret` has them moved to `.env` at
the next save.

---

## config.json: the defaults

Every writable field with its default, secrets left out.

```json
{
    "config_version": 1,
    "language": "auto",
    "soul_path": "data/prompts/soul.md",
    "system_prompt_path": "data/prompts/chat.md",
    "operating_prompt_path": "data/prompts/operating.md",
    "llm_provider": "openrouter",
    "openrouter_model": "deepseek/deepseek-v4-flash",
    "openai_model": "gpt-5",
    "groq_model": "openai/gpt-oss-20b",
    "google_model": "gemini-3.8-flash",
    "claude_model": "claude-sonnet-5",
    "openai_compat_base_url": "",
    "openai_compat_model": "",
    "openai_compat_api": "chat",
    "anthropic_compat_base_url": "",
    "anthropic_compat_model": "",
    "local_base_url": "http://localhost:11434/v1",
    "local_model": "qwen3:8b",
    "obs_text_source": "AIText",
    "obs_avatar_source": "BeaPNG",
    "obs_source_type": "image",
    "obs_host": "localhost",
    "obs_port": 4455,
    "obs_timeout": 2.0,
    "audio_device": "",
    "audio_device_id": null,
    "audio_buffer_ms": 100,
    "audio_idle_close_s": 30.0,
    "audio_latency_s": 0.0,
    "tts_provider": "edge",
    "tts_voice": "en-US-AvaNeural",
    "tts_pitch": "+5Hz",
    "tts_rate": "+10%",
    "tts_volume": "+33%",
    "orpheus_voice": "zoe",
    "tts_compat_base_url": "",
    "tts_compat_model": "tts-1",
    "tts_compat_voice": "alloy",
    "tts_compat_speed": 1.0,
    "kokoro_model": "kokoro-v1.0.fp16.onnx",
    "kokoro_voices_file": "voices-v1.0.bin",
    "kokoro_voice": "af_bella",
    "kokoro_speed": 1.0,
    "kokoro_lang": "en-us",
    "avatar_map": {
        "neutral": {
            "idle": "",
            "talking": ""
        },
        "happy": {
            "idle": "",
            "talking": ""
        },
        "sad": {
            "idle": "",
            "talking": ""
        },
        "angry": {
            "idle": "",
            "talking": ""
        },
        "surprised": {
            "idle": "",
            "talking": ""
        },
        "disgusted": {
            "idle": "",
            "talking": ""
        },
        "bored": {
            "idle": "",
            "talking": ""
        }
    },
    "png_dir": "data/pngs",
    "stage": {
        "avatar_backend": "png",
        "png_render": "obs",
        "caption_backend": "obs",
        "lipsync_fps": 30,
        "model_path": "",
        "models_dir": "data/models",
        "clips_dir": "data/clips",
        "shot": "bust",
        "mood_clips": {},
        "idle_clip": "idle_loop",
        "state_clips": {},
        "expression_intensity": 0.7,
        "face_blend_blink": true,
        "mouth_under_emotion": 0.5,
        "background": "",
        "light_preset": "flat",
        "max_fps": 0,
        "vts_host": "127.0.0.1",
        "vts_port": 8001,
        "vts_expressions": {},
        "vts_clips": {},
        "vts_mouth_param": "MouthOpen",
        "vts_mouth_form_param": "",
        "vts_life": false,
        "vts_life_params": {}
    },
    "text_line_width": 40,
    "text_lines": 4,
    "text_font_size": 75,
    "text_min_font_size": 55,
    "text_font_step": 2,
    "typing_delay": 0.03,
    "text_min_duration": 2.0,
    "updates": {
        "check": true,
        "allow_web_apply": true
    },
    "persona": {
        "name": "Bea",
        "pronouns": "she/her",
        "role": "",
        "owner": ""
    },
    "skills": {
        "speak": {
            "enabled": true,
            "aloud": true,
            "calls": true,
            "dashboard": "voice",
            "prompt_path": "data/prompts/speak.md"
        },
        "monologue": {
            "enabled": false,
            "prompt_path": "data/prompts/monologue.md",
            "interval_seconds": 0,
            "in_a_row": 0,
            "topics": [],
            "sparks": true
        },
        "memory": {
            "enabled": true,
            "db_path": "data/bea.db",
            "embedding_model": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
            "embedding_cache_dir": "data/embeddings_cache",
            "min_similarity": 0.35,
            "recall_limit": 3,
            "notes_shown": 3,
            "diary_pages": 2,
            "during_day": true
        },
        "social_memory": {
            "enabled": true
        },
        "dream": {
            "enabled": true,
            "hour": 4
        },
        "minecraft": {
            "enabled": false,
            "server_url": "ws://127.0.0.1:8080",
            "idle_nudge_seconds": 30,
            "commentary_seconds": 20,
            "build_scripts": true,
            "chat_commands": false,
            "vision": false,
            "vision_seconds": 10,
            "system_prompt_path": "data/prompts/minecraft.md"
        },
        "twitch": {
            "enabled": false,
            "channel": "",
            "nick": ""
        },
        "youtube": {
            "enabled": false,
            "channel": "",
            "client_id": ""
        },
        "screen": {
            "enabled": false,
            "source": "auto",
            "monitor": 1,
            "obs_source": "",
            "look_seconds": 5,
            "comment_seconds": 60
        },
        "director": {
            "enabled": false,
            "switch_scenes": true,
            "scenes": [],
            "polls": true,
            "predictions": true,
            "confirm_payouts": true,
            "clips": true,
            "auto_clips": true,
            "clip_cooldown": 180
        },
        "donations": {
            "enabled": false,
            "react_from": 0,
            "big_from": 0,
            "goal": "",
            "goal_amount": 0,
            "goal_currency": "EUR"
        },
        "web": {
            "enabled": false,
            "search_provider": "auto",
            "searxng_url": "",
            "safesearch": "moderate",
            "max_results": 5,
            "max_chars": 6000,
            "long_pages": "passages",
            "wait_seconds": 3.0
        },
        "telegram": {
            "enabled": false,
            "owner_id": "",
            "allowed_chats": []
        },
        "discord": {
            "enabled": false,
            "api_port": 3030,
            "brain_api_url": "http://127.0.0.1:8000",
            "admin_id": "",
            "talk_over": "natural",
            "duck_threshold_ms": 400,
            "interrupt_threshold_ms": 4000,
            "finish_lines": "group",
            "give_way_ms": 700,
            "group_size": 3,
            "early_stt_ms": -1,
            "think_ahead": true,
            "fill_silences": true,
            "silence_seconds": 6.0,
            "silence_jitter_seconds": 2.0,
            "silence_min_gap_seconds": 25.0,
            "unprompted_per_minute": 1
        }
    },
    "consciousness": {
        "idle_after": 240.0,
        "window": 0.3,
        "call_window": 0.0,
        "text_window": 1.2,
        "max_window": 8.0,
        "burst_steps": 12,
        "correlation_timeout": 90.0,
        "context_max_tokens": 150000,
        "handoff_trigger_tokens": 0,
        "hot_tokens": 0,
        "context_handoff": true,
        "window_persist_after_turn": true,
        "dynamic_context_timeout": 5.0,
        "turn_log": true,
        "turn_log_dir": "data/turns",
        "turn_log_days": 14
    },
    "models": {
        "mind": [],
        "background": [],
        "reasoning": "off",
        "openrouter_sort": "latency"
    },
    "rhythm": {
        "enabled": true,
        "tick_seconds": 900,
        "spontaneous_enabled": true,
        "spontaneous_probability": 0.15,
        "spontaneous_min_silence": 3600,
        "spontaneous_min_activity": 3
    },
    "attention": {
        "enabled": true,
        "cooldown_seconds": 20,
        "voice_cooldown_seconds": 5,
        "quiet_hours": [
            3,
            9
        ],
        "trigger_words": [],
        "hot_names": [],
        "self_ids": [],
        "followup_enabled": true,
        "followup_window_seconds": 180,
        "followup_max_turns": 3,
        "followup_max_interposed": 3,
        "followup_active_bonus": 5,
        "followup_lookback": 30
    },
    "affect": {
        "enabled": true,
        "half_life_minutes": 25,
        "person_half_life_hours": 60
    },
    "timezone": "",
    "stt_provider": "tinyasr",
    "stt_model": "whisper-large-v3-turbo",
    "stt_language": "auto",
    "hearing": { "vocabulary": [], "corrections": [], "backup": "off" },
    "stt_compat_base_url": "",
    "faster_whisper_device": "auto",
    "faster_whisper_compute_type": "auto",
    "faster_whisper_download_root": "data/models/whisper",
    "faster_whisper_vad": true,
    "server": {
        "auth": "auto",
        "public_url": "",
        "trusted_proxies": [],
        "allowed_hosts": []
    }
}
```

`config.example.json` is a starting file, not a dump of the defaults. It fills
the `mind` and `background` pools, hears with `tinyasr` and picks an
Italian EdgeTTS voice (`it-IT-IsabellaNeural`, `+13Hz`, `+12%`).

---

## Core

| Key | Default | Description |
|---|---|---|
| `config_version` | `1` | Which meaning of the file to read it with. See [Languages](languages.md#config_version) |
| `language` | `"auto"` | The language she uses when she speaks first. She answers in the language of the message she is answering. See [Languages](languages.md) |
| `timezone` | `""` | IANA name (`Europe/Rome`) for the clock she is told, the diary and the dream hour. Empty follows the machine. Quiet hours follow the machine clock regardless |
| `soul_path` | `data/prompts/soul.md` | Who she is. Prepended to every context |
| `operating_prompt_path` | `data/prompts/operating.md` | How she works: how she answers, what she notices. How she talks is in `skills.speak.prompt_path`, read only while she has a [voice](skills/speak.md) |
| `system_prompt_path` | `data/prompts/chat.md` | Read only when the operating manual is empty or missing |
| `persona.name` | `"Bea"` | Her name. Fills `{name}` in the prompts and is always one of the words she answers to |
| `persona.pronouns` | `"she/her"` | `subject/object[/possessive]`, for the pronoun placeholders in the prompts |
| `persona.role` | `""` | One sentence on what she is there for, added to her prompt. A [preset](setup.md) fills it |
| `persona.owner` | `""` | What she calls the person who runs her. Set in Settings → Personality |
| `llm_provider` | `"openrouter"` | Used by a role whose `models` pool is empty. One of `openrouter`, `openai`, `groq`, `google`, `claude`, `openai_compat`, `anthropic_compat`, `local` |
| `<provider>_model` | see above | The model that provider uses for a role with an empty pool |
| `openai_compat_base_url` / `anthropic_compat_base_url` | `""` | Your endpoint, ending in `/v1`. Empty means the provider cannot be built and is skipped with a warning |
| `openai_compat_api` | `"chat"` | `chat` or `responses`, whichever your endpoint speaks |
| `local_base_url` | `"http://localhost:11434/v1"` | Ollama. LM Studio answers at `http://localhost:1234/v1` |
| `local_model` | `"qwen3:8b"` | Any model the runner serves. A model used by `mind` must support tool calling |

---

## models: the role pools

```json
"models": {
  "mind":       ["openrouter:deepseek/deepseek-v4-flash", "groq:openai/gpt-oss-120b"],
  "background": ["openrouter:google/gemma-4-31b-it:free", "groq:openai/gpt-oss-20b"],
  "reasoning": "off",
  "openrouter_sort": "latency"
}
```

A spec is `"provider:model"`, split on the first `:`, so OpenRouter ids keep
their `/` and their `:free` suffix. A pool with more than one model rotates on
every call and tries the next one when a call fails.

| Role | Used by | Requirement |
|---|---|---|
| `mind` | the consciousness | must support tool calling |
| `background` | diary, dreamer, person profiles, context handoff | any model |

| Key | Default | Description |
|---|---|---|
| `reasoning` | `"off"` | How much the model thinks before answering: `off`, `low`, `medium`, `high`, or `auto` for the model's own default |
| `openrouter_sort` | `"latency"` | Which host OpenRouter routes to when several serve a model: `latency`, `throughput`, `price`, or `default` for OpenRouter's own balancing. `tools/llm_ttft.py` measures the difference |

A role with an empty pool uses `llm_provider` with `<provider>_model`. A spec
whose provider has no key or URL is skipped. If `mind` ends up with no usable
model the engine refuses to start.

[LLM modules →](modules/llm.md)

---

## consciousness

The one loop. It has no off switch.

| Key | Default | Description |
|---|---|---|
| `idle_after` | `240.0` | Seconds of silence before an idle perception. Used by the `monologue` skill, unless `skills.monologue.interval_seconds` says otherwise |
| `window` | `0.3` | The quiet gap a live sense waits for one more event before the batch closes |
| `call_window` | `0.0` | The same for a line heard in a voice call, where the call itself reports who is still talking |
| `text_window` | `1.2` | The same for written messages |
| `max_window` | `8.0` | Ceiling on how long one batch stays open |
| `burst_steps` | `12` | Most steps one turn may take |
| `correlation_timeout` | `90.0` | Seconds an HTTP caller waits for her reply |
| `context_max_tokens` | `150000` | Size of the sliding window, 150000 to 500000. Applies without a restart |
| `handoff_trigger_tokens` | `0` | Window size that starts a recap. `0` is 80% of `context_max_tokens`. Must stay above `hot_tokens` |
| `hot_tokens` | `0` | Newest tokens a recap keeps word for word. `0` is 20% of `context_max_tokens` |
| `context_handoff` | `true` | Off, no recap is written and the window is trimmed at the ceiling |
| `window_persist_after_turn` | `true` | Off, the window reaches disk only on shutdown |
| `dynamic_context_timeout` | `5.0` | Seconds a turn waits for recalled memories before going on without them |
| `turn_log` | `true` | Writes one JSONL file a day with every turn: prompt, input, actions, cost. It stays on this machine |
| `turn_log_dir` | `"data/turns"` | Where those files go |
| `turn_log_days` | `14` | Days they are kept. `0` keeps them forever |

---

## attention

Gives every perception a priority from 0 to 1 and orders the frame by it.
Nothing is dropped. [How it works →](architecture.md#attention)

Being addressed (by name, in a DM, by a mention or reply, by the owner, by a
donation, or by a reply to something she just asked that person) is priority
1.0. Everything else is scored.

| Key | Default | Description |
|---|---|---|
| `enabled` | `true` | Declared, but nothing in the engine reads it |
| `cooldown_seconds` | `20` | For this long after she spoke in a conversation, unaddressed lines there score 0 |
| `voice_cooldown_seconds` | `5` | The same, for speech in a call |
| `quiet_hours` | `[3, 9]` | Start and end hour. Unaddressed lines score 0, and she starts no conversation on her own |
| `trigger_words` | `[]` | Extra words that count as calling her. Her name (and first name) always count. One typo is tolerated |
| `hot_names` | `[]` | Words that raise a line's score without counting as a call |
| `self_ids` | `[]` | Her own platform ids, to recognise a reply to her |
| `followup_enabled` | `true` | Treat an answer to her as addressed to her, even with no name or mention. A reply to or mention of somebody else is not one |
| `followup_window_seconds` | `180` | How long after she spoke an answer still counts |
| `followup_max_turns` | `3` | Turns in a row she grants one person before they must call her again |
| `followup_max_interposed` | `3` | Other lines allowed between her line and the reply |
| `followup_active_bonus` | `5` | Most extra lines allowed on top of that in a busy conversation |
| `followup_lookback` | `30` | How many turns of the window the check reads |

---

## rhythm

The slow clock that lets her start something.

| Key | Default | Description |
|---|---|---|
| `enabled` | `true` | Runs the clock. Off, reminders do not come back either |
| `tick_seconds` | `900` | How often it checks |
| `spontaneous_enabled` | `true` | Whether she may open a conversation herself |
| `spontaneous_probability` | `0.15` | Chance she does when a conversation qualifies |
| `spontaneous_min_silence` | `3600` | Seconds since she last spoke there |
| `spontaneous_min_activity` | `3` | Fewest messages there in the last 30 minutes |
| `cross_platform` | `true` | Whether she may carry something from one platform to another |

A conversation is considered only if it was live in the last six hours. The owner's chat
on the dashboard is one of them.

---

## affect

Whether what happens to her persists, and for how long. [How it works →](architecture.md#mood)

| Key | Default | Description |
|---|---|---|
| `enabled` | `true` | Off, every line starts from neutral and nothing carries over |
| `half_life_minutes` | `25` | Minutes until a mood is half as strong |
| `person_half_life_hours` | `60` | Hours until how she stands with someone is half as strong. She can say what it was over for as long as it shows |

---

## OBS

| Key | Default | Description |
|---|---|---|
| `obs_host` / `obs_port` | `localhost` / `4455` | obs-websocket 5.x |
| `obs_password` | `""` | A secret: `OBS_PASSWORD`. Empty if authentication is off in OBS |
| `obs_timeout` | `2.0` | Seconds one request may take. Past it the socket is closed and reopened, so an OBS that hangs is never waited on for longer. |
| `obs_avatar_source` | `"BeaPNG"` | Source name for the avatar |
| `obs_source_type` | `"image"` | `image` for PNG, `media` for MP4/GIF/WebM |
| `obs_text_source` | `"AIText"` | Source name for the speech bubble |

If OBS is not running the connection fails with a warning and everything else
continues. [OBS module →](modules/obs.md)

---

## Audio and TTS

| Key | Default | Description |
|---|---|---|
| `audio_device` | `""` | The output her voice plays on, **by name** (Settings → Voice lists them). Empty follows the system default. A name that is not plugged in falls back to the default until it is; a Windows name cut short by the MME api still matches |
| `audio_device_id` | `null` | The old way: a position in the device list, used only when `audio_device` is empty. Positions move whenever a monitor or a headset is plugged in, so the doctor warns about it |
| `audio_buffer_ms` | `100` | Settings → Voice → Advanced, like the two below. The most of her voice written ahead of the speaker. Less stops sooner when she is talked over (a barge-in is heard within this plus the device's latency). It is a ceiling: the stream's own buffer can be smaller (about 85 ms on MacBook speakers, about 300 ms on a bluetooth headset). Floor 20 |
| `audio_idle_close_s` | `30` | Seconds of silence before the sound card is let go. `0` keeps it open |
| `audio_latency_s` | `0` | The latency asked of PortAudio. `0` is its default, the quickest to the speaker. A larger value gives the stream a bigger buffer, for a machine busy enough that her voice breaks up, at the price of a later first sound: on MacBook speakers `0.1` measured 40 ms to the speaker instead of 5 |
| `tts_provider` | `"edge"` | `edge`, `supertonic`, `kokoro`, `piper`, `elevenlabs`, `cartesia`, `deepgram`, `gemini`, `orpheus` or `openai_compat`; an unknown name falls back to `edge`. Changing it loads the new one while she goes on with the old |
| `voice` | `{}` | What makes the voice hers on any engine, see [below](#voice-style) |
| `tts_voice` / `tts_pitch` / `tts_rate` / `tts_volume` | `en-US-AvaNeural`, `+5Hz`, `+10%`, `+33%` | EdgeTTS |
| `orpheus_voice` | `"zoe"` | Orpheus. Key and endpoint come from the environment |
| `tts_compat_base_url` | `""` | Any server speaking OpenAI's `/audio/speech`, up to and including `/v1`. Its key is `TTS_COMPAT_API_KEY`, its own and not the mind's |
| `tts_compat_model` / `tts_compat_voice` / `tts_compat_speed` | `tts-1`, `alloy`, `1.0` | Whatever that server calls them. Every language is allowed: the voices are the server's |
| `kokoro_model` / `kokoro_voices_file` | `kokoro-v1.0.fp16.onnx`, `voices-v1.0.bin` | Downloaded on first run if missing, each from the release asset of the same basename. A bare name is kept in `data/models/`, unless the file is already in the working directory. The `v0.19` names of an older config (`kokoro-v0_19.onnx`, `voices.json`) are read as these |
| `kokoro_voice` / `kokoro_speed` | `af_bella`, `1.0` | Kokoro |
| `kokoro_lang` | `en-us` | Derived from the chosen voice, then from `language`. Only read as a last fallback — see [Languages](languages.md) |

| `supertonic_voice` / `supertonic_steps` | `F1`, `5` | Supertonic. The voice speaks every language it knows; the steps are quality against time (2 to 12) |
| `piper_voice` | `""` | Piper, like `it_IT-paola-medium`. Empty is the first of her `language` |
| `elevenlabs_voice` / `elevenlabs_model` | `""`, `eleven_v4_turbo` | ElevenLabs. Empty is the first voice of the account |
| `elevenlabs_stability` / `elevenlabs_similarity` / `elevenlabs_style` | `0.5`, `0.75`, `0` | Its own three dials, 0 to 1 |
| `cartesia_voice` / `cartesia_model` | `""`, `sonic-3.6` | Cartesia |
| `deepgram_voice` | `""` | Deepgram, like `aura-2-livia-it` |
| `gemini_tts_voice` / `gemini_tts_model` / `gemini_tts_style` | `Kore`, `gemini-3.8-flash-lite-tts`, `""` | Gemini, with the key of the mind's. The style is a direction in words |

`kokoro_voice` and `supertonic_voice` also take a blend: `af_heart:60+af_bella:40`.

### Voice style

The `voice` block. Everything at its default leaves the engine's sound alone.

| Key | Default | Range | What it does |
|---|---|---|---|
| `speed` | `1` | 0.5 to 2 | On top of the engine's own pace |
| `pitch` | `0` | -12 to 12 | Semitones, at the same pace |
| `bass`, `treble`, `gain` | `0` | -12 to 12 | dB |
| `warmth`, `evenness`, `room`, `echo`, `chorus`, `robot`, `radio` | `0` | 0 to 1 | How much of each |
| `mood_pitch` | `false` | | Her mood raises and lowers the pitch, on engines that cannot |
| `pronunciations` | `[]` | | `"GG=gi gi"`: what is written, and how it is said |
| `languages` | `[]` | | `"en=kokoro/af_heart"`: the engine and voice that speak when she answers in that language |
| `backup` | `"off"` | | `supertonic`, `kokoro`, `piper` or `edge`: who speaks when her engine cannot |

[TTS modules →](modules/tts.md)

---

## STT

| Key | Default | Description |
|---|---|---|
| `stt_provider` | `"tinyasr"` | Local: `tinyasr`, `parakeet`, `sensevoice`, `faster_whisper`. Online: `groq`, `openrouter`, `openai`, `deepgram`, `elevenlabs`, `mistral`, `openai_compat`. Anything else disables speech input. She changes ears while she runs; going from none to some needs a restart |
| `stt_model` | `"whisper-large-v3-turbo"` | For the providers that have a choice. A model of another provider counts as none, and the default is used. Rewritten to `openai/whisper-large-v3-turbo` on OpenRouter, and to `large-v3-turbo` on `faster_whisper` |
| `stt_language` | `"auto"` | The language the transcriber is pinned to, on every provider. `auto` detects per turn and misplaces short ones — see [Languages](languages.md#pin-or-detect) |
| `hearing.vocabulary` | `[]` | Names to get right. Her own and `attention.hot_names` are added. See [Names](modules/stt.md#names) |
| `hearing.corrections` | `[]` | What is heard and what was meant: `"bae=Bea"` |
| `hearing.backup` | `"off"` | `tinyasr`, `parakeet`, `sensevoice` or `faster_whisper`: the one that listens when hers cannot |
| `stt_compat_base_url` | `""` | `openai_compat`: any server speaking OpenAI's `/audio/transcriptions`, up to and including `/v1`. The model is `stt_model`; the key is `STT_COMPAT_API_KEY` |

`faster_whisper` runs Whisper on this machine and needs no key. Its four extra
knobs are only read when it is the chosen provider:

| Key | Default | Description |
|---|---|---|
| `faster_whisper_device` | `"auto"` | `auto`, `cpu`, `cuda` or `mlx` (the GPU of an Apple Silicon Mac). Auto takes CUDA when there is one, and the Mac's GPU for `medium` and `large-v3-turbo` |
| `faster_whisper_compute_type` | `"auto"` | Auto is `float16` on a GPU, `float32` on an Apple Silicon Mac, `int8` on other CPUs. Set `int8` on a Mac to save about 500 MB |
| `faster_whisper_download_root` | `"data/models/whisper"` | Where the weights are cached. Gitignored |
| `faster_whisper_vad` | `true` | Drops silence, which Whisper otherwise invents words for |

[STT module →](modules/stt.md)

---

## stage — how she appears

Two independent choices, plus the settings each one needs.

| Key | Default | What it does |
|---|---|---|
| `avatar_backend` | `"png"` | `png`, `model` or `vtube_studio`. An unknown name falls back to `png` with a warning. |
| `png_render` | `"obs"` | Where the `png` avatar is drawn: `obs` swaps a file in an OBS source, `stage` draws it in the browser source with a mouth that follows her voice. |
| `caption_backend` | `"obs"` | `obs`, `stage` (the browser source) or `off`. |
| `lipsync_fps` | `30` | How many times a second her mouth is told what to do. |

**The `model` backend**

| Key | Default | What it does |
|---|---|---|
| `model_path` | `""` | The `.vrm` on this machine. Nothing ships with the repo; `make model` fetches a free one. |
| `models_dir` | `"data/models"` | Where the dashboard's library lists, downloads and uploads models. A `model_path` outside it still works and shows as external. |
| `clips_dir` | `"data/clips"` | Where `.vrma` and Mixamo `.fbx` clips live. They appear by name in the dashboard. |
| `shot` | `"bust"` | `bust`, `half` or `full`. Framed off the head bone, so any model is framed alike. |
| `mood_clips` | `{}` | mood → clip name. Optional; a mood without one just changes expression. |
| `idle_clip` | `"idle_loop"` | The clip always playing under her. Empty, or a clip that fails to load, means a still pose with the arms down. Never offered to `<do:…>`. |
| `expression_intensity` | `0.7` | How strongly a mood shows on her face, 0–1. Scales every emotion weight the engine sends; the proportions between them stay. |
| `face_blend_blink` | `true` | A blink blends under an emotion instead of adding to it, so a smile whose eyes are already shut does not close them twice. Only emotions the model declares with `overrideBlink: none` are changed. |
| `mouth_under_emotion` | `0.5` | How much of the lip sync survives under a full emotion, 0–1. VRoid emotion shapes already move the mouth, and the visemes add on top of them. |
| `state_clips` | `{}` | state (`idle`, `listening`, `thinking`, `talking`, `sleeping`) → clip carrying her in that state instead of `idle_clip`. Changing state crossfades over 0.5 s. |
| `background` | `""` | A colour behind her, or empty for transparent. |
| `light_preset` | `"flat"` | `flat` (one key light and an even ambient), `soft` (a warm key, a cool fill and sky light) or `studio` (key, fill, a light from behind and a rim on MToon materials). Applies live. |
| `max_fps` | `0` | Caps the frame rate of the browser source. `0` follows the display. |

**The `vtube_studio` backend** — nothing is bundled; it drives the VTube Studio you already run.

| Key | Default | What it does |
|---|---|---|
| `vts_host` | `"127.0.0.1"` | Where VTube Studio is. |
| `vts_port` | `8001` | Its plugin API port. |
| `vts_expressions` | `{}` | mood → expression file in **your** model. The dashboard reads the list from the connected model. |
| `vts_clips` | `{}` | name → hotkey id or name. A mood's entry fires when she starts talking; any entry can be used as a `<do:…>` action. |
| `vts_mouth_param` | `"MouthOpen"` | The parameter the lip sync writes to. |
| `vts_mouth_form_param` | `""` | A second mouth parameter for its shape, if the model has one. |
| `vts_life` | `false` | Inject head, eyes and blinks every frame, the same life as the 3D body, for a model with no webcam tracking. Sends `faceFound: true`. |
| `vts_life_params` | `{}` | Replaces the input parameters one signal writes to, e.g. `{"pitch": ["FaceAngleY"]}`. Signals: `yaw`, `pitch`, `roll`, `eye_x`, `eye_y`, `blink`; a leading `-` inverts. |

The token VTube Studio issues is kept in `data/vtube_studio_token.json`
(gitignored), not in `config.json`.

Full reference: **[Avatar module →](modules/avatar.md)**

---

## Avatar and the text bubble

`avatar_map` holds one `{idle, talking}` pair per mood: `neutral`, `happy`,
`sad`, `angry`, `surprised`, `disgusted`, `bored`. Leave a path empty to fall
back to `neutral`. `png_dir` (`data/pngs`) is where they live.

| Key | Default | Description |
|---|---|---|
| `text_line_width` | `40` | Characters per line before wrapping |
| `text_lines` | `4` | Visible lines before paginating; in the browser source, the newest lines kept on screen |
| `text_font_size` | `75` | Starting font size; in the browser source, pixels on a 1080 px tall frame, scaled with the frame |
| `text_min_font_size` | `55` | Floor when long text is shrunk to fit |
| `text_font_step` | `2` | Shrink step |
| `typing_delay` | `0.03` | Seconds per character |
| `text_min_duration` | `2.0` | Minimum seconds a page stays up |

---

## Updates

```json
"updates": { "check": true, "allow_web_apply": true }
```

| Key | Default | Description |
|---|---|---|
| `check` | `true` | Ask `origin` whether there is a newer commit. The only outbound call, and only to the remote this copy was cloned from (in Docker, to this project on GitHub). Off means the dashboard never asks and never shows the pill |
| `allow_web_apply` | `true` | Whether `POST /update/apply` is open. Off leaves `make update` working and closes the button — the endpoint runs `git pull`, `uv sync` and `npm install`, so it is separately revocable |

Neither affects the CLI. In Docker the button is never there: the update is
`make docker-update` on the host.

**[The updater →](updating.md)**

---

## Skills

Every block lives under `skills.<key>`. Skills are switched from the dashboard,
`bea skills` or this file; she has no tool that turns one on.

Each of them also takes `instructions`, empty by default: what you want from her
there, [in your own words](skills/overview.md#your-own-instructions).

| Skill | Keys and defaults | Page |
|---|---|---|
| `speak` | `enabled` true, `aloud` true, `calls` true, `dashboard` `"voice"` (or `written`), `prompt_path` | [her voice](skills/speak.md) |
| `memory` | `enabled` true, `db_path`, `embedding_model`, `embedding_cache_dir`, `min_similarity` 0.35, `recall_limit` 3, `notes_shown` 3, `diary_pages` 2, `during_day` true | [memory](skills/memory.md) |
| `social_memory` | `enabled` true | [social](skills/social.md) |
| `dream` | `enabled` true, `hour` 4 | [dream](skills/dream.md) |
| `monologue` | `enabled` false, `prompt_path`, `interval_seconds` 0 (follows `consciousness.idle_after`), `in_a_row` 0, `topics` `[]`, `sparks` true | [monologue](skills/monologue.md) |
| `minecraft` | `enabled` false, `server_url`, `idle_nudge_seconds` 30, `commentary_seconds` 20, `build_scripts` true, `chat_commands` false, `vision` false, `vision_seconds` 10, `system_prompt_path` | [minecraft](skills/minecraft.md) |
| `discord` | `enabled` false, `api_port` 3030, `brain_api_url`, `admin_id`, `access_mode`, `talk_over` `"natural"`, `duck_threshold_ms` 400, `interrupt_threshold_ms` 4000, `finish_lines` `"group"`, `give_way_ms` 700, `group_size` 3, `early_stt_ms` -1, `think_ahead` true, `fill_silences` true, `silence_seconds` 6, `silence_jitter_seconds` 2, `silence_min_gap_seconds` 25, `unprompted_per_minute` 1, `invite_max_age_seconds` 3600, `invite_max_uses` 1, `auto_leave_seconds` 120 | [discord](skills/discord.md) |
| `telegram` | `enabled` false, `owner_id`, `allowed_chats` `[]` (every chat), `read_media` true, `reactions` true, `transcribe_voice` true, `group_salience` 0.8 | [telegram](skills/telegram.md) |
| `twitch` | `enabled` false, `channel`, `nick`, `say_rate_limit` 19, `announce_raids` true, `announce_subs` true, `chatter_salience` 0.4 | [twitch](skills/twitch.md) |
| `youtube` | `enabled` false, `channel`, `client_id`, `say_rate_limit` 10, `announce_raids` true, `announce_members` true, `chatter_salience` 0.4 | [youtube](skills/youtube.md) |
| `screen` | `enabled` false, `source` `"auto"`, `monitor` 1, `obs_source`, `look_seconds` 5, `comment_seconds` 60 | [screen](skills/screen.md) |
| `director` | `enabled` false, `switch_scenes` true, `scenes` `[]` (none: she cannot change scene), `polls` true, `predictions` true, `confirm_payouts` true (a prediction is paid only once you confirm it on the dashboard), `clips` true, `auto_clips` true, `clip_cooldown` 180, `broadcaster_token` | [director](skills/director.md) |
| `donations` | `enabled` false, `react_from` 0, `big_from` 0, `goal`, `goal_amount` 0, `goal_currency` `"EUR"` | [donations](skills/donations.md) |
| `web` | `enabled` false, `search_provider` `"auto"`, `searxng_url`, `safesearch` `"moderate"`, `max_results` 5, `max_chars` 6000, `long_pages` `"passages"`, `wait_seconds` 3 | [web](skills/web.md) |

`discord.access_mode` is `strict`, `boost` or `open`. A config without the key
runs in `strict`, although the settings screen shows `boost` until it is saved.
Connecting her from **Abilities → Discord** writes `boost`.

Trigger words are shared by every platform: they are `attention.trigger_words`
plus her name.

---

## Environment variables

| Variable | Used for |
|---|---|
| `OPENROUTER_API_KEY` / `OPENAI_API_KEY` / `GROQ_API_KEY` | LLM providers. The Groq and OpenRouter keys also serve their transcribers |
| `GOOGLE_API_KEY` | Google AI Studio (Gemini) |
| `ANTHROPIC_API_KEY` | Claude, called directly |
| `OPENAI_COMPAT_API_KEY` / `OPENAI_COMPAT_BASE_URL` | A custom OpenAI-protocol endpoint. The key is optional — many local servers want none |
| `ANTHROPIC_COMPAT_API_KEY` / `ANTHROPIC_COMPAT_BASE_URL` | A custom Messages-protocol endpoint, same deal |
| `LOCAL_API_KEY` / `LOCAL_BASE_URL` | Local models. No key and the Ollama address by default; point the URL at LM Studio to switch runners |
| `ORPHEUS_API_KEY` / `ORPHEUS_ENDPOINT` | Orpheus TTS |
| `DISCORD_TOKEN` | The Discord bot |
| `DISCORD_ADMIN_ID` | Fallback for `skills.discord.admin_id` |
| `TELEGRAM_TOKEN` | The Telegram bot |
| `TWITCH_OAUTH_TOKEN` | Writing in Twitch chat. Reading needs nothing |
| `TWITCH_BROADCASTER_TOKEN` | Twitch polls, predictions and clips, as the account that streams |
| `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN` | Writing in YouTube chat. Reading needs nothing |
| `DONATION_SECRET` | Shared secret on the donation webhook. Required once she is exposed |
| `OBS_PASSWORD` | obs-websocket password |
| `TTS_COMPAT_API_KEY` / `TTS_COMPAT_BASE_URL` | A custom speech endpoint |
| `STT_COMPAT_API_KEY` / `STT_COMPAT_BASE_URL` | A custom transcription endpoint |
| `BEA_AUTH`, `BEA_PUBLIC_URL`, `BEA_TRUSTED_PROXIES`, `BEA_ALLOWED_HOSTS` | Who may reach the dashboard, over the `server` block. [Web API](web/api.md#who-may-call) |
| `BEA_OWNER_USERNAME`, `BEA_OWNER_PASSWORD_FILE`, `BEA_OWNER_PASSWORD` | The dashboard account, when it comes from the environment |
| `BEA_ALLOW_PLAIN_HTTP`, `BEA_ALLOW_REMOTE_UPDATE` | Explicit opt-ins, `1`. [What they cost](security/online.md#the-switches) |
| `BEA_CONFIG_FILE`, `BEA_ENV_FILE` | Where `config.json` and `.env` live, when not in the working directory. Set in the container |
| `BRAVE_API_KEY` | Optional. Brave Search, tried before the free search |
| `TAVILY_API_KEY` | Optional. Tavily, tried before the free search |
| `HF_TOKEN` | Optional, and no account is needed to run anything here — the whisper and embedding models are public. It buys a higher Hugging Face rate limit, which is what makes the first download crawl, or get refused, on a shared IP |
| `BEA_ALLOWED_ORIGINS` | Extra CORS origins, comma-separated |
| `LOG_LEVEL` | `DEBUG` for verbose output |
| `BEA_PERF` | `off` disables the performance optimisations, to bisect a regression |
| `BEA_NO_TUI` | `1` keeps the plain log lines in a terminal instead of the [console screen](setup.md#the-console-screen) |

---

## CLI arguments

Flags of the engine itself. Each one overrides the config for this launch and
nothing is written to disk, although a later save from the dashboard persists the
running values. The subcommands (`bea config`, `bea skills`, ...) are in
[the command line guide](cli.md).

```bash
uv run bea --web --llm-provider openrouter --tts-provider kokoro --device-id 22
```

| Argument | Notes |
|---|---|
| `--setup` / `--doctor` | Run the setup wizard, or check this machine, and exit |
| `--update` / `--no-rebuild` | [Update](updating.md) and exit; `--no-rebuild` skips `uv sync` and the dashboard build |
| `--install-node` | Install the dashboard and the Discord bot, and exit |
| `--install-launcher` | Put her icon on this computer and the `bea` command on the `PATH`, and exit |
| `--reset-password` | Forget the dashboard account, sign every browser out, and exit |
| `--web` | Serve the dashboard instead of the terminal loop |
| `--open` | With `--web`: open it in the browser once she is up, or open the one already running |
| `--host` / `--port` | Default `127.0.0.1:8000`. See below before changing the host |
| `--no-tui` | Plain log lines instead of the [console screen](setup.md#the-console-screen). Without a terminal it is off anyway |
| `--llm-provider` | `openrouter`, `openai`, `groq`, `google`, `claude`, `openai_compat`, `anthropic_compat`, `local`. Only affects roles with an empty pool |
| `--openrouter-key` / `--openrouter-model` | and the same pair for `--openai-*`, `--groq-*`, `--google-*` and `--claude-*` |
| `--openai-compat-key` / `--openai-compat-base-url` / `--openai-compat-model` / `--openai-compat-api` | the custom OpenAI-protocol endpoint |
| `--anthropic-compat-key` / `--anthropic-compat-base-url` / `--anthropic-compat-model` | the custom Messages-protocol endpoint |
| `--local-key` / `--local-base-url` / `--local-model` | the models on this machine |
| `--stt-provider` / `--stt-model` | Any `stt_provider` above |
| `--stt-compat-base-url` / `--stt-compat-key` | the custom transcription endpoint |
| `--tts-provider` / `--tts-voice` | `edge`, `kokoro`, `orpheus`, `openai_compat` |
| `--orpheus-key` / `--orpheus-endpoint` / `--orpheus-voice` | Orpheus |
| `--tts-compat-base-url` / `--tts-compat-key` / `--tts-compat-model` / `--tts-compat-voice` | the custom speech endpoint |
| `--kokoro-file` / `--kokoro-voices` | Kokoro model and voice pack |
| `--obs-host` / `--obs-port` / `--obs-password` | obs-websocket |
| `--obs-avatar-source` / `--obs-source-type` / `--obs-text-source` | OBS source names |
| `--device` / `--device-id` | Audio output device by name, or by position when no name is given |
| `--typing-delay` | Seconds per character in the OBS bubble |
| `--system-file` / `--png-dir` | Prompt file and avatar directory |

---

## What a save over HTTP may not do

A save from the dashboard or the API is validated before anything is applied,
and a rejected one changes nothing.

- `server` cannot be written over HTTP, and `persona` only through `PUT /persona`.
- `updates`, `kokoro_model` and any key ending in `_file`, `_root`, or an
  unlisted `_path` / `_dir` can only be set in `config.json` on the machine.
- Prompt paths must be `.md` files inside `data/prompts`. `png_dir` and avatar
  images stay in `data/pngs`, `models_dir` and `model_path` in `data/models`,
  `clips_dir` in `data/clips`.
- A URL may not carry a user or password.
- Changing an endpoint (`*_base_url`, `orpheus_endpoint`, `obs_host`) drops the
  stored key that goes with it, unless the same save brings a new one. If that
  key comes from the environment, the change is refused.

A value left as it is always passes, so a hand-edited `config.json` keeps working.

---

## Hot reload

A save applies the new values in place: the soul and the operating manual are
re-read, the model pools rebuilt, and the voice, transcriber, OBS, avatar and
caption reconfigured.

A restart is needed to give her ears (`stt_provider`) when she started with none. The settings
screen also marks the model pools, bot tokens and several Discord keys as
needing one.

---

## Startup behaviour

Skills start according to their saved `enabled` value.

Older files are migrated while they are read: `obs_image_source` becomes
`obs_avatar_source`, old mood names are renamed, and removed keys such as
`consciousness.enabled` are ignored.

---

## Server

Who may reach the web server. Read once at start and never writable over HTTP.

```json
"server": { "auth": "auto", "public_url": "", "trusted_proxies": [], "allowed_hosts": [] }
```

The server binds `127.0.0.1` unless `--host` says otherwise. With `auth: "auto"`
it requires sign-in there too; binding anything else, or setting `public_url`,
also makes it exposed, which asks for a setup code to create the account. See [Web API](web/api.md#who-may-call) and
[putting her online](security/online.md).
