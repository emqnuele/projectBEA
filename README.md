<p align="center">
  <img src="assets/hero.png" alt="ProjectBEA Hero" />
</p>

<h1 align="center">ProjectBEA</h1>

<p align="center">
  An always-on AI persona engine for Discord, Telegram, Twitch, YouTube and Minecraft.<br />
  One loop reads all of them and keeps one memory.
</p>

<p align="center">
  <a href="https://projectbea.emqnuele.dev"><b>Website</b></a> ·
  <a href="https://projectbea.emqnuele.dev/docs"><b>Documentation</b></a> ·
  <a href="#get-her"><b>Download</b></a> ·
  <a href="docs/contributing.md"><b>Contributing</b></a>
</p>

<p align="center">
  <a href="https://github.com/emqnuele/projectBEA/actions/workflows/ci.yml"><img src="https://github.com/emqnuele/projectBEA/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="#run-it-in-docker"><img src="https://img.shields.io/badge/docker-compose%20up-2496ED?logo=docker&logoColor=white" alt="Docker" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue" alt="Python" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2Femqnuele%2FprojectBEA%2Fmain%2Fpyproject.toml&query=%24.project.version&label=version&color=blue" alt="Version" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/emqnuele/projectBEA" alt="License" /></a>
  <a href="https://github.com/emqnuele/projectBEA/stargazers"><img src="https://img.shields.io/github/stars/emqnuele/projectBEA?logo=github&color=yellow" alt="Stars" /></a>
</p>

<p align="center">
  <a href="https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-Setup.exe"><img src="assets/download/windows.png" width="32%" alt="Download Bea for Windows" /></a>
  <a href="https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-mac.dmg"><img src="assets/download/mac.png" width="32%" alt="Download Bea for macOS" /></a>
  <a href="https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-linux.deb"><img src="assets/download/linux.png" width="32%" alt="Download Bea for Linux" /></a>
</p>

<p align="center">
  Download, open, press <b>Install her</b>. No terminal, nothing to install first.<br />
  On a Mac there is <a href="#on-a-mac">one line to paste</a> first. Another Linux? <a href="https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-linux.AppImage">AppImage</a>.
</p>

<p align="center">
  ⭐ <b>Like her?</b> <a href="https://github.com/emqnuele/projectBEA">Leave a star</a>: it is free, and it is how other people find her.
</p>

https://github.com/user-attachments/assets/2d13aac6-2891-433e-afb5-91ed848e5f8d

---

## What it is

ProjectBEA runs one character, Bea by default, as a long-lived process. It does
not wait for a request: it takes in what happens on every surface, decides what
to do, and acts.

- **Input.** Twitch and YouTube chat, Discord text and voice, Telegram, Minecraft events,
  donations and notes from the dashboard all become *perceptions* on one bus.
- **Attention.** Each perception gets a priority. The model reads them as one
  batch and decides which deserve an answer, a tool call or nothing.
- **Memory.** A diary with local embeddings, a card for each person who matters,
  and facts about herself consolidated every night.
- **Output.** Speech, written messages and game actions are tool calls. Spoken
  lines stream to the voice engine while the model is still writing them.

---

## Get her

Bea is an app: a window of her own, an icon in the tray, updates with a button.

1. **Download** the one for your computer: **[Windows](https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-Setup.exe)** ·
   **[Mac with Apple silicon](https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-mac.dmg)** ·
   **[Linux .deb](https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-linux.deb)** ·
   **[Linux AppImage](https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-linux.AppImage)**.
2. **Open it** and press *Install her*. It takes a few minutes, once.
3. **Meet her.** She asks for the language, your name and what she should think
   with, and then you are talking.

Discord, Minecraft, streaming and everything else are switched on later, from
**Abilities**. Step by step: **[Start here](docs/start.md)**. How the app works:
**[The app](docs/desktop.md)**.

### On a Mac

The app is not signed with an Apple certificate, so macOS puts it in quarantine and
refuses to open it. Drag Bea to **Applications**, open the **Terminal**, paste this
once, and open her as any other app:

