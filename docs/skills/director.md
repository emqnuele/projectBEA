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
├── surface.py  the tools, what arms them, the payouts and the automatic clips
├── payout.py   the winner waiting for your yes, kept on disk
├── scenes.py   the scenes OBS has
├── helix.py    Twitch: whose token it is, polls, predictions, clips
└── moments.py  what is worth a clip. Pure
```

---

## What she can do, and when

She is only offered what works right now. Close OBS and `switch_scene` disappears
from her tools and from her prompt within ten seconds.

| Tool | Needs |
|---|---|
| `switch_scene` | OBS connected, and a scene you [chose for her](#scenes) that is not the one on air |
| `make_clip` | the token with `clips:edit`, or the OBS replay buffer running |
| `start_poll` / `end_poll` | the token with `channel:manage:polls`, on an affiliate or partner channel |
| `start_prediction` / `settle_prediction` / `cancel_prediction` | the token with `channel:manage:predictions`, on an affiliate or partner channel |

She always knows which scene is on air, how the poll is going and how much is bet,
whoever started it: a poll opened by hand, or before a restart, is hers to finish
too. When a poll ends its result comes back to her, so that she can say it.

---

## Scenes

She can only put on air the scenes you choose. **With none chosen she cannot change
scene at all**: `switch_scene` is not among her tools, so no viewer can talk her
into it. She still knows which scene is on air.

Choose them in *Settings, Director*. With OBS connected the page lists the scenes OBS
has, to tick. Without it, it shows the ones already chosen and takes a name typed
exactly as OBS has it; upper and lower case do not matter.

Leave out any scene that shows something private: a viewer can suggest a scene to
her, and she may say yes to any you ticked.

---

## Predictions: she names the winner, you pay

A payout cannot be taken back, so she does not make it. When she says how a
prediction went, Twitch stops taking bets and the points stay where they are. The
dashboard shows the question on every page, with the winner she named and the points at
stake, and two buttons:

- **Confirm and pay** settles it on Twitch, and she is told so that she can say it.
- **Refuse** pays nobody. The prediction stays open and she is told she was wrong:
  she can name another winner or call it off.

Only the dashboard can answer. Nothing written or said to her counts, on any
platform and whoever writes it, you included: the confirmation is not one of her tools.

**Do not leave it waiting.** While it waits the viewers' points are held and no other
prediction can start. If no winner is chosen within 24 hours, Twitch
[gives all the points back](https://dev.twitch.tv/docs/api/predictions/#ending-a-prediction).

| If, while it waits | Then |
|---|---|
| you restart her | the question is still there. It can be confirmed once Twitch has said how the prediction is doing, a few seconds after the start |
| you settle or cancel it on Twitch | the question goes away within ten seconds, and she is told how it ended |
| you click twice, or in two windows | it is paid once. The second click is told so |
| she names another winner | the question changes. A click on the old one pays nobody |
| she calls it off | the points go back at once, without asking you |
| the skill is off | the question stays, and can only be refused. Turn the skill on to pay, or settle it on Twitch |
| Twitch does not answer | the question stays until Twitch says whether it was paid |

Turn `confirm_payouts` off and she pays as soon as she names the winner. She is told to
do it only on what she saw happen herself, never because a viewer says so, but that is
an instruction to a model: she can get it wrong, or be talked into it.

`cancel_prediction` never asks: it gives everybody their points back.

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
  "confirm_payouts": true,
  "clips": true,
  "auto_clips": true,
  "clip_cooldown": 180
}
```

| Key | Default | Description |
|---|---|---|
| `enabled` | `false` | Whether she may touch the stream at all |
| `switch_scenes` | `true` | Whether she may change scene |
| `scenes` | `[]` | The scenes she may put on air. Empty is none |
| `polls`, `predictions`, `clips` | `true` | Each of them on its own |
| `confirm_payouts` | `true` | Whether the points of a prediction wait for your yes on the dashboard. Off, she pays them herself |
| `auto_clips` | `true` | Whether the big moments are clipped without her |
| `clip_cooldown` | `180` | Seconds between two automatic clips |

A prediction waiting for you is kept in `data/director_payout.json`.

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
whether the channel is an affiliate or partner, and whether you have chosen any
scene for her. With no token it says what is left to do through OBS.
