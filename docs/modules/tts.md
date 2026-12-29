# TTS Modules

← [Back to README](../../README.md) | [Architecture](../architecture.md)

---

## Overview

The TTS layer is defined by `TTSInterface`. Every engine returns a NumPy audio
array plus a sample rate; **`Expression`** (`src/core/expression/voice.py`) is
what plays it, drives the avatar and captions around it and handles barge-in. No
skill renders speech itself: there is exactly one output sink.

The engine is selected with `tts_provider` and built by `factory.py`.

```
src/modules/tts/
├── providers.py           every engine as data: voices, languages, key, knobs
├── factory.py             builds the selected one, handed the voice it should use
├── audition.py            trying a voice: the studio's own engine
├── styled.py              her voice: the engine, plus everything below, whichever it is
├── effects.py             pitch, tone, room, robot…: the treatment of the sound
├── pronounce.py           how she says the words an engine gets wrong
├── blend.py               one voice made of several
├── supertonic_tts.py      Supertonic 3 (local, one voice in eight languages)
├── kokoro_tts_wrapper.py  Kokoro (local)
├── piper_tts.py           Piper (local, the lightest); piper_catalogue.py its voices
├── edge_tts_wrapper.py    Microsoft EdgeTTS (free, online)
├── edge_spare.py          a websocket to Edge opened ahead of the line that needs it
├── http_voice.py          what every engine behind a POST has in common
├── hosted_tts.py          ElevenLabs, Cartesia, Deepgram and Gemini, one row each
├── openai_compat_tts.py   any OpenAI-compatible speech server
└── orpheus_tts_wrapper.py Orpheus on a Baseten endpoint
```

**An engine does not decide a language.** `providers.py` holds one row per
engine — its voices, the language of each, and whatever else that engine needs
to be told — and `providers.voice_for(config)` is the single answer to "which
voice will actually be used". The wizard, the dashboard, `make doctor` and the
factory all ask it, so they cannot drift. See [Languages](../languages.md).

---

## Interface Contract

```python
class TTSInterface(ABC):
    pieces_in_flight: int = 1  # pieces of one line the engine may make at once
    rates = None               # the slowest and fastest `prosody.rate` it really obeys
    has_pitch = False          # whether `prosody.pitch_hz` reaches the voice

    async def generate_audio(self, text: str, prosody=None) -> (audio, sample_rate)
    async def generate_stream(self, text: str, prosody=None)  # yields (audio, rate)
    def reload_config(self, config) -> None
```

