# Web API Reference

← [Back to README](../../README.md) | [Frontend →](frontend.md)

---

## Overview

The FastAPI server (`src/web/app.py`, one router per subject under
`src/web/routers/`) starts with `uv run bea --web`. It serves
both the REST API and the compiled React frontend from the same origin.

Base URL: `http://localhost:8000`

Every request passes one layer (`src/web/security/`) that refuses by default.

---

## Who may call

Sign-in is decided once, at start, from the bind address and the configuration,
never from where a request comes from. `auto` (the default) asks for it on every
bind, loopback included. The settings live in
the `server` block of `config.json` or the environment, which wins, and no route
can write them.

| Setting | Environment | Meaning |
|---|---|---|
| `server.auth` | `BEA_AUTH` | `auto`, `on` or `off`. `auto` asks for sign-in; `on` also treats a loopback bind as exposed; `off` only with a loopback bind and no public URL |
| `server.public_url` | `BEA_PUBLIC_URL` | the address a reverse proxy publishes her on, `https://host` |
| `server.trusted_proxies` | `BEA_TRUSTED_PROXIES` | networks whose `X-Forwarded-For` is believed |
| `server.allowed_hosts` | `BEA_ALLOWED_HOSTS` | extra names she answers to |
| | `BEA_ALLOW_PLAIN_HTTP=1` | accept sign-in over plain http beyond loopback. Without it the start is refused |
| | `BEA_OWNER_USERNAME` | the owner's name when the password comes from the environment, `owner` by default |
| | `BEA_OWNER_PASSWORD_FILE`, `BEA_OWNER_PASSWORD` | the owner's password; the file wins |
| | `BEA_ALLOWED_ORIGINS` | extra CORS origins; must be `https` while exposed, ignored with a public URL |

A server is **exposed** when it binds beyond loopback, has a public URL, has
`auth: on`, or cannot read its config. Without a password in the environment the
a server only this machine can reach is entered with a ticket, a link that works
once: her icon, `bea open` and the console make one. An account can be added to it
in Settings and then replaces the tickets. An exposed server
prints a one-time setup code to the console and `POST /auth/setup` needs it.
`bea --reset-password` forgets the account, every session and the stage key.

### Principals

| Caller | Proof | May call |
|---|---|---|
| Owner | the session cookie | everything not listed below as bot only or public |
| Discord bot | `Authorization: Bearer <per-process token>` | `POST /discord/chat`, `/discord/audio`, `/voice/transcript`, `/voice/early`, `/interrupt`, `WS /voice/ws` |
| OBS stage | the cookie `POST /stage/session` gives for the stage key | `GET /stage/config`, `/stage/model`, `/stage/clips`, `/stage/clips/{name}`, `/stage/stream`, `/stage/preview` |
| Donation provider | the donation secret | `POST /webhook/donation` |
| Anyone | nothing | `GET /health`, `/auth/session`, `/stage`, `/assets/*`, the dashboard shell; `POST /auth/login`, `/auth/setup`, `/auth/open`, `/stage/session` |

With sign-in off, the owner rows are open to local callers. A server that is not
exposed also serves the OBS stage rows without a key. Bot routes ask for the
bot's token in every mode. A route that is not in the table is owner only.

### What every request must carry

- A `Host` the server answers to: `localhost`, `127.0.0.1`, `::1`, the public
  URL's host, `allowed_hosts`, and any IP address when the bind is not
  loopback. Anything else is `400`.
- On `POST`, `PUT`, `PATCH` and `DELETE`: the header `X-Bea-Request: 1`, and an
  `Origin`, if the browser sends one, that is on the list. Otherwise `403`. This
  holds with sign-in off too. The bot's token and the donation secret replace it,
  since no browser attaches them by itself. A script calling a local engine adds
  the header, and signs in first unless sign-in is off:

```bash
curl -X POST -H 'X-Bea-Request: 1' http://127.0.0.1:8000/interrupt
```

- On a server that is not exposed, a request carrying `Forwarded`,
  `X-Forwarded-For`, `-Host`, `-Proto` or `X-Real-IP` is `403`: something is
  publishing a local bind.
- `GET /update` and `GET /vts/model` do work on the way, so a cross-site read of
  them is `403`.

CORS is a closed list: the public URL alone when one is set on an exposed server,
`BEA_ALLOWED_ORIGINS` when exposed without one, and otherwise the local origins
on the server's port plus the Vite dev server (`localhost:5173`).

Refusals are `401` (nobody), `403` (the wrong somebody) and `429` with
`Retry-After` (too many failed attempts). A websocket is closed with `1008`, also
when its session ends while it is open; event streams end the same way.

### What never leaves

No answer carries a secret. The settings views drop or mask them, a saved token
is echoed back masked, and every text answer, event stream and socket message is
scanned for the value of every key, token and password the process knows, for
credentials inside an address and for strings shaped like a provider key. Secret
fields are write only: `GET /secrets` says which are set.

### What a save may not do

`POST /config` and `POST /settings/{key}` refuse, with `422`:

- the `server` and `updates` blocks, the memory database, the turn log, the
  embedding and whisper caches and the Kokoro files: edit `config.json` on the
  machine;
- a path outside its folder: prompts are `.md` files in `data/prompts/`, avatar
  pictures live in `data/pngs/`, the stage model is a `.vrm` in `data/models/`,
  the library folders stay under `data/models/` and `data/clips/`;
- an address with a user or a password in it.

A value left as it is always passes. Changing an endpoint (`*_base_url`,
`orpheus_endpoint`, `obs_host`) forgets the key stored for it unless the same
save brings one, and is refused when that key comes from the environment.

### Headers, errors and sizes

Every answer carries a Content-Security-Policy (own scripts only, framed only by
itself), `nosniff`, `Referrer-Policy: no-referrer`, a Permissions-Policy that
allows the microphone to this origin alone, `Cross-Origin-Opener-Policy:
same-origin`, and HSTS when the public URL is `https`. API answers are `Cache-Control: no-store`, except the stage model asked
for under its current id (below). An unexpected failure is
`500` with `{"detail": "Internal error", "id": "..."}`; the id is in the log.
There are no generated API docs (`/docs`, `/redoc`, `/openapi.json`).

A body may be 1 MiB, 25 MiB for audio and 200 MiB for a library upload, counted
as it arrives (`413`), and only after the caller has been allowed. One library
upload runs at a time (`409`).

### Sign-in routes

| Route | Body | Does |
|---|---|---|
| `GET /auth/session` | | `{auth_required, exposed, session: {idle_s, lifetime_s}, authenticated, setup_required, setup_code_required, ticket_required, username, has_password, managed_by_environment}`; the last two only to a signed-in caller |
| `POST /auth/setup` | `{username, password, code?}` | creates the account, then signs in; `code` only when exposed |
| `POST /auth/open` | `{ticket}` | trades the ticket in an `#open=` link for a session, once; `409` when there is a password or the server is exposed |
| `POST /auth/login` | `{username, password}` | sets the session cookie |
| `POST /auth/logout` | | revokes it |
| `POST /auth/password` | `{current, new}` | ends every session and replaces the stage key; `409` when the environment owns the password |
| `GET /auth/stage-key` | | `{key, url}`, the address for an OBS browser source |
| `POST /auth/stage-key` | | rotates it and ends every stage cookie |
| `POST /stage/session` | `{key}` | trades the key for a cookie scoped to `/stage` |

A session lasts 12 hours idle and 7 days at most when the server is exposed, and
30 days when only this machine can reach it. Five failed attempts from one
address (one IPv6 /64) lock it for a minute, doubling up to an hour. Sign-in,
setup and password change also share a global budget: 30 failures from anywhere
lock them for five minutes, doubling likewise.

### Asking again

