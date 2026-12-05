# Performance

← [Back to README](../README.md) | [Architecture](architecture.md)

How the engine is measured, what it costs, and which of the obvious
optimisations turned out not to be worth doing. Every number on this page came
out of `tools/bench.py` on a real machine, and nothing here is an estimate.

---

## The rule

**No performance change lands without a before and an after from the harness.**

The live database on a working install holds a handful of rows. At that size
every retrieval path is instant, and the one that scales badly is
indistinguishable from the one that does not — which is exactly how a dead fast
path survived in this codebase for months with a green test suite. Guessing is
not allowed to be the thing anyone acts on.

---

## Running it

```bash
uv run python tools/bench.py                       # everything this machine can run
uv run python tools/bench.py --fast                # only what needs no model
uv run python tools/bench.py --scenario recall --sizes 1000,50000
uv run python tools/bench.py --json after.json     # keep the numbers
```

`--fast` is the reproducible subset: it needs neither a downloaded model nor a
network, so a contributor gets comparable numbers on a clean checkout.

### Method

| | |
|---|---|
| Warmup | 3 iterations, discarded — sqlite pages, ONNX arenas and bytecode all warm up |
| Measured | 30 iterations (fewer for the scenarios that rewrite a whole store) |
| Reported | **p50 and p95**, never a mean |
| Corpus | synthetic, seeded, on disk — never `:memory:`, because WAL and mmap are part of what is measured |
| Vectors | random, not embedded — the model is measured in its own scenario, where it is the thing under test |

The corpus mirrors the real shape: one scope, one `scope_key` per session,
~50 sessions, timestamps spread over 400 days so the recency half of the
ranking is genuinely exercised.

### Scenarios

| Scenario | What it answers |
|---|---|
| `recall` | retrieval narrowed to one session — what the tests exercise |
| `recall_nofilter` | retrieval across every session — **what production actually calls** |
| `remember` | the cost of writing one memory and indexing it |
| `reembed` | the bulk path, which runs inside startup when the model changed |
| `forget` | deleting a scope and its vectors |
| `startup` | opening the store and wiring recall, with the real embedder |
| `embed` | the real model, one text and a batch of 32 |
| `history` | appending one message to a session that already has some |
| `turnlog` | writing one turn down |
| `stt` | local whisper on a sample wav, when one is present |

Each retrieval row is run **twice in the same process**, once with the vector
index and once forced onto the pure-python path, so the two are comparable
without a second run and a second machine.

---

## Baseline

`Darwin arm64`, 10 cpus, python 3.12, sqlite-vec on. p50, milliseconds.

| Scenario | size | before | after |
|---|---|---|---|
| `recall` (one session) | 10 000 | 4.756 py / 0.571 vec | 0.678 py / 0.432 vec |
| `recall_nofilter` (production) | 1 000 | 24.547 py / 24.578 vec | 2.306 py / 0.345 vec |
| `recall_nofilter` (production) | 10 000 | 245.141 py / 246.002 vec | 26.961 py / 3.670 vec |
| `remember` | into 10 000 | 0.064 | 0.070 |
| `reembed_all` | 10 000 | 851.336 | 405.893 |
| `startup` | — | 255.708 | 1.374 |
| `embed` 1 text | — | 2.108 | 2.923 |
| `embed` 32 texts | — | 39.661 | 66.577 |
| `history_append` | session of 2 000 | 3.041 | 0.001 |
| `turnlog_write` | one turn | 0.029 | 0.029 |

### What the baseline says

**The vector index was not being used.** `recall_nofilter` costs the same with
sqlite-vec on and off, to three significant figures, at every size. That is not
a slow index — it is an index the query never reaches. Production passes a
`scope` and no `scope_key`; the old code required both before it would use the
fast path, so every recall a user ever triggered went down the full scan.
`recall`, which does pass a `scope_key`, shows what the index is worth when the
query can actually reach it: **4.756 ms → 0.571 ms** at 10 000 rows.

**Startup was not lazy.** `embed_dim` — reading the width of the embedding model
— cost 257 ms, and `startup` cost 255 ms. They are the same number because they
were the same work: `Rag.__init__` asked the embedder for its width, which
loaded the model. On a warm cache that is a quarter of a second; on a fresh
install it is a 220 MB download, in startup, which the module docstring
promised would never happen.

