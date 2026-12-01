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

The control room asks for an account, a username and a password, created on the
first visit. On `127.0.0.1`, the default, whoever opens it first creates it.
Binding any other address, or setting a public URL, also asks for a setup code
from the console, and plain http is refused unless you opt in. [Putting her online](docs/security/online.md) is the supported way to
expose her; the design and what it does not cover are in the
[threat model](docs/security/threat-model.md).

## What is already known, and is not a vulnerability

**A local program can claim an install that has no account yet**, and while
sign-in is switched off (`BEA_AUTH=off`) it can use the dashboard. Web pages
cannot: requests from another site and names that rebind to this machine are
refused, and a way around either is in scope. On a local install the OBS stage
is readable without a key.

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
