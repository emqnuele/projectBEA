# Director Skill

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

Bea runs the stream while she is on it. She changes the OBS scene, asks the viewers
with a poll, lets them bet channel points on how something will go, and keeps the
good moments as clips. The biggest ones are kept without waiting for her.

Off by default.

```
src/core/skills/director/
├── surface.py  the tools, what arms them, and the automatic clips
├── helix.py    Twitch: whose token it is, polls, predictions, clips
└── moments.py  what is worth a clip. Pure
```

---

## What she can do, and when

She is only offered what works right now. Close OBS and `switch_scene` disappears
from her tools and from her prompt within ten seconds.

| Tool | Needs |
|---|---|
| `switch_scene` | OBS connected, and another scene to go to |
| `make_clip` | the token with `clips:edit`, or the OBS replay buffer running |
| `start_poll` / `end_poll` | the token with `channel:manage:polls`, on an affiliate or partner channel |
| `start_prediction` / `settle_prediction` / `cancel_prediction` | the token with `channel:manage:predictions`, on an affiliate or partner channel |

She always knows which scene is on air, how the poll is going and how much is bet,
whoever started it: a poll opened by hand, or before a restart, is hers to finish
too. When a poll ends its result comes back to her, so that she can say it.

**Predictions pay out points that cannot be taken back.** She is told to settle one
only on what she saw happen herself, and never because a viewer says so. She can
still get it wrong. If that worries you, turn `predictions` off.

---

## Clips

**The ones she makes.** She calls `make_clip`, goes on talking, and hears back when
it is ready. The address stays in front of her for half an hour, so she can put it
in chat.

**The ones that make themselves** (`auto_clips`):

- a raid;
- a gift worth 20 or more on the donation scale, or what
  [`donations.big_from`](donations.md) says is a big one;
- her dying in Minecraft;
- chat going off: at least 10 lines in 8 seconds, and three times faster than the
  last three minutes. A chat that is always fast is not going off.

A clip is asked for 8 seconds after the moment, so that her reaction is in it, and
two of these are at least `clip_cooldown` seconds apart. None is made while she
sleeps. A raid or a sub that the chat's own skill was told to ignore is not one.

**Where they go.** With the token, on Twitch. Without it, OBS saves its replay buffer
to the computer it runs on, which also works on YouTube. Set the buffer up in OBS
(*Settings, Output, Replay Buffer*) and start it with the stream.

---

## Configuration

```json
"director": {
  "enabled": false,
  "switch_scenes": true,
  "scenes": [],
  "polls": true,
  "predictions": true,
  "clips": true,
  "auto_clips": true,
  "clip_cooldown": 180
}
```

| Key | Default | Description |
|---|---|---|
| `enabled` | `false` | Whether she may touch the stream at all |
| `switch_scenes` | `true` | Whether she may change scene |
| `scenes` | `[]` | The scenes she may put on air. Empty is every one of them |
| `polls`, `predictions`, `clips` | `true` | Each of them on its own |
| `auto_clips` | `true` | Whether the big moments are clipped without her |
| `clip_cooldown` | `180` | Seconds between two automatic clips |

**List your scenes if any of them is private.** A viewer can suggest a scene to her,
and with an empty list there is nothing she could not go to.

---

## The Twitch token

It has to belong to the account that **streams**. `TWITCH_OAUTH_TOKEN` is the one
she writes in chat with, usually another account, and does not work here.

1. On [dev.twitch.tv/console](https://dev.twitch.tv/console) register an application
   with `http://localhost` as its OAuth redirect URL, and copy its client id.
2. Signed in as the broadcaster, open this address with your client id in it:

   ```
   https://id.twitch.tv/oauth2/authorize?response_type=token&client_id=YOUR_CLIENT_ID&redirect_uri=http://localhost&scope=clips:edit+channel:manage:polls+channel:manage:predictions
   ```

3. Accept. The browser goes to a page that does not load: the token is in its
   address, between `access_token=` and `&`.
4. Put it in `.env` as `TWITCH_BROADCASTER_TOKEN`, or type it in the dashboard, and
   restart.

Leave a scope out and she is never offered that tool. The log says what the token
allows when she signs in, and warns if it has less than a week left: these last
about two months.

`uv run bea --doctor` says the same before you go live: whether Twitch takes the
token, which scope is missing for what you have switched on, how long it has left,
and whether the channel is an affiliate or partner. With no token it says what is
left to do through OBS.