A JSON answer is compressed with gzip when the caller takes it and it is over 1 KB, and a
`GET` carries an `ETag`: sent back in `If-None-Match`, an answer that did not change is a
`304` with no body. Neither applies to `/auth/`. `no-store` stays: the tag is for a page
that kept the answer in its own memory. Files under `/assets/` are named after their
content and may be kept for ever.

---

## Endpoints

### Status & Config

#### `GET /status`
Returns the current brain state.

**Response:**
```json
{
  "is_speaking": false,
  "is_sleeping": false,
  "is_dozing": false,
  "is_moving_memory": false,
  "memory_change": null,
  "active_skills": ["memory", "discord"],
  "session_id": "session_1750000000",
  "uptime": 1832.4,
  "voice": { "output": "device" },
  "version": "2.23.0"
}
```

`voice.output` is where her **next** line would be heard: `call` (a live voice
call, which always wins), `browser` (a dashboard page claimed her voice) or
`device` (the sound card of the machine the engine runs on).

`is_dozing` is true while she makes up for a missed night: she is asleep, and
the first person who speaks to her wakes her.

`memory_change` is a change of her embedding model while it goes on, or the last one if it
failed (the `job` of `GET /memory/model`). `is_moving_memory` is the part of it where she
stands still: `is_sleeping` is true too, and `POST /chat`, `POST /audio` and
`POST /dream/wake` answer `409`.

`uptime` is seconds since the web process started, not since she was created.
`version` comes from `src/core/update/version.py` — the installed package
metadata, or `pyproject.toml` in a checkout that was never synced. It is the
only version string in the system; the dashboard renders what it is told.

---

#### `GET /config`
Returns the full current config as a JSON object (all `BrainConfig` fields).

> **Secrets:** the response is `BrainConfig.public_dict()`. Top-level secret
> fields (the keys in the [secrets table](../configuration.md)) are removed
> outright, and nested skill secrets (`discord.token`, `telegram.token`,
> `twitch.oauth_token`, the two YouTube ones, the web search keys, `donations.secret`) come back masked
> as `********` so the UI can show that one is stored. Use `GET /secrets` to learn
> *which* are set. Posting a masked value back is ignored rather than applied.

---

#### `POST /config`
Updates one or more config fields and hot-reloads the engine.

**Request:**
```json
{
  "config": {
    "tts_voice": "en-US-AvaNeural",
    "typing_delay": 0.05
  }
}
```

**Response:**
```json
{
  "status": "success",
  "message": "Configuration updated.",
  "restart_required": false,
  "secrets_written_to_env": [],
  "warnings": [],
  "suggested": {}
}
```

`restart_required` is `true` when `stt_provider` goes from none to one, or back. A new
`tts_provider` or `stt_provider` is loaded while she goes on with the old one.
`warnings` names voice, language and provider combinations that cannot work
together; the save is applied anyway, and `suggested` holds the values that
would bring them into step.

A key has to be a declared field of `BrainConfig`, and its value has to fit the
type that field declares — or, where `settings_schema` describes it, the
stricter rule declared there. Anything else is a `422` naming every offending
key, and the whole payload is refused: nothing is half-applied.

Dict-valued fields (`skills`, `stage`, `avatar_map`, …) are merged rather than
replaced, so a save carrying one knob never wipes the ones it said nothing
about. `persona` is not writable here — it has its own endpoint, with guards of
its own.

Secrets are written to `.env`, never to config.json, and
`secrets_written_to_env` names the variables that were written. Posting the
mask the UI reads them back as leaves the stored value alone; posting an empty
string clears it. A secret must be one line of printable characters without
`${`, or the whole save answers 422.

#### `GET /voices`
The language list and the voice engines, from the table the engine and the setup
wizard use: `{ languages: [{code, label}], providers: [{id, label, blurb,
voice_field, languages, open_catalogue, any_language, multilingual, blends,
has_catalogue, local, needs_key, key_field, url_field, quality, megabytes,
licence, voices: [{id, label, language}], knobs: [{field, label, kind, help, min,
max, step, options}]}], presets: {name: {dial: value}} }`. The dashboard draws the
whole Voice page from it.

#### `POST /voices/take`
A line in a voice being tried. Nothing is saved and nobody else hears it.
**Body:** `{ "text": "…", "settings": {…}, "mood": "happy" }`. `text` is at most 400
characters. `settings` are config fields over her own, only the ones that change how
she sounds; the rest is ignored. They pass the rules of a save, so a refused value is
a `422`, and a stored key is not used with a new address.
Returns `{ ok, audio, seconds, ms, loaded_ms }`, `audio` being a WAV in base64, or
`{ ok: false, error }`.

#### `GET /tuning` · `POST /tuning` · `DELETE /tuning`
Trying the engines that run on this machine. `GET` takes `?language=it` and returns
`{ running, now, done, total, language, results, picks, cores, tried_in, candidates }`.
A candidate is `{ kind: "voice"|"ears", id, label, here, megabytes, languages }`, a
result `{ kind, id, label, ms, pace, right, heard, error }`, and `picks` has, for each
kind, `{ id, comfortable }` once the run is over.
`POST` starts one: `{ "voices": [ids], "ears": [ids], "language": "it" }`, `409` while
another is going. `DELETE` stops it after the engine being tried.

#### `GET /ears`
The transcribers and how hers is doing. `{ providers: [{id, label, blurb, local,
languages, any_language, needs_key, key_field, url_field, models, open_models,
vocabulary, megabytes, licence}], status, known }`. `status` is `null` without
ears; otherwise it has `provider`, `loaded`, `last_error`, `loading` (the one
being loaded to replace it), `error` (why the last change failed), `backup` and
`on_backup`. `known` is every name she listens for.

#### `GET /voices/{provider}/account`
The voices your own account holds, for `elevenlabs` and `cartesia`, asked of the
service with the stored key: `{ voices: [{id, label, language, about}], error }`.
A refused key is an `error` in words, not an HTTP one. 404 for an engine that has no
such list.

---

### Settings

The schema in `src/core/settings_schema.py` declares every setting once — its
type, its bounds, whether it needs a restart — and the dashboard renders forms
from it rather than hard-coding one per skill. A section lives either inside
`config.skills[key]` or in a top-level dict on the config.

#### `GET /settings`
The whole schema plus the current values. Secrets read back as `********`.

```json
{
  "sections": [
    {
      "key": "discord", "label": "Discord", "scope": "skills",
      "toggleable": true, "blurb": "Voice and text…",
      "settings": [
        {"key": "api_port", "type": "int", "min": 1024, "max": 65535,
         "default": 3030, "restart": true, "label": "Bot API port", "help": "…"}
      ],
      "values": {"api_port": 3030, "token": "********"}
    }
  ]
}
```

#### `GET /settings/{key}`
One section, in the same shape. `404` for a section that does not exist.

#### `POST /settings/{key}`
Validates the payload against the section's declared rules, writes it, saves and
hot-reloads. A value outside its bounds or a key the section does not declare is
a `422` naming the field — and nothing is written, so a rejected form leaves the
running config exactly as it was.

Flipping `enabled` on a `toggleable` section also starts or stops the live
connection, which a config reload alone does not do.

Each entry of `settings` also carries `options`, `ui`, `step`, `advanced` and
`derives`. `GET /settings/models` adds `fallbacks`: the model the `mind` and
`background` roles use when their pool is empty.

**Response:**
```json
{
  "status": "success",
  "changed": {"api_port": 3040},
  "secrets_written_to_env": [],
  "restart_required": true
}
```

---

### Chat

