# Threat model: the dashboard on the internet

What the dashboard protects, who can reach it, how it is defended and what stays
open. The goal is that the owner can put the control room on a public HTTPS
address and use it remotely, with no way for anyone else to read a key, read her
memory, drive her or run code on the host.

Section 6 is the design, section 7 names the test that holds each mitigation and
section 8 is what is not covered. To deploy her, read
[putting her online](online.md). The code is in `src/web/security/`; paths are
relative to the repository root and `routers/` means `src/web/routers/`.

In this document **exposed** means reachable from another machine, published, or
`auth: on`. A local install differs from an exposed one in four ways: it is entered
with a ticket until its owner chooses a password (6.2), the OBS stage is readable
without a key, the donation secret is optional, and updating asks for no second
password. The rules per route are in the [web API](../web/api.md#who-may-call).

## 1. Assets

| Asset | Where it lives | Notes |
| --- | --- | --- |
| Provider API keys | `.env`, process environment, `BrainConfig` fields | the map is `SECRET_ENV_VARS` in `src/core/config.py`; written by `src/core/secrets.py` |
| Discord, Telegram, Twitch tokens | same | `discord.token`, `telegram.token`, `twitch.oauth_token`, `director.broadcaster_token` |
| Google client secret and refresh token | same | `youtube.client_secret`, `youtube.refresh_token`; the token can write as that account on YouTube |
| Web search keys | same | `web.brave_api_key`, `web.tavily_api_key` |
| OBS password, donation secret | same | `OBS_PASSWORD`, `DONATION_SECRET` |
| Owner credential, sessions, stage key | `data/auth/` | 6.2, 6.3, 6.6 |

| Credentials inside URLs | `*_base_url`, `skills.web.searxng_url` | stored and returned like any other setting |
| `config.json` | working directory | persona, ids, hosts, paths, which providers are used |
| Her memory | `data/bea.db` (+ `-wal`, `-shm`) | conversations, people cards, roster, self facts, plan, diary, what is open with people |
| Turn logs | `data/turns/` | whole turns, prompts included (`src/core/mind/turnlog.py`) |
| Update backups | `data/.backups/<stamp>/` | **contain copies of `.env`**, `config.json` and the database (`src/core/update/backup.py`) |
| VTube Studio token | `data/vtube_studio_token.json` | `src/modules/avatar/vtube_studio.py` |
| Discord whitelist | `data/discord_whitelist.json` | who the bot listens to and who passes commands |
| A prediction to confirm | `data/director_payout.json` | the winner she named; editing it changes what the owner is asked, and pays nobody |
| Prompts and soul | `data/prompts/` | what she is; writable from the web |
| Models and clips | `data/models/`, `data/clips/`, or any configured folder | uploaded or downloaded files |
| Bot API token | memory of both processes | minted per process, `src/core/skills/voice/transport.py` |
| The host | | `POST /update/apply` runs git, `uv sync`, `npm ci`, `npm run build` (`src/core/update/runner.py`), so reaching it means running whatever the remote and the package registries serve |
| Money and the stream | | every model call costs the owner; she can speak live and post in chats |

## 2. Actors

| Actor | Can do |
| --- | --- |
| Anonymous internet | reach any port that is published |
| The authenticated owner | everything the dashboard offers |
| Other users | nothing; see section 5 |
| A malicious page in the owner's browser | send cross-origin requests, open cross-origin WebSockets, rebind a DNS name to `127.0.0.1` |
| Another local process or web app on the same host | reach loopback; share cookies of the same host across ports |
| A compromised dependency (pypi, npm) | run with the full rights of the process that imports it |
| A chat participant (Discord, Telegram, Twitch, YouTube, Minecraft) | put text, audio and links in front of the model, which has tools |
| The donation webhook sender | trigger a guaranteed reaction and write a person card |
| Whoever holds the OBS stage URL | draw her, nothing else |

## 3. Entry points

### 3.1 The brain API (FastAPI, `--port`, default `127.0.0.1:8000`)

- The HTTP routes and three WebSockets (`/voice/ws`, `/companion/voice`,
  `/minecraft/console`) of the routers in `src/web/routers/`.
- The `/assets` static mount of the built dashboard and the SPA catch-all, which
  serves a file only if it resolves inside `dist` and otherwise `index.html`.
- There is no `/docs`, `/redoc` or `/openapi.json`.
- The server binds loopback unless `--host` says otherwise.
- uvicorn runs with `proxy_headers=False`, so forwarding headers are read in one
  place (6.4).

### 3.2 The Discord bot's command API (bot process, `127.0.0.1:3030`)

`src/core/skills/voice/bot/api/server.js`. A token check runs before every route,
`/health` included (`api/guard.js`), compares in constant time and refuses
everything when no token is set. JSON bodies are capped. It binds loopback
(`BIND_HOST`, set by `transport.py`); the port is never published.

### 3.3 Bot to brain

The bot sends its per-process token on every call to the brain: the HTTP calls
(`utils/brain.js`) and `WS /voice/ws` (`classes/BrainLink.js`). The target is
`skills.discord.brain_api_url`, which must be a loopback address while sign-in is
on. The bot is started with a minimal environment and `DISCORD_TOKEN`; no
provider key is passed to it.

### 3.4 Minecraft

The brain is the client: it dials the mod at `skills.minecraft.server_url`,
default `ws://127.0.0.1:8080`. The dashboard's console goes through
`WS /minecraft/console`, which is owner only and relays to that URL from the
server, so a browser never reaches the mod. The mod is a separate repository:
what address it binds and whether it checks a credential or an Origin is outside
this document. The brain presents none.

### 3.5 The stage page

An OBS browser source loads `GET /stage` (`stage.html`, its own bundle). It reads
`/stage/config`, `/stage/stream` (SSE), `/stage/model`, `/stage/clips`,
`/stage/clips/{name}`, `/stage/preview` and `/assets`. The dashboard embeds the
same page for its preview.

### 3.6 The donation webhook

`POST /webhook/donation`. The secret is accepted in the `X-Bea-Secret` header or
in `?secret=`, and compared in constant time.

### 3.7 The owner's screen

With the `screen` skill on (off by default), a picture of the desktop or of an OBS
source goes to the model provider with some turns. It is attached to turns from the
dashboard, a voice call, or her own initiative, and not to one that is only about
written chat from Telegram, Discord or a game (`ScreenSkill._for_the_room`). A turn
that answers both the dashboard and Telegram carries it, and whoever is in the call
with her can ask about it: what she says then is up to the model. Pictures are held in memory, one at a time, and are not
written to disk, to the logs or to the conversation. Text on the screen reaches the
model like any other text written by strangers: 3.9 applies to it.

### 3.8 The stream itself

With the `director` skill on (off by default) a chat line can lead her to change the
OBS scene, or to name the winner of a prediction. The limits are in code:

- **Scenes.** Only the ones the owner chose. With none chosen `switch_scene` is not
  offered to the model at all.
- **Payouts.** Naming a winner stops the bets and pays nobody. The points are paid by
  `POST /director/payout/confirm`, which is owner only and is not one of her tools, so no
  text that reaches the model can call it. The request names the prediction and the
  outcome that were on the screen: an answer she has changed since is refused, and so is a
  second click. A setting that is not a plain `false` counts as on.

What stays with the model:

- A chat line can still lead her to stop the bets, to name the wrong winner for the owner
  to refuse, or to call a prediction off, which gives the points back.
- With `confirm_payouts` off she pays by herself. That she should not do it on a viewer's
  word is then an instruction to the model and nothing stronger.
- With sign-in off (`auth: off`, this machine only) there is no session to ask for: any
  local caller is the owner, for this route as for every other.

`TWITCH_BROADCASTER_TOKEN` acts as the owner's account within the scopes it was made
with, and lives in `.env`.

### 3.9 Chat surfaces

Discord, Telegram, Twitch, YouTube and Minecraft chat end up as text in the model's
window. The tools it can call include web search and fetch, sending messages,
the person-card tools and the Minecraft actions. No tool reads a file or the
environment. Something left open with a person in private, how it ended, and the
private line behind a grudge reach the model only on a turn that person alone can
read (`alone_with` in `src/core/social/rooms.py`). `web_fetch` refuses private addresses, on every redirect and at
resolution (`src/core/skills/web/guard.py`). Minecraft build scripts are `exec`ed
in a separate interpreter after an AST allowlist, with an empty environment and
CPU and memory limits (`src/core/skills/minecraft/buildscript.py`); there is no
OS sandbox.

## 4. Who may call what

The table is `src/web/security/grants.py`. **Any route not listed there is owner
only.**

| Caller | Routes |
| --- | --- |
| Public | `GET /health`, `GET /auth/session`, `POST /auth/login`, `POST /auth/setup`, `POST /stage/session`, `GET /stage`, `GET /assets/*`, the SPA catch-all |
| Bot only | `POST /discord/chat`, `POST /discord/audio`, `POST /voice/transcript`, `POST /voice/early`, `WS /voice/ws` |
| Owner or bot | `POST /interrupt` |
| Owner or stage | `GET /stage/config`, `/stage/model`, `/stage/clips`, `/stage/clips/{name}`, `/stage/stream`, `/stage/preview` |
| Webhook secret | `POST /webhook/donation` |
| Owner | everything else |

`GET /update` and `GET /vts/model` do something on the way (a `git fetch`, a
connection to VTube Studio), so another site may not fire them (6.7).

## 5. Decision: one owner

**There is exactly one account, the owner.**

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

People on Discord, Telegram, Twitch or YouTube are not users of the dashboard and get no
account.

Multi-user is not supported. It would need: a separate memory store and recall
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

- A username and a password. Signing in asks for both.
- **argon2id through `argon2-cffi`**: the maintained
  binding of the reference implementation, a `PasswordHasher` with constant-time
  verification and `check_needs_rehash`, wheels for all three platforms, and no
  framework attached. Its default parameters are used (t=3, m=64 MiB, p=4;
  about 40 ms a hash on Apple silicon).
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
- **On a loopback-only server there is a third way in, a ticket.** What starts her
  (her icon, `bea open`, the console) writes the SHA-256 of a random token to
  `data/auth/tickets.json` (`0600`) and opens the browser on `/#open=<token>`;
  `POST /auth/open` trades it for a session. Being able to write that file is
  already being able to reset the password. A ticket works once, for ten minutes (a
  day for the one printed in the console), travels in the fragment, which is never
  sent or logged, and is refused as soon as an owner exists or the server is
  exposed. After the first one, `POST /auth/setup` needs a session, so nobody else
  on the machine can claim the account. `src/web/security/tickets.py`.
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

A test walks the app's routes and, for every one outside the allowlist, calls it
with no credentials and expects `401` (or a `1008` close). The allowlist is
spelled out in the test, so widening it is a visible diff. `app.routes` holds
router wrappers rather than the routes themselves, so the walk descends into them
and asserts a minimum count and a few known paths.

### 6.6 Principals

| Principal | Proof | Grants |
| --- | --- | --- |
| Owner | session cookie | every `O` row |
| Bot | `Authorization: Bearer <per-process token>` | `POST /discord/chat`, `POST /discord/audio`, `POST /voice/transcript`, `POST /voice/early`, `WS /voice/ws`, `POST /interrupt` |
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
documentation says so. `GET`s with side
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

The dashboard is built to fit this policy:

- the theme script is a file served from `public/`, not inline;
- the fonts are self-hosted, so no third party sees the dashboard;
- `style-src 'unsafe-inline'` is kept for the libraries that style at runtime.

`connect-src` never names the Minecraft mod: the console goes through
`WS /minecraft/console` (3.4).

### 6.11 Secrets, files, errors, limits

**Secrets never leave.**

- Every secret, the OBS password and the donation secret included, lives in
  `.env` and is named in `SECRET_ENV_VARS`.

- No response carries a secret: not `GET /config`, `/skills`, `/settings`, not
  the echo of `POST /settings/{key}`. Fields are write-only: the UI learns
  "set / not set" from `/secrets`.
- URLs with a username or password are refused on write and masked on read.
- One `redact()` replaces every known secret value, credentials inside URLs and
  key-shaped strings. It runs once, on the way out: every JSON, text, event
  stream and websocket message, so events, probe details, doctor findings, STT
  status and update output are covered without any route having to remember.
- A secret found in `config.json` (`obs_password`, `donations.secret`) is moved
  to `.env` by the next save, and stays where it is if that write fails.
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
Probe and doctor details stay, since
they are the point, but pass through `redact()`.

**API docs.** The app is built without `/docs`, `/redoc` or `/openapi.json` in any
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

The image has no `.git` and no git binary, so nothing in the container can update
it. `make docker-update` runs on the host, and the dashboard only shows that
command: starting it from there would take the Docker socket, which is root on the
host.

## 7. Threats

Each test is in the suite: Python under `tests/`, the page ones under
`src/web/frontend/test/`.

| # | Threat | Actor, entry, asset | Mitigation | Test |
| --- | --- | --- | --- | --- |
| 1 | Anyone drives an exposed instance | internet, any route, all | 6.1, 6.5 | `test_every_route_outside_the_allowlist_refuses_an_anonymous_caller` |
| 2 | A new route ships open | maintainer error | 6.5 | `test_a_route_added_later_is_owner_only` |
| 3 | Started exposed without auth | owner error, `--host` | 6.1 | `test_server_refuses_to_start_with_auth_off_on_a_public_bind` |
| 4 | Loopback bind published by a proxy | owner error | 6.1 | `test_forwarded_requests_are_refused_when_auth_is_off` |
| 5 | Setup claimed by a stranger | internet, `/auth/setup` | 6.2 | `test_setup_is_refused_without_the_printed_code` |
| 6 | Weak password | owner | 6.2 | `test_a_short_password_is_refused` |
| 7 | Password guessing | internet, login | 6.4 | `test_login_is_refused_after_five_failures`, `test_failures_from_many_clients_lock_login_globally` |
| 8 | Spoofed client address dodges the limit | internet, `X-Forwarded-For` | 6.4 | `test_forwarded_address_is_ignored_from_an_untrusted_peer` |
| 9 | Stolen or stale session | thief, cookie | 6.3 | `test_an_idle_session_expires`, `test_a_session_ends_after_its_lifetime`, `test_logout_revokes_the_session`, `test_a_password_change_ends_every_session`, `test_a_revoked_session_closes_its_event_stream` |
| 10 | Cookie readable or sent cross-site | page, XSS | 6.3 | `test_session_cookie_is_http_only_strict_and_host_prefixed_over_https` |
| 11 | Drive-by writes: `/plan/reset`, `/interrupt`, `/dream/run`, toggles, `/update/apply` | malicious page, simple POST | 6.7 | `test_a_post_without_the_request_header_is_refused_in_local_mode`, `test_a_foreign_origin_is_refused` |
| 12 | Drive-by upload and forged speech | malicious page, raw and multipart POST | 6.6, 6.7 | `test_a_cross_site_upload_is_refused`, `test_bot_routes_require_the_bot_token_in_local_mode` |
| 13 | JSON body smuggled as `text/plain` | malicious page | 6.7 | `test_a_text_plain_json_body_is_refused` |
| 14 | DNS rebinding reads and writes everything | malicious page, loopback | 6.8 | `test_a_foreign_host_header_is_refused` |
| 15 | Cross-origin WebSocket | malicious page, `/voice/ws` | 6.5, 6.7 | `test_a_websocket_without_a_grant_is_closed` |
| 16 | Secrets in `GET` bodies | any reader | 6.11 | `test_no_get_route_ever_returns_a_planted_secret` |
| 17 | Secrets echoed by writes and errors | owner's screen, logs, a thief | 6.11 | `test_a_saved_token_is_not_echoed`, `test_error_text_is_redacted` |
| 18 | Arbitrary file read through config paths | rebinding page, stolen session; keys | 6.11 | `test_the_web_cannot_point_a_path_outside_its_folder`, `test_stage_files_must_be_what_they_claim` |
| 19 | Key redirected to an attacker's endpoint | same | 6.11 | `test_changing_an_endpoint_forgets_its_key` |
| 20 | Auth or update policy changed through the API | stolen session | 6.1, 6.11 | `test_server_and_update_policy_are_not_writable_over_http` |
| 21 | Code execution through the updater | page, session; host | 6.7, 6.11 | `test_update_apply_is_off_when_exposed` |
| 22 | Bot token or traffic redirected | session; token, audio | 6.6 | `test_brain_url_must_be_loopback_when_auth_is_on` |
| 23 | Compromised npm package in the bot reads keys | dependency, environment | 6.6 | `test_the_bot_environment_carries_no_provider_keys` |
| 24 | Stage URL leaks and grants control | whoever sees OBS settings | 6.6 | `test_the_stage_key_reaches_only_stage_reads`, `test_rotating_the_stage_key_ends_stage_sessions` |
| 25 | Faked donations | internet, webhook | 6.6 | `test_the_webhook_needs_a_secret_when_exposed` |
| 26 | Memory or disk exhaustion | internet or page, uploads | 6.11 | `test_an_oversized_body_is_refused_while_streaming` |
| 27 | Internal detail to clients | any | 6.11 | `test_an_unhandled_error_reveals_nothing` |
| 28 | API map and CDN scripts on the origin | internet, `/docs` | 6.11 | `test_api_docs_are_absent_when_auth_is_on` |
| 29 | Script injection or framing | page, XSS, clickjacking | 6.10 | `test_every_response_carries_the_security_headers`, "the pages have no inline script" (`page.test.js`) |
| 30 | Eavesdropping | network | 6.10, 6.12 | `test_hsts_is_sent_for_an_https_public_url`, `test_compose_publishes_only_the_proxy` |
| 31 | Prompt injection reaching tools | chat participant; memory, reputation | residual, section 8 | existing web guard tests; `test_the_web_fetch_guard_refuses_the_brain_api` |
| 32 | Escape from the build script check | chat participant via her; host | residual | existing build script tests |
| 33 | A saved key adds or reads another variable in `.env` | session or page; keys, switches | 6.11 | `test_a_saved_key_cannot_write_or_read_another_variable` |
| 34 | Chat talks her into paying channel points | chat participant; the viewers' points | 3.8 | `test_without_the_owner_no_payment_is_ever_asked_of_twitch`, `test_nobody_but_a_signed_in_owner_can_confirm`, `test_a_click_on_an_answer_she_has_since_changed_pays_nobody` |
| 35 | Chat talks her onto a private scene | chat participant; what is on the scene | 3.8 | `test_with_no_scene_chosen_she_cannot_change_scene`, `test_a_scene_the_owner_did_not_list_is_neither_named_nor_reachable` |

## 8. Residual risks and out of scope

- **Prompt injection.** Someone in chat may talk her into saying, messaging or
  putting in a URL something from her memory. That is a model problem; auth does
  not touch it. Do not tell her what must not be repeated.
- **One credential, everything.** There is no second factor. A stolen password or an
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
- **The Minecraft mod's own socket** is outside this repository, and a local
  page may be able to reach it. Audit it separately.
- **Third parties** (model providers, Discord, Telegram, Twitch, YouTube) see what is sent
  to them.
- **Browser protections** against public pages reaching loopback vary and were
  not relied on or tested.
