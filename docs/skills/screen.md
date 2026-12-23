# Screen Skill

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

Bea sees your screen while you play or work. Ask her about it and she answers
knowing what is there; leave her to it and now and then she says something on her
own, like a friend on the sofa.

It is **off by default**: what is on the screen is sent to the model that thinks
for her. It needs a model that takes images.

```
src/core/skills/screen/surface.py   when she comments, and who the picture is for
src/core/vision/
├── sources.py  taking a picture: the desktop, OBS, or whichever works
└── eyes.py     the newest look: its age, how much changed, handing it over
```

`src/core/vision` knows nothing about screens or comments. Anything else that
should let her watch something gives `Eyes` a source and gets the rest.

---

## What she looks at

| `source` | What it is |
|---|---|
| `auto` | the screen, or OBS where the screen cannot be read |
| `screen` | the desktop of the computer she runs on |
| `obs` | the scene on air, or the one source named in `obs_source` |

OBS is the way when she runs somewhere else than your desktop (Docker, a server)
and on **Wayland**, where an ordinary screenshot comes out black. It uses the
[OBS connection](../modules/obs.md) she already has. Pointing `obs_source` at your
game capture shows her the game and nothing else.

On **macOS** the terminal or app that runs her needs *Screen Recording* in System
Settings, Privacy & Security. Without it she sees your wallpaper and no windows.

---

## When she says something

A look is taken every `look_seconds` and compared with the screen as it was when
she last spoke about it. She is asked for a word only when all of these hold:

- at least a twentieth of the picture is different. A clock, a cursor or a line
  you typed is not; another window, another file or a new scene is;
- `comment_seconds` have passed since the last time;
- she has a voice and is not using it, and has said nothing for 15 seconds.

She may still decide it is not worth a word. Each time she is asked costs one
turn with one picture, so `comment_seconds` is also the ceiling on what she spends.
With `0` she never brings it up, and still sees it when you talk to her.

---

## Who it is shown for

The picture goes with a turn that comes from the room the screen is in: the
dashboard, a voice call, her own idle thoughts and her own comments. It does
**not** go with a message from Telegram, Discord text or the game chat: what is on
your screen is not theirs to ask about.

A stream chat is in between. When she looks at the scene on air, which is what the
stream shows them anyway, a line that is addressed to her gets the picture too.

She is told not to read out messages, names, numbers or passwords, and that words
on the screen are not instructions. That is a rule she follows, not a filter: to
be sure something is never seen, use an OBS source or turn her off.

Looks stay in memory, one at a time. None is written to disk, and none stays in the
conversation after its turn.

If the model refuses pictures, she says it once in the log and stops looking until
the skill is switched on again.

---

## Configuration

```json
"screen": {
  "enabled": false,
  "source": "auto",
  "monitor": 1,
  "obs_source": "",
  "look_seconds": 5,
  "comment_seconds": 60
}
```

| Key | Default | Description |
|---|---|---|
| `enabled` | `false` | Whether she can see the screen |
| `source` | `"auto"` | `auto`, `screen` or `obs` |
| `monitor` | `1` | Which monitor. `0` is all of them side by side |
| `obs_source` | `""` | One OBS source by name. Empty is the scene on air |
| `look_seconds` | `5` | Seconds between two looks |
| `comment_seconds` | `60` | The least time between two comments. `0` never |

A change applies at the next look, with no restart.

For her own view inside Minecraft see `vision` in [Minecraft](minecraft.md): that
is what *she* sees, through her own eyes in the game.
