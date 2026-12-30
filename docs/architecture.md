# Architecture

How ProjectBEA is actually put together. Every claim here is anchored to a file
so it can be checked against the code rather than trusted.

---

## The shape of it

```
main.py → src/cli.py:run()           # the terminal UI, or plain log lines
  └─ main(args)
      ├─ BrainConfig()               # config.json + env + CLI flags
      ├─ STT / TTS / OBS             # interchangeable modules
      ├─ ModelRegistry(config)       # one model pool per role (mind / background)
      └─ AIVtuberBrain(config, registry, tts, stt, obs)
           ├─ __init__               # stage channel, avatar and caption ports,
           │                         # the output sink, memory
           ├─ initialize()           # soul + manual, OBS, the day she is in, the skills and the mind
           ├─ start_skills()         # the mind (which starts every enabled skill),
           │                         # warmup, the initiative clock
           └─ run_loop() or run_server(brain, host, port)
```

`AIVtuberBrain` (`src/core/brain.py`) is **not an orchestrator**: it is a
composition root plus a handful of HTTP and CLI entrypoints. There is no separate
reactive chat path: the consciousness is the only mind.

| Component | File | Role |
|---|---|---|
| `PerceptionBus` | `src/core/perception/bus.py` | the one sensory channel: a queue that closes a batch on a quiet gap |
| `SkillRegistry` | `src/core/skills/base.py` | the catalog of capabilities |
| `Consciousness` | `src/core/consciousness.py` | the mind: one context, one loop |
| `SingleContext` | `src/core/mind/single_context.py` | the one sliding window: a token-budgeted log |
| `TokenBudget` | `src/core/mind/token_budget.py` | ceiling, trigger, hot/cold split (pure) |
| `HandoffWorker` | `src/core/mind/handoff.py` | background handoff: cold past to prose, hot present verbatim |
| `Attention` | `src/core/attention/` | the gate: how hard each perception pulls |
| `AffectState` | `src/core/affect/` | how she feels, and who put her there |
| `Expression` | `src/core/expression/voice.py` | the **only** voice and visual output sink |
| `LocalPlayer` · `BrowserVoice` | `src/core/expression/player.py` · `browser.py` | where a local line is heard: the sound card, or a dashboard page that claimed her voice |
| `TextHumanizer` | `src/core/expression/humanizer.py` | written output: one line = one message, with typing |
| `StageChannel` | `src/core/stage.py` | fan-out to the OBS browser source |
| `RhythmTick` | `src/core/social/rhythm.py` | the slow clock: intentions that came due, conversations gone quiet |
| `ModelRegistry` | `src/core/agent/registry.py` | one client or pool per model role |
| `MemoryStore` | `src/core/memory/` | everything she remembers, in one SQLite file |
| `EventManager` | `src/core/events.py` | 200-event ring buffer for the dashboard |
| `HistoryManager` | `src/utils/history_manager.py` | one day = one JSON in `data/conversations/` |
| `language` | `src/core/language.py` | what a language code means, for the prompt, the transcriber and the voices |

The skills the brain wires up are listed in `SKILL_CLASSES` (`brain.py`), in
registration order: `SpeakSkill`, `ChatSurface`, `VoiceSurface`, `TelegramSkill`,
`TwitchSkill`, `YouTubeSkill`, `DonationSkill`, `IdleSurface`,
`MinecraftSurface`, `MemorySkill`, `SocialMemory`, `DreamSkill`, `StreamPlanSkill`, `PresenceSkill`,
`ClockSkill`, `WebSkill`, `ScreenSkill`,
`DirectorSkill`.

---

## Repository layout

```
ProjectBEA/
├── main.py                 # thin wrapper; the entrypoint is src/cli.py
├── config.example.json     # copy to config.json and edit
├── install.sh / .ps1       # one-command bootstrap for a fresh machine
├── Dockerfile              # engine + dashboard + discord bot in one image
├── docker-compose.yml      # `setup` runs the wizard, `bea` runs the engine
├── Makefile                # setup · docker · docker-update · run · web · test · lint · migrate
├── assets/                 # the images the README renders
├── data/                   # everything local; only prompts/ is shipped
│   ├── bea.db              # everything she remembers
│   ├── conversations/      # transcripts, one JSON per day
│   ├── models/             # .vrm models
│   ├── clips/              # .vrma and Mixamo .fbx clips
│   ├── pngs/               # avatar pictures per mood
│   └── prompts/            # soul · operating · speak · chat · monologue · minecraft · diary · dreamer · matters
├── docs/                   # this documentation, rendered by the docs site
├── tests/                  # the pytest suite, no network
├── tools/                  # benchmarks, migration, model download, release checks, the docker updater's launcher
└── src/
    ├── cli.py              # argument parsing and composition
    ├── commands/           # the `bea` subcommands
    ├── tui/                # the terminal screen
    ├── core/
    │   ├── brain.py        # composition root
    │   ├── consciousness.py  # the one always-on loop
    │   ├── config.py       # plus config_policy.py and config_write.py: what may be saved
    │   ├── settings_schema.py  # every setting the dashboard renders
    │   ├── events.py       # the event ring and its fan-out
    │   ├── perception/     # bus, Perception, Author
    │   ├── attention/      # the gate: rules (pure) + state
    │   ├── affect/         # how she feels, and who put her there
    │   ├── floor/          # who holds the floor, and when she yields it
    │   ├── mind/           # routing, handoff, window, token budget, tools
    │   ├── memory/         # sqlite, recall, embedder, profiler, plan, dreams, usage
    │   ├── social/         # reach, agenda, open matters, the initiative clock
    │   ├── expression/     # the output sink, players, humanizer, the face
    │   ├── agent/          # LLMClient, role pools, tools
    │   ├── update/         # the updater: git or a library in its place, three-way merge, backups, docker
    │   └── skills/         # one module or package per capability
    ├── interfaces/         # the TTS · STT · OBS · avatar · caption contracts
    ├── modules/            # llm · tts · stt · obs · avatar · caption implementations
    ├── setup/              # the end of the installer, her icon, node and the built
    │                       # dashboard, the wizard behind `bea --setup`, the doctor
    ├── utils/
    └── web/
        ├── app.py          # the FastAPI app: security layers, routers, static files
        ├── server.py       # serving it, and shutting down
        ├── security/       # who may call what, sessions, limits, headers
        ├── routers/        # one module per thing the api is about
        └── frontend/       # React + Vite + Tailwind
            ├── index.html  # the dashboard
            ├── stage.html  # the OBS browser source (separate bundle)
            └── src/stage/  # caption + the VRM and PNG renderers
```

