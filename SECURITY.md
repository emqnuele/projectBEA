# Security

## Reporting a vulnerability

**Do not open a public issue.** Use GitHub's private reporting:
[Report a vulnerability](https://github.com/emqnuele/projectBEA/security/advisories/new).

Include what you ran, what you got, and what an attacker could do with it. You
will get a reply within a few days. This is a side project, not a vendor with
an on-call rotation, and it is better to say so than to promise an SLA nobody
is holding.

## What is in scope

The web API and the control room, the Discord/Telegram/Twitch/Minecraft
surfaces, the setup wizard, the Docker image, and anything that lets input from
one of those reach the filesystem, the database or a shell.

## How the web server is protected

On `127.0.0.1`, the default, the control room asks for no password: whoever can
use this machine's loopback is trusted. Binding any other address, or setting a
public URL, turns sign-in on for every route, and plain http is refused unless
you opt in. [Putting her online](docs/security/online.md) is the supported way to
expose her; the design and what it does not cover are in the
[threat model](docs/security/threat-model.md).

## What is already known, and is not a vulnerability

**Any local program can use the dashboard while sign-in is off.** Web pages
cannot: requests from another site and names that rebind to this machine are
refused, and a way around either is in scope.

**The owner can do anything.** There is one account. A signed-in browser can
rewrite her, spend your model credits and read everything she remembers.

**`BEA_ALLOW_PLAIN_HTTP=1` sends the password in clear.** It exists for a port
that never leaves the machine.

**Prompt injection can make her talk.** Somebody in chat may talk her into
repeating something she remembers. A skill or a prompt that gets a **key** out of
her is in scope.

**She runs on your keys.** Keys sitting in a file on your own machine are not a
vulnerability.

## Supported versions

The latest commit on `main`. There is no backport branch.