**Two suspects were acquitted.** Writing a turn down costs 29 µs and embedding
one sentence costs 2.1 ms. Neither is worth touching, and both had been
proposed as optimisation targets before they were measured.

---

## Voice turn

The number a call is judged by: from the moment somebody stops talking to her
first sound in the room. `tools/call_bench/bench.py` runs everything a call
runs — the real bot (detector, player, socket) and the real brain (routes, bus,
mind, expression, push channel) — with a person out of the `vad_bench` corpus
on one end, and clocks it from the true end of their speech, taken from the
corpus rather than from any detector.

```bash
uv run python tools/vad_bench/corpus.py            # once: the people
uv run python tools/call_bench/bench.py            # the clean scenario, every turn
uv run python tools/call_bench/bench.py --set skills.discord.early_stt_ms=0 --label off
uv run python tools/call_bench/bench.py --stt real --set stt_provider=faster_whisper
uv run python tools/llm_ttft.py --rounds 25        # the real model's first token
```

The three providers are scripted by default, each a fixed, stated time
(transcription 1100 ms, first token 1200 ms then 60 tok/s, first audio
1050 ms): a provider varies by a second from one request to the next, and a
pipeline change worth 300 ms cannot be read through that. Scripted
transcriptions run **one at a time**, as local whisper does (`--stt-parallel`
for a remote transcriber, which takes them side by side). Besides the latency
every run counts what a faster turn must not cost: turns never answered (the
two the corpus has under the minimum length of speech, every run), turns she
talked over, and sentences answered twice because a pause split them. None of
the changes below moved any of those from zero.

### Where the time went

`Darwin arm64`, the `clean` scenario, 16 turns, p50 of each stage before any
of the changes below:

| stage | ms | |
|---|---|---|
| heard | 501 | the hangover: the detector waits out half a second of silence before a turn is over |
| stt | 1106 | scripted |
| gather | 302 | the bus waited 0.3 s more for anything else from the call |
| context | 18 | |
| mind | 1379 | scripted first token, plus the tokens before her first words |
| tts | 1051 | scripted |
| floor, transport | 3 | |

Everything the engine itself does is 20 ms. The rest is the three providers
and two waits: the hangover, and the bus's quiet gap.

### What changed

First sound after they stopped, milliseconds. Each row is one switch, every
other setting at its default.

| change | switch | p50 | p95 | worst |
|---|---|---|---|---|
| before | | 4313 | 4389 | 4408 |
| no quiet gap for the call | `consciousness.call_window` 0.3 → 0 | 4004 | 4074 | 4181 |
| early transcription, local whisper | `skills.discord.early_stt_ms` 0 → 300 | 3816 | 3894 | 3932 |
| early transcription, remote transcriber | `early_stt_ms` 0 → 150, `--stt-parallel` | 3664 | 3720 | 3733 |

The rows for early transcription are against their own `early_stt_ms=0` run
(3999 / 4078 / 4095 one at a time, 4002 / 4074 / 4099 side by side).

With the real transcriber in place of the scripted one (`--stt real`, local
whisper `small`, 14 turns), the default against `early_stt_ms=0`:

| `early_stt_ms` | p50 | p95 | worst | heard | stt |
|---|---|---|---|---|---|
| 0 | 3897 | 4377 | 7851 | 501 | 958 |
| -1 (300 here) | 3643 | 3882 | 7690 | 306 | 923 |

The worst turn is the same one in both runs and not this change: an english
sentence with a second-long pause, transcribed pinned to italian, where
whisper falls back through its temperatures for four seconds and the first half
waits out `max_window` (8 s) for the second. The run also has one turn talked
over and one answered twice, the same turn in both.

**No quiet gap for the call.** A batch from the call closed only after 0.3 s
with nothing else arriving, on the off chance more was coming. The call already
says when somebody is still talking (`hearing`), and a batch is held while they
are, so the blind wait caught nothing the hold did not. It is still 0.3 s for
every other live sense.

