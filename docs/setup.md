# Setup & Installation

← [Back to README](../README.md)

---

**The easy way is [the app](desktop.md)**: download it, open it, press a button.
[Start here](start.md) walks through it. This page is the other ways: from a
terminal, in Docker, from a clone.

## The installer

**macOS / Linux**

```bash
curl -LsSf https://raw.githubusercontent.com/emqnuele/projectBEA/main/install.sh | bash
```

**Windows (PowerShell)**

```powershell
irm https://raw.githubusercontent.com/emqnuele/projectBEA/main/install.ps1 | iex
```

Nothing is needed beforehand, administrator rights included. It installs
[`uv`](https://docs.astral.sh/uv/) if it is missing, which brings Python along,
and hands over to `tools/bootstrap.py`. That downloads her into `projectBEA` in
the folder you are in, installs her packages, downloads the built dashboard, puts
her icon on the desktop and the `bea` command on the `PATH`, starts her and opens
the browser on her first page. Running it again finds the same folder and
finishes what is missing.

What she leaves is an ordinary git checkout, with git or without it. Node.js is
downloaded into `data/tools` when something needs it and the machine has none new
enough: the Discord bot, or the dashboard of a version nobody has published.

| Variable | Effect |
|---|---|
| `BEA_DIR` | the folder to put her in |
| `BEA_REPO`, `BEA_BRANCH` | where she comes from, for forks |
| `BEA_SETUP=terminal` | asks the questions in the terminal, with every choice, instead of in the browser |
| `BEA_START=no` | installs her and stops there |

```bash
curl -LsSf https://raw.githubusercontent.com/emqnuele/projectBEA/main/install.sh | BEA_SETUP=terminal bash
```

On a machine with no browser, such as a server over ssh, the questions are asked
in the terminal by themselves.

From inside a clone, `./install.sh` or `.\install.ps1` does the same to that clone.

### The setup in the terminal

```bash
uv run bea --setup # make setup
```

The wizard asks what you want her for: **Companion**, **Friend on Discord**,
**Minecraft player**, **Discord and Minecraft**, **Streamer**, or **Something
else**, which walks through every choice. It then asks for:

1. the provider of her mind, its key, which is tried on the spot, and the model;
2. the language she speaks first;
3. whether she talks, and if so the voice engine, the voice, the output device
   and whether she hears voice input, with which transcriber;
4. how she appears (Streamer and Something else);
5. the platforms the chosen use needs (Something else asks which ones).

It writes `.env` and `config.json`, then offers to download the models that run
on your machine. Every answer can be changed later in Settings; a use can be
applied again from the [Abilities screen](skills/speak.md#presets) or with
`bea presets`.

The rest of this page is the same steps by hand, and what each extra needs.

**In Docker instead?** `make docker`, then `make docker-up`: see
[Run it in Docker](../README.md#run-it-in-docker). The host needs Docker with the
compose plugin, git and, for updates, Python 3.9 or newer or `uv`. Update with
`make docker-update`: [what it does](updating.md#in-docker).

---

## Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | latest | Python toolchain & dependency manager — installs Python for you |
| Node.js | 22.12+ | Optional: for the dashboard and the Discord bot she downloads her own when there is none |
| OBS Studio | 28+ | Only to show her on stream; obs-websocket 5.x is built in |
| Virtual Audio Cable | any | Optional, to give OBS her voice on its own track, e.g. [VB-Audio CABLE](https://vb-audio.com/Cable/) |

> You do **not** need to install Python yourself. `uv` reads `requires-python` from
> `pyproject.toml` and downloads a matching interpreter automatically.
> Install `uv` with: `curl -LsSf https://astral.sh/uv/install.sh | sh` (macOS/Linux)
> or `powershell -c "irm https://astral.sh/uv/install.ps1 | iex"` (Windows).

---

## 1. Clone & Install

```bash
git clone https://github.com/emqnuele/projectBEA.git
cd projectBEA
```

Install all Python dependencies into a managed virtual environment (`.venv`):

```bash
uv sync
```

`uv` creates `.venv` with every dependency at the version pinned in `uv.lock`.
There is no need to activate it; prefix commands with
`uv run` (e.g. `uv run bea`).

If you have `make` available, the same is wrapped in convenient targets:

```bash
make install        # uv sync
make node           # uv run bea --install-node (the dashboard, and the discord bot when it is on)
make help           # list every target
```

> **Linux note:** Some packages (`numpy`, `tokenizers`) may need to compile from source if a pre-built wheel is unavailable for your Python version. Install a C/C++ compiler first if you hit build errors:
> ```bash
> sudo dnf install gcc gcc-c++   # Fedora/RHEL
> sudo apt install build-essential  # Debian/Ubuntu
> ```

---

## 2. Environment Variables

Create a `.env` file in the project root (`bea --setup` and `bea secrets set`
write it for you). Add only what you use:

```env
# LLM providers — add the ones you plan to use
OPENROUTER_API_KEY=sk-or-...   # recommended: routes to any model
OPENAI_API_KEY=sk-...
GROQ_API_KEY=gsk_...
GOOGLE_API_KEY=AIza...          # Google AI Studio: Gemini with a free tier
ANTHROPIC_API_KEY=sk-ant-...    # Claude, called directly

# Local models need no key. Ollama answers at http://localhost:11434/v1,
# LM Studio at http://localhost:1234/v1 — pick the runner in `bea --setup`.
# Only set these for a remote endpoint or one that wants a key.
# LOCAL_API_KEY=""
# LOCAL_BASE_URL="http://localhost:11434/v1"

# TTS: only for the engine you chose. EdgeTTS and the local ones need none
ELEVENLABS_API_KEY=...
CARTESIA_API_KEY=...
DEEPGRAM_API_KEY=...
MISTRAL_API_KEY=...
ORPHEUS_API_KEY=...
ORPHEUS_ENDPOINT=https://model-xxxxxxxx.api.baseten.co/environments/production/predict

# Discord — only if using the Discord skill
DISCORD_TOKEN=...

# Telegram — only if using the Telegram skill
TELEGRAM_TOKEN=...

# Twitch — only needed to WRITE in chat; reading works anonymously
TWITCH_OAUTH_TOKEN=oauth:...
TWITCH_BROADCASTER_TOKEN=...   # polls, predictions and clips

# YouTube — only needed to WRITE in the live chat; reading needs nothing
YOUTUBE_CLIENT_SECRET=...
YOUTUBE_REFRESH_TOKEN=...

# Donations — shared secret checked on the webhook. Required once sign-in is on
# (see putting her online)
DONATION_SECRET=...

# Hugging Face — optional, and no account is needed to run anything here. The
# whisper and embedding models are public. A token only raises the anonymous
# rate limit, which is what makes the first download crawl (or get refused) on
# a shared or office connection. https://huggingface.co/settings/tokens
HF_TOKEN=hf_...

# Logging — optional, defaults to INFO
LOG_LEVEL=DEBUG   # set to DEBUG to see verbose output (OBS, TTS, audio playback details)
```

For these secrets a set environment variable always wins over `config.json`.
The full list is in [Configuration](configuration.md#secrets).

---

## 3. OBS Studio Setup

1. Open OBS Studio.
2. Go to **Tools → WebSocket Server Settings**.
3. Enable the WebSocket server (default port: `4455`).
4. Set a password and put it in `.env` as `OBS_PASSWORD`, or in Settings.

### Recommended OBS Sources

| Source Name | Type | Purpose |
|---|---|---|
| `BeaPNG` | Image Source, or Media Source with `obs_source_type: "media"` | Avatar |
| `AIText` | Text source | Speech bubble |

Set `obs_avatar_source`, `obs_text_source` in `config.json` to match your source names.

---

## 4. Avatar Images / Videos

Put the pictures in `data/pngs/`, two per mood: idle and talking. The layout below is a convention; `avatar_map` names each file.

```
data/pngs/
├── neutral/
│   ├── idle.mp4       (or .png, .gif)
│   └── talking.mp4
├── angry/
│   ├── idle.mp4
│   └── talking.mp4
├── happy/  sad/  surprised/  disgusted/  bored/   (same structure)
```

The `obs_source_type` config key controls whether OBS uses an **image** source (`image`) or a **media** source (`media`).

Then map the files in `config.json` under the `avatar_map` key:

```json
"avatar_map": {
  "neutral": { "idle": "data/pngs/neutral/idle.mp4", "talking": "data/pngs/neutral/talking.mp4" },
  "angry":  { "idle": "data/pngs/angry/idle.mp4",  "talking": "data/pngs/angry/talking.mp4"  }
}
```

With `stage.png_render: "stage"` the same pictures are drawn in the browser source
at `http://127.0.0.1:8000/stage` instead of an OBS image source: the mouth follows
her voice, and each mood may add a `talking_closed` and a `blink` picture.

### A 3D model instead

Choose **3D model** under Settings → Stream and add `http://127.0.0.1:8000/stage`
to OBS as a Browser Source. The library on that page downloads the free default
model and its idle motion in one click, or takes your own `.vrm` by drag and drop
(VRoid Studio exports work, VRM 1.0 or 0.x). From a terminal:

```bash
make model                                    # the default model and idle motion
uv run python tools/fetch_model.py --list     # everything in the catalog, with licences
```

Models live in `data/models/` and motions in `data/clips/`; both are gitignored.

---

## 5. Audio Device Setup

Her voice plays on the system default output unless you pick one. For a
stream, pick the virtual cable OBS listens to (e.g. *CABLE Input* on Windows)
in **Settings → Voice → Output device**, or set its name in `config.json`:

```json
"audio_device": "CABLE Input (VB-Audio Virtual Cable)"
```

The choice is stored by name, so plugging in a monitor or a headset later does
not move her to another device. To list the names from a terminal:

```bash
uv run python -c "from src.core.expression.player import output_devices; print(*[d['name'] for d in output_devices()], sep='\\n')"
```

A bluetooth headset adds roughly 150-250 ms before the room hears her; the
mouth and the face wait for it. If the same headset is also the microphone the
dashboard listens on, many headsets drop to call quality while it is open —
pick another microphone in the browser, or a wired output.

---

## 6. Discord Bot Setup (optional)

In the dashboard, **Abilities → Discord → Bring her there** needs one paste, the
bot's token. It checks it, sets the bot up, installs what it needs and gives you
the link that invites her.

By hand: put `DISCORD_TOKEN` in `.env`, turn on **Message Content Intent** in
Discord's developer portal, then run `bea skills enable discord`. The bot is a
Node program; its packages are installed the first time it is turned on, or with
`uv run bea --install-node`.

[Discord Skill Details →](skills/discord.md)

---

## 6b. Telegram, Twitch & YouTube (optional)

None needs a subprocess — they run in-process.

**Telegram:** create a bot with [@BotFather](https://t.me/botfather), put the
token in `.env` as `TELEGRAM_TOKEN`, set `skills.telegram.owner_id` to your own
user id, and leave `allowed_chats` empty to let her read every chat she is added
to. [Details →](skills/telegram.md)

**Twitch:** set `skills.twitch.channel` and toggle it on — reading needs no
credentials at all. Only add `TWITCH_OAUTH_TOKEN` and `skills.twitch.nick` if
you want her to type in chat. [Details →](skills/twitch.md)

**YouTube:** set `skills.youtube.channel` to your handle and toggle it on. She
finds the live stream by herself and reads its chat with no key. Writing needs a
Google project of your own. [Details →](skills/youtube.md)

---

## 6c. Web search & reading (optional)

Nothing to install and no key to create: the keyless search works out of the
box. Toggle **Web** on from the dashboard's Abilities page and she can search
and read pages.

For reliability by contract rather than by goodwill, paste a key in
Settings → Web — [Brave](https://brave.com/search/api/) or
[Tavily](https://www.tavily.com/) — or point `searxng_url` at your own
instance. It lands in `.env` as `BRAVE_API_KEY` / `TAVILY_API_KEY`, never in
`config.json`, and applies to the next search. [Details →](skills/web.md)

---

## 6d. Running the stream (optional)

With the `director` skill on, choose in Settings → Director the OBS scenes she may put on
air: with none chosen she cannot change scene.
Polls, predictions and Twitch clips need a token of the account that streams: see
[Director](skills/director.md#the-twitch-token).

---

## 7. A voice that runs here (optional)

Three engines run **entirely on this machine**, with no key. Pick one in Settings →
Voice or in `bea --setup`; it is downloaded once.

| `tts_provider` | Choose it for |
|---|---|
| `supertonic` | one voice that speaks eight languages, and the cleanest sound (145 MB) |
| `kokoro` | many voices in five languages (205 MB) |
| `piper` | a weak machine, or the quickest answer (63 MB a voice) |

**Kokoro.** `kokoro-v1.0.fp16.onnx` and `voices-v1.0.bin` are
downloaded into `data/models/` on first use. Its voices speak English, Italian,
Spanish, French and Portuguese.

To use a different path, update `kokoro_model` and `kokoro_voices_file` in `config.json`.

---

## 7b. Local Ears (optional)

Four transcribers run on this machine, with no key and no account. She comes with the
first:

| `stt_provider` | On disk | Pick it for |
|---|---|---|
| `tinyasr` | 38 MB | All nine of her languages, the shortest wait, any computer |
| `parakeet` | 672 MB | Fewer mistakes in English, Italian, Spanish, French, German, Portuguese |
| `sensevoice` | 240 MB | Japanese, Chinese, Korean, English |
| `faster_whisper` | 75 MB to 1.6 GB | Any language, or a machine with a GPU |

The wizard offers the ones that know her language. The first three have nothing to
set: they download into `data/models` and run on the CPU.
[How they compare →](modules/stt.md#which-one)

### Local Whisper

The same deal for her ears. `faster_whisper` transcribes on this machine, so
voice input needs no key and no account, and nothing you say is uploaded
anywhere to be turned into text.

Set `stt_provider` to `faster_whisper` in `config.json` — or pick **Local
Whisper** in the wizard or on the dashboard's Hearing page — and choose a size:

| `stt_model` | On disk | Notes |
|---|---|---|
| `tiny` | ~75 MB | Fastest, least accurate |
| `base` | ~145 MB | For an old laptop |
| `small` | ~480 MB | The wizard's default |
| `large-v3-turbo` | ~1.6 GB | Most accurate; needs a GPU |

The weights download into `data/models/whisper`, which is gitignored — as a
Hugging Face cache, the same layout `WhisperModel(download_root=...)` reads, so
the copy the wizard fetches is the copy the engine loads. The wizard offers to
fetch them at the end of setup, with a progress bar; decline it, or skip the
wizard, and they arrive on first use instead. In that case her first startup
says so in the log and reports the download as it lands, rather than looking
hung for a few hundred megabytes. `uv run bea --doctor` allows for it either
way and will not call it a failure.

Nothing here needs a Hugging Face account. A token is worth having only for the
rate limit — on a shared or office IP it is the difference between a download
that crawls and one that does not, and a refused download says the same thing.
Put it in `.env` as `HF_TOKEN`.

On a machine with an NVIDIA GPU, set `faster_whisper_device` to `cuda` — this
needs the CUDA and cuDNN runtimes on the system, which `uv sync` does not
install. Leave it on `auto` if you would rather not deal with that; the CPU
path runs `int8` on x86 and `float32` on Apple Silicon. On an Apple Silicon Mac, pick
`large-v3-turbo`: `auto` runs it on the Mac's GPU, whose dependency `uv sync`
installs.

[STT module →](modules/stt.md)

---

## 7c. Local models (optional)

Her mind can run on this machine, with no key and no account. Install a runner
and get a model:

**Ollama** ([ollama.com](https://ollama.com)):

```bash
ollama pull qwen3:8b
```

**LM Studio** ([lmstudio.ai](https://lmstudio.ai)): download a model in the
app, then start its server (Developer → Status: Running, port `1234`).

Then pick **Local models** in `bea --setup`, or set it by hand:

```json
"llm_provider": "local",
"local_base_url": "http://localhost:11434/v1",
"local_model": "qwen3:8b"
```

Point `local_base_url` at `http://localhost:1234/v1` for LM Studio. The two
runners can even share her: put one model in `models.mind` and a cheaper one
in `models.background`, or mix a local model with a cloud one — when the
laptop sleeps, the pool falls over to the key that is set.

Every model in `mind` must support tool calling: she acts only through tools,
and the doctor reports a model that cannot.

[LLM modules →](modules/llm.md)

---

## 7d. Orpheus TTS Setup (optional)

Orpheus is a speech model you deploy on [Baseten](https://baseten.co):

1. Create an account at [baseten.co](https://baseten.co).
2. From the Baseten model library, find and deploy the **Orpheus TTS** model to your workspace.
3. Wait for the deployment to become active (a few minutes).
4. Copy the **Endpoint URL** shown in your deployment dashboard (format: `https://model-xxxxxxxx.api.baseten.co/environments/production/predict`).
5. Copy your **API key** from the Baseten account settings.
6. Add both to your `.env`:

```env
ORPHEUS_API_KEY=your-baseten-api-key
ORPHEUS_ENDPOINT=https://model-xxxxxxxx.api.baseten.co/environments/production/predict
```

> **Security note:** `ORPHEUS_ENDPOINT` is treated as a secret — it is read from the environment variable and is **never saved to `config.json`**, even if set via the web dashboard.

Then in `config.json` set `tts_provider` to `orpheus` and `orpheus_voice` to one of: `zoe`, `tara`, `leo`, `leah`.

> Baseten bills for the deployment. EdgeTTS and Kokoro cost nothing.

---

## 8. The dashboard's pages

The server serves the dashboard from `src/web/frontend/dist/`, which is built,
not committed. `bea --web` gets it ready by itself when it is missing or older than
its sources; ahead of time it is:

```bash
uv run bea --install-node     # or: make node
```

It downloads the build of exactly the sources on disk, which
`.github/workflows/dashboard.yml` publishes for every version. When there is none,
as after you changed them, it builds them here with `npm ci` and `npm run build`.
The Discord bot gets its `npm ci`.

---

## Running the Engine

### CLI mode (interactive terminal)

```bash
uv run bea          # or: make run
```

Write to her in the box at the bottom of the console screen (see below). With
`--no-tui`, or when the output is not a terminal, she reads a `You >` prompt
instead; type `exit` there to quit.

### Web Dashboard mode

```bash
uv run bea --web    # or: make web  (installs and builds the javascript first)
```

Serves the API and the dashboard at `http://127.0.0.1:8000`.

> On `127.0.0.1` she is entered from her icon, with `bea open`, or with the link the
> console prints: each signs the browser in, once. A password is yours to add in
> **Settings → Access**, and from then on it is asked. Binding anything else,
> or setting a public URL, always needs an account, and the setup code printed in
> the console to create it, and she refuses to take a password over plain http unless you allow it.
> `uv run bea --reset-password` forgets the account. See
> [putting her online](security/online.md).

### The console screen

In a terminal, `uv run bea` and `uv run bea --web` open a full-screen console
instead of a stream of log lines:

- **Dashboard**: the address, an *Open dashboard* button (or press `D`) and
  *Copy link* (`C`). The first time, it also shows the setup code when she is
  exposed, and warns when the dashboard pages were never built.
- **Starting up**: each step of the start ticked off as it happens, so a first
  start that is downloading models does not look like a hang. If she cannot
  start, the reason stays on screen with what to run to fix it.
- **Status**, **Running on** and **Skills**: whether she is online, speaking or
  asleep, the model, voice and transcriber in use, and which skills are on.
- **Activity**: what she reads, what she says and (`T` to hide them) what she
  thinks, as it happens. **Log** (`L`) has every log line, filtered with `F`.
- **Chat**: press `W` and write to her; `Esc` leaves the box.

`Q` (or ctrl+c) saves what she learned and stops her; press it again to close without waiting.

The screen only appears when both input and output are a terminal. A pipe, a
container, a service, `--no-tui` or `BEA_NO_TUI=1` keep the plain log lines.

### CLI argument overrides

Any config value can be overridden at launch without editing `config.json`:

```bash
uv run bea \
  --llm-provider openrouter \
  --openrouter-model openai/gpt-4o-mini \
  --tts-provider kokoro \
  --device-id 22 \
  --web
```

[Full CLI & Config Reference →](configuration.md) · [Commands →](cli.md)

---

## Running the Frontend in Development Mode

This is only needed when **actively developing the frontend**. Instead of using the built `dist/`, Vite serves the source files with hot-reload at a separate port.

1. Start the backend first (in one terminal):

```bash
uv run bea --web
```

2. Then start the Vite dev server (in a second terminal):

```bash
cd src/web/frontend
npm install
npm run dev
```

The Vite dev server starts at `http://localhost:5173`. There is no proxy in
`vite.config.js`: the frontend calls the backend directly through `API_BASE`
(`src/web/frontend/src/api.js`), which is `http://localhost:8000` in dev and the
page's own origin in a build. To point the dev server somewhere else, set
`VITE_API_BASE` rather than editing the source.

`http://localhost:5173` is in the backend's CORS allowlist while it serves this
machine only. For any
other origin, set `BEA_ALLOWED_ORIGINS` (comma-separated) before starting the
brain.

---

## Staying up to date

```bash
make update          # or: uv run bea --update
```

Use this instead of `git pull`: the prompts under `data/prompts/` are tracked
and meant to be edited, so a pull either refuses to run or writes conflict
markers into them. The update backs up your prompts, config and database,
fast-forwards, and merges your edits back with a three-way merge. A file it
cannot merge is left as you wrote it, with the new version beside it as
`<name>.new`. It runs `uv sync` and rebuilds the dashboard when needed.

The dashboard's **Maintenance** screen does the same, shows the changelog first
and a side-by-side diff for anything that needs a decision. Updating in place
needs `git`.

**[How it works, and what it refuses to do →](updating.md)**

---

## Troubleshooting

The fastest way to figure out what is wrong is to run the built-in diagnostic:

```bash
uv run bea --doctor    # or: make doctor
```

Twenty checks, run in the order the pieces depend on each other and stopped at
the first blocking failure. A failed check says how to fix it. The exit code is
non-zero when something blocks, so it works in a script.

The same checks run from **Maintenance** in the dashboard. They build the voice,
transcribe a line and call the mind, so they cost a few provider requests and
run only when you ask.

Telegram, Twitch, YouTube and the stream director are checked only when their
skill is on, and none of them blocks: she runs without them. The doctor asks
each service whose token it holds and what it allows. It never writes in a chat,
opens a poll or makes a clip.

| What the doctor says | What it means |
|---|---|
| a service *did not answer* | The network, a firewall or a proxy. The token was never judged |
| a service *refused* a token | It expired, was revoked or was copied wrong. Make a new one with the steps on the skill's page: [Twitch](skills/twitch.md#setup), [YouTube](skills/youtube.md#setup), [director](skills/director.md#the-twitch-token), [Telegram](skills/telegram.md#setup) |
| a voice or a transcriber *refused the key* | The `*_API_KEY` it names is wrong or lacks the permission |
| it is *out of credit or over its limit* | The key works; the account behind it does not |
| *the backup … instead* | Her own engine failed and the backup covered for it |

| Problem | Solution |
|---|---|
| `OBS not connected` warning on start | OBS is not running or WebSocket creds are wrong — the engine continues without it |
| `no usable audio output device found` | No output is visible to PortAudio. Plug one in, check `uv run bea --doctor`, and on Linux that PulseAudio or PipeWire is running. On a machine with no speakers at all (a server, a container) open the dashboard's Companion screen and press **Hear her here** |
| Her voice comes out of the wrong device | Pick it by name in Settings → Voice; the doctor warns when it is still picked by position |
| Local Whisper: `Could not load local whisper` | `stt_model` is not a size it knows or a Hugging Face repo that exists, or `faster_whisper_download_root` is not writable. She keeps running; only voice input is lost |
| Local Whisper: the first voice line takes minutes | The weights are being downloaded, once. Watch `data/models/whisper` grow |
| Local Whisper on a GPU fails to load | `faster_whisper_device: "cuda"` needs the CUDA and cuDNN runtimes, which `uv sync` does not install. Set it back to `auto` |
| Discord bot never comes online after a fresh clone | Run `uv run bea --install-node` |
| `Embedder unavailable` on start | The embedding model could not be downloaded. Everything else keeps working — only long-term recall is lost until it can |
| `No usable model for role 'mind'` | No model in the pool (or `llm_provider`, when the pool is empty) has its key or URL. Check `config.json` and the matching `*_API_KEY` |
| A model in `mind` "does not support tool calling" | Remove it from the pool. She acts only through tools, so a model without them never says anything |
| She never starts anything in Minecraft | Check `skills.minecraft.idle_nudge_seconds` (30 by default, `0` turns it off): after that long with nothing in her hands she is told to play, with today's objectives from the Stream Plan when there are any |
| The update says you have local changes to the engine | You have edited a tracked file outside `data/prompts/`. Commit, stash or revert it — the updater merges prompts, not source |
| The dashboard looks unchanged after an update | The build is gitignored. Run `uv run bea --install-node`, or check whether the `dashboard` step reported a missing `npm` |
| A prompt has a `.new` beside it | An update changed the same lines you had. Yours is in use; compare them in Maintenance, or with `diff data/prompts/operating.md data/prompts/operating.md.new` |