`generate_audio` and `reload_config` are abstract. `generate_stream` defaults to
one chunk holding the whole of `generate_audio`. `prosody` is the mood's
deviation from the configured voice (`None` is no change); what each engine can
do with it is listed under [Providers](#providers). `Expression` also calls
`warm()`, `bind_loop(loop)` and `close()` on an engine that has them.

`Expression` owns playback, not the engine, which is what makes interruption
possible.

## Where the voice goes

The [`speak` skill](../skills/speak.md) decides whether she may be heard at all,
on this machine (`aloud`) and in Discord calls (`calls`). When she may, a line
takes one of two routes:

| Route | What happens |
|---|---|
| `local` | `generate_audio()` per piece, played by `LocalPlayer` on this machine, or by a dashboard page that claimed the voice |
| `call` | `generate_stream()` per piece; every part is pushed into the Discord call the moment it exists |

The route is `call` whenever a call is live and the call switch is on. A call
that drops in the middle of a turn does not fall back onto the speakers of
somebody who only wanted her heard in calls.

A line is cut into pieces as it is written (`expression/chunking.py`). An
engine that sets `pieces_in_flight = 2` (EdgeTTS, Orpheus and the custom
endpoint, where a request is mostly waiting) starts on the next piece as soon as
its words exist, beside the one before it; the pieces still play in order.
Kokoro keeps one at a time, because a second synthesis takes the cores the first
one needs.

Parts of one piece are converted to the call's 48 kHz by one `CallResampler` and
lip-synced as one piece, so a streamed sentence sounds and moves like one made
whole.

### One line after another

She writes three messages in the time it takes to say one, so local lines queue
(`Expression._aloud`), on the sound card and in a page alike. In a call the
[channel keeps the order](../skills/discord.md#one-line-after-another).

- **A line never cuts the one before it.** It is synthesised while it waits, so
  it starts as soon as the room has heard the end of the other. The face, the
  caption and `is_speaking` change hands at that moment, not when it is opened.
- **Her next message waits, her hands do not.** `Consciousness._speak` settles a
  line only when the one being heard has been handed to the output whole
  (`Expression.until_free`, at most `LOCAL_HOLD_MAX_S`). Until then it is not in
  the history or on the dashboard. The first line of an answer to a quiet room
  waits for nothing.
- **Somebody writes or speaks to her meanwhile**: the message still waiting is
  dropped, she is told it was not said, and she reads theirs at once. When she
  answers, the line being heard ends at the sentence it is on
  (`Expression.finish_sentence`) and the dashboard shows where.
- **Stopping her** (`Expression.interrupt`) takes the waiting lines too, and the
  turn ends there.

### In a dashboard page (`expression/browser.py`)

A dashboard page can claim the voice over its WebSocket. While one holds it,
local lines are sent to that page as binary mono 16-bit frames instead of going
to the sound card, and the mouth, captions and in-line direction fire on the
playback positions the page reports. The newest page to ask wins. A page that
vanishes or reports no progress for 2 s loses the voice: the rest of the line
runs against the clock, silently, and is not moved to the speakers.

### Playing on this machine (`expression/player.py`)

One output stream stays open while she talks, in PortAudio's blocking mode, and
one thread of its own (`voice-out`) writes into it. The event loop never calls
PortAudio: opening, writing, reopening and closing all happen on that thread.

- **Kept at most `audio_buffer_ms` ahead** of what the device has taken (100 ms
  by default, and never more than the stream's own buffer). The writer wakes
  once at least 10 ms of room is free and fills all of it in one write, never
  more than the ring holds, so a write never blocks and a writer that woke late
  catches up at once. Every call into PortAudio lets go of the GIL and has to
  win it back, which is why `bootstrap()` sets the interpreter's switch interval
  to 1 ms (unless `BEA_PERF=off`): at the default 5 ms a busy engine kept the
  writer behind the speaker. A hole the room did hear is logged as a warning,
  at most once every 30 s. The stream asks PortAudio for its default latency,
  the quickest to the speaker; `audio_latency_s` trades some of that for a
  bigger buffer.
- **Pieces follow each other in the same stream.** `play()` returns once less
  than a buffer's worth of the piece is left to write, so the next piece is
  queued while this one is still sounding and nothing is ever cut or gapped
  between sentences.
- **Timed by the speaker.** The moment a sample is heard is what is still queued
  in the ring plus the device's own latency (`default_low_output_latency`, as
  PortAudio reports it). The mouth, the caption of a sentence written as it
  goes, a `<mood:…>` or `<do:…>` inside the line, and the end of the line all
  fire at that moment, in the order they were queued. `is_speaking` stays true
  until the end is heard.
- **The stream opens before she speaks**: when a turn somebody waits on starts
  (`Expression.warm_up`, skipped during a call and for her own idle thoughts;
  an engine with a `warm()` — Orpheus and the custom endpoint — opens its
  connection there too, in a call as well, at most once every 20 s),
  and again when a line starts, while the model is still thinking and the
  first piece is still being synthesised. A bluetooth output that has been
  quiet takes a few hundred ms to open; this is where that time goes. It opens
  in 24 kHz mono (what every bundled engine makes); a piece in another format
  reopens it once, after the audio already queued has played.
- **A barge-in** drops everything queued and fades out the chunk being written
  over 12 ms. What is still heard is at most `audio_buffer_ms` plus the device's
  latency. It never blocks.
- **The output is chosen by name** (`audio_device`, empty for the system
  default; `audio_device_id` as a position is still read when no name is set).
  PortAudio lists devices only when it starts, so it is restarted each time the
  stream is about to open: a headset plugged in while she runs is found. If the
  chosen output is missing or refuses to open (a bluetooth headset in headset
  mode does), the system default is tried, then any other output, with one
  warning. With no output at all, each piece still takes as long as it lasts,
  so everything timed on her voice keeps its pace.
- **An output that disappears mid-sentence** is reopened once and the sentence
  goes on; a second failure drops the rest of that piece.
- **After `audio_idle_close_s` of silence** (30 s) the device is let go and the
  thread ends; the next line starts both again.

---

## What makes it hers (`styled.py`)

`build_tts` never hands out a bare engine: it hands out a `StyledVoice` around
one, set by the `voice` section (Settings → Voice). With nothing configured it
passes the engine's samples through untouched.

- **Style** (`effects.py`). Speed, pitch, bass, treble, warmth, evenness, room,
  echo, chorus, robot, radio and level, and eleven presets that are only values
  for them. It costs 1 to 14 ms for 7.5 s of speech, and under half a
  millisecond on the first part of a streamed one. A line sounds the same
  streamed or whole: the parts go through one chain that keeps its state.
- **Pitch without a pitch shifter.** The engine is asked to speak slower (or
  faster) and its samples are played faster (or slower) by the same amount: the
  pace comes back, the pitch does not. That is a resampling, so it is clean,
  streams and costs nothing. What is beyond the engine's own pace range, and
  every shift on an engine with none, goes through pedalboard's `PitchShift`,
  which needs the whole piece first.
- **Pronunciations** (`pronounce.py`). `GG=gi gi` changes what the engine is
  given. Captions, memory and transcript keep the word as written.
- **A voice for each language.** She answers in the language she was written to.
  `voice.languages` gives one its own engine and voice, `"en=kokoro/af_heart"`,
  and hers says every other. The language of a piece is read off its words
  (`core/language.py`), and a piece that could be any ("Ahah!") stays with who
  was speaking. If that voice fails, hers says the line. Each is loaded ahead: a
  hosted one costs nothing, a local one its memory, twice when it is the engine
  she already uses. One voice given to two languages is loaded once.
- **Backup.** If the engine raises or says nothing, the backup says that piece,
  and keeps speaking for 30 s before hers is tried again. A piece that broke
  halfway is not said twice. The backup is loaded ahead, so a local one costs
  its memory all the time.
- **Changing engine while she is live.** The new one is downloaded and loaded on
  a thread while the old one goes on speaking; if it cannot be loaded, she keeps
  the one she has.

**Blends** (`blend.py`): where an engine's voices are vectors (Kokoro and
Supertonic), up to four can be averaged into one. It is written in the voice's own
field, `af_heart:60+af_bella:40`, and has the accent of its largest part.

---

## Trying a voice (`audition.py`)

Settings → Voice opens on the studio: a line, a mood, and a play button that
renders the settings on the page before they are saved. It plays in the browser,
never on stream. The last eight takes stay to be compared, given back to the
page, or downloaded as WAV; the engine's voices can be listened to one by one.

It has an engine of its own, so trying a voice never touches the sentence she is
in the middle of. That engine is dropped after three minutes without a take; on a
local engine it holds as much memory as hers until then. The backup is off here:
a voice that fails has to be heard failing. A take in a paid engine is billed like
any other line.

---

## Fit to this PC

Settings → Fit to this PC (`src/modules/tuning.py`) runs the local voices and the
[local ears](stt.md#which-one) on the machine they will run on and says which pair
to use. In one language, yours or the one picked there:

1. Each voice says a short opening three times, and the middle time counts: that
   is what somebody waits for. Then it says a whole sentence, for how many times
   faster than speech it is.
2. Each transcriber hears that sentence back three times, and what it wrote is
   compared with what was said.

The best voice is the highest quality one that opens in under 900 ms and is at
least 2.5 times faster than speech; when none is, the fastest. The best ears are
the fastest among those within 5 points of the most accurate. When even the best
would be slow, the page suggests an online engine.

Engines already on the disk are ticked; one that has to be downloaded is only tried
if you tick it, and its size is next to it. They run one at a time and leave the
memory after. She goes on working while they do, on the same cores, so the times
are those of a busy machine: run it with the game open. One synthesized sentence
says little about accuracy with your voice and microphone; for that, use Settings →
Hearing → Try it.

---

## Providers

| Engine | Where | Languages | Download | 7.5 s of Italian | A short line |
|---|---|---|---|---|---|
| Supertonic | here | en it es fr de pt ja ko, one voice for all | 145 MB | about 0.5 s | about 0.2 s |
| Kokoro | here | en it es fr pt | 205 MB | about 2 s | |
| Piper | here | en it es fr de pt, one voice each | 63 MB a voice | | 50 to 150 ms |
| EdgeTTS | Microsoft, free | all nine | | | |
| ElevenLabs, Cartesia, Deepgram, Gemini | paid | theirs | | | |
| Orpheus | your Baseten | en | | | |
| Custom endpoint | your server | its own | | | |

Measured on 4 cores of a shared Xeon (2026-12-23), the whole piece. A desktop
CPU is faster. Kokoro's figure is scaled from the 5.3 s in its own table.

### Supertonic (`supertonic_tts.py`)

**Config keys:** `supertonic_voice` (`F1`…`F5`, `M1`…`M5`, a blend, or a style of
your own), `supertonic_steps`

Supertonic 3, run directly on ONNX Runtime at 44.1 kHz, from a pinned revision
of its int8 graphs. Each line is read in the language it is written in
(`language.detect`, by its script and its commonest words), and by the same
voice. A line too short to tell keeps the language of the one before. Chinese is
not among its languages.

`supertonic_steps` (5) is how many times a line is refined: time grows with it.
Two threads are used at most; more made it slower here. The first load saves a quicker
copy of two of the graphs in `data/models/.ready`
([what changes in it](../performance.md#the-settings-that-move-it)).

**A voice of your own**: put a style in Supertonic's JSON form in
`data/voices/`, and it is in the menu under its file name.

The weights are under OpenRAIL-M, which forbids some uses (see `NOTICE`).

### Piper (`piper_tts.py`)

**Config key:** `piper_voice`

One small VITS graph per voice, phonemised with espeak-ng. The quickest to answer,
and the one to choose on a weak machine. `piper_catalogue.py` lists only voices
whose licence allows commercial use, and the licence of each. Voices marked
"slower, cleaner" are the `high` ones, several times slower.

### Hosted: ElevenLabs, Cartesia, Deepgram, Gemini (`hosted_tts.py`)

**Env vars:** `ELEVENLABS_API_KEY`, `CARTESIA_API_KEY`, `DEEPGRAM_API_KEY`, and
`GOOGLE_API_KEY`, the one her mind uses too.

Each is one row: where to post, what to send, and how to read what comes back.
All stream raw samples, except Gemini, which answers with the whole piece.

| Engine | Mood | Knobs |
|---|---|---|
| ElevenLabs | pace, volume | model, stability, likeness, style |
| Cartesia | acts it (`emotion`), pace | model |
| Deepgram | pace, volume | |
| Gemini | directed in words | model, a direction of your own |

ElevenLabs and Cartesia voices belong to your account: the dashboard asks for the
list once the key is saved, and with none chosen she uses the first. A refused
request is silence, and **Render a test line** shows the service's own reason.

OpenAI's hosted voices have no row: its documentation announces the end of those
models for 6 January 2027. The custom endpoint still reaches them until then.

### EdgeTTS (`edge_tts_wrapper.py`)

**Library:** `edge-tts`  
**Cost:** Free (uses Microsoft Edge's TTS API)  
**Config keys:** `tts_voice`, `tts_pitch`, `tts_rate`, `tts_volume`

Gathers the MP3 from the Edge websocket in memory and decodes it with `soundfile` on a worker thread, never on the event loop. `generate_stream()` hands the audio over as it arrives: an MP3 cut at any byte decodes to exactly the start of what the whole file decodes to, so each part is the next stretch of the same samples. Parts are decoded once a third of a second of speech has arrived and then at every doubling, so a sentence costs a handful of decodes.

`edge-tts` always asks the service for 48 kbps MP3 and takes no argument to ask otherwise. The service also serves the same 24 kHz voice at 96 kbps, as fast and with far fewer MP3 artefacts, so the wrapper swaps that one constant in the request `edge-tts` sends and leaves the rest of its protocol alone. If a release of `edge-tts` no longer contains the constant, the library is used as it comes, at 48 kbps, with a warning; a test fails on the installed version when that happens. The first part is measured in speech, not bytes, so the richer format starts her no sooner and no later. Every piece is its own websocket connection, which is why the wrapper sets `pieces_in_flight = 2`.

Opening that connection is most of the wait: 784 ms p50 to open it against
202 ms to synthesise once it is open. So the wrapper keeps one opened ahead
(`edge_spare.py`). A turn that is going to speak warms it while the mind is
still thinking; each piece takes it and opens the next one for the piece after.
A spare older than 20 s is dropped unused, because the service closes an idle
connection between 30 and 45 s and pings do not keep it. The spare is handed
to `edge-tts` by giving its stream function its own `aiohttp` that answers the
first `ws_connect` with the open socket; everything else in the request is the
library's. If a spare turns out dead before any audio arrived, the piece is
asked again on a fresh connection; once audio has played, it is never asked
twice. When an installed `edge-tts` no longer opens its own session the way
this expects, there is no spare, a warning says so once, and a test fails.

That prefix invariant is a property of the service, not of this code, so it is checked twice: each longer decode is compared against the shorter one it grew from (a break is logged rather than played as a repeat or a skip), and the nightly `edge-prefix` CI job runs `tools/edge_prefix_check.py` against the real service.

**Voice format:** `"it-IT-IsabellaNeural"`, `"en-US-AvaNeural"`, etc.  
Full voice list: `uv run edge-tts --list-voices`

A mood moves pitch, rate and volume on top of the configured values.

---

### Kokoro ONNX (`kokoro_tts_wrapper.py`)

**Library:** `kokoro-onnx`  
**Cost:** Free (runs entirely locally)  
**Config keys:** `kokoro_model`, `kokoro_voices_file`, `kokoro_voice`, `kokoro_speed` (`kokoro_lang` is derived from the voice)

Runs the Kokoro model locally via ONNX Runtime. No internet connection is needed once the model files are downloaded, and no text leaves the machine. A mood changes its speed and volume; it has no pitch control.

The first piece of a line is made on every core. The next ones, while there is still sound to be heard, are made on half of them, so that a game or an encoder keeps the rest ([numbers](../performance.md#beside-a-game)).

**Model files:** `kokoro_model` and `kokoro_voices_file` are **downloaded automatically** when the engine is built and they are missing, each from the kokoro-onnx release asset of the same basename. A name without a folder is kept in `data/models/`, unless that file already sits in the working directory. A config from before v1.0 names `kokoro-v0_19.onnx` and `voices.json`, which the library no longer reads: both are read as the v1.0 files in the same folder, with a warning. Every voice of the old pack is in the new one.

| `kokoro_model` | Download | 5.3 s of Italian speech, 4 threads |
|---|---|---|
| `kokoro-v1.0.fp16.onnx` (default) | 177 MB | 1.4 s |
| `kokoro-v1.0.onnx` | 325 MB | 1.9 s |
| `kokoro-v1.0.int8.onnx` | 92 MB | 2.3 s |

Measured on a 4-core Xeon with half-precision instructions (2026-12-23). A CPU without them runs the first two at about the same speed.

To use a custom path, set `kokoro_model` and `kokoro_voices_file` in `config.json`.

Voices blend (`af_heart:60+af_bella:40`).

**Voices:** 37, in English, Italian, Spanish, French and Portuguese: `af_heart`, `bf_emma`, `if_sara`, `im_nicola`... See [Languages](../languages.md#voice-engines) for the ones left out and why.

---

### Orpheus (`orpheus_tts_wrapper.py`)

**Library:** `requests`  
**Cost:** API-based (Baseten — billed per inference)  
**Config keys:** `orpheus_voice`  
**Env vars (secrets — never saved to `config.json`):** `ORPHEUS_API_KEY`, `ORPHEUS_ENDPOINT`

Calls an Orpheus model deployed in your own [Baseten](https://baseten.co) workspace; see [Setup Guide](../setup.md) for the deployment steps. The endpoint takes a voice and a text and nothing else, so a mood does not change how she sounds.

The wrapper POSTs to your endpoint with `stream: true` and reads raw PCM
(24 kHz, 16-bit mono) straight off the response: `generate_stream()` yields it
in ~150 ms blocks, which reach the call as they arrive. A stream dropped
halfway — a barge-in cancelling the piece — stops reading and closes the
response at once, rather than downloading the rest of a sentence nobody will
hear while the interruption waits on it. `generate_audio()` downloads to a
temporary file in `temp/`, reads it back and deletes it.

**Voice examples:** `zoe`, `tara`, `leo`, `leah`

> The class default is `tara`; the effective default is `zoe`, from
> `BrainConfig.orpheus_voice`.

---

### Custom OpenAI endpoint (`openai_compat_tts.py`)

**Library:** `requests`  
**Config keys:** `tts_compat_base_url`, `tts_compat_model`, `tts_compat_voice`, `tts_compat_speed`  
**Env var:** `TTS_COMPAT_API_KEY` (optional, its own — not the custom LLM endpoint's)

Any server speaking OpenAI's `/audio/speech`: Kokoro-FastAPI, speaches,
LocalAI, openedai-speech, OpenAI itself. The base URL goes up to and including
`/v1`.

It asks for `wav`, not `pcm`: raw pcm carries no sample rate, and the rate a
server chose is not something to guess. `generate_stream()` reads the header
off the front of the response — the data size is ignored, since a streamed wav
is written before its length is known — and yields the samples in ~150 ms
blocks as they arrive, never splitting a frame. A barge-in closes the response at once, as
Orpheus does. 16- and 32-bit pcm and 32-bit float are read; stereo is folded
to mono.

The mood's rate rides on `speed` (left out at 1.0, since a server that does
not know the field may refuse it), its volume is applied to the samples, and
its pitch cannot be said. The voices belong to the server, so the row declares
`any_language`: no language is refused, no voice is swapped when `language`
changes, and the dashboard shows no mute warning.

---

## Hot Reload

Everything applies at the next piece she says, the engine included. A change of
`tts_provider` loads the new one in the background (see
[above](#what-makes-it-hers-styledpy)); `reload_config()` on the engine takes the
rest. Every engine takes its **voice** from `providers.voice_for(config)` rather
than reading a field of its own, and Kokoro takes its phonemiser language from
`factory.kokoro_language(config)`.

---

## Adding a New TTS Engine

1. Create `src/modules/tts/my_tts.py` and extend `TTSInterface`. One behind an
   HTTP POST extends `HttpVoice`, or is only a row in `hosted_tts.SERVICES`.
2. Implement `async generate_audio(text, prosody=None) -> (np.ndarray, int)` and
   `reload_config(config)`; override `generate_stream()` if the source is
   chunked, set `pieces_in_flight = 2` if a request is mostly waiting, and
   `rates` if it can change pace.
3. Add one `VoiceProvider` row to `providers.py`: its voices and their languages,
   its key and address fields, its `knobs`.
4. Add a two-line builder to `BUILDERS` in `factory.py`. It is handed the
   `Voice` to use; it does not look one up.

That is all. The setup wizard, the dashboard's engine cards, voice menus and
knobs, the language warnings and `make doctor` are all drawn from the row.
`test_tts_providers.py` fails if a row has no builder, if a builder has no row,
or if a row names a config field that does not exist.
