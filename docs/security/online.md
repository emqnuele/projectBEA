# Putting her online

← [Setup](../setup.md) | [Web API](../web/api.md) | [Threat model](threat-model.md)

---

This puts the control room on `https://your.domain`, behind one account. It is
for the owner to use from anywhere. There are no other accounts and no read-only
role: **whoever has the password has everything** (her memory and every conversation, her configuration,
her voice, your model bill). Giving somebody access means giving them the
password, and taking it back means changing it. The only thing meant to be handed
out is the [OBS link](#the-obs-browser-source), which can look and cannot touch.

## What you need

- A Linux server with Docker and the compose plugin.
- A domain name whose `A` (and, if you have IPv6, `AAAA`) record points at it.
- Ports 80 and 443 open to the internet, and nothing else. Port 80 is used to get
  the certificate and to redirect to https.
- An ordinary user allowed to run Docker. She writes `data/` and `state/` as that
  user.

## Steps

**1. Build and configure.** The wizard asks for your model keys and writes them to
`state/.env`; the rest goes to `state/config.json`.

```bash
git clone https://github.com/emqnuele/projectBEA.git
```

```bash
cd projectBEA
```

```bash
make docker
```

**2. Choose the password.** At least 12 characters, not a common one and not built
from her name. This writes a random one that only you can read:

```bash
mkdir -p secrets && (umask 077 && openssl rand -base64 24 > secrets/owner_password)
```

**3. Start her.**

```bash
BEA_DOMAIN=bea.example.com BEA_UID=$(id -u) BEA_GID=$(id -g) docker compose -f docker-compose.online.yml up -d
```

Open `https://bea.example.com` and sign in as `owner` (or the name you set in
`BEA_OWNER_USERNAME`) with the contents of `secrets/owner_password`. If she does not come up, `docker compose -f
docker-compose.online.yml logs bea` says why: she refuses to start with a weak
password, with sign-in off, or with a password that would cross the network in
clear.

Do not run `docker-compose.yml` and `docker-compose.online.yml` at the same time:
they share `data/` and `state/`.

**4. Check it from another machine.**

| Command | Expected |
| --- | --- |
| `curl -i https://bea.example.com/config` | `401` |
| `curl -i http://bea.example.com/` | a redirect to https |
| `curl -m 5 http://bea.example.com:8000/health` | no connection |
| `curl -i https://bea.example.com/docs` | the dashboard's own page, no API map |

## What is running

```
internet ── 80/443 ──> caddy ── private network ──> bea:8000 ── outbound ──> providers
```

- Only Caddy publishes ports. It gets and renews the certificate by itself.
- She shares one internal network with Caddy and believes `X-Forwarded-For` from
  Caddy's address alone, so the sign-in log and the throttle see the real caller.
- Both containers run with a read-only filesystem, no capabilities (Caddy keeps
  the one that lets it bind 80 and 443) and `no-new-privileges`. She runs as an
  ordinary user.
- Keys and memory are never in the image. They are in `state/`, `data/` and
  `secrets/` on the host.

If your server already uses `172.31.250.0/29`, change the subnet, both fixed
addresses and `BEA_TRUSTED_PROXIES` together, in
[a compose file of your own](../updating.md#your-own-docker-setup): editing
`docker-compose.online.yml` stops the updater.

## Signing in

- A session on an exposed server ends after 12 hours unused, or 7 days in any
  case. One reachable only from its own machine lasts 30 days.
- After five wrong passwords an address waits a minute, and longer each time.
  Thirty wrong ones from anywhere close the door to everybody for five minutes,
  longer if it goes on, so a determined stranger can keep you from signing in but
  cannot get in. Sessions already open are not affected.
- **Changing the password:** replace the contents of `secrets/owner_password`,
  then recreate her. Every browser is signed out and the OBS link is replaced.

```bash
BEA_DOMAIN=bea.example.com BEA_UID=$(id -u) BEA_GID=$(id -g) docker compose -f docker-compose.online.yml up -d --force-recreate bea
```

The password comes from that file, so the dashboard's own "change password" form
refuses. Without `BEA_OWNER_PASSWORD_FILE` the first start prints a setup code in
the log, the dashboard asks for it together with a username and a password, and
`bea --reset-password` starts over.

## Keys

A key typed in the dashboard is written to `state/.env` and never sent back to a
browser: the field only says whether one is stored. A key that is set in the
container's environment (an `environment:` or `env_file:` entry you add) wins at
every start over the one the dashboard saved.

Changing the address a key is sent to (a base URL, the OBS host) forgets that
key, so type it again with the new address.

## The OBS browser source

Settings › Access (and Settings › Stream) holds a link ending in `#key=…`. Paste
it into an OBS Browser Source. The key reaches her stage and nothing else, and
"Replace the link" cuts off the old one at once. The part after `#` is never sent
to a server, so it does not end up in access logs.

## What does not work from a server

- **Local sound.** A server has no speakers. Discord calls carry her voice.
- **OBS over WebSocket.** She would have to reach the OBS on your own computer.
  Do not expose OBS to the internet; set the avatar and the caption to the browser
  source instead.
- **VTube Studio**, for the same reason.
- **The Minecraft console** in the dashboard, which dials the mod from your
  browser. It is hidden on an exposed server.
- **Updating from the dashboard.** Maintenance says when there is a new version. The
  update itself runs on the server.

## Updating

In her folder on the server:

```bash
make docker-update
```

It keeps the prompts you edited, backs up her memory and your keys, and goes back
to the previous version by itself if the new one does not start. The domain, the
user and the compose files are read from the running containers.
[What it does →](../updating.md#in-docker)

## Donation webhooks

Set `DONATION_SECRET` in `state/.env` (or in Settings › Donations) and give the
service `https://bea.example.com/webhook/donation` with the secret in the
`X-Bea-Secret` header. A service that can only put it in the address may use
`?secret=`, which any access log along the way will record. Without a secret the
webhook is closed.

## Backups

`data/` holds everything she remembers and `state/` holds your keys. Copy both,
somewhere as private as the server. `data/auth/` holds the password hash and the
open sessions.

## Your own reverse proxy, or no Docker

She treats herself as exposed as soon as she is given a public address. Natively, behind a
proxy on the same machine:

```bash
BEA_PUBLIC_URL=https://bea.example.com BEA_TRUSTED_PROXIES=127.0.0.1 uv run bea --web
```

The proxy must:

- terminate https and be the only way in (keep her on `127.0.0.1`, or firewall the
  port);
- pass the original `Host`, or one listed in `BEA_ALLOWED_HOSTS`;
- set or append `X-Forwarded-For`;
- pass websockets, and not buffer `text/event-stream`.

`BEA_TRUSTED_PROXIES` names the proxy and nothing wider: any address it covers can
claim to be anybody in the sign-in throttle. With a second proxy or a CDN in front
of yours, list it too, or every caller shares its address.

## The switches

| Variable | Effect |
| --- | --- |
| `BEA_PUBLIC_URL` | the `https://` address browsers use; makes her exposed |
| `BEA_AUTH` | `auto` (default), `on`, `off`. `off` is refused when reachable from elsewhere |
| `BEA_OWNER_USERNAME` | the account's name when the password comes from here, `owner` by default |
| `BEA_OWNER_PASSWORD_FILE`, `BEA_OWNER_PASSWORD` | the password; the file is the better of the two |
| `BEA_TRUSTED_PROXIES` | addresses or networks whose `X-Forwarded-For` is believed |
| `BEA_ALLOWED_HOSTS` | extra names she answers to |
| `BEA_ALLOW_REMOTE_UPDATE=1` | lets the dashboard run an update, asking for the password again |
| `BEA_ALLOW_PLAIN_HTTP=1` | serves sign-in over http. Anyone on the path can take the password: only for a port that never leaves the machine |
| `BEA_CONFIG_FILE`, `BEA_ENV_FILE` | where `config.json` and `.env` live |

A second factor is not built in. If you want one, put an authenticating proxy in
front, and leave `/webhook/donation`, `/stage` (with everything under it) and
`/assets` open for the callers that cannot sign in to it.
