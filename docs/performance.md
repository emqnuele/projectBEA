# Performance

← [Back to README](../README.md) | [Architecture](architecture.md)

How the engine is measured, what it costs, and which of the obvious
optimisations turned out not to be worth doing. Every number on this page came
out of a script in `tools/` on a real machine, and nothing here is an estimate.

---

## The rule

**No performance change lands without a before and an after from the harness.**

The live database on a working install holds a handful of rows. At that size
every retrieval path is instant, and the one that scales badly is
indistinguishable from the one that does not, so a fast path that is never taken
passes every test. Only a measurement on a large corpus shows it.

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
| `voice` | turning a synthesised sentence into call-format audio, whole and streamed |

Each retrieval row is run **twice in the same process**, once with the vector
index and once forced onto the pure-python path, so the two are comparable
without a second run and a second machine.

---

## Baseline

`Darwin arm64`, 10 cpus, python 3.12, sqlite-vec on. p50, milliseconds.

| Scenario | size | p50 |
|---|---|---|
| `recall` (one session) | 10 000 | 0.678 python / 0.432 vector index |
| `recall_nofilter` (production) | 1 000 | 2.306 python / 0.345 vector index |
| `recall_nofilter` (production) | 10 000 | 26.961 python / 3.670 vector index |
| `remember` | into 10 000 | 0.070 |
| `reembed_all` | 10 000 | 405.893 |
| `startup` | — | 1.374 |
| `embed` 1 text | — | 2.923 |
| `embed` 32 texts | — | 66.577 |
| `history_append` | session of 2 000 | 0.001 |
| `turnlog_write` | one turn | 0.029 |

**Retrieval across every session is the case that matters.** Production passes a
`scope` and no `scope_key`, so `recall_nofilter` is the row to watch: the vector
index has to be reachable without a session filter.

**Startup does not load the embedding model.** Reading the model's vector width
loads it, which costs about a quarter of a second on a warm cache and a 220 MB
download on a fresh install, so nothing at startup may ask for it.

**Writing is cheap.** A turn costs 29 µs and embedding one sentence 2–3 ms;
neither is worth optimising.

---

## The whole app

`tools/app_bench.py` starts the real `bea --web` in a throwaway folder, with a
scripted model on localhost, and measures it from outside. It takes any checkout
(`--bea`), so two versions are compared on the same machine with the same script.

```bash
uv run python tools/app_bench.py                              # every profile, 5 starts each
uv run python tools/app_bench.py --profile local --models data
uv run python tools/app_bench.py --bea ../other/.venv/bin/bea
```

`light` is a fresh install, `hosted` speaks through a server, `local` runs Kokoro,
Parakeet and the memory's model here. 4 virtual cores of a 2.1 GHz Xeon, python 3.13:

| | `light` | `hosted` | `local` |
|---|---|---|---|
| the dashboard answers | 0.81 s | 0.80 s | 1.57 s |
| cpu spent starting | 1.8 s | 1.8 s | 2.8 s |
| memory of her own | 79 MB | 82 MB | 200 MB |
| after six turns | | 85 MB | 258 MB |
| model pages in the disk cache | 310 MB | 313 MB | 1270 MB |
| cpu of a typed turn | | 117 ms | 2767 ms |
| cpu while nothing happens | 0.2% | 0.2% | 0.2% |
| stopping | 0.37 s | 0.37 s | 0.47 s |

A command (`bea help`, `bea version`, `bea status`) takes 110 to 130 ms.

A typed turn takes 1.35 s in every profile, and 1.2 s of it is `text_window`, the
wait for whoever is typing to finish: it is a choice about manners, not a cost. The
cpu of a `local` turn is the voice being made.

**Memory of her own** is what the system cannot take back (`RssAnon`). The models'
pages are the disk cache's, and go when something else needs the room.

**What she does not use is not loaded.** A library is imported by the first thing
that needs it (`src/utils/late.py`), so a skill that is off costs neither memory nor
time at startup. A module that imports a heavy library at its top puts it back in
every start.

