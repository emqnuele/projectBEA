# Threat model: the dashboard on the internet

This is the design the web security work is built and reviewed against. The goal
is that the owner can put the control room on a public HTTPS address and use it
remotely, with no way for anyone else to read a key, read her memory, drive her
or run code on the host.

It has two halves. Sections 3 to 5 audit the code **as it was before** the
mitigations existed; they are kept because they say why each one is there.
Section 6 is the design the code follows now, section 7 names the test that holds
each mitigation, and section 8 is what stays open. To deploy her, read
[putting her online](online.md). Paths are relative to the repository root;
`routers/` means `src/web/routers/`.

How claims were checked:

- **run**: reproduced against the real FastAPI app with a stand-in brain, planted
  canary secrets and a scratch working directory, no frontend build, FastAPI
  0.141.1, Starlette 1.6.0, uvicorn 0.52.4.
- **read**: established from the code only.
- **unverified**: depends on something outside this repository or not exercised.

When audited, nothing in the brain API authenticated a request except the voice
WebSocket (`routers/voice.py`) and the optional donation secret
(`src/core/skills/donation/surface.py`).

**Since the account.** Sign-in is now asked of every install, local ones
included, with a username and a password. Where this document says "auth on" it
means what the code calls *exposed*: reachable from another machine, published,
or `auth: on`. A local install differs from it in four ways: the account is
created on the first visit without a setup code, the OBS stage is readable
without a key, the donation secret is optional, and updating asks for no second
password. The current rules are in the [web API](../web/api.md#who-may-call).

## 1. Assets

| Asset | Where it lives | Notes |
| --- | --- | --- |
| Provider API keys | `.env`, process environment, `BrainConfig` fields | map in `src/core/config.py:24` (`SECRET_ENV_VARS`); `SECRET_KEYS`, `SECRET_SKILL_FIELDS` are derived from it; written by `src/core/secrets.py` |
| Discord, Telegram, Twitch tokens | same | `discord.token`, `telegram.token`, `twitch.oauth_token` |
| Web search keys | same | `web.brave_api_key`, `web.tavily_api_key` |
| OBS password | `config.json`, in clear | `src/core/config.py:136`; **not** in `SECRET_ENV_VARS`. `.env.example` lists `OBS_PASSWORD` but no code reads it |
| Donation shared secret | `DONATION_SECRET` or `skills.donations.secret` | not in `SECRET_ENV_VARS` |
| Credentials inside URLs | `*_base_url`, `skills.web.searxng_url` | stored and returned like any other setting |
| `config.json` | working directory | persona, ids, hosts, paths, which providers are used |
| Her memory | `data/bea.db` (+ `-wal`, `-shm`) | conversations, people cards, roster, self facts, plan, diary |
| Turn logs | `data/turns/` | whole turns, prompts included (`src/core/mind/turnlog.py`) |
| Update backups | `data/.backups/<stamp>/` | **contain copies of `.env`**, `config.json` and the database (`src/core/update/backup.py:39`) |
| VTube Studio token | `data/vtube_studio_token.json` | `src/modules/avatar/vtube_studio.py:37` |
| Discord whitelist | `data/discord_whitelist.json` | who the bot listens to and who passes commands |
| Prompts and soul | `data/prompts/` | what she is; writable from the web |
| Models and clips | `data/models/`, `data/clips/`, or any configured folder | uploaded or downloaded files |
| Bot API token | memory of both processes | minted per process, `src/core/skills/voice/transport.py:93` |
| The host | | `POST /update/apply` runs git, `uv sync`, `npm ci`, `npm run build` (`src/core/update/runner.py:293,571,650`), so reaching it means running whatever the remote and the package registries serve |
| Money and the stream | | every model call costs the owner; she can speak live and post in chats |

## 2. Actors

| Actor | Can do |
| --- | --- |
| Anonymous internet | reach any port that is published |
| The authenticated owner | everything the dashboard offers |
| Other users | nothing in v1; see section 5 |
| A malicious page in the owner's browser | send cross-origin requests, open cross-origin WebSockets, rebind a DNS name to `127.0.0.1` |
| Another local process or web app on the same host | reach loopback; share cookies of the same host across ports |
| A compromised dependency (pypi, npm) | run with the full rights of the process that imports it |
| A chat participant (Discord, Telegram, Twitch, Minecraft) | put text, audio and links in front of the model, which has tools |
| The donation webhook sender | trigger a guaranteed reaction and write a person card |
| Whoever holds the OBS stage URL | after this work: draw her, nothing else |

## 3. Entry points

### 3.1 The brain API (FastAPI, `--port`, default `127.0.0.1:8000`)

- 85 HTTP routes and 1 WebSocket (`/voice/ws`) from the 14 routers in
  `src/web/routers/__init__.py`, all audited in section 4.
- FastAPI's own `/docs`, `/docs/oauth2-redirect`, `/redoc`, `/openapi.json`
  (`src/web/app.py:22` sets no `docs_url`): all answer 200 (run). `/docs` and
  `/redoc` load scripts from a CDN.
- The `/assets` static mount of the built dashboard (`src/web/app.py:51`), only
  when the build exists.
- The SPA catch-all `GET /{full_path:path}` (`src/web/app.py:58`): serves a file
  only if it resolves inside `dist`, otherwise `index.html` (read; traversal was
  not exercised against a real build).
- The server binds loopback unless `--host` says otherwise
  (`src/cli.py:68`, `src/web/server.py:50`); a non-loopback bind only logs a
  warning (`src/web/server.py:63`).
- CORS (`src/web/app.py:26-40`): a closed list of localhost origins plus
  `BEA_ALLOWED_ORIGINS`, with credentials. There is no Host check and no Origin
  check; CORS only controls who may *read* a response.
- uvicorn is started without `proxy_headers=False` (`src/web/server.py:77`), so
  its default applies: `X-Forwarded-For` is trusted from `FORWARDED_ALLOW_IPS`,
  by default `127.0.0.1` (read in uvicorn's `config.py`).
- uvicorn's access log is on, and logs query strings.

### 3.2 The Discord bot's command API (bot process, `127.0.0.1:3030`)

`src/core/skills/voice/bot/api/server.js`: `GET /health`, `GET /voice/channels`,
`POST /send`, `/reply`, `/typing`, `/react`, `/dm`, `/summon`, `/voice/join`,
`/voice/leave`. `requireToken` runs before every route, `/health` included
(`api/server.js:15`, `api/guard.js:29`), compares in constant time and refuses
everything when no token is set. JSON bodies are capped at 256 KB. Errors return
`e.message`, which only the brain sees. It binds loopback (`BIND_HOST`, set by
`transport.py`). No change needed beyond never publishing the port.

### 3.3 Bot to brain

| Call | Where | Sends the token |
| --- | --- | --- |
| `POST /discord/chat` | `handlers/messages.js:99` | no |
| `POST /discord/audio` | `classes/VoiceManager.js:482-487` | no |
| `POST /voice/transcript` | `classes/VoiceManager.js:482-487` | no |
| `POST /interrupt` | `classes/VoiceManager.js:441,506` | no |
| `WS /voice/ws` | `classes/BrainLink.js:20,36` | yes, `Authorization: Bearer` |

The target is `BRAIN_API_URL`, taken from `skills.discord.brain_api_url`
(`transport.py:141`), which any caller of `POST /config` or
`POST /settings/discord` can point anywhere; after a restart the bot would send
chat and call audio there, and its token on the WebSocket.

The bot inherits the brain's **whole environment**, every API key included
(`transport.py:132`), although it needs only `DISCORD_TOKEN`.

### 3.4 Minecraft

The brain is the **client**: it dials the mod at `skills.minecraft.server_url`,
default `ws://127.0.0.1:8080` (`src/core/skills/minecraft/client.py:190`). The
dashboard's console dials the same URL **from the browser**
(`src/web/frontend/src/components/console/MinecraftConsole.jsx:52`) and sends
raw actions. The mod is a separate repository: what address it binds, and whether
it checks a credential or an Origin, is **unverified**. The brain's client code
presents none and notes the mod answers every connection.

### 3.5 The stage page

An OBS browser source loads `GET /stage` (`stage.html`, its own bundle, no
React). It reads `/stage/config`, `/stage/stream` (SSE), `/stage/model`,
`/stage/clips`, `/stage/clips/{name}`, `/stage/preview`, and `/assets`. The
dashboard embeds the same page in an iframe for its preview, which also reads
`/stage/library/models/{id}/file` (`src/web/frontend/src/stage/main.js:52`).

### 3.6 The donation webhook

`POST /webhook/donation` (`routers/donations.py:24`). The secret travels in the
query string, so it lands in access logs; it is compared with `==`; with none
configured every request is accepted (`donation/surface.py:43-48`).

### 3.7 Chat surfaces

Discord, Telegram, Twitch and Minecraft chat end up as text in the model's
window. The tools it can call include `web_search`, `web_fetch`,
`message_person`, `discord_send_message`, `discord_send_dm`, `discord_summon`,
`telegram_send_message`, `twitch_say`, `remember_person`, `link_person`,
`recall_person`, `remember_to` and the Minecraft actions. No tool reads a file or
the environment (read). `web_fetch` refuses private addresses, on every redirect
and at resolution (`src/core/skills/web/guard.py:38,82`). Minecraft build scripts
are `exec`ed in a separate interpreter after an AST allowlist, with an empty
environment and CPU and memory limits
(`src/core/skills/minecraft/buildscript.py:55,154,231`); there is no OS sandbox.

## 4. Route audit (before the mitigations)

Column meanings:

- **Leaks**: returns secret (`S`) or private (`P`) data. `-` is neither.
- **W**: changes state. **X**: runs code, touches the filesystem or opens an
  outbound connection chosen by configuration.
- **Cross-site**: can a page on another origin make the handler run with a CORS
  "simple request" (no preflight)? `yes` = it can today. `json` = needs a JSON
  body; refused with 422 for `text/plain` and for no content type (run). That
  protection is FastAPI's strict content type, not anything this project states.
  `pre` = `PUT`/`PATCH`/`DELETE`, stopped by the preflight. `read` = a `GET`:
  it can be fired, the response cannot be read.
- **Allowed**: who may call it after this work. `P` public, `O` owner session,
  `B` bot service token, `S` stage key session, `H` webhook secret.

Every row is additionally reachable, readable and writable by **DNS rebinding**:
a rebound name is same-origin to the browser and no Host is checked. A real
uvicorn on loopback answered `GET /config` and `POST /plan/reset` with
`Host: rebound.evil.example` with 200 (run).

### settings (`routers/settings.py`)

| Method and path | Reads / writes | Leaks | W | X | Cross-site | Allowed |
| --- | --- | --- | --- | --- | --- | --- |
| GET `/config` | whole config | **S**: `obs_password`, `skills.donations.secret`, URL credentials (run) | | | read | O |
| POST `/config` | writes config and `.env`, reloads | warnings only | yes | files, paths, endpoints (4.1) | json | O |
| GET `/voices` | voice table | - | | | read | O |
| GET `/settings` | schema and values, declared secrets masked | P: ids, hosts; `searxng_url` credentials | | | read | O |
| GET `/settings/{key}` | one section | P, as above | | | read | O |
| POST `/settings/{key}` | writes a section and `.env`, may start a skill | **S**: echoes the posted token in `changed` (`settings.py:156`, run) | yes | starts skills | json | O |
| GET `/secrets` | which secrets are set, booleans | P | | | read | O |
| GET `/audio/devices` | host audio devices | P | | | read | O |

### persona (`routers/persona.py`)

| Method and path | Reads / writes | Leaks | W | X | Cross-site | Allowed |
| --- | --- | --- | --- | --- | --- | --- |
| GET `/persona` | soul file at `soul_path` | **S**: any UTF-8 file under `data/` once `soul_path` points at it, backup `.env` included (run) | | file read | read | O |
| PUT `/persona` | writes soul file and `.bak` | - | yes | overwrites the file at `soul_path`, anything under `data/` (read) | pre | O |
| GET `/onboarding` | questions | - | | | read | O |
| POST `/onboarding/draft` | asks the mind's model | provider error text | | model call | json | O |
| POST `/persona/refine` | asks the mind's model, writes nothing | - | | model call | json | O |
| POST `/onboarding/skip` | sets a flag | - | yes | | **yes** | O |

### chat and sessions (`routers/chat.py`)

| Method and path | Reads / writes | Leaks | W | X | Cross-site | Allowed |
| --- | --- | --- | --- | --- | --- | --- |
| GET `/history` | recent messages | P | | | read | O |
| GET `/sessions` | sessions | P | | | read | O |
| POST `/sessions` | new session | - | yes | | **yes** | O |
| POST `/sessions/{session_id}/activate` | switches session | - | yes | | **yes** | O |
| PATCH `/sessions/{session_id}` | renames | - | yes | | pre | O |
| DELETE `/sessions/{session_id}` | deletes | - | yes | | pre | O |
| POST `/chat` | a turn of hers, spoken | P | yes | model call, tools | json | O |
| POST `/interrupt` | stops her speaking | - | yes | | **yes** | O, B |

Session ids are checked against path separators (`chat.py:30`).

### voice (`routers/voice.py`)

| Method and path | Reads / writes | Leaks | W | X | Cross-site | Allowed |
| --- | --- | --- | --- | --- | --- | --- |
| WS `/voice/ws` | her voice out, reports in | P | yes | | needs a header a browser cannot set; compared with `!=` | B |
| POST `/audio` | transcribes, she answers | P | yes | writes `temp/`, no size limit | **yes** (multipart, run) | O |
| POST `/discord/chat` | a perception | - | yes | | json | B |
| POST `/discord/audio` | transcribes into the mind | P | yes | writes `temp_discord/`, no size limit | **yes** (run) | B |
| POST `/voice/transcript` | overheard speech | `str(e)` (`voice.py:203`) | yes | same | **yes** (same shape, read) | B |

`user_id` and `whitelisted` are whatever the caller says
(`voice.py:139-189`), so a cross-site multipart POST can speak to her as any
person, with audio of the attacker's choosing.

### status (`routers/status.py`)

| Method and path | Reads / writes | Leaks | W | X | Cross-site | Allowed |
| --- | --- | --- | --- | --- | --- | --- |
| GET `/status` | state, version, session id | P | | | read | O |
| POST `/dream/run` | consolidation pass | model output | yes | model calls, rewrites memory | **yes** (run) | O |
| POST `/dream/wake` | wakes her | - | yes | | **yes** | O |
| GET `/presets` | which skills are on, role sentence | P | | | read | O |
| POST `/presets/{key}` | starts and stops skills | - | yes | starts processes and connections | refused: needs the request header | O |
| GET `/skills` | skill blocks, mapped secrets masked | **S**: `skills.donations.secret` (run) | | | read | O |
| POST `/skills/{name}/toggle` | starts or stops a skill | - | yes | starts processes and connections | **yes** (run) | O |
| GET `/skills/logs` | thoughts, errors | P | | | read | O |
| GET `/events` | event buffer | **P**: messages, thoughts, tool arguments and results (`consciousness.py:1189,1436`), raw provider errors (`consciousness.py:392`) | | | read | O |
| GET `/events/stream` | the same, live | P | | | read | O |
| GET `/overview` | home screen | P; `stt.endpoint`, `stt.last_error` with the provider's response body (`stt/openai_compat_stt.py:73,92`) | | | read | O |
| GET `/health` | liveness | - | | | read | P |
| GET `/context` | window status | P | | | read | O |

### plan, minecraft, memory

| Method and path | Reads / writes | Leaks | W | X | Cross-site | Allowed |
| --- | --- | --- | --- | --- | --- | --- |
| GET `/plan` | plan | P | | | read | O |
| POST `/plan/directive` | sets directive | - | yes | | json | O |
| POST `/plan/objectives` | adds | - | yes | | json | O |
| PATCH `/plan/objectives/{objective_id}` | edits | - | yes | | pre | O |
| DELETE `/plan/objectives/{objective_id}` | removes | - | yes | | pre | O |
| POST `/plan/order` | reorders | - | yes | | json | O |
| POST `/plan/reset` | **deletes the plan** | - | yes | | **yes** (run) | O |
| POST `/minecraft/ask` | asks her | - | yes | model call | **yes** | O |
| GET `/minecraft/now` | current action | P | | | read | O |
| POST `/minecraft/stop` | stops her | - | yes | | **yes** | O |
| POST `/memory/save` | writes the session to memory | - | yes | model call | **yes** | O |
| GET `/memory/overview` | counts | P | | | read | O |
| GET `/memory/people` | people cards, identities, facts | **P** | | | read | O |
| GET `/memory/roster` | everyone seen, donations | **P** | | | read | O |
| GET `/memory/self` | self lore, hot facts | P | | | read | O |
| GET `/memory/search` | recall | **P** | | embeds the query | read | O |
| GET `/memory/browse` | diary, recaps | **P** | | | read | O |

### probes and doctor (`routers/probes.py`, `routers/health.py`)

| Method and path | Reads / writes | Leaks | W | X | Cross-site | Allowed |
| --- | --- | --- | --- | --- | --- | --- |
| POST `/test/llm` | one model call | `str(e)[:300]` (`probes.py:33`), which carries the provider's response body (`modules/llm/base.py:339`) | | sends the key to the configured URL | **yes** (costs money) | O |
| POST `/test/tts` | one synthesis | `str(e)[:300]` | | same | **yes** | O |
| POST `/test/obs` | connects OBS | `str(e)`, host and port | | outbound to configured host | **yes** (run) | O |
| POST `/test/vts` | connects VTube Studio | error text | | outbound; may write the token file | **yes** | O |
| GET `/vts/model` | model, hotkeys | P, error text | | outbound, as above | read, **with side effects** | O |
| GET `/doctor` | last findings | P: error text and paths (`health.py:85`) | | | read | O |
| POST `/doctor/run` | runs every check | - | yes | paid calls, hardware, network | **yes** (same shape, read) | O |

Whether a given provider puts part of a key in its error body is **unverified**
and outside our control; the body is passed through as received.

### stage and library (`routers/stage.py`, `routers/library.py`)

| Method and path | Reads / writes | Leaks | W | X | Cross-site | Allowed |
| --- | --- | --- | --- | --- | --- | --- |
| GET `/stage/config` | drawing settings, no secrets | - | | | read | O, S |
| GET `/stage/model` | file at `stage.model_path` | **S: any file on the host, `.env` included** (run); 404 prints the path | | file read | read | O, S |
| GET `/stage/clips` | clip names | - | | | read | O, S |
| GET `/stage/clips/{name}` | one clip, contained in the folder | - | | file read | read | O, S |
| GET `/stage/stream` | mouth, mood, caption | P: what she is saying | | | read | O, S |
| GET `/stage` | the stage page | - | | | read | P |
| GET `/stage/preview` | image named by `avatar_map` | **S: any file on the host** (run); 404 prints the path | | file read | read | O, S |
| GET `/stage/library` | models, clips, absolute paths | P: host paths | | | read | O |
| GET `/stage/library/downloads` | progress | error text | | | read | O |
| POST `/stage/library/download` | fetches a catalog asset | - | yes | network, writes into the folder | json | O |
| GET `/stage/library/models/{model_id}/thumbnail` | embedded picture | - | | file read | read | O |
| GET `/stage/library/models/{model_id}/file` | model file; `external` = `stage.model_path` | **S: any file** (run) | | file read | read | O |
| DELETE `/stage/library/models/{model_id}` | deletes a `.vrm` in `models_dir` | - | yes | deletes in whatever folder is configured | pre | O |
| POST `/stage/library/select` | sets `model_path` to a listed model | path | yes | | json | O |
| POST `/stage/library/models/upload` | raw body to `models_dir` | error text | yes | writes up to 200 MB | **yes** (`text/plain`, read) | O |
| POST `/stage/library/clips/upload` | raw body to `clips_dir` | error text | yes | writes | **yes** (`text/plain` created a file, run) | O |
| GET `/stage/moods` | static weights | - | | | read | O |

The upload limit checks `content-length` and counts the bytes written
(`library.py:117`, `library.save_upload`); nothing limits how many files.

### updates (`routers/updates.py`)

| Method and path | Reads / writes | Leaks | W | X | Cross-site | Allowed |
| --- | --- | --- | --- | --- | --- | --- |
| GET `/update` | status, commits | P | cache | `git fetch` | read, **with side effects** | O |
| POST `/update/check` | forced check | P | cache | `git fetch` | **yes** | O |
| POST `/update/apply` | **pull, sync, build** | step output | yes | **code execution** | **yes** (same shape as the routes run; never executed here) | O, off when exposed |
| GET `/update/run` | progress | tail of git, uv, npm output | | | read | O |
| GET `/update/reviews` | pending prompt merges | paths | | | read | O |
| GET `/update/reviews/{name}` | both versions | P | | file read, names from a fixed list | read | O |
| POST `/update/reviews/{name}` | picks one | - | yes | writes a prompt | json | O, off when exposed |

### donations, framework and static

| Method and path | Reads / writes | Leaks | W | X | Cross-site | Allowed |
| --- | --- | --- | --- | --- | --- | --- |
| POST `/webhook/donation` | a donation: perception, tally, person card | - | yes | | json; open to any client with no secret | H |
| GET `/docs`, `/docs/oauth2-redirect`, `/redoc`, `/openapi.json` | API description | the whole API surface | | CDN scripts | read | P with auth off; 404 with auth on |
| GET `/assets/*` | built files | - | | file read, contained | read | P |
| GET `/{full_path:path}` | SPA shell and files in `dist` | - | | file read, contained | read | P |

### 4.1 What a config write can do

`POST /config` accepts every `BrainConfig` field except `persona`
(`src/core/config_write.py:29`), and passes undeclared keys inside blocks through
unchecked (`config_write.py:140`). All of the following were accepted with 200
(run); the consequence of each is read unless marked:

| Written | Consequence |
| --- | --- |
| `stage.model_path`, `avatar_map` | any file on the host is served back (run) |
| `soul_path` (anywhere under `data/`) | file read through `/persona` (run), overwrite through `PUT /persona` |
| `operating_prompt_path`, `system_prompt_path` | any file becomes part of the system prompt and is sent to the model provider (`brain.py:220`, `utils/prompts.py:8`) |
| `openai_compat_base_url`, `local_base_url`, `tts_compat_base_url`, `stt_compat_base_url`, `orpheus_endpoint`, `anthropic_compat_base_url` | the stored key for that slot is sent to the new URL |
| `skills.discord.brain_api_url` | the bot sends chat, audio and its token there after a restart |
| `skills.memory.db_path`, `consciousness.turn_log_dir`, `stage.models_dir`, `stage.clips_dir` | writes and deletes move anywhere the process may write |
| `kokoro_model`, `kokoro_voices_file` | download to, or removal of, a chosen path at the next start (`modules/tts/kokoro_tts_wrapper.py`) |
| `updates.allow_web_apply` | re-enables the updater the owner switched off |

Because `POST /config` needs a JSON body, a plain cross-site page cannot do this
today. **DNS rebinding can**, against a default local install: one request sets
`stage.model_path` to `.env`, the next downloads every key.

## 5. Decision: one owner

**v1 has exactly one account, the owner.**

ProjectBEA is one mind (`docs/architecture.md`, "One mind, one loop"): one soul,
one memory database, one set of people, one window, one loop, one
`config.json`, one set of keys paid by one person. Isolating a second user would
mean partitioning all of it: recall, sessions, people cards, the diary and the
dream that consolidates them, the live window and its handoff recap, events,
plan, config and keys. A login that separated only the HTTP responses would be a
false promise, since whatever one person tells her can come back out of her mouth
to another. Roles over the shared state (a "viewer" or "operator") do not help
either: reading events or memory already is reading everything, and chatting with
her is a way to read memory.

So "use it from anywhere" means the owner signs in from anywhere. "Let someone
else use it" means giving them the owner's password, and that person can then
read all her memory and every conversation, spend on the owner's keys, speak as
the owner, and change what she is. It cannot be partially withdrawn: the remedy
is a password change, which ends every session. The documentation must say this
in those words.

People on Discord, Telegram or Twitch are not users of the dashboard and get no
account.

Multi-user is future work. It would need: a separate memory store and recall
index per tenant; a separate window, history, plan and event stream; separate
config and secrets; a mind instance per tenant (in practice a process each); and
per-tenant quotas. Running one instance per person already gives all of that.

## 6. Mitigation design

### 6.1 Auth mode

- A new top-level `server` block in `config.json` (not `web`, which is the search
  skill): `auth` (`auto` | `on` | `off`), `public_url`, `trusted_proxies`,
  `allowed_hosts`. Environment variables win: `BEA_AUTH`, `BEA_PUBLIC_URL`,
  `BEA_TRUSTED_PROXIES`, `BEA_ALLOWED_HOSTS`. An unknown value stops the start.
- The `server` block is not writable through any route (`GUARDED`), so a session
  cannot switch auth off.
- `auto` (default): auth is required when the bind address is not loopback **or**
  `public_url` is set. `on`: always. `off`: accepted only with a loopback bind
  and no `public_url`; otherwise **the server refuses to start** and says why.
- Loopback means `localhost` or an address `ipaddress` calls loopback. Anything
  else, `0.0.0.0`, `::` and empty included, is not.
- The decision is made once, at start, from bind and config. **Never** from the
  client address of a request.
- An app that was never given a policy (someone runs `uvicorn src.web.app:app`)
  behaves as auth required.
- With auth off, a request carrying `Forwarded` or `X-Forwarded-*` headers is
  refused: it means a proxy or tunnel is publishing a loopback bind.
- `bea --web --host 0.0.0.0` therefore starts with auth on and prints the setup
  code if no owner exists. The Docker image binds `0.0.0.0`, so it always has
  auth on, even when published on `127.0.0.1` only.
- With auth on and a bind or public URL that is not loopback, the server
  **refuses to start** over plain http: `public_url` must be `https`, or
  `BEA_ALLOW_PLAIN_HTTP=1` must say the owner accepts that the password and the
  cookie cross the network in clear, with a warning at every start.

### 6.2 Owner credential

- **argon2id through `argon2-cffi`** (`uv add argon2-cffi`): the maintained
  binding of the reference implementation, a `PasswordHasher` with constant-time
  verification and `check_needs_rehash`, wheels for all three platforms, and no
  framework attached. Its 25.1.0 defaults are t=3, m=64 MiB, p=4; one hash took
  40 ms on an Apple silicon development machine. Keep the defaults.
- At most two verifications run at once, off the event loop, so login attempts
  cannot exhaust memory or stall her voice.
- Stored in `data/auth/owner.json`, directory `0700`, file `0600`, written with
  `atomic_write_text`. Never in `config.json`, never in `data/bea.db`, never
  copied into update backups, and outside every web-readable or web-writable
  path.
- Set from `BEA_OWNER_PASSWORD_FILE` (docker secrets) or `BEA_OWNER_PASSWORD`;
  the file wins. When either is set it is the source of truth: if it does not
  verify against the stored hash, the hash is replaced and every session ends.
  Both variables are removed from `os.environ` once read, so no child process
  inherits them.
- Otherwise **first run**: while no owner exists and auth is on, the server
  generates a setup code (`secrets.token_urlsafe(16)`), prints it to the console
  only, and `POST /auth/setup` requires it. It is kept in memory, dies on
  success or restart, and is throttled like a login. Without the code, no one on
  the internet can claim the instance.
- Password rule: 12 to 128 characters, not made of one repeated character, not on
  a short built-in list of common passwords, not the persona or product name. No
  composition rules; length does the work.
- Changing the password (current one required) ends **every** session, the
  current one included, and rotates the stage key.
- Forgotten password: a local command (`bea --reset-password`) removes the
  credential and sessions. It needs shell access, which is already everything.

### 6.3 Sessions

- Id: `secrets.token_urlsafe(32)`. The server keeps only its SHA-256, with
  created and last-seen times, in `data/auth/` (`0600`), so a restart does not
  sign the owner out and a stolen store is not a stolen session.
- Cookie: `HttpOnly`, `SameSite=Strict`, `Path=/`, no `Domain`. When
  `public_url` is `https`: `Secure` and the name `__Host-bea_session`; otherwise
  `bea_session_<port>`, since cookies ignore the port and two engines on one host
  would overwrite each other.
- **Idle timeout 12 hours**: one sign-in covers a long stream and the same day,
  and a forgotten browser is closed by the next morning. **Absolute lifetime 7
  days**: bounds a stolen cookie, even one kept busy.
- Both limits apply when the server is exposed. Reachable only from its own
  machine, a session lasts 30 days: nothing else can present the cookie.
- A new id at every login; an id presented by the client is never adopted.
- Logout deletes the record server side and expires the cookie.
- Open SSE streams recheck their session at least every 15 seconds (the existing
  keep-alive tick) and close once it is gone.

### 6.4 Login throttling

- Per client: after 5 failures within 15 minutes, locked for 1 minute, doubling
  with each further failure up to 1 hour. IPv6 clients are grouped by /64.
- Global: after 30 failures within 15 minutes from any source, all logins are
  refused for 5 minutes, doubling up to 1 hour. This lets an attacker delay a new
  sign-in; existing sessions keep working, which is the right trade for one
  owner. The counters are bounded in size.
- A refusal is `429` with `Retry-After`, and no hash is computed while locked.
- Password and setup code comparisons are constant time (argon2 verification,
  `hmac.compare_digest`).
- One message for every failure: "Sign-in failed."
- Client address: the socket peer. Only when the peer is in `trusted_proxies` is
  `X-Forwarded-For` read, taking the rightmost entry that is not itself a trusted
  proxy. uvicorn runs with `proxy_headers=False` so that this is the only place
  the header is interpreted. Failures are logged with the address, never with
  the password.

### 6.5 Enforcement: deny by default

One pure ASGI middleware (pure, so it covers WebSockets and does not buffer SSE),
in `src/web/security/`:

1. Check Host (6.8) and request size (6.11).
2. Resolve which registered route the request would hit, by method and path
   template, using the app's own matching.
3. Look the `(method, template)` up in **one policy table** of grants. Anything
   not in the table is **owner only**. Mounts are listed explicitly.
4. Identify the principal (cookie, bearer, stage cookie, webhook secret) and
   allow only a listed one; `401` otherwise, `403` for a wrong kind, close code
   `1008` for a WebSocket.
5. With auth off, authentication is skipped; Host, Origin, header, size and
   header rules still apply.

A route added tomorrow is therefore owner only without anyone doing anything: it
can only be too closed, never open. Public access exists only as an explicit
table row.

The complete public allowlist: `GET /health`, `GET /auth/session`,
`POST /auth/login`, `POST /auth/setup`, `POST /stage/session`, `GET /stage` (a
static page), `GET /assets/*`, `GET /{full_path:path}` (the SPA shell; every API
`GET` is registered before it and so resolves to its own row). The dashboard's
own routes live under `/dashboard` and `/login`, which do not collide with API
paths.

The test walks the app's routes and, for every one outside the allowlist, calls
it with no credentials and expects `401` (or a `1008` close). The allowlist is
spelled out in the test, so widening it is a visible diff. Note that in FastAPI
0.141 `app.routes` holds `_IncludedRouter` wrappers, not the routes themselves
(run): a naive loop would check nothing and pass. The walk must descend into them
and assert a minimum count and a few known paths.

### 6.6 Principals

| Principal | Proof | Grants |
| --- | --- | --- |
| Owner | session cookie | every `O` row |
| Bot | `Authorization: Bearer <per-process token>` | `POST /discord/chat`, `POST /discord/audio`, `POST /voice/transcript`, `WS /voice/ws`, `POST /interrupt` |
| Stage | stage cookie from the stage key | `GET /stage/config`, `/stage/model`, `/stage/clips`, `/stage/clips/{name}`, `/stage/stream`, `/stage/preview` |
| Webhook | donation secret | `POST /webhook/donation` |
| Public | nothing | the allowlist |

Every route has exactly one set, as in section 4. Bot-only routes refuse the
owner cookie too. `POST /interrupt` is the one route two principals need.

- **Bot**: the bot sends its token on every call to the brain (`axios` and the
  socket), compared in constant time. With auth off the token is still required
  on the bot-only routes, which closes the cross-site multipart forgery locally.
  `brain_api_url` must resolve to a loopback address when auth is on, so the
  token and the call audio cannot be redirected. The bot receives a minimal
  environment: what the system needs to run node, `DISCORD_TOKEN` and its own
  settings, no provider keys.
- **Stage key**: 32 random bytes, shown to the owner on demand and rotatable
  (`GET`/`POST /auth/stage-key`, owner only), stored in `data/auth/` (it must be
  re-displayable, so it is kept readable at `0600`). The browser source URL is
  `https://host/stage#key=...`. A fragment is never sent to a server or written
  to a log; the page posts it to `POST /stage/session`, which sets an `HttpOnly`,
  `SameSite=Strict` cookie scoped to `Path=/stage`. Rotation ends stage sessions.
  Whether OBS's browser source keeps that cookie across reloads is **unverified**;
  the page posts the key again on each load, so it need not.
- **Webhook**: with auth on, a secret is mandatory; without one the route answers
  `403`. It is accepted in an `X-Bea-Secret` header and, because some providers
  can only set a URL, in `?secret=`; the access log and the proxy log must redact
  that parameter. Constant-time comparison, rate limited.

### 6.7 CSRF

On every `POST`, `PUT`, `PATCH`, `DELETE` and every WebSocket, **in local mode
too**:

1. If `Origin` is present it must be in the allowed list; `null` is refused.
2. The request must carry `X-Bea-Request: 1`. A custom header forces a
   preflight, which a foreign origin fails.
3. The session cookie is `SameSite=Strict`.

Bearer and webhook-secret requests are exempt from 1 and 2: a browser cannot
attach those credentials on its own. `api.js` adds the header in one place,
`upload` included. Scripts that call a local brain must add it too, and the API
documentation says so. This closes every "yes" in section 4. `GET`s with side
effects (`/update`, `/vts/model`) additionally refuse a foreign
`Sec-Fetch-Site`.

`SameSite` is about *site*, not origin: another web app on another port of the
same host is same-site. The Origin check is what stops it.

### 6.8 Host allowlist (DNS rebinding)

Applies in every mode. Accepted `Host` names: `localhost`, `127.0.0.1`, `::1`,
the host of `public_url`, and `allowed_hosts`. When the bind is not loopback, IP
literals are also accepted: a rebinding page always sends its DNS name, never an
address. Anything else is `400`. The port is not part of the decision.

### 6.9 CORS

A closed list, never a wildcard. Auth on with `public_url`: only that origin.
Auth off: the loopback origins for the real port, plus the vite dev origins and
`BEA_ALLOWED_ORIGINS` as today. Auth on: `BEA_ALLOWED_ORIGINS` entries must be
`https`.

### 6.10 Security headers

On every response:

```
Content-Security-Policy: default-src 'self'; script-src 'self';
  style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:;
  font-src 'self'; media-src 'self' blob:; connect-src 'self' blob: data:;
  worker-src 'self' blob:; object-src 'none'; base-uri 'none';
  form-action 'self'; frame-ancestors 'self'
X-Content-Type-Options: nosniff
Referrer-Policy: no-referrer
Permissions-Policy: microphone=(self), camera=(), geolocation=(), payment=(), usb=()
Cross-Origin-Opener-Policy: same-origin
Cache-Control: no-store            (API responses; the model under its current id is immutable)
Strict-Transport-Security: max-age=31536000    (https public_url only)
```

`frame-ancestors 'self'`, not `'none'`: the dashboard frames `/stage`.
`microphone=(self)` keeps push-to-talk; browsers only grant a microphone on
`https` or on `localhost`.

Required frontend changes:

- `src/web/frontend/index.html:18` has an **inline script** (theme before first
  paint): move it to a file served from `public/`.
- `index.html:12-16` loads **Google Fonts**: self-host the three families, or
  extend `style-src` and `font-src`. Self-hosting is preferred: no third party
  sees the dashboard.
- `stage.html` has no inline script and no external font.
- `style-src 'unsafe-inline'` is kept for the libraries that style at runtime;
  whether it can be dropped is **unverified**.
- `connect-src` for the 3D loaders (`blob:`, `data:`) and the absence of inline
  script in the *built* pages must be verified on a real build.
- `connect-src` never names the Minecraft mod. The console goes through
  `WS /minecraft/console`, which is owner-only like every socket without a grant
  and relays to the configured `server_url` from the server. The mod is never
  published, and a remote browser never reaches it directly.

### 6.11 Secrets, files, errors, limits

**Secrets never leave.**

- `obs_password` and `donations.secret` join `SECRET_ENV_VARS` (`OBS_PASSWORD`,
  `DONATION_SECRET`), with a migration out of `config.json`.
- No response carries a secret: not `GET /config`, `/skills`, `/settings`, not
  the echo of `POST /settings/{key}`. Fields are write-only: the UI learns
  "set / not set" from `/secrets`.
- URLs with a username or password are refused on write and masked on read.
- One `redact()` replaces every known secret value, credentials inside URLs and
  key-shaped strings. It runs once, on the way out: every JSON, text, event
  stream and websocket message, so events, probe details, doctor findings, STT
  status and update output are covered without any route having to remember.
- A secret an older `config.json` carries (`obs_password`, `donations.secret`)
  is moved to `.env` by the next save, and stays where it is if that write fails.
- A canary test plants a unique value in every secret slot, crawls every `GET`
  route, and asserts none appears in any body.

**A key is one line, and only itself.** `.env` refuses a value with a line break
or any other unprintable character, which would add a variable such as
`BEA_ALLOW_REMOTE_UPDATE`, and one containing `${`, which the loader would expand
into another stored key and so carry it to wherever this one is sent.

**A key only goes where it was entered for.** When a write changes the URL paired
with a stored key (the base URL and endpoint fields, `obs_host`), the stored key
is cleared unless the same request provides it. A key provided by the process
environment would come back at the next start, so for it the write is refused.

**Paths written from the web stay inside their folder.** One validator, applied
by `POST /config` and `POST /settings/{key}`; an unchanged value passes, so a
hand-edited `config.json` keeps working.

| Setting | Must resolve inside | Suffix |
| --- | --- | --- |
| `soul_path`, `operating_prompt_path`, `system_prompt_path`, skill prompt paths | `data/prompts/` | `.md` |
| `avatar_map` images, `png_dir` | `data/pngs/` | image types |
| `stage.model_path` | `data/models/` | `.vrm` |
| `stage.models_dir`, `stage.clips_dir` | `data/models/`, `data/clips/` | |
| `db_path`, `embedding_cache_dir`, `turn_log_dir`, `kokoro_*`, `faster_whisper_download_root`, `updates.*` | not writable from the web | |

Reading side, as a second line: `/stage/model`, `/stage/preview` and the
`external` model refuse a file without the right suffix and magic bytes, and 404
messages name no path.

**Errors.** A global exception handler answers `{"detail": "Internal error",
"id": ...}` and logs the rest. Validation errors drop the echoed `input`. The
`str(e)` at `routers/voice.py:203` goes. Probe and doctor details stay, since
they are the point, but pass through `redact()`.

**Docs.** The app is built without `/docs`, `/redoc` or `/openapi.json` in any
mode: they load scripts from a CDN, which the policy below forbids.

**Size limits**, enforced while the body streams, not only on `content-length`:
1 MiB by default; 25 MiB for `/audio`, `/discord/audio`, `/voice/transcript`;
200 MiB for library uploads (the existing `UPLOAD_LIMIT`). Authentication is
decided before any body is read. One library upload at a time.

**The updater.** With auth on, `POST /update/apply` and
`POST /update/reviews/{name}` answer 403 unless `BEA_ALLOW_REMOTE_UPDATE=1` is
set in the environment, which no route can set. When enabled they also require
the password again. With auth off they stay, behind the CSRF and Host rules.

**Internal services** are never published: the bot API stays on loopback with its
token; the Minecraft mod and OBS and VTube Studio sockets are reached outbound.

### 6.12 Docker and the reverse proxy

**Caddy.** It obtains and renews certificates itself and redirects HTTP to HTTPS,
from a configuration of a few lines, in one container. nginx with certbot is two
moving parts and a renewal job that fails quietly. Traefik's usual container
discovery needs the Docker socket, which is root on the host, for a feature one
service does not use. A client-supplied `X-Forwarded-For` does not get through it:
**run**, with the shipped compose file, a forged header was not the address the
sign-in log recorded.

Compose layout for exposed use (`docker-compose.online.yml`):

- Only `caddy` publishes ports (80, 443). `bea` uses `expose`.
- The two share an internal network. Both have a fixed address on it and
  `BEA_TRUSTED_PROXIES` is Caddy's alone, so no other address is believed. `bea`
  reaches the providers over a second network Caddy is not on.
- `BEA_PUBLIC_URL=https://...`, `BEA_OWNER_PASSWORD_FILE=/run/secrets/...`; keys
  in `state/.env`, never in a layer (`.dockerignore`).
- A non-root user, `read_only: true`, `cap_drop: [ALL]` (Caddy adds back
  `NET_BIND_SERVICE`), `no-new-privileges`, a `HEALTHCHECK` on `/health`.
- Base images pinned to a version and a digest. Debian packages are not pinned.

Everything the code writes, and where it goes in the container:

| Written | In the container |
| --- | --- |
| `data/` (database, prompts, auth, turns, models, clips, caches, whitelist, vts token) | bind mount |
| `config.json` and `.env` | `state/`, through `BEA_CONFIG_FILE` and `BEA_ENV_FILE` |
| `temp/`, `temp_discord/` (uploads, Orpheus audio) | tmpfs |
| Kokoro model files | `data/models/` |
| `/tmp` (Telegram voice notes, merge workspace), `HOME` | tmpfs |

`state/` is a directory and not two mounted files because a write replaces the
file by rename. A value injected into the container's environment wins over the
saved one at the next start, which is why the shipped compose files inject no
keys.

The image has no `.git` and no git binary, so the updater does not work in a
container; update by rebuilding.

## 7. Threats

Each test is in the suite: Python under `tests/`, the page ones under
`src/web/frontend/test/`.

| # | Threat | Actor, entry, asset | Before | Mitigation | Test |
| --- | --- | --- | --- | --- | --- |
| 1 | Anyone drives an exposed instance | internet, any route, all | vulnerable: no auth | 6.1, 6.5 | `test_every_route_outside_the_allowlist_refuses_an_anonymous_caller` |
| 2 | A new route ships open | maintainer error | vulnerable: nothing to forget, all open | 6.5 | `test_a_route_added_later_is_owner_only` |
| 3 | Started exposed without auth | owner error, `--host` | vulnerable: warning only (`server.py:63`) | 6.1 | `test_server_refuses_to_start_with_auth_off_on_a_public_bind` |
| 4 | Loopback bind published by a proxy | owner error | vulnerable | 6.1 | `test_forwarded_requests_are_refused_when_auth_is_off` |
| 5 | Setup claimed by a stranger | internet, `/auth/setup` | n/a, no accounts | 6.2 | `test_setup_is_refused_without_the_printed_code` |
| 6 | Weak password | owner | n/a | 6.2 | `test_a_short_password_is_refused` |
| 7 | Password guessing | internet, login | n/a | 6.4 | `test_login_is_refused_after_five_failures`, `test_failures_from_many_clients_lock_login_globally` |
| 8 | Spoofed client address dodges the limit | internet, `X-Forwarded-For` | n/a; uvicorn default trusts loopback | 6.4 | `test_forwarded_address_is_ignored_from_an_untrusted_peer` |
| 9 | Stolen or stale session | thief, cookie | n/a | 6.3 | `test_an_idle_session_expires`, `test_a_session_ends_after_its_lifetime`, `test_logout_revokes_the_session`, `test_a_password_change_ends_every_session`, `test_a_revoked_session_closes_its_event_stream` |
| 10 | Cookie readable or sent cross-site | page, XSS | n/a | 6.3 | `test_session_cookie_is_http_only_strict_and_host_prefixed_over_https` |
| 11 | Drive-by writes: `/plan/reset`, `/interrupt`, `/dream/run`, toggles, `/update/apply` | malicious page, simple POST | **vulnerable** (run) | 6.7 | `test_a_post_without_the_request_header_is_refused_in_local_mode`, `test_a_foreign_origin_is_refused` |
| 12 | Drive-by upload and forged speech | malicious page, raw and multipart POST | **vulnerable** (run) | 6.6, 6.7 | `test_a_cross_site_upload_is_refused`, `test_bot_routes_require_the_bot_token_in_local_mode` |
| 13 | JSON body smuggled as `text/plain` | malicious page | ok today, by a framework default (run) | 6.7 | `test_a_text_plain_json_body_is_refused` |
| 14 | DNS rebinding reads and writes everything | malicious page, loopback | **vulnerable** (run) | 6.8 | `test_a_foreign_host_header_is_refused` |
| 15 | Cross-origin WebSocket | malicious page, `/voice/ws` | ok: bearer required (`voice.py:82`) | 6.5, 6.7 | `test_a_websocket_without_a_grant_is_closed` |
| 16 | Secrets in `GET` bodies | any reader | **vulnerable**: obs password, donation secret, URL credentials (run) | 6.11 | `test_no_get_route_ever_returns_a_planted_secret` |
| 17 | Secrets echoed by writes and errors | owner's screen, logs, a thief | **vulnerable**: settings echo (run); `str(e)` paths (read) | 6.11 | `test_a_saved_token_is_not_echoed`, `test_error_text_is_redacted` |
| 18 | Arbitrary file read through config paths | rebinding page today, stolen session later; keys | **vulnerable** (run) | 6.11 | `test_the_web_cannot_point_a_path_outside_its_folder`, `test_stage_files_must_be_what_they_claim` |
| 19 | Key redirected to an attacker's endpoint | same | **vulnerable** (run, write accepted) | 6.11 | `test_changing_an_endpoint_forgets_its_key` |
| 20 | Auth or update policy changed through the API | stolen session | **vulnerable** for `updates` (run) | 6.1, 6.11 | `test_server_and_update_policy_are_not_writable_over_http` |
| 21 | Code execution through the updater | page, session; host | **vulnerable** (read) | 6.7, 6.11 | `test_update_apply_is_off_when_exposed` |
| 22 | Bot token or traffic redirected | session; token, audio | **vulnerable** (run, write accepted) | 6.6 | `test_brain_url_must_be_loopback_when_auth_is_on` |
| 23 | Compromised npm package in the bot reads keys | dependency, environment | **vulnerable** (`transport.py:132`) | 6.6 | `test_the_bot_environment_carries_no_provider_keys` |
| 24 | Stage URL leaks and grants control | whoever sees OBS settings | vulnerable: no key at all | 6.6 | `test_the_stage_key_reaches_only_stage_reads`, `test_rotating_the_stage_key_ends_stage_sessions` |
| 25 | Faked donations | internet, webhook | **vulnerable** with no secret | 6.6 | `test_the_webhook_needs_a_secret_when_exposed` |
| 26 | Memory or disk exhaustion | internet or page, uploads | **vulnerable**: audio unlimited (`voice.py:42`) | 6.11 | `test_an_oversized_body_is_refused_while_streaming` |
| 27 | Internal detail to clients | any | partly: `str(e)`, paths | 6.11 | `test_an_unhandled_error_reveals_nothing` |
| 28 | API map and CDN scripts on the origin | internet, `/docs` | **vulnerable** (run) | 6.11 | `test_api_docs_are_absent_when_auth_is_on` |
| 29 | Script injection or framing | page, XSS, clickjacking | vulnerable: no security headers | 6.10 | `test_every_response_carries_the_security_headers`, "the pages have no inline script" (`page.test.js`) |
| 30 | Eavesdropping | network | vulnerable if exposed over http | 6.10, 6.12 | `test_hsts_is_sent_for_an_https_public_url`, `test_compose_publishes_only_the_proxy` |
| 31 | Prompt injection reaching tools | chat participant; memory, reputation | partly: SSRF guarded, no file tools; memory can be messaged or put in a fetched URL | residual, section 8 | existing web guard tests; `test_the_web_fetch_guard_refuses_the_brain_api` |
| 32 | Escape from the build script check | chat participant via her; host | not demonstrated; no OS sandbox | residual | existing build script tests |
| 33 | A saved key adds or reads another variable in `.env` | session or page; keys, switches | **vulnerable** (run) | 6.11 | `test_a_saved_key_cannot_write_or_read_another_variable` |

## 8. Residual risks and out of scope

- **Prompt injection.** Someone in chat may talk her into saying, messaging or
  putting in a URL something from her memory. That is a model problem; auth does
  not touch it. Do not tell her what must not be repeated.
- **One credential, everything.** No second factor in v1. A stolen password or an
  unlocked signed-in browser is full control of her. A second factor or an
  authenticating proxy in front is the owner's option.
- **The owner's account can still do much.** Rewrite her, spend money, read all
  memory, point `obs_host` or `minecraft.server_url` at internal addresses.
- **A compromised dependency** in the brain or in the build runs with full
  rights. Locked versions and audits reduce the chance, nothing here contains it.
  Enabling the remote updater extends this to whatever the remote serves.
- **The VTube Studio token** goes to whatever `stage.vts_host` names. Unlike the
  keys in `.env`, changing that host does not forget it, so a stolen session can
  collect a token that only drives the avatar.
- **Whoever controls the host** reads `.env`, memory and sessions. Keys are not
  encrypted at rest.
- **Cookies ignore ports.** Another web service on the same host name receives
  the session cookie. Give her a host name of her own.
- **Plain http accepted** with `BEA_ALLOW_PLAIN_HTTP=1` sends the password and
  cookie in clear to anyone on the network path. Use the proxy.
- **A proxy that rewrites `Host` and adds no forwarding header**, in front of a
  loopback bind with auth off, defeats 6.1. Set `public_url` whenever anything
  publishes the dashboard.
- **Local processes** of the same user can read the files; the API is not their
  barrier.
- **A web app on the vite dev port** is an allowed origin while auth is off.
- **Denial of service** by volume is the proxy's and the network's problem; the
  global login lock can delay the owner's sign-in.
- **The Minecraft mod's own socket** is outside this repository: unverified, and
  a local page may be able to reach it. Audit it separately.
- **Third parties** (model providers, Discord, Telegram, Twitch) see what is sent
  to them.
- **Browser protections** against public pages reaching loopback vary and were
  not relied on or tested.
