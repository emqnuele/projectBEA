# YouTube Skill

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

Reads the live chat of a channel's stream and lets Bea talk to it. She treats it
the way she treats [Twitch](twitch.md): it is the room she is standing in. With a
voice she answers it **out loud**, and she types into it only if she has an
account to type with.

```
src/core/skills/stream_chat.py   what every stream chat shares: tally, texture, events
src/core/skills/youtube/
├── surface.py  YouTubeSkill: what reaches her, and what she writes
├── live.py     finding the stream and following its chat
├── api.py      writing, through the official API
└── parse.py    YouTube's JSON as lines and events; pure
```

---

## Reading needs no key

`live.py` reads the chat the way a browser does, from the page anybody can open.
The official API charges for every look at a chat, and its free allowance is
gone in under three hours of stream, so it is used only to write.

One loop does all of it:

1. opens `/<channel>/live` to find the stream. A channel that is not live is
   asked again every minute;
2. follows the chat, a look every 2.5 seconds. It reads the whole chat, not the
   "top chat" YouTube shows first;
3. when the stream ends, goes back to looking for the next one.

What was said before she came in is not read to her. After a dropped connection
she picks up where she left off, and no line reaches her twice. A line held for
review is read when a moderator lets it through, and one taken down before she
looked never reaches her.

This is the site's own interface, not a documented one. YouTube can change it,
and then the skill logs what it could not read and keeps trying.

---

## What reaches her

Every line is tallied in the roster and deposited at `chatter_salience`; the
crowd becomes one line of texture in every prompt, exactly as on
[Twitch](twitch.md):

```
[YOUTUBE CHAT]
chat: 34 messages in the last minute, mostly about boss, music (channel=fV-q-wwyzps)
```

These are events, at `salience=0.95` and marked as addressed to her:

| Event | Counted as |
|---|---|
| Super chat, super sticker | what was paid, on one rough scale: ¥1,000 is not a thousand euros |
| Gift | noticed, with no amount: YouTube does not say one |
| New member | 5 units |
| Gifted memberships | 5 units each |
| Membership milestone | noticed, no money |
| Raid (another channel's redirect) | noticed, no money |

`announce_raids` silences raids, and `announce_members` the membership ones.
Money always reaches her.

---

## Writing

Optional. It goes through the official API, so it needs a Google account and a
project of your own. Without one she is never offered this chat as somewhere to
write.

With one, `send_message` reaches `youtube`. Lines are at most 200 characters and
several lines become one message, because every message costs 20 of the 10,000
units a day Google gives a project: about 500 messages. When they run out she
stops trying for half an hour at a time, and the log says why.

YouTube has no replies, private messages or reactions for bots. A line that
answers somebody starts with their `@name`.

---

## Configuration

```json
"youtube": {
  "enabled": false,
  "channel": "",
  "client_id": ""
}
```

| Key | Default | Description |
|---|---|---|
| `enabled` | `false` | Whether she reads the chat |
| `channel` | `""` | A handle (`@bea`), a channel id, or a link to the channel or to one stream |
| `client_id` | `""` | The Google client she writes through. Empty only reads |
| `say_rate_limit` | `10` | Messages she may write per 30 s |
| `announce_raids` | `true` | Whether a raid reaches her |
| `announce_members` | `true` | Whether new members, milestones and gifted memberships do |
| `chatter_salience` | `0.4` | How hard an ordinary chat line pulls at her attention |

`YOUTUBE_CLIENT_SECRET` and `YOUTUBE_REFRESH_TOKEN` are read from `.env`. Typing
them in the dashboard writes them there, and they take effect on restart.

---

## Setup

**To only read:** set `channel` and toggle the skill on. An unlisted stream is
not on the channel page, so give her its own link. A private one cannot be read.

**To also write:**

1. In the [Google Cloud console](https://console.cloud.google.com/) create a
   project and enable the **YouTube Data API v3**.
2. Under *Google Auth Platform* set up the app as *External* and **publish** it.
   An app left in *Testing* gives tokens that stop working after seven days.
3. Create an OAuth client of type *Web application* with
   `https://developers.google.com/oauthplayground` as an authorised redirect URI.
   Its id goes in `client_id`, its secret in `YOUTUBE_CLIENT_SECRET`.
4. Open the [OAuth Playground](https://developers.google.com/oauthplayground/),
   and in the gear menu tick *Use your own OAuth credentials* and paste both.
5. Authorise the scope `https://www.googleapis.com/auth/youtube.force-ssl`, signed
   in as the account she writes as. Google warns that the app is unverified: it
   is yours.
6. Exchange the code for tokens, and put the refresh token in
   `YOUTUBE_REFRESH_TOKEN`.

Use a channel of her own rather than yours, so that chat can tell who is talking.

**To check it:** `uv run bea --doctor` looks for the channel and tries the refresh
token, which spends no quota. A channel that is not live passes. A link to a stream
that is over does not: it is good for that stream only.