**Early transcription, in pieces.** The hangover is the only way to tell a
breath from the end of a turn, and it is not moved. What moves is when the
transcriber starts: a moment into every silence, what was said since the last
one goes out as a piece, and the bot says once the hangover has decided whether
more follows ([how](skills/discord.md#early-transcription-in-pieces)).
`heard` drops from 500 to the early delay.

How early depends on whether the transcriber can take two clips at once:

| `early_stt_ms` | one at a time: p50 / p95 / worst | side by side: p50 / p95 / worst |
|---|---|---|
| 0 | 3999 / 4078 / 4095 | 4002 / 4074 / 4099 |
| 150 | 3710 / 4242 / 4536 | 3664 / 3720 / 3733 |
| 250 | 3793 / 4013 / 4302 | |
| 300 | 3816 / 3894 / 3932 | |

One at a time, a piece sent at a short pause can still be transcribing when the
turn ends, and the last piece waits behind it: at 150 ms the slowest turns got
slower. At 300 ms fewer pauses count (8 pieces followed by more speech across
the run, against 25 at 150) and every percentile beats waiting. The default
`-1` picks 300 for local whisper and 150 for anything remote.

**OpenRouter's quickest host.** One model id on OpenRouter is several hosts,
picked per request by price unless told otherwise. `tools/llm_ttft.py`, the
mind's request against `deepseek/deepseek-v4-flash`, 25 rounds each, first
token of the tool call:

| `models.openrouter_sort` | p50 | p90 |
|---|---|---|
| default (price) | 1121 | 2966 |
| `latency` | 1086 | 1484 |
| `throughput` | 1247 | 1704 |

The median does not move; the slowest tenth halves. A second run of 8 rounds
agreed (p90 1836 by price, 1521 by latency). `latency` is the default.

**Full precision whisper on Apple Silicon.** `auto` used to mean int8 on any
CPU. On an M5 (`tools/stt_bench.py --computes`, `small`, italian pinned), full
precision transcribes faster at the same error rate:

| `faster_whisper_compute_type` | clean p50 | fan p50 | far p50 | cer | model memory |
|---|---|---|---|---|---|
| `int8` | 1365 | 1124 | 1575 | 0.01–0.02 | +796 MB |
| `float32` | 893 | 1016 | 949 | 0.01–0.06 | +1300 MB |
| `int8_float32` | 1095 | 1100 | 1124 | 0.01–0.02 | |

In the call (`--stt real`, 16 turns) the transcription stage went from 936 to
839 ms p50 and first sound from 3634 / 4278 to 3530 / 3815 (p50 / p95). The
worst turn is the english one above in both runs, missed once and late once.
`auto` is now float32 on an Apple Silicon Mac, int8 on every other CPU, and
`int8` still saves the memory for whoever needs it.

**Edge's connection opened ahead.** DNS, TCP and TLS to Edge's host are only
40–60 ms, which is why this was once rejected; but the websocket upgrade
behind them is not. Timed apart, opening the socket took 784 ms p50 and
synthesising once it was open 202 ms. `tools/tts_latency.py`, a socket warmed
700 ms before the line is asked for, against none:

| Edge | first audio p50 | p90 |
|---|---|---|
| connection opened by the request | 889 | 1167 |
| connection opened ahead | 192 | 264 |

The wrapper keeps one spare and hands it to `edge-tts` without touching its
protocol ([how](modules/tts.md#edgetts-edge_tts_wrapperpy)). The service drops
an idle socket after 30–45 s whatever is sent on it, so a spare lives 20 s.

**Whisper on the GPU of a Mac.** faster-whisper has no Metal backend; MLX
runs the same weights on the GPU ([numbers](modules/stt.md#local-whisper-faster_whisper_sttpy)).
`small` went from 1147 to 213 ms p50, but MLX has no beam search and `small`
there heard one line as something nobody said, so `auto` keeps it on the CPU.
`large-v3-turbo`, with no character wrong across 38 clips, took 577 ms, still
half of `small` on the CPU, and `auto` runs it there. `uv sync` installs
`mlx-whisper` on Apple Silicon and nowhere else.

**The model.** The mind's request (its real prompt, 6k tokens of context,
reasoning off, `openrouter_sort` latency), to the first piece of her line
(`tools/llm_ttft.py`), on OpenRouter:

| model | first piece p50 |
|---|---|
| `deepseek/deepseek-v4-flash` | 576–718 |
| `nvidia/nemotron-3.5-lightning` | 710 |
| `qwen/qwen3.8-27b` | 725 |
| `meta-llama/llama-3.1-8b-instruct` | 827 |
| `llama-3.3-70b` | 1008 |
| `google/gemini-3.5-flash-lite` | 1049 |
| `openai/gpt-oss-120b` | 1165 |
| `anthropic/claude-haiku-5.5` | 1333 |

The default model is already the quickest tried. A request with a cold prompt
cache pays about 490 ms more (1195 against 708 p50); the prompt is already laid
out stable part first, so there is nothing to move.

**End to end.** `tools/call_bench/bench.py --stt real --llm real --tts real`,
the `clean` scenario, OpenRouter `deepseek-v4-flash`, Edge, italian pinned;
p50 of each stage, milliseconds:

| run | first sound | heard | stt | mind | tts |
|---|---|---|---|---|---|
| before, `small` on the CPU | 3518 | 304 | 1163 | 831 | 1242 |
| `small` on the GPU | 2018 | 310 | 116 | 965 | 424 |
| `large-v3-turbo` on the GPU | 2558 | 308 | 403 | 1448 | 390 |
| `small` on the CPU, `auto` | 3224 | 313 | 1050 | 1518 | 412 |

The mind is the same model and request in every row, and its p50 moved from
831 to 1518 ms over one morning: that is the provider. Read across the other
stages, the changes are the hearing (1163 → 403 with `large-v3-turbo` on the
GPU) and the voice (1242 → ~400; 240 alone, the rest is the rest of the turn
running on the same loop). With the mind at its 831, the turbo row is
about 1950 ms. What is left is the hangover (500), the model (650–1500) and
Edge (~250-400): under a second needs a model that starts her line in about
300 ms, and none tried on OpenRouter does.

**Where it shows.** The home screen's *Call speed* tile reads the same
stopwatch from the last 20 call turns: her first sound p50, each stage, and
the stage past its limit with what to change. The limits (hearing 700 ms,
voice 500 ms, thinking 1000 ms) are what the faster choices above do comfortably.

### Rejected, with numbers

**Pinning OpenRouter hosts.** Naming the three quickest hosts of
`deepseek-v4-flash` by their last-30-minute latency (708 ms p50) did not beat
`sort=latency` (676 ms), and a named host that slows down is not left.

**Kokoro or Piper in place of Edge.** Kokoro here is english only (its
multilingual frontend needs numpy 2, pinned below that); through sherpa-onnx,
int8, its first audio was 641 ms at a real-time factor of 0.86, slower than
Edge with its socket ready. Piper made its first audio in 35 ms, but
`piper-tts` is GPL-3.0 and the italian voice's data licence is unclear: a
licensing decision, not a speed one.

**Retracting an early turn.** The first version of early transcription sent
the turn so far and took it back when the person went on, transcribing the
whole of it again at the end. One at a time its slowest turns were far worse
than not starting early: p50 3937, p95 5122, worst 5973 against 3999 / 4078 /
4095. 31 of 52
transcriptions were thrown away, and each one queued in front of the one that
mattered. Pieces throw nothing away.

**A cache of her opening words.** Of 421 lines in the recorded turns, 419
began with a piece never said before: a cache would have hit 0.5% of the time.

**A shorter first piece for Edge.** Its first audio does not depend on the
length of the text (709 ms for "Ah, ecco.", 750 ms for a sentence of 110
characters), so cutting the first piece shorter buys nothing.

---

## Voice detector

The Discord voice detector (`VoiceActivity` + `SpeechBuffer`, see
[Discord](skills/discord.md#voice-input-turn-segmentation)) has its own
harness. The voice path is Node, and what matters there is turns, not
milliseconds per call.

```bash
uv run python tools/vad_bench/corpus.py   # 15 scenarios, ~95 s each, into data/vad_bench/
node tools/vad_bench/bench.js             # --hangovers 500,400 --json out.json
```

**Corpus.** Sixteen turns from six edge-tts voices (Italian and English), from
"Sì." to a 7-second story with pauses inside it, 1.6–3.2 s apart. The same
timeline runs under every background: clean, fan, hiss, keyboard and tonal
music with a beat, at 15 and 5 dB SNR; the same noise with nobody talking; and
a speaker 20 dB quieter. Ground truth comes from the clean track (−40 dB from
the peak). Six of the sixteen turns contain a pause of about a second, so any
500 ms hangover splits them: six splits per scenario are the floor.

**Path.** Each 20 ms frame goes through Opus at 64 kbps and back, then into the
real `SpeechBuffer` with the sweep on the same clock. "Open" is a microphone
that always transmits. "Gated" is Discord's own voice activity closing the
stream (an assumed 300 ms release). End = time from the true end of speech
until the turn is sent.

The harness also plays the clean track 20, 25 and 30 dB quieter while she
is talking: her own voice leaking back through a headset, or a television in
somebody's room. Every duck or turn out of that is her being cut off by
something nobody said to her.

`Apple M5`, node 24, hangover 500 ms, open microphone unless noted.

| | result |
|---|---|
| end p50 / p95, clean + mild noise | 464 / 1140 ms |
| end p50 / p95, heavy noise (5 dB) | 433 / 2300 ms |
| noise interrupting her, noise only | 0 |
| her voice leaking back at −20 / −25 / −30 dB: ducks | 6 / 0 / 0 |
| turns missed, clean + mild noise (64) | 8 |
| turns missed, quiet speaker (32) | 23 |
| cpu per second of audio | 1.2 ms |

### Known limits

- **One-word answers.** Only vowels count as voice (an s sits above the speech
  band and looks like hiss), and the onset is not counted. A quick "sì" or
  "yeah" can fall under `MIN_SPEECH_MS` and be dropped. Counting them sends
  fillers ("hmm", "ehm") as turns of their own too, and she answers those.
  That only works once a filler followed by more speech can be joined to it.
- **Quiet speakers.** A voice 20 dB under the rest is kept out by
  `ENTER_MARGIN`, the same margin that keeps her echo out. The two are the same
  signal, and the echo is the one that breaks a call.
- **Music with a strong beat** under a voice can merge two turns. The level
  is measured over the full band, so a kick drum at 55 Hz counts as loudness.

---

## Rejected optimisations

Kept here with their numbers so they are not proposed again.

### CoreML for embeddings (macOS)

`onnxruntime` on macOS already ships `CoreMLExecutionProvider` — no extra
package is needed, and the provider can simply be requested. It does not help:

| | CPU | CoreML |
|---|---|---|
| load | 0.37 s | 0.53 s |
| 1 text | 2.0 ms | 2.0 ms |
| 32 texts | 40.7 ms | 41.9 ms |

The model is a 12-layer MiniLM. It is small enough that the round trip to the
neural engine costs more than the work saved, and the session takes longer to
build. **Not adopted.**

### `onnxruntime-gpu` / `onnxruntime-directml` as optional extras

`onnxruntime` is a *transitive, mandatory* dependency of both `fastembed` and
`kokoro-onnx`. The GPU and DirectML builds are mutually exclusive with it, so an
extra that installs one replaces a package two other dependencies rely on —
the most likely single thing to break `uv sync --locked` across the three-OS CI
matrix. The payoff would be on a model that costs 2 ms a call.

**Not adopted.** The GPU win worth having is in whisper, and it needs no extra
package at all — see below.

### Dropping the `commit()` on read paths

`Database.query` committed after every `SELECT`. Removing it is worth
**0.2 µs per read** (1.3 µs → 1.1 µs). It was done anyway, because a commit
after a read is code that misstates its own intent, but it is not a
performance change and should not be described as one.

---

## Per-OS

There is very little, and that is the honest answer rather than a gap.

| Platform | What is actually different |
|---|---|
| Linux / Windows + NVIDIA | whisper runs on CUDA in `float16` instead of CPU `int8` |
| Windows | `mmap_size` is set lower (128 MB vs 256 MB) |
| macOS | nothing — the CPU path is already the fast one, see above |

The CUDA difference is resolved at runtime inside the process, not by the
installers. `install.sh` and `install.ps1` deliberately contain no hardware
detection: the same decision living in three places is how three places
disagree.

### Turning it all off

`BEA_PERF=off` disables every optimisation introduced for performance — the
vector path, thread tuning, device selection, and the debounced history writer —
and the engine runs the way it did before any of it. It exists so that a
regression can be bisected in one step, and CI runs the suite with it set.