**Memory goes back when it is quiet.** The C library keeps what a turn freed; on
Linux it is handed back every twenty seconds in which she is not speaking
(`src/utils/memory.py`), which takes 0.3 to 15 ms: 347 MB to 313 MB after four
`local` turns.

### The dashboard

`tools/dashboard_bench.py` opens her pages in a real Chromium, over the data of an install
used for months (300 conversations, 120 people, 500 accounts, 30 days of tokens), on this
machine and over two slower links. A page is there when what it is about is drawn, not its
skeleton. 4 virtual cores, **no graphics card**, median of 3 rounds:

```bash
npm run build --prefix src/web/frontend
uv run python tools/dashboard_bench.py --link "this machine"
uv run python tools/dashboard_bench.py --root ../old        # another checkout, built
```

| | 2.30.1 | 2.30.3 |
|---|---|---|
| main thread busy, a minute of looking at the overview | 33.7 s | 0.42 s |
| going through all 8 pages once more | 473 kB | 20 kB |
| opening it the first time | 1455 kB, 82 requests | 595 kB, 35 requests |
| going back to Memory, 150 ms away | 1013 ms | 135 ms |
| going back to Today, 150 ms away | 459 ms | 57 ms |

Going back to a page takes the same time from another continent as on this machine: nothing
of it waits for the network. What is left is drawing, two to four frames of it.

