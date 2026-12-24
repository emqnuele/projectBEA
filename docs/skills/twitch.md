# Twitch Skill

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

Reads a Twitch channel's chat and lets Bea talk to it. Chat is not a
conversation she is having, it is the room she is standing in: with a voice she
answers it **out loud**, from the stage, and types into it only when she means
to. With no voice, typing is the only way she answers (see [speak](speak.md)).

```
src/core/skills/twitch/
├── surface.py  TwitchSkill: what reaches her, and one tool
└── irc.py      raw IRC over asyncio; the parsing half is pure
```

The tally, the texture and the events are shared with [YouTube](youtube.md), in
`src/core/skills/stream_chat.py`.

---

## Volume is the whole problem

At thirty messages a minute, one reasoning cycle per message is unaffordable and
also not what a streamer does — a streamer reads chat as a texture and picks out
the lines that are for them. So the skill splits chat in two:

**Every message is tallied.** One INSERT into the roster, cheap enough for
thousands of chatters, whether or not it ever reaches the mind. That is what
makes a regular a regular, and it happens before the gate sees anything.

**Almost none of them wake her.** Messages are deposited at `salience=0.4`
(`chatter_salience`; `0.9` for a cheer), so her name, a hot name or the gate's
presence score is what pulls her in. Everything else is filtered out.

**The rest becomes texture.** `pulse()` renders one line, how many messages
arrived in the last minute and which words keep coming back, from an in-memory
window with no model call. It is in `live_state()`, so it is in every prompt:

```
[TWITCH CHAT]
chat: 34 messages in the last minute, mostly about kekw, ferrari
```

She is aware of chat without deliberating over it.

---

## Cheers, subs and raids

A cheer carries `bits`, which the skill converts into `Author.extra["amount"]`
(100 bits are 1 unit). The attention gate treats any author with an amount as a
donation, which is an unconditional react, past the cooldown and quiet hours.

Subs, resubs, gifted subs, raids and announcements arrive as Twitch
`USERNOTICE` events. Each is deposited at `salience=0.95` and marked as
addressed to her. A sub is worth 5, 10 or 25 units by tier, times the number
gifted. `announce_raids` silences raids, and `announce_subs` the rest.

Bits and sub units are added to the person's donation total in the roster.

---

## Reading works with no credentials

`irc.py` speaks raw IRC over asyncio — the protocol we need is a dozen lines, so
a client library would only drag in another HTTP stack. Read-only works
**anonymously** (`justinfan<random>`, no password), so you can follow chat with
nothing configured but the channel name.

A token is only needed to write back. Without one she is not told of any way to
write here, and the chat is not somewhere `send_message` reaches: she answers
out loud, or not at all.

The connection is TLS on port 6697. It reconnects with a backoff from 2 s to
60 s and answers PINGs; the parsing half is pure and tested against captured
lines.

---

## Tools

| Tool | Effect |
|---|---|
| `twitch_say(text)` | type into the channel. Armed only with a token |

Chat is tagged `twitch:<channel>` and read in the one frame with everything
else. Lines longer than 500 characters are split. Writing is limited to
`say_rate_limit` messages per 30 s, because Twitch times an account out for
going over 20; a line past the limit is dropped with a warning. She cannot
react to messages or whisper on Twitch.

---

## Configuration

```json
"twitch": {
  "enabled": false,
  "channel": "",
  "nick": ""
}
```

| Key | Default | Description |
|---|---|---|
| `enabled` | `false` | Whether she reads the channel |
| `channel` | `""` | Channel to join, without the `#` |
| `nick` | `""` | Her account name. Empty reads anonymously |
| `say_rate_limit` | `19` | Messages she may write per 30 s |
| `announce_raids` | `true` | Whether a raid reaches her |
| `announce_subs` | `true` | Whether subs, resubs, gifts and announcements do |
| `chatter_salience` | `0.4` | How hard an ordinary chat line pulls at her attention |

The token is read from `TWITCH_OAUTH_TOKEN` in `.env`; typing it in the
dashboard writes it there, and it takes effect on restart. Trigger words come
from `attention.trigger_words`.

---

## Setup

1. To only read: set `channel` and toggle the skill on. Nothing else.
2. To also write, make a token of the account she writes as:
   1. On [dev.twitch.tv/console](https://dev.twitch.tv/console) register an
      application with `http://localhost` as its OAuth redirect URL, and copy its
      client id.
   2. Signed in as that account, open this address with your client id in it:

      ```
      https://id.twitch.tv/oauth2/authorize?response_type=token&client_id=YOUR_CLIENT_ID&redirect_uri=http://localhost&scope=chat:read+chat:edit
      ```

   3. Accept. The browser goes to a page that does not load: the token is in its
      address, between `access_token=` and `&`.
   4. Put it in `.env` as `TWITCH_OAUTH_TOKEN`, set `nick` to that account's name
      and restart.

These tokens last about two months. `uv run bea --doctor` says whether the channel
is set, and whether the token works, can write in chat and belongs to `nick`.