#### `POST /chat`
Deposits a line of the owner in [their chat](../architecture.md#the-owners-chat) and
waits for what she answers there. She may decide to say nothing — the attention gate and her own
`stay_silent` are both real outcomes — in which case `content` comes back empty
after at most `consciousness.correlation_timeout` seconds.

Speech is rendered by the consciousness itself, so the background output task is
a no-op while the brain is alive.

**Request:**
```json
{ "message": "Hello Bea!", "client_id": "m2x9-1-ab12cd" }
```

`client_id` is optional, at most 64 characters, and comes back on the `heard`
message of the event stream, so a page can tell its own bubble apart from a new
line.

> **Validation:** `message` must be between 1 and 4000 characters and must not be empty or whitespace-only. Leading/trailing whitespace is stripped automatically. A malformed request returns `422 Unprocessable Entity` with field-level error details.

**Response:**
```json
{
  "status": "success",
  "response": {
    "role": "assistant",
    "content": "Oh, you finally showed up.",
    "mood": "bored",
    "line_id": "0f7c…",
    "id": 412
  }
}
```

`content` never carries `<mood:…>` or `<do:…>` direction. `line_id` and `id` name
the line exactly as the `said` message of the event stream does, and `id` is its
row in `/history`: the answer and the stream arrive in no fixed order, so a page
shows one line by matching these, not the text. Both are missing when she said
nothing.

---

#### `POST /audio`
Sends a recording for transcription and response. The dashboard sends whatever
`MediaRecorder` produced (WebM, Ogg or MP4); the speech-to-text provider has to
accept it.

**Request:** `multipart/form-data`, field `file` = the recording, optional field
`client_id` as for `/chat`.

A take with no words in it, or one that is only her own recent speech coming back
through the microphone, is not perceived: `content` is empty, and so is
`user_transcript`.

**Response:**
```json
{
  "status": "success",
  "response": {
    "role": "assistant",
    "content": "...",
    "mood": "neutral",
    "user_transcript": "the transcribed text",
    "line_id": "0f7c…",
    "id": 413
  }
}
```

---

#### `POST /interrupt`
Immediately stops current speech and typing.

**Response:**
```json
{ "status": "success", "message": "Interrupted" }
```

---

#### `POST /companion/listening`
**Body:** `{ "active": true }`. Shows her listening face while the owner talks
into the dashboard, and puts back her resting face on `false`. It does nothing
while she is speaking or asleep, and lets go by itself after 60 seconds, so a
closed tab does not leave her listening.

---

#### `WS /companion/voice`
Her voice in a dashboard page, for the owner only. The handshake follows the
[web security rules](#who-may-call): the `Host` must be one the server
answers to, a foreign `Origin` is refused, and with sign-in on the page must be
signed in. A refusal closes with code `1008`.

Connecting changes nothing. A page takes her voice by sending `claim`, which the
dashboard does only from a click, once its audio context is running. The newest
claim wins and the previous page is told `released`. The output is chosen once
per line: a line never moves between sinks halfway, and a live call always wins.

**Brain → page.** Audio is the same framing as `/voice/ws`,
`[uint32 big-endian header length][header json][pcm]`, with mono signed-16
little-endian samples. The header is
`{ "type": "audio", "utterance_id", "seq", "sample_rate" }`. Control messages are
JSON text:

| type | payload | meaning |
|---|---|---|
| `claimed` | | this page now holds her voice |
| `released` | | it no longer does |
| `end` | `utterance_id` | the last piece of that line has been sent |
| `stop` | `utterance_id, ramp_ms` | fade out and stop; report `played_ms` |

**Page → brain**, JSON text:

| type | payload |
|---|---|
| `claim` / `release` | |
| `playback` | `utterance_id, played_ms, state` where state is `playing`, `done` or `stopped` |

Her mouth, captions and in-line direction follow these reports. If audio is
outstanding for 2 seconds with no progress, the page loses her voice and the line
finishes silently against the clock; it is not replayed on the speakers.

---

### Discord Endpoints

#### `POST /discord/chat`
Receives a text message from the Discord bot and **returns immediately**.

The message becomes a `CHAT` perception carrying
`conversation_key = "discord:<channelId>"` in the one frame of the single loop.
Bea answers on her own, through `send_message(platform="discord", …)` or
`react`, whenever she decides to. She may also decide not to.

**Request:**
```json
{
  "username": "alex",
  "message": "hello bea",
  "channelId": "123456789",
  "userId": "4711",
  "messageId": "987654321",
  "isDm": false,
  "mentioned": false,
  "replyToBot": true,
  "quotedAuthor": "Bea",
  "quotedText": "what are you all playing?",
  "images": [{ "url": "https://cdn.discordapp.com/…", "name": "shot.png" }]
}
```

`userId` is the stable identity behind the roster and the person cards;
`messageId` is what lets her reply to or react to that exact message.
`mentioned` and `replyToBot` say it was meant for her, and the two `quoted`
fields carry the message it replies to, which she reads in front of it.
`whitelisted` (default `true`) says whether the sender is already known, and up to
four `images` are fetched before the message is perceived when she can see
pictures on Discord.

> **Validation:** `username` at least 1 character, `message` 1–4000 and not
> whitespace-only. `422` on failure.

**Response:**
```json
{ "status": "perceived" }
```

---

#### `POST /discord/audio`
Receives a voice chunk from the bot's VoiceManager, transcribes it and deposits
a `VOICE` perception. It returns immediately: her voice reaches the call over
`/voice/ws`, whenever she decides to speak, which is what lets her open her
mouth without having been asked a question first.

**Request:** `multipart/form-data`
- `file` — WAV audio file
- `username` — Discord username
- `user_id` — stable Discord user id (optional, but it is the identity)
- `whitelisted` — whether the bot already knows this voice; a stranger arrives
  quieter instead of not arriving at all
- `listeners` — how many humans are in the call. At one, everything said is said
  to her and the attention gate stops rolling dice
- `ended_ms_ago` — how long before the upload the speaker stopped, for timing
- `early_id`, `follows` — the ids of a turn sent in pieces: `early_id` names a
  piece sent before the turn is over, `follows` the piece this one continues

**Response:** `{"status": "perceived", "transcript": "..."}`. A transcription
failure is `500`.

The perception bus coalesces a burst of chunks into a single batch, so two
people talking at once produce one turn and one answer.

---

#### `WS /voice/ws`
The push channel: her voice out, playback reports back. The bot connects on
start-up and reconnects on its own, so a brain restart does not leave her mute.
It carries her actual voice over TCP, so it presents the same per-process
`API_TOKEN` as the bot's command API, as an `Authorization: Bearer` header.

**Brain → bot.** Audio is one self-contained binary frame,
`[uint32 header length][header json][pcm]`, where the payload is 48 kHz stereo
signed-16 little-endian — exactly what Discord plays, so the bot never has to
decode or resample. Control messages are JSON text:

| type | payload | effect |
|---|---|---|
| `play` | `utterance_id, seq, last` + pcm | queue and start playing at the first chunk |
| `stop` | `utterance_id, ramp_ms` | fade out and stop; answers with `played_ms` |
| `duck` | `utterance_id, gain, ramp_ms` | turn her down without stopping her |
| `cancel` | `utterance_id` | stop accepting more; what is queued plays out |
| `calls` | `allowed` | whether she may be in a voice call |

**Bot → brain**, JSON text:

| type | payload | meaning |
|---|---|---|
| `joined` | `channel_id, listeners` | she is in a call — being dragged in counts |
| `members` | `listeners` | someone came or went |
| `left` | — | she is out of the call |
| `playback` | `utterance_id, played_ms, state` | how much of it the room actually got |
| `hearing` | `user_id, state` | somebody started talking (`start`), a turn of theirs was sent for transcription (`sent`), or they stopped (`end`) |

> `played_ms` is the point of the whole exchange. Without it she believes she
> said a whole sentence the room only half heard, and refers to it later.

---

#### `POST /voice/transcript`
Overheard speech: transcribes a snippet and deposits a `VOICE` perception
without waiting for anything. The attention gate decides whether it was worth
reacting to — she may answer a moment later on her own, or ignore it.

**Request:** `multipart/form-data`, with `file`, `username`, `user_id`,
`whitelisted`, `listeners`, `early_id` and `follows` as for `/discord/audio`.

**Response:**
```json
{ "status": "perceived", "transcript": "ok continue" }
```

`status` is `pending` while a turn sent in pieces is not whole yet, and `error`
(still `200`, with an `error` text) when the transcription fails.

#### `POST /voice/early`
The bot's verdict on a piece of a turn it sent early. Body
`{ "id": "…", "verdict": "more" | "end" | "drop" }`. Answers
`{ "status": "settled" }`, or `409` with no voice call.

---

### Her chat with the owner

#### `GET /history`
The owner's chat with her, oldest first and across days: what was typed or said to her
from the dashboard, and what she wrote back there. `limit` (50, up to 500) lines, the
last ones, or those before the line `before`.

**Response:**
```json
[
  { "id": 41, "session_id": "session_1700000000", "role": "user", "content": "[user] hi", "timestamp": "..." },
  { "id": 42, "session_id": "session_1700000000", "role": "assistant", "content": "oh, hi", "timestamp": "..." }
]
```

Her lines are returned without direction tags. What she said out loud to a call, to the
game or to nobody is not here: it is in the [day](#her-days).

---

### Her days

One day is everything that happened between one dream and the next, wherever it
happened ([how a day ends](../architecture.md#her-days)). Its id is the `session_id`
of its lines.

| Method | Path | |
|---|---|---|
| `GET` | `/days?limit=30&before=` | The newest first, up to 200. `before` is the `started_at` of the last one already seen |
| `GET` | `/days/{day_id}` | One day, with `page`, the diary entry she wrote about it, and `dream`, the id of the dream that went over it |
| `GET` | `/days/{day_id}/messages?room=&limit=100&before=&after=` | What was said and what happened, oldest first: the end of the day, or what comes before or after a line. `room` keeps one conversation |
| `PATCH` | `/days/{day_id}` | Renames it. Body `{ "title": "…" }` |
| `DELETE` | `/days/{day_id}` | Deletes the day and every line of it. What she learned from it is untouched. `409` for the day she is in |

`404` if there is no such day, `400` for an id that is not a plain file name.

---

### Memory

#### `POST /memory/save`
Writes a diary page for the day so far. `400` when the memory skill
does not exist; `{"status": "error", …}` when it is off or nothing was said yet.

---

### Events (Brain Activity)

#### `GET /events`
Returns the last N events from the `EventManager` buffer.

**Query param:** `?limit=50` (default 50)

**Response:** Array of event objects:
```json
[
  {
    "id": "uuid",
    "timestamp": 1700000000.0,
    "category": "output",
    "source": "llm",
    "message": "Oh you finally showed up.",
    "metadata": { "mood": "bored" },
    "turn": "4aec7b10c2d3"
  }
]
```

Event categories: `system`, `input`, `output`, `thought`, `skill`, `tool`, `error`.

Tool events, and the error for a turn nobody heard, carry `metadata.page`: `true`
when the turn was answering something said on the dashboard.

`turn` is the turn the event is part of, `""` outside of any. What a turn started
keeps its id after the turn is over. The last 400 events are kept.

Every turn is told at both ends by an event with `source: "attention"`:

| `metadata.phase` | With it |
|---|---|
| `reading` | `purpose` and `read`: what she is being shown, the strongest pull first. Sent again when something joins the turn halfway |
| `over` | `outcome` (`answered`, `acted`, `silent`, `unheard`, `failed`, `restarted`), `verdicts`, `ms`, `steps`, `tokens`, and `reason`, hers for saying nothing |

Each entry of `read` and `verdicts` has `perception` (the id the `input` event carries in
`metadata.perception`), `kind`, `surface`, `who`, `text` (cut at 200 characters), `ts`,
`priority` and `why`, the names of what gave it that priority. A verdict adds `reaction`
and `how`:

| `reaction` | `how` |
|---|---|
| `react` | `answered` where it was said, or `acted` on it |
| `note` | `overheard`: the answer there was for somebody who spoke to her. `passed`: read, and left |
| `drop` | `failed` with its turn, or `asleep`: an `over` with `outcome: "asleep"` and no `turn` |

#### `GET /events/stream`
The same events as server-sent events, `?backlog=50` first.

It also carries named `talk` messages (`event: talk`): the owner's chat with her
while it happens. They are sent to whoever is connected and kept nowhere, so they are
absent from `/events`, never replayed, and may be dropped for a client that falls
behind. Each has a `phase`:

| phase | payload | meaning |
|---|---|---|
| `heard` | `id, text, spoken, ts, client_id?` | the owner said something |
| `writing` | `line_id, text, mood` | her line so far, without direction tags |
| `said` | `line_id, id, text, mood, route, ts` | the line she settled on; `id` is its history row |
| `voiced` | `line_id, voiced` | whether any sound came of it |
| `cut` | `line_id, heard` | interrupted: the part that reached the room. `voiced`, `cut` and `dropped` also come for lines said elsewhere: one whose `line_id` was never `writing` or `said` is not in this chat |
| `dropped` | `line_id` | a line she never said |

---

### Skills

#### `GET /skills`
Returns the skills that can be switched on and off, keyed by name (`speak`,
`discord`, `telegram`, `twitch`, `youtube`, `donations`, `monologue`, `minecraft`,
`memory`, `social_memory`, `dream`, `web`, `screen`, `director`):

```json
{
  "memory":    { "enabled": true,  "active": true,  "config": { "db_path": "data/bea.db", "..." } },
  "discord":   { "enabled": false, "active": false, "config": { "token": "", "..." } },
  "minecraft": { "enabled": false, "active": false, "config": { "server_url": "ws://localhost:8080", "..." } },
  "monologue": { "enabled": false, "active": false, "config": { "idle_after": 240.0, "..." } }
}
```

Each entry has:
- `enabled` — whether the skill is configured to run
- `active` — whether the skill is currently running
- `config` — the skill's config block from `config.json`, secrets masked

---

#### `POST /skills/{name}/toggle`
Toggles a skill on or off.

**Query parameter:** `?enable=true` or `?enable=false`

```
POST /skills/discord/toggle?enable=true
```

**Response:**
```json
{ "status": "success", "enabled": true }
```

`404` for a name that is not a skill.

---

### Persona & onboarding

Who she is. The two calls that ask a model write nothing: what they return is
saved with `PUT /persona`. Both use the **mind**'s model, since the character is
the one text every answer depends on.

#### `GET /persona`
`{ name, pronouns, role, owner, trigger_words, soul, customised, … }`: who she
is, the text of her soul file, and whether that text differs from the shipped
one.

#### `PUT /persona`
Writes any of `name`, `pronouns`, `role`, `owner`, `soul` and `trigger_words`,
then reloads. The previous soul is kept as `.bak`. `422` for an unknown field,
an empty name, or a `role` or `owner` that is too long (600 and 60 characters);
`413` for an over-long soul. The whole payload is validated before anything is
written.

#### `GET /onboarding`
`{ questions, needed }`: the onboarding questions, and whether the dashboard
should still ask them.

#### `POST /onboarding/draft`
Body: the answers, keyed by question; only `name` is required (`422` without
it). Returns `{ name, soul, problem }`. `problem` is empty, or says why the
model could not write the persona, and `soul` is then only the answers in order.

#### `POST /persona/refine`
Body: `{ "soul", "instruction", "name" }`. Returns `{ soul }`, the same character
with what was asked changed. `502` when the model fails or answers with something
unusable.

#### `POST /onboarding/skip`
Marks onboarding as done.

---

### The first run

What the welcome page calls. `src/web/routers/welcome.py`.
Not under `/welcome`: that is the address of the page, and an endpoint there would
answer a refresh with JSON.

#### `GET /first-run`
`{ needed, provider, language, owner, languages, providers, local_models }`.
`needed` is true while she has no model to think with. `local_models` lists what an
Ollama on this machine offers, `null` without one.

#### `GET /first-run/local`
`{ models }`: the same list, asked again.

#### `POST /first-run/you`
`{ language, owner? }`. Sets the language of her voice and ears with it, and starts
downloading a body when she has none.

#### `POST /first-run/mind`
`{ provider, key?, model?, base_url? }`. Tries the key by using it, and keeps it only
if it works: `{ ok, message, ... }`, with a reason written for the person who typed it.

#### `GET /first-run/ears` · `POST /first-run/ears`
The transcriber that would run on this machine for her language and its size, and
downloading it and switching to it (`202`).

### Her process

#### `GET /system`
What this installation can do: whether she can restart herself, and whether she has
an icon or could make one.

#### `POST /system/restart` · `POST /system/stop`
`202`, then she leaves through her ordinary shutdown. A restart answers `409` where
nothing would start her again.

#### `POST /system/icon`
Makes her icon and the `bea` command, for an install older than them.

### Connecting Discord

#### `GET /discord/setup`
`{ has_token, enabled, state, trouble, bot, servers, can_hear }`. `state` is `off`,
`preparing`, `starting`, `online` or `failed`; `trouble` says why in plain words.
`bot` carries her name there and the link that invites her.

#### `POST /discord/setup`
`{ token }`. Checks it with Discord, turns on **Message Content Intent** if it is
off, stores the token in `.env`, makes the bot's owner her admin when there is none
and turns the skill on. `{ ok: false, message }` when Discord refuses it.

### Presets

What she is used for. A preset sets the skill switches once and is not remembered:
everything it set stays editable. See [her voice](../skills/speak.md#presets).

#### `GET /presets`

```json
{
  "presets": [{ "key": "player", "label": "Minecraft player", "blurb": "...",
                "voices": [{ "key": "none", "label": "Never, only in writing" }],
                "on": ["minecraft"], "off": ["discord"] }],
  "current": { "key": "player", "voice": "none" },
  "where": [{ "key": "speak", "where": "Voice", "what": "Never talks out loud" }],
  "warnings": [{ "key": "discord", "text": "..." }],
  "role": "You are a player on a Minecraft server..."
}
```

`current` is the preset the switches happen to add up to, or `null`. `role` is
written through `PUT /persona`.

#### `POST /presets/{key}`

**Body:** `{ "voice": "none" }`, one of the preset's `voices`; empty takes the
first. Answers like `GET /presets`. An unknown preset is a `404`, a voice it does
not offer a `422`.

---

### Stream Plan

What the owner wants Bea to get done on this stream. Every endpoint returns the
whole plan, so the dashboard never has to guess what the server holds:

```json
{
  "directive": "today you play minecraft on the survival server",
  "objectives": [
    { "id": 1, "text": "build a base", "detail": "", "status": "todo",
      "outcome": "", "position": 1, "created_at": 0.0, "updated_at": 0.0 }
  ]
}
```

`status` is one of `todo`, `doing`, `done`, `dropped`. The `id` is also the
number Bea passes to `objective_done`.

#### `GET /plan`
Returns the current plan.

#### `POST /plan/directive`
Sets the headline. Body: `{ "text": "..." }` (empty clears it).

#### `POST /plan/objectives`
Adds an objective. Body: `{ "text": "...", "detail": "..." }`. Blank text is a
`422`.

#### `PATCH /plan/objectives/{id}`
Updates one objective. Body may carry any of `text`, `detail`, `status`,
`outcome`. An unknown status is a `422`; an unknown id is a `404`.

#### `DELETE /plan/objectives/{id}`
Removes an objective. Unknown id is a `404`.

#### `POST /plan/order`
Reorders the list. Body: `{ "ids": [3, 1, 2] }`.

#### `POST /plan/reset`
Clears the headline and every objective — a new stream from nothing.

---

### Director

The owner's side of the [director](../skills/director.md). All three are owner only: the
bot's token does not open them, and nothing she can call reaches them.

The prediction waiting for a yes is `payout` in [`GET /overview`](#get-overview):

```json
{
  "prediction_id": "bc637af0-…", "question": "Will I live?",
  "outcome_id": "73085848-…", "outcome": "No",
  "asked_at": 1700000000.0, "active": true, "points": 1000,
  "outcomes": [ { "id": "73085848-…", "title": "No", "points": 900, "people": 3 } ]
}
```

`active` is whether the skill is on. `points` is `null`, and `outcomes` empty, until
Twitch has said how the prediction is doing.

#### `POST /director/payout/confirm`
Pays the points on Twitch. **Body:** `{ "prediction_id": "…", "outcome_id": "…" }`, the
ones that were on the screen. Answers `{ "status": "success" }` once they are paid.

`409` when this call did not lead to a payment, with the reason in `detail`: nothing is waiting, she
has named another winner since, it is being paid already, it was closed on Twitch, the
skill is off, or Twitch refused or did not answer. Only in that last case may the points
have been paid: the question stays until Twitch says.

#### `POST /director/payout/refuse`
Pays nobody and forgets the question. The prediction stays open on Twitch. Same body
and the same `409`, but it works with the skill off too.

#### `GET /director/scenes`
`{ "connected": true, "scenes": ["Game", "BRB"], "on_air": "Game" }`, read from OBS now,
whether the skill is on or not. `connected` is `false`, and the list empty, when OBS cannot be read.

---

### Minecraft

#### `POST /minecraft/ask`

Asks her, right now, to say what she is up to in the game, standing still or
not — off the clock, and pushing the next automatic word back so she does not
answer twice in a row.

`409` when the skill is not active: a button that silently does nothing is worse
than one that says why.

```json
{ "status": "asked" }
```

#### `GET /minecraft/now`

What she is doing in the game: the action in her hands and its arguments, how
long it has been going, the progress it last reported, and the last one she
finished. The same things her own frame carries.

```json
{ "active": true, "connected": true, "mod_version": "3.2.1+26.2",
  "doing": "find_block(block=log, count=16)", "elapsed": 41.2,
  "progress": "", "last": "craft_item: SUCCESS: crafted 1 wooden_axe …" }
```

#### `POST /minecraft/stop`

Puts her hands down: the mod's `stop_moving`. The action it stops reaches her as
interrupted. Answers `{ "status": "stopped", "detail": … }`; `409` when she is
not in the game.

#### `WS /minecraft/console`

The dashboard console. The server opens its own socket to the mod at
`skills.minecraft.server_url` and relays text frames both ways unchanged:
actions out, game state and answers back. So the console works from any machine
that can open the dashboard, not only the one beside the game. Owner-only, like
every socket. Closes with `1011` when the mod cannot be reached.

---

### Overview

#### `GET /overview`

Everything the home screen needs in one request, so the dashboard does not fan
out to six endpoints on load.

```json
{
  "status": { "is_speaking": false, "is_sleeping": false, "active_skills": [],
              "session_id": "session_1750000000", "uptime": 1832.4 },
  "day": { "id": "session_1750000000", "title": "", "started_at": 1750000000.0, "messages": 12 },
  "plan": { "directive": "…", "total": 4, "closed": 1,
            "counts": { "todo": 2, "doing": 1, "done": 1, "dropped": 0 },
            "objectives": [ … ] },
  "skills": [ { "name": "memory", "enabled": true, "active": true } ],
  "memory": { "people": 3, "roster": 41, "memories": 512,
              "hot_facts": 2, "self_facts": 9, "rag_ready": true },
  "dream": { "last_night": "2026-09-20" },
  "lines_said": 100,
  "payout": null,
  "engine": { "llm_provider": "openrouter", "model": "…", "tts_provider": "kokoro",
              "stt_provider": "groq", "stt": { "provider": "groq", "loaded": true },
              "language": "en", "obs_connected": false },
  "context": { "enabled": true, "version": 3, "total_tokens": 41200,
              "max_tokens": 150000, "trigger_tokens": 120000,
              "hot_tokens": 30000,
              "needs_handoff": false, "over_max": false,
              "handoff_enabled": true, "handoff_running": false,
              "handoff_swaps": 1, "continuity_chars": 812 },
  "call_speed": { "turns": 14, "first_sound_ms": 1620,
                  "stages": [ { "stage": "stt", "label": "hearing", "ms": 1150, "slow": true } ],
                  "slow": [ { "stage": "stt", "label": "hearing", "ms": 1150,
                              "advice": "Local whisper is running on the CPU. …" } ] }
}
```

`payout` is the prediction [waiting to be confirmed](#director), or `null`.

`dream.last_night` is the date of the last consolidation pass, `""` before
the first one.

`lines_said` is how many things she has ever said, on any platform, counted up to
100. The dashboard waits for ten before it asks for a GitHub star.

`call_speed` reads the stopwatch of the last 20 Discord call turns
(`src/core/skills/voice/speed.py`): the p50 of each stage and of her first
sound, and every stage past its limit (hearing 700 ms, voice 500 ms,
thinking 1000 ms) with what to change, worded for the provider in use. It is
`{"turns": 0}` before the first call turn, or with no Discord voice.

#### `GET /context`
The sliding window, live: `version`, the budget (`total_tokens`, `max_tokens`,
`trigger_tokens`, `hot_tokens`, `needs_handoff`, `over_max`,
`valve_evicted_tokens`), the handoff state (`handoff_enabled`,
`handoff_running`, `handoff_swaps`) and the continuity prose (`last_prose`,
`continuity_chars`), under `enabled: true`. `{"enabled": false}` before the mind
starts. `max_tokens` is the ceiling from Settings.

#### `POST /dream/run`
Puts her to sleep, runs a consolidation pass and wakes her. Answers when the pass
is over: `{ "status": "success" | "error", "result": {…} }`.

#### `POST /dream/wake`
Wakes her before the pass is over. `{ "status": "success", "is_sleeping": false }`.

---

### What she spends

#### `GET /usage?hours=24`
Tokens spent in the last `hours` (1 to 768), one row per hour, purpose and
model. `hour` is when it began, in unix seconds, and hours with no calls have no
row. Days are left to the caller, which knows the timezone.

```json
{
  "now": 1767225600.0,
  "rows": [
    {
      "hour": 1767222000, "purpose": "discord", "model": "some/model", "calls": 12,
      "prompt_tokens": 84000, "cached_tokens": 71000,
      "completion_tokens": 900, "reasoning_tokens": 0,
      "instructions_tokens": 9000, "tools_tokens": 14000, "briefing_tokens": 3000,
      "cost": 0.0184, "priced_calls": 12
    }
  ]
}
```

`purpose` is one of `call`, `dashboard`, `discord`, `telegram`, `twitch`, `youtube`,
`minecraft`, `screen`, `director`, `donation`, `initiative`, `web`, `dream`, `people`, `handoff`,
`upkeep` or `other`. `cached_tokens` are part of `prompt_tokens`. A provider
that reports no usage leaves its calls counted with zero tokens.

`instructions_tokens`, `tools_tokens` and `briefing_tokens` split the prompt by
what filled it; the rest of `prompt_tokens` is the conversation. They are
estimated from the length of each part, since providers report only the total.

`cost` is what OpenRouter charged, in dollars, and `priced_calls` is how many of
the `calls` it covers. Other providers do not report a price, so their calls are
in `calls` and not in `priced_calls`. With your own provider key on OpenRouter,
`cost` includes what that provider charged.

#### `GET /usage/jobs?since=…&purpose=&order=cost&limit=30`
What the tokens went on, one job at a time: a turn, a dream, a page read. `since`
is in unix seconds, `order` is `cost` (the dearest first, by tokens where no
price is known) or `latest`, `limit` goes up to 200. Each
job carries the fields above plus `id`, `at`, `about` (the start of what set it
off) and `did` (the tools it used). Jobs are kept for 32 days.

### Her dreams

#### `GET /dreams?limit=30&before=…`
Every dream on record, newest first. `before` is an id: only older ones come
back. `limit` goes up to 100.

```json
{ "dreams": [ {
    "id": 12, "started_at": 1750000000.0, "ended_at": 1750000094.2,
    "trigger": "night", "reason": "", "status": "done", "error": "",
    "titles": ["A patch night"],
    "counts": { "sittings": 1, "failed": 0, "people": 2, "facts": 3,
                "self_facts": 1, "hot_facts": 1, "recaps": 2, "pages": 1,
                "matters": 1 }
} ] }
```

In `counts`, `sittings` is how many days she went over. `trigger` is `night`, `herself` (she used `go_to_sleep`, and `reason` may say
why), `asked` (the dashboard) or `late` (she made up for a night she was off). `status` is `running`, `done`, `failed`,
`woken` (by the owner, before it was over) or `interrupted` (the engine stopped).

#### `GET /dreams/{id}`
One dream, with `steps` on top: `id`, `at`, `kind`, `line` and `data`. The kinds
are listed in [the dream skill](../skills/dream.md#the-record-of-a-dream). `404`
for an id that does not exist.

### What she remembers

#### `GET /memory/overview`
The `memory` block of `GET /overview`, on its own.

#### `GET /memory/people`
Every person card: names, identities, the facts she keeps, her attitude toward
them, and why they were promoted. `mood` is how she stands with them lately, in
words, and `mood_why` the line that did it.

#### `GET /memory/roster?limit=60`
Every identity she has seen, newest first, with message and session tallies.
`limit` goes up to 500. Most of these never earn a card.

#### `GET /memory/self`
Her self-lore (`facts`, each `{id, text, created_at}`), her `profile`, and the
`hot_facts` that are true right now and decay on their own (each with its `id`).

#### `GET /memory/search?q=…&k=8`
The same semantic recall she runs on herself, returned split:

```json
{ "facts": [ { "id": 7, "text": "…", "who": "alex", "source": "person",
               "similarity": 0.82, "created_at": 1750000000,
               "scope": "diary", "scope_key": "…" } ],
  "hers":  [ … ] }
```

`facts` is what people told her; `hers` is what she said herself. They are kept
apart deliberately — her persona invents on purpose, and her own output must
never come back as though it were true. `scope` names where the memory lives
(`diary`, `conversation`, `person`, `note`), `scope_key` which page, thread or person
it belongs to. `400` when the memory skill is off.

#### `GET /memory/browse?scope=diary&limit=20`
The latest entries of one scope, newest first, without a semantic query.
`scope` is one of `diary` (one page per day), `conversation` (one recap
per thread), `person` (one note per person met), `note` (what she wrote down
on purpose) or `matter` (how something open with a person ended). Recall finds "what was
said about x"; this is "what is written down at all" — what the diary screen
reads. Anything else is a `400`. Each entry carries its `id`, as recall does.

### Correcting what she remembers

Everything she writes down on her own can be corrected or taken back. Rows are
addressed by id, never by their text. A missing row is a `404`, an empty text a
`422`, and anything touching the notebook while the memory skill is off a `400`.
What the owner writes is marked `owner` (`source` on facts and live facts, `tags`
on memories), so it can be told apart from what she worked out herself. The
logic lives in `src/core/memory/curation.py`.

| Method and path | What it does |
|---|---|
| `POST /memory/people/merge` | `{into, others, aliases}`: these cards are one person. Folds them and keeps every name; answers `{person_id, name, names}` |
| `GET /memory/people/{id}` | Everything about one person: the card, `fact_rows` with ids, every account with its tally, the `notes` written about them, the `mentions` of any of their names in diary pages and recaps, their latest `messages` from every account, and the `agenda` about them |
| `PATCH /memory/people/{id}` | `name`, `attitude`, `reason`, `warmth` (-1 to 1, set rather than nudged; it still fades) |
| `DELETE /memory/people/{id}` | The card goes; its accounts stay on the roster as strangers, unmarked, so they can earn a fresh card |
| `POST /memory/people/{id}/facts` · `PATCH`/`DELETE …/facts/{fact_id}` | Add, rewrite or remove one fact. A rewrite that repeats another fact folds into it |
| `PUT /memory/people/{id}/facts/{fact_id}/ended` | `{ended}`: it is not true any more, or it is after all. In `fact_rows`, `ended_at` is 0 while it is true and `replaced_by` is the fact that took its place |
| `DELETE /memory/people/{id}/accounts?identity=…` | Take an account off the wrong card (its tally stays). An alias (`named:`) is forgotten |
| `POST /memory/roster/noticed` | `{identity, noticed}` |
| `POST /memory/roster/forget` | `{identity}`: the tally and every memory about or by them. Answers how many memories went |
| `GET /memory/entries?scope=&q=&source=&limit=&offset=` | The notebook, a page at a time, filtered by plain text: `{total, items, by_scope}` |
| `POST /memory/entries` | `{scope, text, who}`: write something down by hand, in any scope but `moment`, `event` and `matter`. `status: "duplicate"` when it was already there |
| `PATCH /memory/entries/{id}` | Rewrite one memory: stored as a new row (so it is embedded again) with the old date, scope and author; answers the new `id` |
| `PUT /memory/entries/{id}/star` | `{starred}`: this one matters, or it is one like the others |
| `DELETE /memory/entries/{id}` | Forget one memory, vector included |
| `POST /memory/self/facts` · `PATCH`/`DELETE /memory/self/facts/{id}` | Her self-lore |
| `PUT /memory/self/profile` · `DELETE /memory/self/profile?key=` | `{key, value}`; an empty value removes the key |
| `POST /memory/self/hot` · `DELETE /memory/self/hot/{id}` | `{text, hours}`: something true for a while |
| `GET /memory/agenda` | Her intentions: `{pending, done}`, each with the person's name |
| `POST /memory/agenda` · `PATCH`/`DELETE /memory/agenda/{id}` | `{note, due_ts, person_id?, conversation_key?, repeat?}`; a patch takes `note`, `due_ts`, `done`, `repeat`. `repeat` is `daily`, `weekdays`, `weekly` or empty |
| `GET /memory/events` | What has a day: `{ahead, over, past}`, each with `id`, `what`, `when`, `starts_at`, `ends_at`, `all_day`, `when_text`, `place`, `status`, `outcome`, `every_year`, `people`, `person_ids`, `source`, `created_at` |
| `POST /memory/events` · `PUT`/`DELETE /memory/events/{id}` | `{what, starts_at, ends_at, all_day, when_text, place, people, every_year, status, outcome}`. `status` is `planned`, `done` or `called_off`. Answers with the lists |
| `GET /memory/model` | The embedding models to choose between (`id`, `size_mb`, `default`, `here`, `current`) and how a change is going: `job.state` is `idle`, `downloading`, `loading`, `waiting` (for a dream or a turn to end), `reading`, `done` or `failed`, with `percent`, `read` and `total`. `stale` is true while her memories were read by another model than the one she is on |
| `POST /memory/model` | `{model}`: changes it while she runs. She stands still while it reads everything (`is_moving_memory` in `GET /status`). `409` when a change is going on, `422` for a model that is not one of them |
| `GET /memory/matters` | What is still open with people, the latest to move first: `id`, `person_id`, `person`, `what`, `why`, `settles`, `quote`, `conversation_key`, `private`, `opened_at`, `updated_at` |
| `POST /memory/matters/{id}/close` | Closes one by hand and answers with the list. She keeps no memory of how it ended |
| `GET /memory/window` | Her working memory: the live context window line by line, its token budget, and the prose carried over from the last window |

Every write on a person, her self-lore or the agenda answers with the whole
updated object, so the dashboard never has to guess what is stored.

---

### Secrets and probes

#### `GET /secrets`
Which secrets are set, never their values:

```json
{ "openrouter_key": true, "openai_key": false, "discord.token": true }
```

#### `POST /test/stt`
**Body:** multipart `file`, a recording. What her ears make of it, without telling
her: `{ ok, transcript, ms, provider, error }`.

#### `POST /test/llm` · `/test/tts` · `/test/obs` · `/test/vts`
Each returns `{ "ok": bool, "message": str, "detail": str }`. The LLM probe asks
for one word and reports the round trip, the TTS probe renders a line without
playing it, the OBS probe reconnects, and the VTube Studio probe reports how many
expressions and hotkeys the loaded model has.

#### `GET /vts/model`
The expressions and hotkeys of the model VTube Studio has loaded, so the
dashboard offers them as a list.

#### `GET /audio/devices`
Output devices as `{ id, name, channels, latency_ms, default }`. `name` is what
`audio_device` stores; `id` is only today's position. `latency_ms` is the
device's own delay as PortAudio reports it, and `default` marks the system
default output. Returns `[]` if `sounddevice` cannot enumerate them.

---

### Health

#### `GET /health`
A liveness check, open to anyone.

**Response:**
```json
{ "status": "ok", "brain": true }
```

`brain` is `false` until the engine behind the server exists.

---

### Updating

Implemented in `src/web/routers/updates.py`, mounted before the SPA catch-all. See
**[Updating](../updating.md)** for the merge semantics these endpoints expose.

#### `GET /update`
Everything the update screens need, in one request. Server-side cached for 30
minutes; `?force=true` refetches.

**Response:**
```json
{
  "supported": true, "available": true, "reason": "",
  "behind": 3, "current": "4523164a", "latest": "96f7125b", "version": "2.6.0",
  "latest_version": "", "command": "",
  "commits": [ { "sha": "96f7125b", "subject": "…", "author": "…", "date": "2026-09-10" } ],
  "reviews": [ { "name": "operating.md", "path": "data/prompts/operating.md" } ],
  "can_apply": true, "needs_password": false, "busy": false, "run": null
}
```

`supported` is false with a populated `reason` when the updater itself is missing
or `updates.check` is switched off. A check that could not reach the remote keeps
`supported` true and says why in `reason`.

In a Docker container there is no git to ask. The version published on `main` is
compared with the running one: `latest_version` holds it, `command` is what to run
[on the host](../updating.md#in-docker), `available` says whether it is newer, and
`can_apply` is always false. `behind`, `current`, `latest` and `commits` stay
empty. When the check fails, `latest_version` is empty and `reason` says why.

`reviews` lists prompts carrying a `.new` — an unresolved conflict from an
earlier run.

#### `POST /update/check`
Forces a fetch and returns the same payload.

#### `POST /update/apply` → `202`
Starts the run on a worker thread and returns the initial step list. `409` while
one is in flight, `403` when `updates.allow_web_apply` is false or she runs in
Docker.

> This endpoint runs `git`, `uv sync` and `npm ci`, which is to say it
> executes code. On an exposed server it answers `403` unless the machine's
> environment has `BEA_ALLOW_REMOTE_UPDATE=1`, and then wants
> `{"password": "..."}` in the body; `GET /update` reports `needs_password`.
> `POST /update/reviews/{name}` follows the same password rule. Both are owner
> only, the run refuses to touch any tracked file modified outside
> `data/prompts/`, and `updates.allow_web_apply` closes this endpoint entirely.

#### `GET /update/run`
Progress while it runs, the finished report afterwards.

```json
{
  "state": "done",
  "steps": [ { "id": "reconcile", "label": "Putting your edits back",
               "status": "done", "detail": "1 file(s) need your eyes" } ],
  "report": {
    "status": "updated", "ok": true, "headline": "Updated — some prompts need a look",
    "prompts": [ { "name": "operating.md", "state": "conflict",
                   "detail": "your edits and the new version touch the same lines",
                   "needs_review": true } ],
    "backup": "20260911-104500", "restart_required": true, "needs_review": 1
  }
}
```

`report.status` is one of `updated`, `up-to-date`, `blocked`, `failed`. A
`blocked` report carries `blocked_paths`. `restart_required` means the new code
is on disk and the running process is still on the old one.

#### `GET /update/reviews`
`{ "reviews": [ { "name", "path" } ] }`.

#### `GET /update/reviews/{name}` · `POST /update/reviews/{name}`

`GET` returns `{ "mine": "…", "theirs": "…" }` for the diff view. `POST` takes
`{"choice": "mine" | "theirs"}`, advances that file's recorded base, deletes the
`.new` and reloads the config so the decision is live without a restart. It
answers `{ resolved, reviews }`.

`{name}` is matched against the flagged list rather than joined onto a path, so
a name from the browser never addresses a file the updater did not itself
report.

---

### Diagnostics

#### `GET /doctor` · `POST /doctor/run` → `202`

The checks behind `bea --doctor`, in `src/web/routers/health.py`. `POST` starts the run
as an asyncio task; `GET` returns findings as they land, then a verdict.

```json
{
  "state": "done", "total": 20,
  "findings": [ { "title": "The mind", "ok": false, "detail": "…",
                  "fix": "…", "blocking": true, "stops": true } ],
  "verdict": { "level": "blocked", "headline": "The mind is in the way",
               "detail": "16 check(s) below it never ran.",
               "blocking": ["The mind"], "warnings": [] }
}
```

The sequence stops at the first blocking failure, so `findings` is shorter than
`total` on a `blocked` verdict and the checks that never ran must not be read as
passes. `verdict.level` is `ok`, `warning` or `blocked`. `409` when a run is
already going. It is never triggered automatically:
the checks build a voice, transcribe a line and call the mind.

---

### Donations

#### `POST /webhook/donation`
The address a donation provider, or a relay for it, posts to. The caller proves
itself with the donation secret, as the header `X-Bea-Secret` or the query
parameter `?secret=`. With no secret set it is refused on an exposed server; on a
local one it is open to callers that send `X-Bea-Request: 1`.

```json
{ "name": "someone", "amount": 5.0, "currency": "EUR", "message": "hi",
  "platform": "donation", "donorId": null, "eventId": null }
```

Only `amount` is required. Answers `{"status": "perceived"}`, or `"duplicate"`
for an `eventId` already seen; `503` when donations are off; `401` for a wrong
secret. See [donations](../skills/donations.md).

---

### Skill logs

#### `GET /skills/logs`
The events among the last 100 whose category is `skill`, `thought` or `error`,
reshaped:

```json
[
  { "timestamp": 1700000000.0, "skill": "monologue", "message": "…" }
]
```

`skill` is the event's `source`. `GET /events` carries the same with more detail.

---

### The stage

What the OBS browser source reads, and what the dashboard asks about the avatar.
`/stage` is public; `/stage/config`, `/stage/model`, `/stage/clips`,
`/stage/stream` and `/stage/preview` take the owner's session or the stage
cookie; `/stage/moods` and everything under `/stage/library` are owner only. None
of them carries a secret.

#### `GET /stage`
The page to point an OBS **Browser Source** at. `404` with "run `uv run bea --install-node`"
when the frontend has not been built. `?view=companion` is the dashboard's frame:
it draws the body named by `companion_body` and no caption.

#### `GET /stage/stream`
Server-sent events for the browser source. **One snapshot first**, then patches:

```
data: {"type": "snapshot", "mood": "angry", "state": "talking", "caption": "..."}
data: {"type": "patch", "envelope": [0.02, 0.31, ...], "envelope_fps": 30}
```

Deliberately no backlog. OBS reloads a browser source whenever it is toggled,
and replaying what already happened would have her act out the last minute of
the stream again.

#### `GET /stage/config`
What the page needs to draw her: the two backends, the shot, the lip sync rate
and the caption's typography. `companion_body` is `model`, `png` or `none`: what
the companion screen can draw. Never a key, a token or a password.

#### `GET /stage/model`
The configured `.vrm`. `404` when none is set, or when what it names is not a
`.vrm` on disk. `GET /stage/preview` likewise serves only real images and clips.
Asked for as `?v=<model_id>` with the id `/stage/config` gives, the answer is
`Cache-Control: private, max-age=31536000, immutable`: the id changes with the
file, so the browser downloads the model once instead of on every page load.
Any other `v`, or none, is `no-store`.

#### `GET /stage/clips` · `GET /stage/clips/{name}`
The clips installed, as `[{"name": "idle_loop", "role": "base"}, {"name": "wave", "role": "gesture"}]`,
and one clip file each, `.vrma` or a Mixamo `.fbx` (the `.vrma` when both exist).
`base` is a clip named by `idle_clip` or `state_clips`: it
loops under her and is never offered to `<do:…>`. A name that would walk out of
the clips folder is a `404`.

#### `GET /stage/moods`
Every mood's expression weights (`weights_for`), so the dashboard's preview can
wear a mood without the engine.

#### `GET /stage/library`
`{ models, catalog, clips, models_dir, clips_dir, upload_limit }`. A model is
`{ id, file, name, authors, vrm, size, licence, credit, emotions, warnings,
has_thumbnail, version, active, external }`; `id` is its file name in
`models_dir`, or `external` for a configured model outside it. A catalog entry
carries `installed` and, while one runs, its `download`. A clip is
`{ name, file, size, role, duration, bones, drives_gaze }`.

#### `POST /stage/library/download` · `GET /stage/library/downloads`
**Body:** `{ "id": "avatar-sample-b" }`. Starts fetching a catalog entry on a
thread and answers `202` at once; `404` for an unknown id, `409` while that entry
is already downloading. `downloads` maps each id to
`{ state: running|done|failed, written, total, error }`.

#### `GET /stage/library/models/{id}/thumbnail` · `GET /stage/library/models/{id}/file`
The picture the model embeds, and the `.vrm` itself for the preview. Only ids
the library lists; anything else is a `404`.

#### `POST /stage/library/select`
**Body:** `{ "id": "AvatarSample_B.vrm" }`. Saves `stage.model_path` and rebuilds
the stage alone. Returns `{ model_path }`.

#### `POST /stage/library/models/upload?name=…` · `POST /stage/library/clips/upload?name=…`
The file is the request body. `201` with `{ file }`; `409` if that name exists,
`413` over 200 MB, `422` if it is not a VRM, a VRM animation or, for clips, a
binary FBX.

#### `DELETE /stage/library/models/{id}`
Deletes a model from `models_dir`. `409` for the model on stage or one outside
the folder.

#### `GET /stage/preview`
**Query:** `mood`, `state` (`idle` by default). One avatar image, for the
preview in the dashboard. Only paths that appear in `avatar_map` are served —
anything else is a `404`, so the endpoint cannot be used to read the disk.

---

## Frontend Static Serving

Two entry points are built from `src/web/frontend`: `index.html` (the dashboard)
and `stage.html` (the OBS browser source). They are separate bundles — the stage
does not carry React, the router or the dashboard, and three.js is loaded only
when the 3D backend is chosen.

`dist/assets/` is mounted as a `StaticFiles` route at `/assets`. Everything else
falls through to a catch-all `GET /{full_path}` (paths under `api/` are `404`),
which serves a **real file** if
one exists under `dist/` (the favicon, `stage.html`) and otherwise returns
`dist/index.html` so the SPA can route it.

[Frontend Documentation →](frontend.md)
