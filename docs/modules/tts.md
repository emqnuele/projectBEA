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
├── providers.py           every engine as data: its voices and their languages
├── factory.py             builds the selected one, handed the voice it should use
├── edge_tts_wrapper.py    Microsoft EdgeTTS (free, online)
├── edge_spare.py          a websocket to Edge opened ahead of the line that needs it
├── kokoro_tts_wrapper.py  Kokoro ONNX (local, no API)
├── orpheus_tts_wrapper.py Orpheus on a Baseten endpoint
└── openai_compat_tts.py   any OpenAI-compatible speech server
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

## Providers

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

**Model files:** `kokoro_model` and `kokoro_voices_file` are **downloaded automatically** when the engine is built and they are missing, each from the kokoro-onnx release asset of the same basename. A name without a folder is kept in `data/models/`, unless that file already sits in the working directory. A config from before v1.0 names `kokoro-v0_19.onnx` and `voices.json`, which the library no longer reads: both are read as the v1.0 files in the same folder, with a warning. Every voice of the old pack is in the new one.

| `kokoro_model` | Download | 5.3 s of Italian speech, 4 threads |
|---|---|---|
| `kokoro-v1.0.fp16.onnx` (default) | 177 MB | 1.4 s |
| `kokoro-v1.0.onnx` | 325 MB | 1.9 s |
| `kokoro-v1.0.int8.onnx` | 92 MB | 2.3 s |

Measured on a 4-core Xeon with half-precision instructions (2026-12-23). A CPU without them runs the first two at about the same speed.

To use a custom path, set `kokoro_model` and `kokoro_voices_file` in `config.json`.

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

`reload_config()` updates pitch, rate and volume for EdgeTTS; speed for Kokoro;
key and endpoint for Orpheus; url, key, model and speed for the custom endpoint. Every engine takes its **voice** from
`providers.voice_for(config)` rather than reading a field of their own, and
Kokoro takes its phonemiser language from `factory.kokoro_language(config)`.
Changing `tts_provider` itself needs a restart — the object type changes, and
the dashboard says so when you save.

---

## Adding a New TTS Engine

1. Create `src/modules/tts/my_tts.py` and extend `TTSInterface`.
2. Implement `async generate_audio(text, prosody=None) -> (np.ndarray, int)` and
   `reload_config(config)`; override `generate_stream()` if the source is
   chunked, and set `pieces_in_flight = 2` if a request is mostly waiting.
3. Add one `VoiceProvider` row to `providers.py`, listing its voices and the
   language each one speaks.
4. Add a two-line builder to `BUILDERS` in `factory.py`. It is handed the
   `Voice` to use — it does not look one up.

That is all. The setup wizard, the dashboard menus, the language warnings and
`make doctor` are all generated from the row; there is no branch to add in any
of them. `test_tts_providers.py` fails if a row has no builder, if a builder has
no row, or if a row names a config field that does not exist.
