# Discord Skill

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

Discord is Bea's voice and one of her text platforms. She can sit in a voice
call and talk, read and answer text channels, DM people, react, and decide on
her own to join a call or pull someone into one.

It is the only skill that needs a **second runtime**: Discord voice requires
`@discordjs/voice`, so a Node.js bot runs as a subprocess. Telegram and Twitch
are in-process precisely because they are text only. Discord encrypts voice
end to end (DAVE) and enforces it on voice channels, so the bot joins with
`daveEncryption: true` via `@snazzah/davey` — without it the bot shows up in
the channel but stays deaf and mute.

---

## The three pieces

```
src/core/skills/voice/
├── surface.py     VoiceSurface — the skill: senses, tools, prompt rules
├── transport.py   DiscordTransport — owns the node subprocess + its HTTP API
└── bot/           the Node.js bot (Discord.js)
```

`VoiceSurface` extends [`PlatformSkill`](overview.md#two-shapes-of-skill), so
building an `Author` and sending text is all it owes; perception building and
humanized delivery come from the base.

---

## How the two processes talk

Both directions are HTTP over localhost.

```
┌──────────────────────────────────────────────────────────┐
│  Python — the brain                                      │
│                                                          │
│  VoiceSurface        senses ──► PerceptionBus            │
│      │                                                   │
│      └─ DiscordTransport ──► POST localhost:3030/...     │
│                              (send, reply, react, dm,    │
│                               typing, summon, voice/*)   │
│                                                          │
│  FastAPI endpoints the bot calls back into:              │
│      POST /discord/chat        text message              │
│      POST /discord/audio       voice heard in the call   │
│      POST /voice/transcript    overheard speech          │
│      POST /interrupt           barge-in                  │
│      WS   /voice/ws            her voice out, push;      │
│                                playback and hearing back │
└──────────────────────────────────────────────────────────┘
```

`DiscordTransport.start()` (`src/core/skills/voice/transport.py`) gives the
subprocess a filtered environment, not the engine's own: the token, the port,
the engine's address, the admin id, the access mode, the barge-in and early
transcription thresholds, the invite limits and the data folder.

The bot's API binds loopback only, and every call in both directions carries
`Authorization: Bearer <token>`, a secret the transport mints for the run. A
request to the bot without it is refused.

If the bot process dies, `_watch_transport()` notices within two seconds and
brings it back after `restart_backoff`; a bot that never stays up for
`healthy_after` seconds is refusing to run rather than crashing, so after
`max_failed_starts` the surface says why once and goes inactive.

`start()` checks that `api_port` is free before spawning anything, so a port in
use (another copy of her, or a bot that outlived its engine) is reported as
that. The bot itself binds the port only after logging into Discord.

On shutdown the supervisor stands down first: a bot killed by the shutdown
itself is not restarted. The bot runs in its own process group so Ctrl+C never
reaches it directly; `stop()` asks with SIGTERM — the bot leaves every call,
stops the brain link and destroys the gateway — and only kills what ignores
the ask.

---

## Text and voice take different paths

**Voice** is the stage. A transcript arrives at `POST /discord/audio`, becomes a
`VOICE` perception, and the request ends there. Her voice travels the other way,
over the `WS /voice/ws` push channel, whenever she decides to speak — so she can
answer, but she can also start, and every sentence of a turn reaches the room
rather than only the first.

**Text** is not the stage. A message arrives at `POST /discord/chat`, becomes a
`CHAT` perception carrying `conversation_key = "discord:<channel_id>"`, and the
endpoint returns `{"status": "perceived"}` immediately. The message is read in
the one frame of the single loop and answered in writing via
`send_message(platform="discord", …)` or `react` — never out loud, because a
written channel has no `speak` tool.

In a server she receives a message that mentions her, replies to her or says one
of her names (`attention.trigger_words`); a DM always. She also receives an
answer to something she said, with no name in it: from the person she wrote to,
within `attention.followup_window_seconds`, unless it replies to or mentions
somebody else (`followup_*` in [configuration](../configuration.md)). The rest
of the chat is dropped before it reaches her mind, and only counted.

Images sent with a message travel with it and are shown to the model; the line
she reads marks them as `[image]` or `[N images]`.

**Overheard speech** (`POST /voice/transcript`) is a third path: it deposits a
perception and returns without waiting. The attention gate decides whether it
was worth reacting to.

---

## What she can do from the live loop

| Tool | Effect |
|---|---|
| `discord_send_message(channel_id, text)` | write in a channel unprompted |
| `discord_reply(channel_id, message_id, text)` | reply, quoting the original |
| `discord_react(channel_id, message_id, emoji)` | react with one emoji |
| `discord_send_dm(user_id, text)` | private message |
| `discord_list_voice_channels()` | who is in which call right now |
| `discord_join_voice(channel_id)` | go hang out; only while [her voice](speak.md) is allowed in calls |
| `discord_leave_voice()` | leave — armed only while she is actually in a call |
| `discord_summon(user_id, channel_id, text)` | DM someone an invite link — a bot cannot ring |

Every one goes through `DiscordTransport`, which returns `{"ok": bool, ...}` so
a failure becomes a clean observation Bea can react to rather than an exception.

Text written with any of these is delivered by the **humanizer**: one line per
message, with a typing indicator and a delay proportional to length. The mind
hands the answer over and carries on — the pauses are what make it read like
somebody typing, and they are not the loop's to sit through. Two answers for the
same channel go out one after the other.

**Whom she is answering.** With several people in a channel she quotes the
message she is replying to and answers each person apart. The bot tells her when
a message mentions her or replies to somebody, along with what was quoted, so
"yes" under a question reads as the answer to it
([how the reply is chosen](../architecture.md)).

`discord_leave_voice` is in the schema only while `voice_channel` is set, and
the prompt only offers it then. That is one set of facts, not two: the toolbox
is assembled from the live skills on every read, so being dragged into a call
by somebody else arms the door exactly as joining one herself does.

---

## The bot

```
src/core/skills/voice/bot/
├── index.js               client setup, command loading
├── config.js              env-driven config
├── access.js              who may reach her, who may run a command, invite limits

├── api/server.js          the Express API the brain calls (guard.js checks the token)

├── classes/VoiceManager.js voice connection, opus decode, playback, barge-in
├── classes/BrainLink.js   the push channel: her voice in, reports out
├── classes/PcmGain.js     volume ramps, and how much was really played
├── handlers/messages.js   every readable message -> POST /discord/chat
├── commands/              !hello, !join, !leave, !wl
├── whitelist.js           who may talk to her
└── utils/                 the call back into the brain, pictures, quotes, embeds
```

**Express routes** (`api/server.js`): `GET /health`, `POST /send`,
`POST /reply`, `POST /typing`, `POST /react`, `POST /dm`, `POST /summon`,
`GET /voice/channels`, `POST /voice/join`, `POST /voice/leave`.

**Who is in the call travels the other way.** `voiceStateUpdate` makes the bot
push `{type: "joined", channel_id, listeners}` on the socket, so the brain is
told rather than asking: `auto_leave_seconds` is checked every two seconds and
`GET /voice/channels` is not called at all on that path. With the socket down
the clock is held instead of run — walking out of a call full of people is
worse than sitting in an empty one a little longer.

Being dragged to another channel updates the tracked `channelId` and
re-announces; being kicked destroys the voice connection and reports `left`.
A dropped connection waits `DISCONNECT_TIMEOUT_MS` (5s) for the library to
move it back to `Signalling`/`Connecting` on its own — a transient blip keeps
the call — and only a connection still stuck in `Disconnected` afterwards is
destroyed and reported `left`, so Discord never keeps her sitting in a call
the brain thinks she left.

**Voice in:** per-user Opus stream → `prism-media` decoder → 48 kHz stereo PCM →
VAD gate + turn buffer → 16 kHz mono WAV → `POST /discord/audio` (or
`POST /voice/transcript`) → transcription → a perception. The request ends there.

### Voice input: turn segmentation

Discord exposes per-client transmit streams, not utterances. Segmentation is
implemented in `src/core/skills/voice/bot/classes/` as pure functions
(audio + clock in, decisions out). One `SpeechBuffer` + one `VoiceActivity` +
one downsampler per speaker.

**`VoiceActivity.js`** — frame classifier, 20 ms frames (`FRAME_MS`).

| Parameter | Default | Meaning |
|---|---|---|
| `SPEECH_LOW_HZ` / `SPEECH_HIGH_HZ` | `200` / `3400` | two-pole band-pass; `MIN_FOCUS` is the surviving-energy ratio |
| `MIN_FOCUS` | `0.32` | minimum in-band energy ratio to count as voice |
| `ENTER_OVER_FLOOR` / `EXIT_OVER_FLOOR` | `2.2` / `1.35` | relative level vs. per-speaker noise floor (hysteresis) |
| `ENTER_MARGIN` / `EXIT_MARGIN` | `200` / `100` | absolute level guards (digital-silence floor = 0) |
| `ONSET_MS` | `60` | sustained voice before `started` |
| `HANGOVER_MS` | `500` | sustained silence before `ended` |
| `FLOOR_WINDOW_MS` | `2000` | the floor is never below the quietest level of this much received audio |
| `MAX_VOICE_MS` | `15000` | continuous run released as non-voice (music/noise); floor set to run minimum |

Floor adaptation: learned from non-voiced frames (`FLOOR_FALL = 0.25` down,
`FLOOR_RISE = 0.02` up). While speaking, only unvoiced frames above the floor
can raise it. On top of that, the floor never sits below the quietest frame of
the last `FLOOR_WINDOW_MS` of received audio. Speech always dips there:
measured on real speech, gated or not, every two seconds contain a frame under a
tenth of its level. A song or a steady hiss does not, so it becomes the room
within two seconds instead of holding the gate until `MAX_VOICE_MS`. This rule
only ever raises the floor. `silence(ms)` (no packets received) advances the
hangover and restarts that window, without touching the floor.

`ENTER_MARGIN` is what keeps a quiet voice out, and that is deliberate. A voice
25 dB under somebody talking to her is, as a signal, her own echo in their
headset or a television in their room. Discord's automatic gain brings real
speakers far above it.

**`SpeechBuffer.js`** — per-speaker turn accumulator.

| Parameter | Default | Meaning |
|---|---|---|
| `PREROLL_MS` | `400` | pre-voice audio prepended at `started` |
| `MIN_SPEECH_MS` | `250` | minimum voiced audio, else `take()` returns `null` |
| `MAX_TURN_MS` | `30000` | turn cut and sent as-is |
| `duckMs` / `interruptMs` | from `duck_threshold_ms` / `interrupt_threshold_ms` | barge-in thresholds (overlap, see below) |
| `earlyMs` | from `early_stt_ms` | how far into a silence `early()` hands over the next piece |

Turns are emitted after `HANGOVER_MS` of silence regardless of socket
boundaries. `take()` returns `{pcm, ms, voicedMs, overheard, interrupted,
lastVoiceAt}`, and for a turn that went out in pieces also `pieces: true`,
`covered` (nothing worth sending after the last piece) and otherwise `rest`.

A sweep looks at every speaker once a frame (`TICK_MS = 20`), so the end of a
turn is noticed within twenty milliseconds of the hangover. Packets arrive a
frame apart while somebody transmits, and a sweep landing between two of them
is not a silence: `gap()` only counts one once nothing has arrived for
`GAP_MS` (three frames), and then counts the whole of it, once. The sweep
passes whether she is speaking, as `push()` does: a breath taken while talking
over her is still talking over her, and does not reset the barge-in count.

**`Pcm.js`** — 48 kHz stereo → 16 kHz mono.

63-tap Hamming-windowed sinc low-pass, `CUTOFF_HZ = 6600`, applied before
3:1 decimation. Stateful per speaker; use one `createDownsampler()` instance
per stream so packet boundaries do not introduce discontinuities.

**Voice out:** the mind → TTS → 48 kHz stereo PCM → `play` frames on
`WS /voice/ws` → `PassThrough` → `PcmGain` → opus encoder → `AudioPlayer`.
Playback starts at the first chunk. Each frame's PCM is written in 20 ms
slices, and the encoder is the bot's own with a one-packet buffer, so a
stream is pulled as it plays: a duck or a fade reaches the room within
`FADE_LAG_MS` (80 ms, measured), and a stop waits that long past its ramp
before cutting. What is reported heard (`played_ms`) is the player's own count of
what it has taken off the stream (`heardOf`), not what went through the gain.
A line ends when the brain sends its last frame (or a stop),
never because the audio ran out. The player rides out up to `MAX_GAP_MS` (3 s)
of waiting for the next sentence as silence — her still speaking, rather than
going quiet after its own default of a tenth of a second. Past that it gives up
on the stream, and the utterance waits: the next frame for it starts a fresh
stream (`resumeUtterance`) that carries on the played count and the volume,
and an end frame that arrives with nothing left to play reports it done.

**Somebody who pauses mid-sentence.** A turn ends on `HANGOVER_MS` of silence,
and people pause longer than that inside a sentence. So the bot also tells the
brain about speech *as it happens*, over `/voice/ws`:

```
{"type": "hearing", "state": "start" | "voiced" | "sent" | "end", "user_id": "..."}
```

`start` is sent when a speaker's run is believed (≈60 ms in), `voiced` once they
have said enough to be sent (`MIN_SPEECH_MS`; a cough never is), `sent` when a
turn of theirs leaves for transcription, and `end` when the run is over.
`VoiceChannel.busy()` is true while somebody is talking or a turn of theirs has
not been transcribed yet. Both routes call `VoiceSurface.transcribed()` after
the perception is on the bus, and each state times out on its own
(`TALKING_MAX_S`, `TRANSCRIPT_MAX_S`), so a lost message cannot silence her.
Three things read it:

- **The batch.** `PerceptionBus.settle` does not close a batch from the call
  while the call is busy, up to `max_window`. The rest of the sentence joins
  the same turn.
- **Her first sound.** `Expression` holds the first piece of a call line while
  the call is busy (`FLOOR_HOLD_MAX_S`), and `Consciousness._speak` waits
  before the line is written to her history. Once she is audible, somebody
  talking is a barge-in, below.
- **Starting over.** A `sent` that arrives while a turn about the call is in
  flight cancels the turn if nothing has been said, sent, run or heard yet
  (`_can_start_over`). Its perceptions go back on the bus and come back with
  the rest of the sentence as one turn. A `start` that ends without a `sent`
  (a cough, a breath) only delays her line.

When nobody talks, none of this waits. It covers a pause up to the hangover
plus the transcription plus her own thinking time. Anyone who starts again
after that finds her already talking.

#### One line after another

The bot plays one utterance at a time and drops the one it is playing when a
new one arrives. So a call line waits for the one before it:

- **Her next line queues.** `Expression` holds the first piece of a call line
  until the line already in the call has been heard to its end
  (`VoiceChannel.until_heard`), then the floor check above runs.
- **Her next step waits too.** After a call line, `Consciousness._speak` returns
  only once 80% of it has been heard (`CALL_PACE_SHARE`). The last fifth covers
  the time she takes to think of what comes next, so the next line is ready as
  this one ends instead of cutting into it.

Both waits follow the bot's playback reports. When the reports stop, a wait
gives up `HEARD_SLACK_S` after the line should have finished playing from the
last report, so a lost message cannot silence her. A barge-in stops the line
and ends both waits at once.

#### Early transcription, in pieces

The hangover is what tells a breath from the end of a turn. Transcription does
not wait for it to run out: `early_stt_ms` into every silence
(`SpeechBuffer.early()`), what was said since the last one goes out as a piece
of the turn, with an `early_id` and the id of the piece it `follows`, and a
`sent` goes out with it. The brain transcribes each piece as it lands, and
`TurnPieces` (`src/core/skills/voice/early.py`) holds the words until the bot
settles the piece with `POST /voice/early {"id", "verdict"}`:

| Verdict | When | What the brain does |
|---|---|---|
| `more` | they spoke again, and the turn is worth cutting there (`SpeechBuffer.resumed()`) | keeps the words for the piece that follows |
| `again` | they spoke again anywhere else | forgets the piece: its audio comes again, whole, with the next |
| `end` | the hangover ran out with nothing more said | joins every piece of the turn, oldest first, and perceives one line |
| `drop` | they left, or the turn went out whole after all (its route changed) | forgets every piece of the turn |

A turn that ends with words after its last piece (cut for length, say) sends
them as the rest of it: an upload with `follows` and no `early_id`, which ends
the turn by arriving. A verdict may land before its piece, and is kept for it;
a piece never settled drops its turn after `PATIENCE_S` (10 s).

Going out early is not being cut. A transcriber given half a sentence hears half
a sentence, and gets it wrong more often, so a turn is cut only after `SHORT_MS`
(3 s) of it and a pause of `CUT_MS` (300 ms), or at any pause once `LONG_MS`
(10 s) have gone by. Before that the pause only takes the piece back
([the numbers](../performance.md#voice-turn)). TinyASR reads the pieces of
several people side by side. Any other transcriber on this machine reads one piece
at a time, and skips a piece taken back while it was queueing: with several people
talking the queue thins itself out. When a turn ends does not depend on any of this.

#### Thinking ahead

Her thinking takes longer than the hangover, so it does not wait for it either
(`think_ahead`). The words of a piece go to the mind as soon as they exist, as a
guess that the turn ends there (`Perception.guess`, `VoiceSurface.foresee()`).
She thinks on it, and until the bot has settled the piece:

- **Nothing is said.** She has no floor while the person counts as talking, and
  `_speak` waits for the guess as well.
- **Nothing is done.** Every tool but `speak` waits (`_until_certain`).
- **Nothing is written down.** The stream, the session and the dashboard get the
  line once it is `end`.

On `end` the guess is confirmed and her line leaves. On anything else it is
withdrawn: the turn is called off, and the words come back whole with the rest.
A guess is made only when it would start a turn that can be called off, never in
the middle of something she is doing. It costs a model call thrown away for each
wrong one.

**Giving way.** A pause longer than the hangover is not always the end, and
quick answers land in the middle of it. When the person she is answering goes on
within `give_way_ms` (700) of the start of her line, she stops, ends the turn, and
answers the whole of it when they are done. She waits for `voiced` before she
stops: a cough has nothing to answer behind it, and would only leave her silent.
In a crowd, and wherever she finishes her lines (`finish_lines`), nobody gives way.

**After a silence** of `MIND_COOLS_S` (60 s) the model's connection is about to
close and its prompt cache may be gone. The moment somebody starts talking she
sends it everything the turn will need but the words, and asks for nothing.

**Where her voice starts.** Every engine begins a sentence with a tenth to a
third of a second of silence. In front of a line it is only more waiting, so it
is taken off (`Opening` in `src/core/expression/pcm.py`), never between two
sentences.

#### In a crowd

With one person, waiting for silence is manners. With eight, silence never
comes. From `group_size` (3) people in the call, `src/core/floor/manners.py` decides
how long she holds back, by `talk_over`:

| `talk_over` | A line that is ready waits | Lets who she is answering finish | May cut into a long speech |
|---|---|---|---|
| `polite` | 3.0 s | 3.0 s | never |
| `natural` | 0.8 s | 1.5 s | after 12 s |
| `bold` | 0.2 s | 0.8 s | after 6 s |

- **A new voice does not restart her.** In a crowd her turn starts over at most
  `CROWD_RESTARTS` (1) time, and only for words that change what she is
  answering.
- **She can cut in.** The pieces of [early
  transcription](#early-transcription-in-pieces) let her read what somebody is
  saying before they finish. Past the limit above she is offered it as a
  partial perception (`meta.partial`), and may speak or let it go. She is asked
  at most once every `CUT_IN_GAP_S` (45 s). Past that limit the bot cuts at any
  pause with `SHORT_MS` (3 s) before it, so a way in does not wait for a long one.
- **Her line says it goes over somebody.** `play` carries `"over": true`, and
  the bot neither ducks for the voice she is knowingly talking over nor stops at
  the usual threshold: it doubles, as it does in any crowd.
- **`[THE CALL]`** in her live state names who is there and who is talking.

Whisper writes a few phrases when it hears noise: subtitle credits, a lone
"thank you". `src/core/skills/voice/phantom.py` drops them before they count as
somebody speaking. A bare thank-you is kept when it can be an answer to her.

`tools/call_bench/crowd.py` simulates a room and measures how often she speaks
and how long people wait for her.

**Barge-in, in two stages.** After `duck_threshold_ms` of overlapping speech
she ducks to 0.25 gain; after `interrupt_threshold_ms` she fades out over
200 ms (plus the fade lag) and the bot calls `POST /interrupt`.

**Finishing her line.** `finish_lines` says when the second stage does not
happen: `group` (the default) in a crowd, `always` with anybody, `never` not at
all. She is still turned down, and the turn is still marked as said to her: she
answers it once she is done. The brain sends the bot this, `group_size` and the
cut-in limit as a `manners` message when it connects and whenever they change, so
none of them needs a restart.

Both thresholds measure **overlap**: voiced milliseconds where both sides are
speaking, accumulated from `SpeechBuffer` `voicedMs` frames. The counter resets
when she stops, and unvoiced hold time (`HANGOVER_MS`) is excluded. Rationale:
she often starts answering mid-sentence, so total turn length would trigger on
the first frame.

The bot then reports `played_ms`, and the next perception frame tells her where
she actually stopped:

```
[YOU WERE CUT OFF] You got as far as "allora la cosa che volevo" and stopped
there. Nobody heard the rest, so do not talk as if they did.
```

Without that line her history holds the whole sentence and she goes on
referring to a second half nobody heard — which reads as a bot far more than
any amount of latency does.

### Echo suppression

Speakers recycle her output into a microphone input. The audio is already lost
at that point, so filtering is text-side in `src/core/skills/voice/echo.py`,
consumed by `VoiceSurface.perceive` (returns `None` on echo).

- Reference: `VoiceChannel.recent_texts()` (default `RECENT_SECONDS = 25.0`).
- Comparison: `plain()` + `overlap()` in `src/utils/text_match.py`
  (character-based; survives transcription edge errors and spaceless scripts).
- Thresholds: `MATCH = 0.72` minimum overlap ratio, `MIN_CHARS = 12` minimum
  normalized transcript length (short utterances are never dropped).

**Filling a silence.** A call that goes quiet is not a call that has nothing
left in it, and a bot that only ever answers is obviously a bot. The reflex
(`src/core/floor/`) watches the room on a clock of seconds and, after
`silence_seconds` (± `silence_jitter_seconds`, so it does not sound like the
timer it is), puts one perception on the bus marked `addressed: silence`.

It is a *door*, not a line: the mind decides whether there is anything worth
saying, and `stay_silent` remains a perfectly good answer. The reflex has no
memory, no persona and no words of its own — its output is an enum. Turn
`fill_silences` off and Bea is the same person with worse timing.

`unprompted_per_minute` is the number that sets her character: one is present
and discreet, three is the loudest person in the room.

**Whitelist.** `access_mode` decides whether an unlisted person reaches her in
text: with `strict` they do not; with `boost` or `open` they do, at a damped
salience (×0.55). In voice she hears everyone in the channel, since whoever is
in the room can be heard, and an unlisted voice is damped the same way.

The admin (`admin_id`) can run every command. Other whitelisted users can run
`!hello`, `!join` and `!leave`; `!wl add|remove|list` is the admin's alone. A
stranger is told they are not whitelisted, with their id. The list is runtime
state in `data/discord_whitelist.json`, untracked, so it never reads as a local
change to the updater.

---

## Configuration

```json
"discord": {
  "enabled": false,
  "api_port": 3030,
  "brain_api_url": "http://127.0.0.1:8000",
  "admin_id": "",
  "talk_over": "natural",
  "duck_threshold_ms": 400,
  "interrupt_threshold_ms": 4000
}
```

| Key | Default | Description |
|---|---|---|
| `admin_id` | `""` | Discord user id of the owner (else `DISCORD_ADMIN_ID`) |
| `access_mode` | `strict` | `strict`, `boost` or `open`; see the whitelist above. Settings offers `boost` as its default, which applies once saved. Needs a restart |
| `talk_over` | `natural` | How she takes her turn in a crowded call: `polite`, `natural` or `bold`. See [in a crowd](#in-a-crowd) |
| `api_port` | `3030` | Port of the bot's API |
| `brain_api_url` | `http://127.0.0.1:8000` | Where the bot calls back into the engine. An untouched value follows `--host`/`--port` (with `0.0.0.0` dialled back as `127.0.0.1`); a customized one wins, and a mismatch with the running engine is logged at startup |
| `duck_threshold_ms` | `400` | Overlapping voiced speech before ducking to 0.25 gain |
| `interrupt_threshold_ms` | `4000` | Overlapping voiced speech before `POST /interrupt`. Overlap, not turn length: see [Barge-in](#the-bot) |
| `finish_lines` | `group` | When nobody talking over her stops a line she has started: `never`, `group` or `always` |
| `give_way_ms` | `700` | How far into her line the person she is answering can still take the turn back. `0` is never. See [thinking ahead](#thinking-ahead) |
| `group_size` | `3` | From how many people, without her, the call is a crowd |
| `early_stt_ms` | `-1` | How far into a silence a piece goes to be transcribed. `0` waits the hangover out first; `-1` picks 60 for Parakeet and SenseVoice, 300 for local whisper and 150 for a remote transcriber. See [early transcription](#early-transcription-in-pieces) |
| `think_ahead` | `true` | Whether she starts thinking in the silence, before the turn is known to be over. See [thinking ahead](#thinking-ahead) |
| `fill_silences` | `true` | Whether she may speak into a quiet call unasked |
| `silence_seconds` | `6.0` | How long the call stays quiet before the door opens |
| `silence_jitter_seconds` | `2.0` | Random spread on that wait |
| `silence_min_gap_seconds` | `25.0` | How long before she may fill another silence |
| `unprompted_per_minute` | `1` | Hard limit on speaking up unasked |
| `auto_leave_seconds` | `120` | Seconds alone in a voice channel before she leaves. `0` stays |
| `invite_max_age_seconds` | `3600` | How long an invite she sends stays valid. Never unlimited. Needs a restart |
| `invite_max_uses` | `1` | How many people one invite lets in. Needs a restart |

The bot token is read from `DISCORD_TOKEN` in `.env`; typing it in the
dashboard writes it there, never into `config.json`.

---

## Setup

**Abilities → Discord → Bring her there** in the dashboard asks for one thing, the
bot's token, and shows where it is. It then:

- checks the token with Discord, and says what is wrong with it;
- turns on **Message Content Intent**, without which she reads empty messages;
- makes the account that owns the bot her admin (`admin_id`), and sets
  `access_mode` to `boost` when nothing else was chosen;
- installs the bot's packages, and Node.js if there is none;
- turns the skill on and gives you the link that invites her to a server.

By hand:

1. Create a bot at [discord.com/developers](https://discord.com/developers/applications)
   and turn on **Message Content Intent** on its *Bot* page.
2. Put `DISCORD_TOKEN` in `.env`.
3. Invite it with the `bot` scope and permission to read and write messages, connect
   and speak.
4. Turn the skill on. The bot's packages are installed the first time.

What the bot process prints is in `data/run/discord.log` when she was started from
her icon.

[Setup Guide →](../setup.md)