**The first row is the software renderer.** With a graphics card the backdrop is cheap and
goes on moving; without one, or beside a game, the page notices and stops it
([how](web/frontend.md#what-it-costs-while-nobody-looks)).

How it is kept quick is in
[the frontend's page](web/frontend.md#what-is-kept-and-what-is-fetched-ahead).

### Beside a game

`tools/game_bench.py` runs a stand-in for a game on every core, sixty frames a
second, while she says a line of six sentences, and counts the frames that come late.

```bash
uv run python tools/game_bench.py --tts kokoro --game 0.4
```

| the game takes, of every core | | first word | her cpu, a line | late frames |
|---|---|---|---|---|
| 25% | Kokoro | 823 ms | 12.1 s | 0.00% |
| | Supertonic | 211 ms | 2.5 s | 0.00% |
| 40% | Kokoro | 977 ms | 12.9 s | 0.34% |
| | Supertonic | 263 ms | 2.4 s | 0.00% |
| 55% | Kokoro | 1024 ms | 13.9 s | 10.4% |
| | Supertonic | 245 ms | 2.2 s | 0.17% |

Neither leaves a silence inside the line. With every piece of Kokoro on all the cores
the late frames are 1.50% at 40% and 18.5% at 55%. On a machine where the game leaves
little, Supertonic is the voice to choose.

The first piece of a line is waited for, so it takes every core. The next ones have
until the ones before are over, and Kokoro makes them on half the cores as long as
there is time (`src/core/ahead.py`, `_engine_for`). When a piece on half the cores
turns out slow, the next goes back to all of them. The second session costs about
45 MB, and is loaded the first time a line is long enough to want it. On three
cores or fewer half of them could not keep up, and nothing changes. Supertonic and
Piper use two threads at most and need none of this.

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
uv run python tools/call_bench/bench.py --stt real --tts real --llm-first-ms 600 --llm-tps 120 \
    --set stt_provider=parakeet --set tts_provider=supertonic    # everything local but the model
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
the changes below moved any of those from zero. A line she started and dropped
at once because they went on ([giving way](skills/discord.md#thinking-ahead)) is
counted apart, as `gave way`.

Her first sound is the first one anybody can hear: the bench adds the silence her
line opens with, in its own column. Runs from before 2.29 did not, and read about
0.4 s better than they sounded with a local voice.

### Where the time goes

`Darwin arm64`, the `clean` scenario, 16 turns, scripted providers:

| stage | ms | |
|---|---|---|
| heard | 150–300 | how long the bot waits into a silence before sending audio to the transcriber |
| stt | ~1100 | scripted |
| context | ~20 | |
| mind | ~1380 | scripted first token, plus the tokens before her first words |
| tts | ~1050 | scripted |
| floor, transport | ~3 | |

The engine's own work is about 20 ms. The rest is the three providers and the
waiting at the end of a turn.

### Thinking during the silence

Everything above happened in a row: wait for the silence, transcribe, wait to be
sure, think, speak. With Parakeet and Supertonic on the machine, 14 turns of the
`clean` scenario on 4 cores at 2.3 GHz, the model scripted at 600 ms to its first
token and 120 tok/s (the slow end of what `deepseek-v4-flash` measured below),
milliseconds:

| | p50 | p95 | heard | stt | mind | tts | silence in front |
|---|---|---|---|---|---|---|---|
| 2.28 | 1774 | 1912 | 313 | 195 | 705 | 160 | 380 |
| 2.29 | 1098 | 1467 | 70 | 178 | 706 | 154 | 20 |
| 2.29, first token at 475 ms (6 turns) | 1006 | 1161 | 74 | 184 | 580 | 173 | 20 |

The model is what is left. Its share is scripted here, and with a real one the
provider decides it.

- **She thinks on a guess** ([how](skills/discord.md#thinking-ahead)). What
  is left of the hangover after the transcription no longer counts, whatever the
  transcriber. On 32 recordings of real speech, 11 s long on average, a pause
  long enough for a wrong guess came 0.7 times a turn: that is the price in
  model calls thrown away. `skills.discord.think_ahead` turns it off.
- **She gives way.** Answering in a second lands inside a pause of 900 ms. Without
  it, 4 turns in 6 with a pause that long were talked over and answered twice, and
  the answer to the whole came 2.4 to 4 s late. With it, none was, in 1.1 s.
- **The silence in front of her voice** was the largest single stage nobody had
  measured: 360 to 440 ms in front of every line of Supertonic, `tts` not included.
- **After a minute of silence** the next request pays for its connection (110 to
  190 ms) and maybe for a cold prompt cache (490 ms, below). Warming both while
  somebody is still talking is not in the numbers above: the scripted model has
  neither.

**Where a turn is cut.** Pieces cut at every pause were cheap and wrong. Word error
rate of Parakeet on real speech (FLEURS), pieces joined:

| cut at | clips | italian | english |
|---|---|---|---|
| never | 14 | 6.2% | 9.7% |
| every pause of 300 ms | 14 | 6.2% | 9.7% |
| every pause of 150 ms (remote transcribers until 2.28) | 14 | 11.8% | 15.0% |
| every pause of 100 ms | 14 | 29.2% | 36.3% |
| never | 32 | 5.2% | 4.9% |
| pauses of 300 ms, or any after 10 s | 32 | 8.9% | 8.2% |
| the same, and never less than 3 s | 32 | 8.0% | 6.2% |

The last row is what the bot does. The rest of the time a piece goes out again whole,
which costs work and no words: a remote transcriber gets as many requests as before,
each a little longer.

**Several people at once.** A transcriber on this machine reads one piece at a time
and skips the ones already taken back. From the moment somebody stops to their words,
real speech overlapping:

| people talking | 2.28, p50 / worst | 2.29, p50 / worst |
|---|---|---|
| 1 | 694 / 730 | 487 / 513 |
| 2 | 579 / 708 | 416 / 533 |
| 4 | 618 / 733 | 452 / 614 |
| 6 | 683 / 1011 | 518 / 1025 |

It takes more processor: 1.8 cores against 0.6 with four people talking without a
break. Turning `early_stt_ms` up to 300 gives most of that back.

**TinyASR reads them side by side** (2.32.5), up to one turn a core; the others
still queue. Turns of 4 s that all end at once, four threads, 4 cores, milliseconds
to their words:

| people | queued, p50 / worst | side by side, p50 / worst |
|---|---|---|
| 1 | 153 / 153 | 148 / 148 |
| 2 | 168 / 223 | 158 / 163 |
| 4 | 312 / 504 | 260 / 274 |
| 6 | 416 / 708 | 308 / 458 |

That is the best case. In a simulated call, people starting at their own times and
half the turns sending a piece that is then taken back, the gain is in the slowest
pieces only. Milliseconds from a piece to its words, p50 / p95:

| people | TinyASR queued | side by side | Parakeet queued | side by side | SenseVoice queued | side by side |
|---|---|---|---|---|---|---|
| 1 | 128 / 147 | 136 / 155 | 354 / 462 | 400 / 480 | 251 / 285 | 239 / 290 |
| 2 | 128 / 174 | 127 / 155 | 411 / 604 | 395 / 594 | 237 / 347 | 260 / 336 |
| 4 | 131 / 220 | 131 / 189 | 430 / 742 | 459 / 704 | 261 / 544 | 315 / 459 |
| 6 | 136 / 254 | 127 / 174 | 582 / 1072 | 567 / 890 | 311 / 649 | 358 / 594 |

Parakeet and SenseVoice keep the queue. All at once they would gain as much
(6 people, worst: 2220 to 1189 ms and 1281 to 752), but in a call the median is no
better and at times 50 ms worse: a piece taken back is skipped in a queue and read
side by side without one. Local Whisper (`small`, CPU) with four workers takes 4
turns that end together from 6.3 to 3.8 s, for about 130 MB more, and there a
piece read for nothing costs 2 s.

### The settings that move it

**No quiet gap for the call** (`consciousness.call_window`, default 0). The call
already says when somebody is still talking (`hearing`), and a batch is held
while they are, so a blind wait adds nothing. The other live senses wait 0.3 s.
Setting it to 0.3 on a call costs about 300 ms per turn.

**Early transcription, in pieces** (`skills.discord.early_stt_ms`, default -1).
The hangover, 500 ms of silence, is the only way to tell a breath from the end
of a turn. The transcriber does not wait for it: a moment into every silence,
what was said since the last one goes out as a piece, and the bot says once the
hangover has decided whether more follows
([how](skills/discord.md#early-transcription-in-pieces)). `heard` is then the
early delay rather than the hangover. First sound, milliseconds:

| `early_stt_ms` | one at a time: p50 / p95 / worst | side by side: p50 / p95 / worst |
|---|---|---|
| 0 (off) | 3999 / 4078 / 4095 | 4002 / 4074 / 4099 |
| 150 | 3710 / 4242 / 4536 | 3664 / 3720 / 3733 |
| 250 | 3793 / 4013 / 4302 | |
| 300 | 3816 / 3894 / 3932 | |

One at a time, a piece sent at a short pause can still be transcribing when the
turn ends, and the last piece waits behind it, so 150 ms makes the slowest turns
slower than 300 ms does. `-1` picks 300 for local whisper, 150 for anything remote,
and 60 for TinyASR, Parakeet and SenseVoice, which read a turn in less than the hangover. At
40 ms they were no quicker than at 60 and read a third more pieces.

With the real transcriber (`--stt real`, local whisper `small`, 14 turns):

| `early_stt_ms` | p50 | p95 | worst | heard | stt |
|---|---|---|---|---|---|
| 0 | 3897 | 4377 | 7851 | 501 | 958 |
| -1 (300 here) | 3643 | 3882 | 7690 | 306 | 923 |

The worst turn in both runs is an english sentence with a second-long pause,
transcribed pinned to italian: whisper falls back through its temperatures for
four seconds and the first half waits out `max_window` (8 s) for the second.

**OpenRouter's host** (`models.openrouter_sort`, default `latency`). One model id
on OpenRouter is several hosts, picked per request by price unless told
otherwise. `tools/llm_ttft.py`, the mind's request against
`deepseek/deepseek-v4-flash`, 25 rounds each, first token of the tool call:

| `openrouter_sort` | p50 | p90 |
|---|---|---|
| `price` | 1121 | 2966 |
| `latency` | 1086 | 1484 |
| `throughput` | 1247 | 1704 |

The median barely moves; the slowest tenth halves.

**Whisper's precision** (`faster_whisper_compute_type`, default `auto`). On an
M5 (`tools/stt_bench.py --computes`, `small`, italian pinned) full precision
transcribes faster than int8 at the same error rate:

| compute type | clean p50 | fan p50 | far p50 | cer | model memory |
|---|---|---|---|---|---|
| `int8` | 1365 | 1124 | 1575 | 0.01–0.02 | +796 MB |
| `float32` | 893 | 1016 | 949 | 0.01–0.06 | +1300 MB |
| `int8_float32` | 1095 | 1100 | 1124 | 0.01–0.02 | |

`auto` is float16 on CUDA, float32 on an Apple Silicon CPU and int8 on every
other CPU. `int8` saves memory for whoever needs it.

**Edge's connection is opened ahead.** DNS, TCP and TLS to Edge's host take only
40–60 ms, but the websocket upgrade behind them takes much longer: opening the
socket costs 784 ms p50 and synthesising on an open one 202 ms.
`tools/tts_latency.py`, a socket warmed 700 ms before the line, against none:

| Edge | first audio p50 | p90 |
|---|---|---|
| connection opened by the request | 889 | 1167 |
| connection opened ahead | 192 | 264 |

The wrapper keeps one spare and hands it to `edge-tts` without touching its
protocol ([how](modules/tts.md#edgetts-edge_tts_wrapperpy)). The service drops
an idle socket after 30–45 s whatever is sent on it, so a spare lives 20 s.

**Models read off the disk.** onnxruntime rewrites a model while loading it and
packs its weights for the processor, in memory, next to the original.
`src/utils/ready_model.py` saves the result once, in `data/models/.ready`, and later
loads map that file: its pages are disk cache, which the system takes back when a
game needs it. Private memory of one process that loads the model and uses it, and
the time to its first answer, on 4 cores at 2.3 GHz:

| | before | after | first answer |
|---|---|---|---|
| Parakeet | 1272 MB | 135 MB | 2.9 s → 1.2 s |
| SenseVoice | 458 MB | 83 MB | 2.3 s → 0.7 s |
| Kokoro | 468 MB | 198 MB | 3.0 s → 2.3 s |
| memory embeddings | 616 MB | 337 MB | same |
| Piper | 330 MB | 164 MB | 1.1 s → 0.5 s |
| **the whole app** (Kokoro, Parakeet, SenseVoice as backup, memory) | **3.0 GB** | **0.7 GB** | |

What they compute is the same: identical vectors, audio and transcripts, and no
measurable change in the time of a sentence.

The price is disk, about twice each model (2.3 GB for the row in bold). No
copy is made for a model that would leave less than 5 GB free. A copy belongs to one
model file, one onnxruntime and one processor, and is made again when any changes;
the folder can be deleted at any time. `BEA_PERF=off` reads the originals.

**Models rewritten on the way.** Two voices are saved with some of their operations
replaced by equal ones the runtime is quick at (`src/utils/onnx_graph.py`). The files
that were downloaded are not touched. Short, medium and long sentence, 4 cores:

| | as published | as she runs it |
|---|---|---|
| Supertonic, ms | 396 / 825 / 1690 | 151 / 331 / 730 |
| Supertonic, cpu ms | 607 / 1444 / 3105 | 238 / 570 / 1300 |
| Supertonic, memory of its own | 294 MB | 93 MB |
| Kokoro, ms (short, medium) | 795 / 1477 | 735 / 1367 |

Supertonic's 1x1 convolutions on whole numbers become the matrix products they are,
which processors have instructions for. The products are rounded in another place, so
the audio is not bit for bit the same: over 64 lines in five languages, whisper's
error rate on it is 4.6% against 4.9%, and its DNSMOS 3.373 against 3.392 (difference
-0.019 ± 0.009, on a scale of 5). The rewritten copy takes 207 MB of disk.
In Kokoro the short Fourier transform of 20 samples becomes a convolution, 98 ms a
line down to 0.4: DNSMOS differs by -0.001 ± 0.014.

**Whisper without the empty half minute.** Whisper reads a window of 30 seconds
whatever it is given. On the processor the window ends 10 seconds of silence after the
last word. `small`, a short, medium and long line:

| | whole window | shortened |
|---|---|---|
| ms | 1257 / 1800 / 3025 | 634 / 1277 / 2587 |
| cpu ms | 3550 / 4615 / 7060 | 1450 / 2860 / 5700 |

Over 160 recordings of real speech (Italian and English, whole and cut mid-sentence)
the word error rate is the same: 20.7% against 21.5%, 9.6% against 9.3%, 8.2% against
8.9%, 4.9% against 4.9%. Less silence than that is not enough: with 0.5 to 6 seconds
whisper starts inventing sentences. Working out which language a line is in does need
the whole window (31 of 40 two-second clips right against 29), so that is what a line
gets until the language is known or pinned. The GPU always reads the whole window.

**The dashboard rests when nobody looks.** Behind another window, or untouched for 30
seconds, its animations stop
([how](web/frontend.md#what-it-costs-while-nobody-looks)). Chromium drawing it without
a GPU goes from 972 ms of cpu a second to about 30.

**Whisper on the GPU of a Mac.** faster-whisper has no Metal backend; MLX runs
the same weights on the GPU ([numbers](modules/stt.md#local-whisper-faster_whisper_sttpy)).
`small` takes 213 ms p50 on MLX against 1147 ms on the CPU, but MLX has no beam
search and `small` there mishears, so `auto` keeps `small` on the CPU.
`large-v3-turbo`, with no character wrong across 38 clips, takes 577 ms on the
GPU, and `auto` runs it there. `uv sync` installs `mlx-whisper` on Apple Silicon
only.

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

A request with a cold prompt cache pays about 490 ms more (1195 against 708
p50); the prompt is laid out stable part first so the cache can hit.

**End to end.** `tools/call_bench/bench.py --stt real --llm real --tts real`,
the `clean` scenario, OpenRouter `deepseek-v4-flash`, Edge, italian pinned;
p50 of each stage, milliseconds:

| whisper | first sound | heard | stt | mind | tts |
|---|---|---|---|---|---|
| `small` on the GPU | 2018 | 310 | 116 | 965 | 424 |
| `large-v3-turbo` on the GPU | 2558 | 308 | 403 | 1448 | 390 |
| `small` on the CPU | 3224 | 313 | 1050 | 1518 | 412 |

The mind is the same model and request in every row, and its p50 ranges from
965 to 1518 ms: that is the provider. The hearing is what the machine decides.

**Where it shows.** The home screen's *Call speed* tile reads the same stopwatch
from the last 20 call turns: her first sound p50, each stage, and any stage past
its limit with what to change. The limits are hearing 700 ms, thinking 1000 ms
and voice 500 ms (`SLOW_MS` in `src/core/skills/voice/speed.py`).

### Rejected, with numbers

**A transcriber that writes as they talk.** Nemotron 3.5 streaming, the best open one
for italian and english, on 4 cores: 7.9% of italian words wrong at 560 ms of delay
and 11.1% at 320, against 5 to 6% for Parakeet on the same clips, for about six times
the work (0.44 s of one core per second of speech). At 160 ms it did not keep up.
Parakeet has the whole turn written 180 ms after it was sent.

**TinyASR's live session.** Its library also writes while somebody is still
talking. On 30 recordings of italian (FLEURS, 16 s on average) fed as they would
arrive, closed 60 ms into the silence, where the bot sends a piece: 279 ms p50 against
341 ms for reading them in one go, and 8.5% of words wrong against 8.7%. It costs
0.2 to 0.3 of a core for each person talking the whole time they talk, against about
0.02. A turn of 16 s is read in 243 ms (four threads, 4 cores) while the bot is still
waiting out the hangover, so the words would be there no sooner. It is quicker only
once it has heard 500 ms of silence (89 against 230), and by then the piece was read
long ago.

**TinyASR's end-of-turn head, to shorten the hangover.** On 40 of the same
recordings it found 32 of the real ends, 260 ms into the silence, and also called 62
of 131 pauses in the middle of a sentence an end, at its own threshold of 0.5.

**A model that says whether a sentence is over.** Smart Turn v3.2, 36 ms on a core:
it knew 29 real ends out of 32, and called 24 pauses out of 39 an end as well. Giving
way covers the same mistake without asking.

**The words before a cut, given again as context.** Two or three seconds of it bring
the error back to that of the whole turn, and cost 150 ms or more at every turn that
was cut; one second made english worse (12.1%).

**Workers kept awake through a run.** About 20 ms less for Parakeet and 13 for
Supertonic, for a tenth to a fifth more processor beside a game.

**No silence in front of what Parakeet reads.** 15 ms, and the same words.

**Pinning OpenRouter hosts.** Naming the three quickest hosts of
`deepseek-v4-flash` by their last-30-minute latency (708 ms p50) did not beat
`sort=latency` (676 ms), and a named host that slows down is not left.

**Kokoro v0.19 in place of Edge.** Through sherpa-onnx, int8, its first audio
was 641 ms at a real-time factor of 0.86, slower than Edge with its socket
ready. Measured before v1.0, which is faster and speaks five languages: see
[its table](modules/tts.md#kokoro-onnx-kokoro_tts_wrapperpy).

**Retracting an early turn.** Sending the turn so far, taking it back when the
person goes on and transcribing the whole of it again at the end makes the
slowest turns far worse than not starting early, one transcription at a time:
p50 3937, p95 5122, worst 5973 against 3999 / 4078 / 4095. 31 of 52
transcriptions are thrown away, and each one queues in front of the one that
matters. That was whisper at 1.1 s a piece. A piece is taken back now as well, for the
words it saves, but one still queueing is skipped, and whisper is only asked after
300 ms: over 7 turns with pauses it is as quick as before (3821 ms p50, 3878 worst,
against 3817 / 3874).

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

### Other ways of running the local models

| Tried | Result |
|---|---|
| Kokoro's operators side by side (`ORT_PARALLEL`) | 40% slower, 65% more cpu |
| Kokoro's sine as a polynomial | more cpu than the runtime's own, which is already vectorised |
| Kokoro on fewer cores for every piece | the same cpu, a later first word |
| Threads that spin between operators | cpu burned, no time gained |
| 1D convolutions as 2D ones, to have them blocked | twice as quick on the depthwise ones, slower on the rest |
| Supertonic's vocoder on whole numbers | no gain, and further from the original (correlation 0.97) |
| Lower priority for the voice beside a game | fewer late frames (85% to 43% under a heavy one), and the first word twice as late, with seconds of silence inside a line |

Kokoro's convolutions run at about 290 billion operations a second here, close to what
the processor can do: what is left in it is arithmetic.

### Dropping the `commit()` on read paths

`Database.query` does not commit after a `SELECT`. That is about correctness of
intent, not speed: a commit there is worth 0.2 µs per read (1.3 µs against
1.1 µs).

---

## Per-OS

| Platform | What is different |
|---|---|
| Linux / Windows + NVIDIA | whisper runs on CUDA in `float16` |
| Apple Silicon | whisper runs in `float32` on the CPU, and on the GPU through MLX for the large models |
| Windows | `mmap_size` is lower (128 MB against 256 MB) |

The device is resolved at runtime inside the process. `install.sh` and
`install.ps1` contain no hardware detection, so the decision lives in one place.

### Turning it all off

`BEA_PERF=off` disables every optimisation introduced for performance — the
vector path, thread tuning, device selection, and the debounced history writer —
and the engine runs the way it did before any of it. It exists so that a
regression can be bisected in one step, and CI runs the suite with it set.