---

## Where she is heard

`Expression` picks one output per line, at the moment the line starts, and the
line stays there:

1. a live call, if there is one;
2. else a dashboard page that holds her voice (`WS /companion/voice`);
3. else the sound card of the machine the engine runs on.

`BrowserVoice` answers to the same calls as `LocalPlayer`, so line order, the
mouth, captions and direction inside a line behave the same on both. What differs
is the clock: the page reports how many milliseconds it has played, and an
interruption uses that figure to tell the mind how far she got. While a page
holds her voice the sound card stays closed. A page that stops reporting for two
seconds loses it, and the rest of that line passes silently rather than moving to
the speakers.

The companion screen is not a second mind. What is typed or recorded there arrives
on the `chat:ui` surface like any other perception, in a conversation of its own
([the owner's chat](#the-owners-chat)), and an answer that is read out loud goes
through `Expression` like every other line. The only addition is a set of live `talk`
messages on the event stream (`src/core/talk.py`) so the page can show a line while it is
being written and say what became of it.

---

## One mind, one loop

"One mind" is a constraint on *identity* — one soul, one self-lore, one set of
people, one memory — and on *concurrency*: one loop, one frame, one window.
A telegram DM and a voice call land in the same batch, are read together, and
answered from the same context.

```
                          ┌────────────────────────────────────────┐
   senses  ──────────────▶│           PerceptionBus                │
                          └──────────────────┬─────────────────────┘
                                             ▼
                          ┌────────────────────────────────────────┐
                          │            Attention                   │
                          │  annotate: every perception gets a     │
                          │  priority (addressed/follow-up = 1.0,  │
                          │  else a clamped score). Nothing is     │
                          │  ever dropped here.                    │
                          └──────────────────┬─────────────────────┘
                                             ▼
                          ┌────────────────────────────────────────┐
                          │  Mind — the one loop                   │
                          │  one frame per batch, ordered by       │
                          │  priority; one sliding window for      │
                          │  context; speak or send_message        │
                          └───────┬────────────────────┬───────────┘
                                  ▼                    ▼
                       ┌──────────────────┐  ┌────────────────────────┐
                       │  Expression      │  │  platform skills       │
                       │  voice + OBS     │  │  send_message / react  │
                       └──────────────────┘  └────────────────────────┘
```

**The rule that must never break:** one batch, one frame, one turn. The
conversation key (`src/core/mind/routing.py`) only tags *where a perception
came from* — answering the same message twice, from two contexts that know
nothing about each other, is the worst failure mode here.

Two things hold that rule up, and both live outside the model. The **batch
boundary** is a quiet gap rather than a stopwatch: the bus keeps taking until
nothing new has arrived for `text_window` (1.2s for typed text) or `window`
(0.3s for a live sense), so three lines typed in a row are one batch. The gap
is counted from the last arrival, not from when the loop gets to it: what
queued up while she was answering has already been quiet all along. And a
perception that lands *during* a turn is added to that same turn's context at
her next step, never to a second context beside it: she reads it knowing what
she has already said, marked as having come in after her reply, and answers it
once or lets it pass.

What is the **stage**: her voice, a Discord call, the game, the console, the
Twitch and YouTube chats. She is present, live, and answers out loud. What is a **written
conversation**: asynchronous text — a Discord channel, a Telegram group, the owner's
chat on the dashboard. It is read in the same frame and answered with
`send_message(platform, channel, text)`, because the destination rides in the tool
arguments, not in a rule a model can ignore. None of it is said out loud, except that
what she writes in the owner's chat can also be read aloud.

Cross-awareness is **deterministic grounding**: a `[WHERE YOU ARE]` block
(platform, conversation, who — injected from code) plus a per-line `[via …]`
provenance tag. That is how she never concludes she has no telegram while
answering on it.

### The owner's chat

What is typed or said to her from the dashboard comes in as `dashboard:owner`, with the
name set for the owner, and is one conversation among the others. She answers it with
`send_message(platform="dashboard", channel="owner", …)`, and only that puts a line on
the page. Her monologue, what she says to a call and what the game did are not written
there, live or after a reload.

`skills.speak.dashboard` decides whether what she writes there is also read out loud.
With her voice off, or while she is in a call, it is only written. While it is read out
loud, a plain `speak` in a turn that is about the owner's chat and nobody else counts as
the answer there, and is put on the page too.

### Her days

A day is what happened from one dream to the next, in every conversation, and is what
the sidebar lists. It is a row of `sessions`, and its id is on each line of `messages`.
Starting her again goes on with the day she was in (`src/core/days.py`); a finished
dream closes it. With the dream skill off nothing would, so the first quiet moment
after midnight does it instead, once something was said.

---

## The consciousness loop

`Consciousness.run()` is the heart. Per iteration:

1. **Drain the bus.** With the `idle` skill active, `bus.wait_or_idle(idle_after)`
   synthesises an `IDLE` perception after the timeout; otherwise `bus.drain()`
   blocks until something real happens. Both then **settle** the batch the same
   way: every arrival pushes the deadline out, and the batch closes when the
   senses have been quiet for the gap that the most impatient thing in it
   wants — `text_window` for a typed message, `window` for a voice line or a
   game event — or at `max_window` however busy it stays. A batch of pure
   texture — everything in it marked `noise`, like the game body's heartbeat —
   does not count as something happening: it is swallowed and the timer keeps
   running, or a surface that ticks faster than `idle_after` would hold the
   silence off forever and she would never notice it.
2. **Correlations, stream, gates.** The `correlation_id`s in the batch are
   collected (HTTP callers waiting on a reply) and every memorable perception is
   written to the `messages` log. While she sleeps the loop stops here. A batch
   that is only noise does not wake the model, and neither does an idle tick
   when she has [no voice](skills/speak.md).
3. **Barge-in.** If she is speaking and the batch holds a `VOICE` perception, her
   voice is interrupted, while the context is being built. Written text waits.
3b. **Attention.** `Attention.annotate(batch)` assigns every perception a
    priority, highest first: addressed and follow-up always 1.0, everything
    else a clamped score. Nothing is dropped, nothing costs a model call —
    the model itself decides what deserves an answer.
4. **Build the context.** The static system message (soul, what she is for, the
    language directive, operating manual, the active skills' sections, and a note
    on where she can be heard) is deliberately split from the briefing
    (`_briefing`: live states such as the clock and the game, how she feels, the
    retrieved context, and the [notes that close it](#the-sliding-window)), which travels as its own system message *below* the
    sliding window, so a provider caches the static prompt **and the window
    behind it**. Every transport preserves that order:
    `_to_items` and `_to_messages` hoist only the *leading* system messages
    into `instructions` / `system`. Retrieval runs in `asyncio.to_thread`, and
    after `dynamic_context_timeout` seconds the turn goes on without it.
5. **Append the perception frame** as a `user` message. Pictures (something sent
    to her, or what she sees in the game) go with this request only and never
    enter the window. A model that refuses images has them removed, the request
    is repeated and vision is switched off.
6. **The turn is a loop**, up to `burst_steps` (12) steps. It works the way
   an agent does: she keeps going — talks, acts, talks again — until she takes
   a step in which she calls nothing.
   - `_steering()` takes whatever arrived since the last step, **without
     waiting**, and adds it as a **steering** frame with an explicit header.
     Messages are added to her context; they never interrupt her and never
     hold a step. Everything goes in — voice or text, from any conversation,
     answered this turn or not. A line from a conversation she has already
     answered gets its own header (the next thing they said). She decides
     what to do with each: answer it, fold it in, or let it pass. Only an
     answer written as plain text earns the rescue; ending the turn without a
     word for a line is her choice. A step does not wait for
     whoever is still typing.
   - `llm.complete(context, tools=…)`; the LLM **streams** its response back;
   - free assistant text is **inner monologue** (published as
     `EventCategory.THOUGHT`, kept in the Turn Log) and is never spoken;
    - tools run, and each one publishes its own outcome — `EventCategory.TOOL`
      when it worked, `EventCategory.ERROR` when it did not;
    - talking does **not** end the turn: after `speak` or `send_message` she
      gets another step (the same goes for `mc_chat`), so "ok, I'll do it" is followed by the call that does
      it. The turn ends on a step with no tool call; on a step that only
      chose silence (`stay_silent`, `say_nothing`); or on a step that only
      answered and set things going in the background once she has already
      reached someone — another step could learn nothing until those report
      back, and they come back as a perception. Before it ends, anything that
      arrived while she was deciding to stop (`bus.has_waiting()`) is read in
      the same turn instead of becoming a turn of its own.
    - **nobody talking to her is left hanging.** Everyone who addressed her
      (attention priority 1.0: a mention, a DM, a follow-up) is tracked by
      conversation until she answers there, reacts, or chooses silence. If
      she stays busy for `_WAITING_STEPS` (2) steps without answering them,
      a `[STILL WAITING ON YOU]` note names them once; a turn that would end
      over them gets the one rescue step. Lines nobody addressed to her she
      may let pass silently. The loop is also bounded: `burst_steps` per turn.
    - **in a call, a closing step never holds an answer.** Once she has said
      or done something this turn, a step that is still only thinking is
      dropped the moment somebody in the call speaks (`bus.arrival`), and the
      next step starts with their words in it. A step whose line has already
      started streaming is never cut.
    - **a crowd is not one person.** From three people in a call the rules above
      loosen: her turn starts over once at most, she takes a short gap instead
      of waiting for silence, and she may cut into a long speech
      ([in a crowd](skills/discord.md#in-a-crowd)).
   - if nothing she did reached anybody — a final answer written as plain
     text, or every audience-reaching tool failed — she is told so once and
     given one more step (`_no_tool_nudge`). Only tools that declare
     `reaches=True` (audience: `speak`, chat sends, reacts, DMs, explicit
     silence) count as reaching someone; side effects (`objective_*`,
     game actions, recall) never stand in for the answer.
     An audience success suppresses the rescue even if plain text follows it —
     no double answer, the extra words stay in `thought`.
    - **a skill can ask for one more step.** When a turn is about to end with its
      world left waiting (`Skill.left_undone`, used by the game), she gets one
      line about it and one more step. A skill can also hold tools back for the
      first step (`held_back`), so that she acts before she talks.
    - **a reply aimed at the wrong room is held once.** A call that writes in the
      game or on the dashboard, when nothing in the turn came from there, fails
      with where the turn did come from; calling it again sends it.
    - **a third message to somebody who has not answered is held once.** She may
      send two in a row (`IN_A_ROW`). At the third, when nobody in that chat
      wrote meanwhile, `send_message` is sent back (`_said_enough`); calling it
      again sends it. The first two went out.
      Calls held on purpose are logged as `tool` with `held` in the metadata,
      not as errors.
7. **Resolve** any dangling correlations, **write** the full context and decision to the Turn Log, and **mirror** the turn into the sliding
    window (`_record_window`) — retention is token-budgeted (ceiling 150k by
    default, up to 500k),
    never message-count-trimmed. The turn only marks the window dirty; a flush
    behind it writes it in one transaction, and stopping the mind flushes it
    synchronously. A handoff is **scheduled** when the budget
    hits the trigger (`_schedule_handoff`) — see below.

**Somebody in a call goes on talking.** When more of a speaker's sentence is on
its way to the transcriber and she has not yet said, sent or run anything, the
turn is cancelled, its perceptions go back on the bus, and it starts again with
the whole sentence.

Details that matter:

- **`speak` is streamed:** the model streams the `message` argument out of a
  JSON string that has not closed yet, so voice synthesis and chunking start
  while she is still writing the line.
- **`send_message` is handed over, not waited on:** every written line goes out
  with a typing pause in front of it, and the mind does not hold still for it.
  A message that never lands, or lands only in part, is published as an error
  and comes back to her as an `ACTION` perception naming the lines nobody read.
  A destination that cannot exist (`PlatformSkill.not_a_channel`) is refused in
  the call itself, and after two losses in a row a chat is refused for a minute,
  so a platform that is down does not have her retrying forever. Stopping the mind waits (up to ten seconds) for the lines still going out.
  Each channel has its own queue (`PlatformSkill.deliver`): a second answer for
  a channel starts typing when the first has finished.
- **`speak` is not waited on either:** when a line ends without a sound (a voice
  engine that failed), she is told once, and `speak` answers that her voice is
  not working until a line is heard again.
- **A reply says whom it is for:** every written line carries its message id in
  the `[via …]` tag, and `send_message(reply_to=…)` quotes it. When she leaves
  it out and exactly one person is waiting in a channel where several have been
  talking, `_quoted_for` quotes that person's last message. With several waiting
  it never guesses, and a private chat is never quoted.
- **Body actions** (`long_running=True`) run in a single background task. Actions
  asked for in one turn queue in order; a later plan replaces what is still
  going. Each result comes back as a perception.
- **The Turn Log:** with `consciousness.turn_log` on (the default), every turn
  that is not an idle tick is written to `data/turns/`: the context, the
  perceptions, what she thought in plain text, the tool calls with their
  outcomes, and what it cost, reasoning tokens included.
- **Every call to a model is counted:** the LLM transport reports each answer's
  tokens to `src/core/usage.py`, under whatever the caller named with
  `spending_on("…")`. They add up by hour, purpose and model in `token_usage`,
  which the Usage page reads. `token_jobs` holds the same tokens one turn or
  errand at a time, with what set it off and the tools it used, for 32 days.
  OpenRouter says what each call cost, and that is kept next to its tokens.

---

## The sliding window

One mind, one log. Every live turn lands in `SingleContext`
(`src/core/mind/single_context.py`), a token-budgeted append-only log that
replaces message-count trimming with a real ceiling. The ceiling is the one
number the owner sets — **150k by default, adjustable from 150k to 500k** —
and the rest of the shape follows it: handoff trigger at four fifths, hot
present at a fifth (the default is **150k max, trigger at 120k, 30k hot**).
The fifth between trigger and ceiling is the room she keeps talking in while
a handoff is being written. Trigger and hot can still be pinned individually
(`0` means "follow the ceiling"); the trigger is clamped so it never passes
the ceiling, and a save that would put it at or below the hot present is
refused, since every new window would then open already due for a recap. The window lives in RAM
while she talks —
appends never touch the disk — and a flush after each turn, plus a synchronous
one at shutdown, carries it over in a single transaction.

The window is written down as plain entries (who, where, what) and read back
by the model through `replay()`, which hands her own lines back as the calls
they were: a spoken line becomes a `speak` call with the mood it was said
with, a written one a `send_message` to the conversation it went to and the
message it quoted, each followed by the tool's answer. Every other tool she used
is an `action` entry — the call and its result in one, so a trim can never keep
half of the pair — replayed the same way, in the order the turn went. A result
is kept up to 1200 characters; a tool whose answer is written by strangers, like
a web page, sets `keep_as` and leaves a fixed note instead; and a tool she no
longer has is replayed as words. That is the one protocol the manual gives her —
plain text is thinking nobody hears — and a history of bare assistant text
would teach her the opposite with every line. Call ids come from the entry's
`seq`, so the same window always replays identically and the provider's
prefix cache holds. The budget counts what a replayed call costs on the wire,
not just its words. `messages()` stays the log as written, for everything that
reads the window rather than answers from it.

The window also carries **time**. When 20 minutes or more pass between two
entries, `replay()` puts a line like `[9 hours go by]` between them. It is worked
out from the entries, so it never changes and the prefix cache holds.

Three notes close the briefing, because what is near the answer weighs most:

- `[YOU ARE REPEATING YOURSELF]` names the openings and phrases she keeps using
  (`mind/habits.py`), only when there are some.
- `[STILL YOU …]` is a few lines of who she is (`persona.anchor`): the section
  of the soul called `Always`, or its first lines.
- `[THE PACE HERE]` says how many words their last messages have and how many hers
  do (`mind/pace.py`), and is the very last thing above the messages.

The pace is counted in **one conversation**, the one she is about to answer: the
median of the last 6 messages on each side, where one line is one message and
only what somebody typed counts, not the names and ids around it. The note
appears when hers is more than 1.6 times theirs. It stays out:

- with fewer than 4 messages on either side;
- when nobody wrote to her in that turn;
- when they ask for a story or an explanation, where a long answer is right. That is
  a list of common ways of asking, widest in Italian and English;
- in calls and in Minecraft, which share the one `stage` key: a median over a
  transcript and a game chat is the pace of neither;
- in the chat of a stream, which many strangers write and she mostly answers out loud.

When one turn answers more than one conversation, each note names its own.

`tools/pace_replay.py` replays a file of conversations against a real model, with the
note and without it, and prints words and messages per answer, how many messages have three
words or less, and how many answers reuse the other person's words. `--dry-run`
needs no API key and shows where the note appears:

```bash
uv run python tools/pace_replay.py --dry-run
uv run python tools/pace_replay.py my_chats.json --provider openrouter --model deepseek/deepseek-v4.1-flash
```

A real replay sends the file to the provider. The examples in the repository
(`tools/pace_examples.json`) are invented.

A perception is written into the window, and into the stream, as it arrived —
unless it says otherwise. A sense that delivers something bulky, like a web
page that finished loading after its turn, sets `meta["keep_as"]`: she reads
the whole page in the turn it lands, and what stays behind is that one line
(`Perception.kept`). Without it every later turn would pay for a page she has
already answered from.

Every write to the store carries a **write sequence**, taken when the snapshot
is built rather than when it lands, and the store keeps only what is strictly
newer than what it holds. That is what orders two writes: `version` moves only
on a swap or a clear, so the flushes of one window all share it, and a
background flush, a swap and the synchronous flush at shutdown can land in any
order. On restore the sequence is read back, so it keeps rising across
restarts.

When the trigger hits, `HandoffWorker` (`src/core/mind/handoff.py`) runs on
the background pool, in parallel with the loop. Turns keep going the whole
time. Nothing in the handoff blocks the loop, and the only step that touches
the window, the slide at the end, is synchronous:

- the **cut** is taken when the handoff starts. **Hot** is the newest
  `hot_tokens` (30k by default), counted in tokens only: a conversation that
  paused for an hour is still the conversation. Up to 5k tokens of the
  older past right before it stay verbatim as well, so a sentence is never
  cut in half at the boundary. Everything older is **cold**;
- the cold part goes to the worker, which writes a short prose recap — "you
  talked about food for two hours": facts and open threads, no identity (the
  soul is already in context);
- when the recap is ready, the window **slides**. The recap opens the next
  window as an `[EARLIER]` system block, followed by **every** line after the
  cut, read off the window as it is at that moment: the hot present plus
  everything that arrived while the recap was being written. None of these
  was summarized, so none of them is dropped to reach a resting size. They
  only give way to the ceiling, oldest first, and that loss is counted in
  `valve_evicted_tokens`;
- the window breathes: it fills up to the trigger and comes back to about
  the hot present, never pinned at the ceiling. A failed handoff keeps the
  old window intact and tries again five minutes later. A handoff that
  finishes after the consolidation has emptied the window drops its recap
  instead of putting the evening back.

Written channels get two related guarantees: a deterministic `[WHERE YOU ARE]`
header (platform, conversation, who — injected from code, so she never
concludes she has no telegram while answering on it), and one rescue retry
when a text-only answer would otherwise leave a mute turn.

`GET /context` exposes the budget live; the dashboard overview shows it as
the Context tile, and a ceiling changed in Settings → Window reaches the live
window on the next turn — no restart. New knobs live under `consciousness`
(`context_max_tokens`, plus the advanced pins `handoff_trigger_tokens` and
`hot_tokens`, and `context_handoff`,
`window_persist_after_turn`, `dynamic_context_timeout`) — see [Configuration](configuration.md#consciousness).

---

## Skills

A `Skill` (`src/core/skills/base.py`) may do any subset of: perceive, expose
tools, contribute static prompt rules (`context_section`), contribute per-batch
prompt content (`context_for`), expose volatile state (`live_state`), own
infrastructure (`start`/`stop`).

`enabled` reads `config.skills[key].enabled`: **the UI is the single source of
truth**. Bea can never arm a capability by herself.

**The toolbox is assembled on every read** (`src/core/mind/tools.py`). A skill's
tools move with the skill's own state and not with whether it is switched on:
`discord_leave_voice` exists only while she is in a call, `objective_done` only
while there is a plan, the game tools only while the mod is connected. The
whole set costs microseconds to build, and `unarmed`
(`src/core/mind/operating.py`) logs an `ERROR` when a skill's prompt section
names a tool the schema does not carry — a model told to call something it has
not been given invents the call.

| Skill | `name` | toggle | What it does |
|---|---|---|---|
| `SpeakSkill` | `speak` | `speak` | whether she talks out loud, and where. See [her voice](skills/speak.md) |
| `ChatSurface` | `chat:ui` | — (core) | text input from the dashboard; `Author(platform="ui", is_owner=True)` |
| `VoiceSurface` | `voice:discord` | `discord` | owns the **node subprocess** (needed for voice); input arrives via the HTTP endpoints the bot calls |
| `TelegramSkill` | `chat:telegram` | `telegram` | in-process polling, no subprocess; written conversations answered via `send_message` |
| `TwitchSkill` | `chat:twitch` | `twitch` | anonymous IRC read; every message is tallied, all of them reach the one frame with a priority |
| `YouTubeSkill` | `chat:youtube` | `youtube` | live chat read from the public page, written through the API; the same shape as Twitch |
| `DonationSkill` | `donation` | `donations` | `POST /webhook/donation`; always reacts (or from `react_from` up), promotes the donor immediately, tracks a goal |
| `IdleSurface` | `idle` | `monologue` | produces no input: supplies the monologue rules and something to start from on a pure-idle frame, and decides how long and how often a silence is worth breaking |
| `MinecraftSurface` | `game:mc` | `minecraft` | WebSocket client to the mod; every game tool is hers, actions that take time run in the background and answer as `ACTION` perceptions |
| `MemorySkill` | `memory` | `memory` | RAG over `bea.db`, injected via `context_for` in labelled blocks; `search_memory`, `read_back`, `keep_note`, `drop_note` |
| `SocialMemory` | `social` | `social_memory` | roster tally + person cards; injects `[WHO YOU'RE TALKING TO]` and `[STILL OPEN BETWEEN YOU]`; `open_matter`, `close_matter` |
| `DreamSkill` | `dream` | `dream` | self-lore + hot facts always in context; morning pass; `go_to_sleep`; offline dreamer, which also merges what has piled up |
| `StreamPlanSkill` | `plan` | — (core) | the owner's plan for the stream in `live_state`; `objective_started/progress/done/dropped`, and `objective_add` for when the owner asks out loud. Only the last one while the plan is empty |
| `PresenceSkill` | `social:presence` | — (core) | `remember_to`, `reminder_move`, `reminder_drop`, `event_note`, `event_change`, `event_over`, and with `rhythm.cross_platform` also `where_can_i_reach` and `message_person` |
| `ScreenSkill` | `screen` | `screen` | the newest look at the owner's screen as a `picture`, and a poke when it has changed. See [screen](skills/screen.md) |
| `DirectorSkill` | `director` | `director` | OBS scenes, Twitch polls, predictions and clips. Looks at everything that lands on the bus (`onlookers`) for a moment to clip. See [director](skills/director.md) |
| `ClockSkill` | `clock` | — (core) | the date, time and configured timezone in `live_state` |
| `WebSkill` | `web` | `web` | `web_search` down a provider chain with the keyless search last, `web_fetch` as markdown; off by default, every URL and DNS answer SSRF-checked |

---

## Initiative

Every `rhythm.tick_seconds` (900 by default), unless she is asleep or `rhythm`
is off, `RhythmTick` makes four passes. The one for intentions also runs on its own every 20
seconds (`AGENDA_SECONDS`), so a reminder is on time:

- **What is still open** (`src/core/social/nudge.py`). At most once a day, outside
  quiet hours, one [open matter](skills/social.md#what-is-still-open) is put on the
  agenda, for a private chat with that person.
- **How it went.** When something [with a day](skills/social.md#what-is-coming-up) is over
  and the people in it have not been heard since, she asks one of them, once.
- **Intentions.** What she noted with `remember_to` and is now due arrives as a
  `SYSTEM` perception addressed to the conversation it belongs to, or to a
  channel where that person can be reached; about nobody, it goes to the stage. One
  whose place is out of reach is tried again, and one more than a week overdue
  expires. [How reminders work →](skills/overview.md#reminders)
- **Spontaneous presence** (`src/core/mind/spontaneous.py`). For each
  conversation alive in the window (a line in the last six hours): outside quiet
  hours, with at least `spontaneous_min_activity` lines in the last half hour
  and `spontaneous_min_silence` seconds since she spoke there, a draw against
  `spontaneous_probability` offers her the chance to open it.

All of it only puts a perception on the bus. What to say, or nothing, is decided by the
same loop as everything else.

---

## Discord

Two processes, HTTP in both directions plus one socket that stays open:

```
  Python (brain)                        Node (src/core/skills/voice/bot/)
  ──────────────                        ─────────────────────────────────
  DiscordTransport ──POST /send,/reply,─▶ api/server.js  (express, port 3030)
   (transport.py)     /react,/dm,/summon,
                      /voice/join,/leave

  routers/ ◀──POST /discord/chat─────── handlers/messages.js
   voice.py◀──POST /discord/audio────── classes/VoiceManager.js
          ◀──POST /voice/transcript──── classes/VoiceManager.js
          ◀──POST /voice/early───────── classes/VoiceManager.js
   chat.py◀───POST /interrupt────────── classes/VoiceManager.js

  Expression ═══WS /voice/ws══════════▶ classes/BrainLink.js
   (her voice out)  ◀══ played_ms ════  (what the room really heard)
```

Everything the bot sends is a *sense*: it deposits a perception and the request
ends. Her voice travels the other way, on the socket, whenever she decides to
speak — which is what separates a bot that answers from someone who is in the
call.

- **Text** reaches her when it mentions her, replies to her or is a DM, from a
  whitelisted user or, with `access_mode` `boost` or `open`, from anyone. It
  deposits a perception and returns immediately: she decides on her own whether
  and how to answer, using the discord tools.
- **Voice in** decodes Opus → PCM 48k stereo → mono 16k WAV, with a
  robust Voice Activity Detection (VAD) layer that accurately hears a sentence out
  to its end. It uses a two-stage barge-in: duck first, stop only if they
  keep going.
- **Voice out** is pushed over the socket as 48 kHz stereo PCM as it is
  synthesised — part by part within a sentence, when the engine streams — so
  the room hears the start of a line while the rest is still being made. The
  socket is uncompressed: raw PCM barely shrinks, and deflating it would cost
  the brain's event loop in front of every sentence.
- The bot **dies silently** when the token is missing or `node_modules` is
  absent; `VoiceSurface._watch_transport` then marks the skill inactive.

The bot token is read from `DISCORD_TOKEN`. It is never written to
`config.json` and is masked in `GET /config`. See [the Discord skill](skills/discord.md).

---

## Minecraft

The mod is a separate project, [BeaCraft](https://github.com/emqnuele/beacraft)
(Fabric, NeoForge and Forge on Minecraft 26.2 with Java 25, NeoForge on 1.21.1
with Java 21). It is
**client-side**: it drives the local player by simulating input and sends normal
packets, so to a server it looks like an ordinary client.

Python side (`src/core/skills/minecraft/`):
- `client.py` — WebSocket thread bridged to the event loop with
  `call_soon_threadsafe`. Dispatches on packet `type` **before** `status`, so
  chat, joins, combat and the full death event reach the surface instead of
  falling on the floor.
- `surface.py` — turns those packets into perceptions with a real `Author` built
  on the player's UUID. That one detail is what switches the entire social stack
  on inside the game: the roster, person cards, promotion and the attention gate
  are all keyed on `Author`, so none of them needed Minecraft-specific code.
- `tools.py` — the game tools, handed to her like any other skill's. One that
  takes time (walking, mining, crafting, building, fighting) is long-running:
  the consciousness starts it in the background and its answer comes back as an
  `ACTION` perception. Several in one turn run in order, the first failure
  stops the rest; a later turn replaces what is still going. The fast loop of
  playing is the mod's: reflexes and whole-job actions.
- `state.py` — renders the state packet as a few readable lines instead of a wall
  of JSON, and it lives in `live_state()` rather than in a perception: it is
  *where she is*, always true, not an event that should make her think.

**Two audiences, on purpose.** `speak` is her voice — her stream hears it.
`mc_chat` is what she types in game — the players read it. Using both in the same
turn is usually right, and is much of what makes a persona playing multiplayer
worth watching. With [no voice](skills/speak.md) there is only the second one,
and it is the whole of her answer.

**The two nudges.** The heartbeat is marked `noise` so a quiet server costs
nothing. Two perceptions ask something of her, and `surface.py` emits at most
one per tick:

- she is **in the middle of something long** — what, for how long, how far it
  has got and what she carries, at most every `commentary_seconds` (20 by
  default, 0 to disable) and only when something in it changed since she last
  heard. It asks for words, not a decision.
- she is **standing around** — no action running for `idle_nudge_seconds` (30
  by default, 0 to disable), with the open objectives of the stream plan when
  there are any.

Both carry `meta["addressed"]`, which is what makes them survive the gate: a
nudge filed under "noticed" is a nudge that never happened.

---

## The stream plan

What the owner tells her to get done, edited from the dashboard's **Today** page
and stored in `bea.db` (`objectives` + `settings`).

- `src/core/memory/plan.py` — the store. A headline directive plus an ordered
  list of objectives, each `todo` / `doing` / `done` / `dropped` with an
  outcome in her own words.
- `src/core/skills/plan/surface.py` — a core skill: `live_state()` puts
  `[TODAY'S PLAN]` in every prompt and `tools()` arms the three tools that close
  an item. Both are empty while there is no plan, so an unused feature costs no
  prompt space and no tokens.

The number shown next to an objective is its database id, and it is the same
number she passes to `objective_done` — one identifier, no mapping to get wrong.

---

## Memory

Everything lives in one transactional SQLite file, `data/bea.db`
(`src/core/memory/`). One store means promoting someone touches two tables in a
single transaction, and "who have I seen most" is a query rather than a scan.

| Register | Table | Always in context | Written by |
|---|---|---|---|
| Episodic diary | `memories` (scope `diary`) | no, top-3 per batch | `DiaryGenerator` when the day is over |
| Moments of the day | `memories` (scope `moment`) | no, by relevance | `DayKeeper`, while the day goes on |
| Events | `events` + `event_people` | the next two weeks, and what is just over | `event_note` + the day's pass + the dream + the owner |
| Roster (tally) | `roster` + `identities` | never | `SocialMemory.context_for`, per perception |
| Person cards | `people` + `facts` | only those present, max 5 | auto-promotion + `remember_person` + dreamer + profiler |
| The stream | `messages` | append-only log for dream/recall/dashboard, never built into live context | the consciousness |
| Self-lore | `self_facts` + `self_profile` | yes (last 15 facts) | the dreamer + the owner |
| Hot facts | `hot_facts` (TTL) | yes (max 6) | dreamer + morning pass |
| Open matters | `matters` | with the card of whoever is there, max 5 open | the dream + `open_matter`, `close_matter` |
| Standing mood | `settings` (`affect.state`) | only past a threshold | every line she speaks |
| Standing with a person | `people.warmth` + `warmth_why` | with their card | a strong reaction |
| Days | `sessions` | never | the brain + the dreamer |
| Dreams | `dreams` + `dream_steps` | never, the dashboard only | the dream skill |
| Token counts | `token_usage`, `token_jobs` | never | every call to a model |

A memory is found by meaning and by its words together, and ranked by that, by how
recent it is and by [how much it mattered](skills/memory.md#how-a-result-is-ranked). Every
injection is explicitly capped so the prompt cannot bloat.

**Three things worth knowing:**

- **Three logs, one live.** The sliding window is the only context the loop
  reads. SQLite `messages` and the JSON files, one a day (`HistoryManager`), are
  append-only: dream, recall and the dashboard read them, the loop never does.

- **The stream is append-only; the cap is on the read.** Nothing deletes from
  `messages` but the owner striking off a day: a year of four hours a day is ~74 MB
  and every read of it is indexed. One consolidation reads at most `STREAM_LIMIT`
  (2000) rows of a day, the most recent ones, and logs a warning for a day longer
  than that — the start of it is outside the pass, and `stream_overflow` says
  by how many rows.

- **`memories.source`** separates what *people said* (`person`) from what *Bea
  said* (`bea`). `recall_split` returns them as two labelled blocks. Bea invents
  on purpose; without the split her own inventions would re-enter the prompt as
  facts and the fiction would compound into incoherence.
- **The embedding model is multilingual**
  (`paraphrase-multilingual-MiniLM-L12-v2`), because her people write in Italian
  and an English-only model collapses Italian into one region of the space,
  making retrieval close to random. `Rag.ensure_model` re-embeds automatically if
  the model ever changes — vectors from two models are not comparable.

Vector search uses `sqlite-vec` when available, purely as a coarse pre-filter;
the ranking decision is always the same Python cosine, so both paths agree.

Importing a Chroma-era store: `uv run python tools/migrate_to_sqlite.py`
(idempotent, `--dry-run` supported).

---

## Attention

`src/core/attention/`. It exists so that a perception does not cost a reasoning
cycle of its own, which with the game connected would be a model call every few
seconds.

- `rules.py` is **pure** — no IO, no asyncio, no `Skill`. It takes primitives and
  returns a number or a reason, which is what makes the scoring testable
  against a table of cases instead of tuned by watching a live stream.
- `gate.py` holds the state (per-conversation activity, when she last spoke)
  with `clock` injected, and `annotate()` assigns every perception a priority
  without ever dropping one. The follow-up question ("are they answering me")
  reads the tagged entries of the one sliding window, never SQLite.

Two questions, deliberately kept apart. **"Is this for me?"** (`is_addressed`) is
deterministic and bypasses cooldowns and quiet hours. **"Does this concern
me?"** (`score`) is a deterministic heuristic over salience, cooldowns, quiet
hours and recent activity.

Every perception is ordered by its priority in the one frame the model reads,
and the model itself decides what deserves an answer. There is no threshold,
no dice, no digest, no second regime.

What became of each one is told when the turn is over (`mind/verdicts.py`, pure):
she reacted to it, let it pass, or never got to it because she slept or the turn
broke. `Attention.why()` names what gave it its priority. Both are published for
the [Activity page](web/api.md#events-brain-activity) and change nothing she does.

## Mood

`src/core/affect/`. Everything that happened to her either lasted under two
minutes (a cooldown, an activity window) or became a fact in a prompt. Nothing
lived on the scale of the last half hour, which is the scale on which people
read someone's mood.

There is **no new sense and no new tool**. She already picks a mood for every
line she speaks. A semantic picker maps whatever expression she names to the nearest
one the avatar actually has. It is the signal, so this costs no extra model call and no extra prompt.

- `rules.py` is **pure** — `Affect` is `(valence, arousal, updated_at)`, and
  the two axes are two rather than one because angry and sad are both negative
  and sound nothing alike.
- `state.py` holds it, persists it in `settings` and decides who caused it.

**It decays on read, not on a tick.** The value carries the moment it was
written and is aged when someone asks for it — the same reason `hot_facts` has
no sweeper. No background task, and a restart comes back correctly aged for
free: crash while furious and she reboots furious, sleep on it and she does not.

One strong line lands on two clocks:

| | Where | Half-life |
|---|---|---|
| the mood itself | `settings` | ~25 min |
| how she stands with whoever caused it | `people.warmth` | ~2.5 days |

The line that did it is kept next to that person (`people.warmth_why`) and shows for
as long as the feeling does. One said in private shows only in private with them.

**Attribution is one clear author or nothing.** In a busy room the mood is the
room's, and picking a face out of it would be inventing a grudge. Someone who
did get a real reaction out of her earns a card, through the promotion rule that
already exists — `marked_by_bea` — rather than a new one. The owner counts like
anyone else, and is one person on the dashboard and on their accounts.

Two rules keep it honest:

- **It never touches `is_addressed`.** That gate is deterministic so that
  answering someone who just spoke to you is not a dice roll. A mood may colour
  the probabilistic side; it may not make her ignore her own name.
- **It describes, it never prescribes.** `[HOW YOU FEEL]` says how she feels and
  stops. How a person like her *acts* on that is the soul's business, and the
  soul is a file the owner writes — an instruction here would be the engine
  overwriting somebody's character.

Where it is audible: `expression/prosody.py` turns a mood into a deviation from
the configured voice (rate, pitch, volume), which each TTS wrapper translates as
far as it can: Edge does all three, Kokoro and OpenAI-compatible servers rate
and volume, Orpheus none. `Prosody()`
is neutral and byte-identical to no prosody at all, so switching the feature off
really does leave her voice alone.

A written reply has no mood to pick, so the mood forms on stage and merely
colours what she types.

---

## Models

`src/core/agent/registry.py`. One pool per role, as `provider:model` specs.
Round-robin spreads rate limits; the rest of the pool is the fallback, so a
single 429 does not make her mute. A role with an empty pool uses
`llm_provider` with that provider's model.

- **`mind`**: the consciousness. Every model in it **must support tool calling**,
  since she speaks only through tools. A call that fails for lack of it goes to
  the next model and is logged at `ERROR`: that is configuration, not a
  transient failure.
- **`background`**: diary, dreamer, person profiles, the window handoff and the
  persona draft. Batch work that must never compete with the part of her that
  talks.

## Web and UI

FastAPI (`src/web/app.py`, one router per subject under `src/web/routers/`) +
React/Vite/Tailwind (`src/web/frontend`). Every endpoint takes the brain as a
dependency, so what it needs is declared rather than reached for. Events
arrive over **SSE** (`GET /events/stream`) rather than a two-second poll, so the
UI is current and the brain is not answering requests for nothing. Each turn
publishes what it cost (calls, tokens, ms) — the point of the attention gate is
spending fewer of them, and that cannot be tuned unseen.

**Security** (`src/web/security/`): one layer in front of every request refuses
by default. The server binds `127.0.0.1` unless told otherwise; an exposed one
requires the owner's sign-in; writes need a header no foreign page can add; and
no answer carries a secret. See [Web API](web/api.md#who-may-call) and
[running her online](security/online.md).

---

## Contracts

### A perception

```python
Perception(
    kind=PerceptionKind.CHAT,          # CHAT|VOICE|GAME|ACTION|IDLE|SYSTEM
    surface="discord:text",            # who produced it
    content="[marco] ciao bea",        # already-rendered text
    salience=0.8,                      # INFORMATIVE, not imperative
    meta={"channel_id": "...", "message_id": "...", "conversation_key": "discord:123"},
    author=Author(platform="discord", native_id="4711", display_name="marco"),
)
```

`author.identity` (`platform:native_id`) is the truth; `display_name` is
cosmetic. Every input skill is responsible for building a correct, stable
`Author` — the whole social stack is keyed on it.

### A tool

```python
Tool(
    name="discord_reply",
    description="...",                 # this IS prompt: write it like one
    parameters={...},                  # JSON Schema
    handler=async_or_sync_callable,    # returns a string = the observation
    long_running=False,                # True → runs async, preempts, returns as a perception
)
```

Errors are **not raised**: they come back as observations, so the model can
react to them instead of dropping the loop. `surface` is what a long-running
action's result gets attributed to when it comes back as a perception.

An observation starting `ERROR` or `FAILED` is published as
`EventCategory.ERROR` rather than `EventCategory.TOOL`, and it does not count
as having answered anybody: a turn whose only tool call failed gets the same
rescue as a turn that produced nothing but plain text. Whether a tool can
stand in for an answer is declared on the tool itself (`Tool.reaches`, default
`False`); the turn record carries a `rescued` flag so "she chose silence" and
"nobody heard her" stay distinguishable after the fact.

---

## Testing

> Decisions are pure functions. Effects are injected.

That is the whole rule, and it is why the pure layers here (`attention/rules.py`,
`humanizer.split`, `sanitize`, `routing`, the scheduler, `is_bot_called`, the
Twitch IRC parser) are tested against tables of cases rather than against a live
stream.

`tests/fakes.py` carries the piece neither this project nor its reference had: a
`FakeLLMClient` that replays scripted `AssistantMessage`s. With it, the whole
consciousness loop runs end-to-end without a network, and questions like "how
many model calls did those thirty chat messages cost?" or "how many replies did
those three typed lines get?" become assertions rather than something you find
out on stream (`tests/test_one_batch_one_turn.py`).

Three checks exist because the two halves of one fact are written in two
places and can drift: `tests/test_prompt_promises.py` (every tool a skill's
prompt section names is in the schema), `tests/test_the_manual.py` (the shipped
operating manual and the built-in copy of it say the same thing) and
`src/web/frontend/test/flux.test.js` (every event category the engine publishes
has a badge and a filter in the dashboard).

Coverage is not a percentage target. The rule is: **every new pure function
arrives with its tests in the same commit.**

---

## Commands

```bash
make install        # uv sync
make node           # uv run bea --install-node (dashboard + discord bot)
make run            # CLI
make web            # build the javascript + dashboard on :8000
make update         # fast-forward, preserving edited prompts (see updating.md)
make docker-update  # the same for an install in Docker, run on the host
uv run bea --doctor # or: make doctor (diagnose and fix issues)
make test           # pytest
make lint           # ruff
make migrate        # one-shot: import a chroma/json store into data/bea.db
```

`uv run bea --install-node` installs the dashboard and the Discord bot.

`install.sh` and `install.ps1` only install uv. The rest of an installation is
`tools/bootstrap.py`, which runs before she is on the machine and imports nothing of
hers, and `src/setup/arrive.py`, which runs after.
Minecraft mod: `make build && make run` from the [BeaCraft repo](https://github.com/emqnuele/beacraft).