```bash
xattr -dr com.apple.quarantine /Applications/Bea.app
```

### On Windows

The installer is not signed either. If a blue window says that Windows protected
your PC, press **More info**, then **Run anyway**.

### From a terminal

For developers, for servers, or if you would rather have her in your browser. It is
the same Bea in the same folder, and the app finds her there if you want it later.
Nothing has to be installed first: no git, no Node.js, no Python.

**macOS / Linux**

```bash
curl -LsSf https://raw.githubusercontent.com/emqnuele/projectBEA/main/install.sh | bash
```

**Windows (PowerShell)**

```powershell
irm https://raw.githubusercontent.com/emqnuele/projectBEA/main/install.ps1 | iex
```

Put `BEA_SETUP=terminal` before `bash` to be asked everything there. To work on her,
clone the repository and run `uv run bea --setup` (`make setup`), then
`uv run bea --web`. Every `make` target is one `uv run` command, so Make is optional.
There is [Docker](#run-it-in-docker) too.

> [!NOTE]
> A model key from OpenRouter, OpenAI, Groq, Google AI Studio or Anthropic is
> the usual setup. [Local models](#running-on-your-own-machine) need no key.

---

## Updating without losing her

```bash
uv run bea --update
```

Not `git pull`. The files that hold who she is — her soul, her operating manual
— ship with the engine *and* are yours to rewrite. A plain pull either refuses
to run or writes conflict markers straight into the text her personality is read
from, and nobody finds out until she starts talking like someone else.

`--update` backs up your prompts, config and memory, then merges the new version
into your edits the way git merges a branch: you keep the character you wrote
and still get the changes to the engine's own instructions. Where both touched
the same lines, yours stays and the incoming version is written beside it.

The dashboard does the same: **Update** appears at the top when there is
one, and the Maintenance screen shows the two versions side by side when a file
needs your call. It works without `git` installed.

In Docker the command is `make docker-update`, on the machine that runs her. It
does the same, rebuilds the image while she keeps running, and goes back to the
previous version by itself if the new one does not start.

**[What it does, and what it refuses to do →](docs/updating.md)**

---

## She remembers you

<img src="assets/remembers.png" align="right" width="290" alt="Bea" />

Everything she remembers is in one SQLite file, `data/bea.db`, which you can
open, back up or delete.

- **The diary.** What happened, in her words, written as she goes. Recall runs
  over it with local embeddings, so remembering something costs no API call.
- **Person cards.** A tally for everyone she meets, and a card for the ones who
  turn out to matter. Talk to her enough and you get promoted from a number to a
  person.
- **Self-lore.** Overnight she sleeps, consolidates the day, and works out
  things about herself. Those conclusions come back as facts she holds about who
  she is.


**[How memory works →](docs/skills/memory.md)** · **[Social →](docs/skills/social.md)** · **[Dream →](docs/skills/dream.md)**

<br clear="right" />

---

## Minecraft

<img src="assets/minecraft.png" align="left" width="290" alt="Bea in Minecraft" />

She plays on a vanilla server as an ordinary player that other people can walk
up to.

The game is one more surface, like a call or a chat, and its tools are her
hands. An action such as *chop sixteen logs* walks, chops and picks up on its
own while she keeps talking; the result reaches her as a perception and she
decides the next step. Eating, fighting back and landing a fall are reflexes in
the mod, answered within game ticks.

Players who write in game chat are authors like anyone else, so the roster,
person cards and attention rules apply to them.

It runs on **[BeaCraft](https://github.com/emqnuele/beacraft)**
([download](https://github.com/emqnuele/beacraft/releases/tag/v3.2.1%2B26.2)),
a client-side mod for Fabric, NeoForge and Forge that simulates input and sends
ordinary packets. The server sees a normal player. Nothing is needed server-side.

**[How the skill is built →](docs/skills/minecraft.md)**

<br clear="left" />

---

## Talk to her

Click her icon, or run `uv run bea --web`, and she is there.

- **See her.** Her model or her pictures beside the conversation, with her
  current expression and a moving mouth. OBS is not needed.
- **Read her as she writes.** Replies appear line by line. After an interruption
  the screen shows how far you heard.
- **Hear her here.** One click moves her voice into the browser, so a headless
  box or a container can be heard too.
- **Just talk.** Hold a button, or go hands-free with headphones on.
- **Know why not.** A checklist tests the model and the voice and installs a
  sample model, and a turn with no reply says why.

What you say here is part of the same context and memory as the call and the
game.

**[How the screen works →](docs/web/frontend.md#the-companion-screen)**

---

## Her voice and her ears

<p align="center">
  <img src="docs/images/voice-studio.jpg" width="680" alt="The voice studio: a line to say, its waveform, a mood, and two takes from different engines to compare" />
</p>

Ten voice engines and eleven transcribers, all set from the dashboard. Three voices
and four transcribers run on your own processor, with no GPU and no key.

- **Hear it before you save it.** The studio plays her with the settings on the
  page. Takes stay in a list, so two voices can be compared and either one put
  back.
- **Make a voice nobody else has.** Blend two Kokoro or Supertonic voices, change
  speed and pitch, add effects, and teach her how names are pronounced.
- **A voice for each language.** Italian on one engine, Japanese on another; she
  changes when she changes language.
- **Names come out right.** Give her the names of your people and games and they
  are not turned into the nearest ordinary word.
- **A backup for both.** When an online engine fails, the line is still said and
  the sentence still heard.
- **Fit to this PC.** One click times every local engine on your machine and
  recommends the pair to use.

**[Voices →](docs/modules/tts.md)** · **[Ears →](docs/modules/stt.md)** · **[Languages →](docs/languages.md)**

---

## On stream

There are three avatar backends. Pick one in **Settings → Stream**, which shows
a live preview of what the stream will see.

![The stream preview showing Bea's 3D model](assets/3dmodel.png)

| | What it is | What you need |
|---|---|---|
| **Images** | One picture per mood, swapped in OBS | Your PNGs |
| **3D model** | A VRM in an OBS browser source | A `.vrm` file |
| **VTube Studio** | Your own Live2D model, driven over its API | VTube Studio running |

Her speech bubble is a separate choice — an OBS text source, the same browser
source, or nothing — so you can mix them however you like.

For the 3D backend, the library in Settings → Stream downloads a free model and
its idle motion (`make model` fetches the same files), accepts your own `.vrm`
by drag and drop, shows what each model's licence allows and previews a model
before it goes on stage. The same inspection is available from a terminal:

```bash
uv run python tools/inspect_vrm.py your-model.vrm
```

It reports whether the model has a moving mouth and a face for each mood, and
the licence the file carries. Gestures are `.vrma` clips in `data/clips`,
assigned one per mood.

The mood she picks for a line drives whichever backend is selected: a semantic
picker maps the expression she names to the nearest one the model has. The
avatar blinks, breathes and looks around on its own, and its mouth follows the
audio.

**[How it works, and how to add a backend →](docs/modules/avatar.md)**

---

## Attention

The model is called once per batch of perceptions, not once per message, so a
busy chat costs about as much as a quiet one.

```
   30 messages   ────────▶   one batch, one turn
```

Nothing is dropped. A batch closes when the typing stops, and a message that
arrives while she is answering waits for the next turn, so three messages sent
in a row by one person get one reply.

| Priority | When |
|---|---|
| **1.0** | Addressed by name, spoken to directly, answering her, or reported by her own body. Bypasses cooldowns and quiet hours. |
| **scored** | Everything else, from salience, cooldowns, quiet hours and recent activity. |

**[The attention gate →](docs/architecture.md#attention)**

---

## One context window

All conversations share one sliding window: 150k tokens by default, adjustable
up to 500k in Settings. At 80% of it (120k by default) a background pass
summarises the oldest part while she keeps talking. The latest 30k tokens, and
everything said while the summary is being written, are carried over word for
word.

Every message in the window carries where it came from, so she answers there: a
Telegram message gets a Telegram reply.

**[How the window works →](docs/architecture.md#the-sliding-window)**

---

## Dreaming

<img src="assets/dream.png" align="right" width="290" alt="Bea sleeping" />

At a set hour a nightly pass reads the days it has not processed and writes
out titles, facts about each person, short-lived facts, and facts about her own
life that stay in her prompt from then on.

**[Dream and self-lore →](docs/skills/dream.md)**

<br clear="right" />

---

## Skills

A **skill** is a plugin that can perceive, expose tools, add prompt rules and
run its own infrastructure. Each is switched on or off at runtime by the owner;
she cannot enable one herself.

| Skill | What it is |
|---|---|
| **[Discord](docs/skills/discord.md)** | Voice calls and text channels, through a Node.js bot it runs itself |
| **[Telegram](docs/skills/telegram.md)** | Private chats and groups, polled in-process |
| **[Twitch](docs/skills/twitch.md)** | Chat read anonymously, no token needed |
| **[YouTube](docs/skills/youtube.md)** | The live chat of your stream, super chats and members, no key needed |
| **[Minecraft](docs/skills/minecraft.md)** | A player on a vanilla server: she works on objectives, reads game chat, remembers players |
| **[Screen](docs/skills/screen.md)** | She sees your screen while you play or work, and comments on it. Off by default |
| **[Director](docs/skills/director.md)** | Runs the stream: OBS scenes, Twitch polls and predictions, clips of the big moments |
| **[Donations](docs/skills/donations.md)** | A webhook whose events bypass cooldowns |
| **[Stream Plan](docs/skills/plan.md)** | Today's objectives, set by the owner; she works through them and ticks them off |
| **[Memory](docs/skills/memory.md)** | Diary entries and recall, over one SQLite file |
| **[Social](docs/skills/social.md)** | Who people are: a tally for everyone, a card for the ones who matter |
| **[Dream](docs/skills/dream.md)** | Sleep, self-lore and nightly consolidation |
| **[Monologue](docs/skills/monologue.md)** | Filling the silence when nothing is happening |

| **[Speak](docs/skills/speak.md)** | Speaking out loud |
| **[Web](docs/skills/web.md)** | Web search and page reading |

**[The Skill API →](docs/skills/overview.md)**

---

## The control room

`uv run bea --web` serves a FastAPI backend and a React dashboard on port 8000.

https://github.com/user-attachments/assets/00991f61-5eed-48cc-aefb-f2f6460120d7

<p align="center"><em>The control room: everything she is perceiving, thinking and doing, on one screen.</em></p>

- **Overview.** Whether she is awake, her last line, today's progress, attention, spend, abilities and the live feed
- **Companion.** A private chat with her, apart from everything else she does: streamed text, her voice in the browser, push-to-talk
- **Today.** The instructions she reads every turn, and objectives you can reorder, edit and close
- **Activity.** The attention gate live, and every turn told from what reached her to what she did about it, with the raw event log one tab away
- **Usage.** Tokens spent, and on what
- **Memory.** Who she knows, everyone she has met, search over what she remembers, and her facts about herself
- **Dreams.** What she concluded in each nightly pass
- **Abilities.** Each capability on or off at runtime, and the Minecraft controls
- **Maintenance.** Updates, and the `--doctor` diagnostic
- **Settings.** Grouped sections with connection tests and one save. API keys and bot tokens go to `.env`, never to `config.json`

`⌘K` opens the command palette from anywhere.

Her icon signs you in, and a password can be added in Settings. The server binds to `127.0.0.1` unless `--host` says otherwise; see
[Putting her online](docs/security/online.md) before exposing it.

On stream, the avatar and a text bubble are driven over the OBS WebSocket or a
browser source.

**[API Reference →](docs/web/api.md)** · **[Frontend →](docs/web/frontend.md)** · **[OBS →](docs/modules/obs.md)**

---

## Architecture

Every surface pushes onto one bus, the attention gate assigns priorities, and
one loop reasons over each batch and acts through tools.

```
  discord · telegram · twitch · youtube · minecraft · donations · the dashboard
                          │  perceptions
                          ▼
                  ┌───────────────┐
                  │ PerceptionBus │
                  └───────┬───────┘
                          ▼
                  ┌───────────────┐   every perception,
                  │   Attention   │   one priority each —
                  └───────┬───────┘   nothing dropped
                          ▼
        ┌─────────────────────────┐
        │  the one loop           │  one frame per batch,
        │  voice · game · owner · │  ordered by priority
        │  written channels       │
        └────────────┬────────────┘
                     │
        ┌────────────┴────────────┐
        ▼                         ▼
  Expression → voice+OBS    send_message → the channel
                     │
                     ▼  tools
   speak · send_message · react · say_nothing · find_block · objective_done · …
                     │
                     ▼
        Expression → TTS + OBS      ·      bea.db (memory)
```

Four invariants hold it together: one bus, one mind, one set of facts about
what she can do, one sink. They are
written down in **[Contributing](docs/contributing.md#the-four-invariants)**,
and a change that breaks one is agreed on in an issue first.

**[Full architecture →](docs/architecture.md)** · **[Repository layout →](docs/architecture.md#repository-layout)**

---

## Providers

Each component sits behind an abstract interface, in
`src/interfaces/base_interfaces.py` (the LLM one in
`src/core/agent/llm_client.py`).

| Component | Interface | Implementations |
|---|---|---|
| **LLM** | `LLMClient` (tool-aware) | OpenRouter, OpenAI, Groq, Google AI Studio, Claude, any OpenAI- or Anthropic-compatible endpoint, local models (Ollama / LM Studio) |
| **TTS** | `TTSInterface` | Local: Supertonic (one voice in 8 languages), Kokoro, Piper. Online: EdgeTTS (free), ElevenLabs, Cartesia, Deepgram, Gemini, Orpheus, any OpenAI-compatible server |
| **STT** | `STTInterface` | Local: TinyASR (the default), Parakeet, SenseVoice, Whisper (faster-whisper, MLX on Apple Silicon). Online: OpenRouter, Groq, OpenAI, Deepgram, ElevenLabs Scribe, Mistral Voxtral, any OpenAI-compatible server |
| **Avatar** | `AvatarInterface` | Images (OBS), 3D model (VRM), VTube Studio |
| **Caption** | `CaptionInterface` | OBS text source, browser source, off |
| **OBS** | `OBSInterface` | OBS WebSocket |

Models are configured per **role**: `mind` for the consciousness, `background`
for the diary, the dreamer and the other side passes. Each role is a pool that
rotates to spread rate limits and falls back when a provider is down. Models,
voices and settings can be changed at runtime without a restart.

**[LLM →](docs/modules/llm.md)** · **[TTS →](docs/modules/tts.md)** · **[STT →](docs/modules/stt.md)** · **[Avatar →](docs/modules/avatar.md)** · **[OBS →](docs/modules/obs.md)**

---

## Running on your own machine

The language model can run locally through Ollama or LM Studio, with no key:

```bash
ollama pull qwen3:8b
```

Pick **Local models** in the setup. `mind` and `background` are separate pools,
so a capable model can do the talking and a small one the diary and the dreamer,
or local and cloud models can be mixed.

Memory embeddings are always local. So is hearing: she comes with TinyASR, which knows her
nine languages in packs of about 38 MB and hears a turn in about a tenth of a second on
four CPU cores. The default voice (EdgeTTS) is an online service: to keep everything
on your machine, also choose Supertonic, Kokoro or Piper.

With a local voice, local ears and her memory she holds about 260 MB of RAM after a
few turns (Kokoro and Parakeet, on Linux). The models are laid out for your processor
once and read off the disk after, so their pages go back to whatever needs the room
([how](docs/performance.md#the-whole-app)).

**[Local setup →](docs/setup.md#7c-local-models-optional)**

---

## Run it in Docker

One image carries the engine, the dashboard and the Discord bot.

```bash
make docker      # builds the image, then runs the setup wizard in it
make docker-up   # http://127.0.0.1:8000
```

The dashboard asks you to create an account: the first start prints the setup
code it needs in `docker compose logs bea`. Settings and keys are kept in `state/`, memory in
`data/`. `make docker-state` copies a
`config.json` and `.env` from the project folder into `state/`.

Or without the Makefile:

```bash
mkdir -p state && cp config.example.json state/config.json && touch state/.env
```

```bash
BEA_UID=$(id -u) BEA_GID=$(id -g) docker compose run --rm setup
```

```bash
BEA_UID=$(id -u) BEA_GID=$(id -g) docker compose up -d
```

**What runs in a container:** the dashboard, her memory, Discord (voice
included, since it travels over the network), Telegram, Twitch, YouTube and Minecraft.

**Her voice:** press **Hear her here** on the Companion screen and it plays in
your browser.

**What does not:** her speaking out of your computer's speakers. That needs a
real audio device. On Linux, add `/dev/snd` in a
[`docker-compose.override.yml`](docs/updating.md#your-own-docker-setup). On macOS and Windows, Docker Desktop cannot pass an audio
device through at all, so if you are streaming with OBS, run her natively.

**Updating:** `make docker-update`, or `./tools/docker-update.sh` without `make`. It
keeps the prompts you edited, your settings and her memory. **[How →](docs/updating.md#in-docker)**

The compose file publishes the dashboard to `127.0.0.1:8000`, never to
`0.0.0.0`. OBS lives on the host, so point `obs_host` at `host.docker.internal`.

**On the internet, with https:** `docker-compose.online.yml` puts Caddy in front
and publishes nothing else. **[Putting her online →](docs/security/online.md)**

---

## Manual setup

`uv run bea --setup` covers all of this. Here it is by hand.

**Prerequisites:** [uv](https://docs.astral.sh/uv/) (it installs Python for
you), Node.js 22.12+ if you want your own (she downloads one when she needs it), OBS Studio with the
WebSocket server enabled if you are streaming (*Tools -> WebSocket Server
Settings*), and a virtual audio cable such as
[VB-Audio Cable](https://vb-audio.com/Cable/) if you want her voice on a
separate track.

```bash
uv sync                    # or: make install
uv run bea --install-node  # or: make node   (the dashboard, and the discord bot when it is on)
uv run bea --setup         # or: make setup  (writes config.json and .env for you)
```

The Discord bot is a separate Node program, installed the first time Discord is
turned on.

Or by hand, copy `.env.example` to `.env`:

```env
OPENROUTER_API_KEY=sk-or-...
OPENAI_API_KEY=sk-...
GROQ_API_KEY=gsk_...
GOOGLE_API_KEY=AIza...
ANTHROPIC_API_KEY=sk-ant-...
DISCORD_TOKEN=...
```

Local models need no key at all — see [above](#running-on-your-own-machine).

Then review `config.json` for your OBS source names, audio device, TTS voice and
which skills are enabled.

```bash
uv run bea                       # or: make run   (CLI mode)
uv run bea --web                 # or: make web   (dashboard on :8000, one key away)
uv run bea --llm-provider openrouter --tts-provider kokoro --web   # override the config for one run
```

Everything the dashboard does also works from a terminal, running or not:
`uv run bea help` lists it, and [the command line guide](docs/cli.md) explains it.

```bash
uv run bea status                        # is she running, and how is she
uv run bea config set llm_provider groq  # any setting, checked like the dashboard does
uv run bea secrets set groq_key          # keys go to .env, asked hidden
uv run bea skills enable telegram        # live if she runs, at next start if not
uv run bea chat                          # talk to her
uv run bea logs -f                       # watch her think
```

**Tests and diagnostics:**

```bash
uv run bea --doctor  # or: make doctor
make test          # uv run pytest -q
make lint          # uv run ruff check src tests
```

The tests run without network access or API keys: model clients, surfaces and
transports are faked. [Contributing](docs/contributing.md#a-working-checkout)
lists everything CI runs.

> [!TIP]
> **Something broken?** If she stops answering, you lose audio, or the avatar
> breaks, run `uv run bea --doctor` (or `make doctor`) — or open **Maintenance** in the dashboard
> and press the button. It runs its checks in the order the pieces depend on
> each other, stopping at the first thing that would stop her, each failure carrying
> the exact command that fixes it. Run it before you go live too: it tells you whether your
> Twitch, YouTube and Telegram tokens still work.

**[Setup guide →](docs/setup.md)** · **[Configuration →](docs/configuration.md)**

---

## Build your own

| What | How |
|---|---|
| **A new LLM provider** | One row in `src/modules/llm/providers.py` if it speaks Responses, Chat Completions or Anthropic Messages, plus its config fields, CLI flags and wizard entry |
| **A new TTS engine** | Implement `TTSInterface`, add its row and builder ([how](docs/languages.md#adding-an-engine)) and its CLI choice |
| **A new transcriber** | Implement `STTInterface`, add its row in `src/modules/STT/providers.py` and its builder in `factory.py` |
| **A new skill** | Extend `Skill`, add it to `SKILL_CLASSES` in `src/core/brain.py` |
| **A new text platform** | Extend `PlatformSkill`; the roster, person cards and attention priorities come with it |

**[The Skill API →](docs/skills/overview.md)** · **[Contributing →](docs/contributing.md)**

---

## Documentation

Everything is written next to the code and rendered at
**[projectbea.emqnuele.dev/docs](https://projectbea.emqnuele.dev/docs)** from the
same source.

| | |
|---|---|
| [Architecture](docs/architecture.md) | System design, data flow, the event system |
| [Start here](docs/start.md) | Installing her and talking to her, for somebody who has never opened a terminal |
| [The app](docs/desktop.md) | The download for Windows, Mac and Linux: what it does, building and signing it |
| [Setup & Install](docs/setup.md) | Installation, OBS setup, audio routing |
| [Configuration](docs/configuration.md) | Every config field, CLI arg and `.env` var |
| [Command line](docs/cli.md) | `bea config`, `bea skills`, `bea chat`, `bea logs`...: everything the dashboard does, from a terminal |
| [Performance](docs/performance.md) | What a turn costs, and how to measure it |
| [Languages](docs/languages.md) | How a language is resolved, and what each voice engine can say |
| [Updating](docs/updating.md) | How an update keeps the prompts you edited |
| [Skills Overview](docs/skills/overview.md) | The `Skill` API, the registry, every tool |
| [Modules](docs/modules/llm.md) | [LLM](docs/modules/llm.md) · [TTS](docs/modules/tts.md) · [STT](docs/modules/stt.md) · [Avatar](docs/modules/avatar.md) · [OBS](docs/modules/obs.md) |
| [Skills](docs/skills/overview.md) | [Memory](docs/skills/memory.md) · [Social](docs/skills/social.md) · [Dream](docs/skills/dream.md) · [Plan](docs/skills/plan.md) · [Discord](docs/skills/discord.md) · [Telegram](docs/skills/telegram.md) · [Twitch](docs/skills/twitch.md) · [YouTube](docs/skills/youtube.md) · [Screen](docs/skills/screen.md) · [Director](docs/skills/director.md) · [Minecraft](docs/skills/minecraft.md) · [Donations](docs/skills/donations.md) · [Monologue](docs/skills/monologue.md) · [Speak](docs/skills/speak.md) · [Web](docs/skills/web.md) |
| [Web](docs/web/api.md) | [API reference](docs/web/api.md) · [Frontend](docs/web/frontend.md) |
| [Contributing](docs/contributing.md) | Where to start, the invariants, tests, pull requests |
| [Security](SECURITY.md) | What is in scope, and how to report it privately; [online](docs/security/online.md), [threat model](docs/security/threat-model.md) |

---

## About

Built by **[Emanuele Faraci](https://emanuelefaraci.com)** in Italy.

Pull requests are welcome. [Start here](docs/contributing.md).


## License

[GNU AGPL v3.0](LICENSE) (AGPL-3.0-only), from version 2.22.0.

Use it, fork it, change it, even sell it. What you build on it stays open: if
you hand someone a changed version, or run one that other people use over a
network (a hosted Bea, a bot they talk to), you give them its source under the
same licence. [NOTICE](NOTICE) has the copyright and the third-party parts.

Versions up to 2.21.0 were released under MIT, and those releases keep it.
