# Her voice

← [Skills](overview.md) | [Configuration](../configuration.md)

---

Not everybody runs her to stream. Her voice is a skill like the others: switched
off, she never talks out loud and only writes.

**File:** `src/core/skills/speak/surface.py`. **The switches:**
`src/core/expression/outlets.py`.

| Key (`skills.speak`) | Default | What it does |
|---|---|---|
| `enabled` | `true` | whether she has a voice at all |
| `aloud` | `true` | on this machine: the speakers, the dashboard, a stream |
| `calls` | `true` | in Discord calls. Off, she never joins one |
| `dashboard` | `"voice"` | whether what she writes in the dashboard chat is also read out loud (`voice`) or not (`written`). With no voice, or while she is in a call, it is only written |
| `prompt_path` | `data/prompts/speak.md` | how she talks: the `speak` tool, moods, direction |
| `prompt` | `""` | the same text written in the dashboard; when set it wins over the file |

A config with no `speak` block has a voice everywhere. All of it applies live:
turning it off cuts the sentence she is in the middle of.

---

## Where she answers

She answers where she was written to, with what the switches leave her.

| Written to from | With a voice | Without |
|---|---|---|
| the dashboard | `send_message`, also read out loud unless set to written | `send_message` |
| Discord or Telegram text | `send_message` | `send_message` |
| Twitch chat | `speak`, `twitch_say` with a token | `twitch_say` with a token |
| YouTube chat | `speak`, `send_message` with an account | `send_message` with an account |
| Minecraft chat | `mc_chat`, and `speak` | `mc_chat` |
| a Discord call | `speak` | she does not join |
| nobody (idle thoughts, commentary) | `speak` | the turn never starts |

The dashboard is a chat of its own, like one on Telegram: what she says out loud to
a call, to the game or to nobody is not written there. See
[the owner's chat](../architecture.md#the-owners-chat).

---

## How "never" is enforced

Three layers, each enough on its own:

1. **The sink.** `Expression.open_line` refuses a line whose route is closed, so
   no audio is generated whatever asked for it. `Expression.voice_route` is where
   a line started now would go: `call`, `local`, or nothing. A call that drops
   does not fall back on the speakers of somebody who only allowed calls.
2. **The tools.** `speak` is in the schema only while `voice_route` is something.
   The join tools are armed only while calls are allowed, and the bot refuses
   `!join` as well.
3. **The prompt.** `speak.md` is mounted only while she can use it. The last
   block of the system prompt is written from the switches and says what she can
   do now, because the files above it are yours to edit and may still describe a
   voice she no longer has.

Her conversation window is replayed the same way: a line she once spoke is shown
as a note, not as a call to a tool she no longer has.

---

## Presets

**File:** `src/core/presets.py`. In the dashboard, Abilities, "What is she for?".

A preset is a starting point. It sets the switches once, and nothing in the
engine ever asks which one was picked.

| Preset | Her voice | Turns on | Turns off |
|---|---|---|---|
| Companion | out loud, or never | | Discord, Twitch, YouTube, donations, Minecraft |
| Friend on Discord | never, or only in calls | Discord | Twitch, YouTube, donations, Minecraft, idle thoughts |
| Minecraft player | never, or out loud | Minecraft | Discord, Twitch, YouTube, donations, idle thoughts |
| Discord and Minecraft | never, or only in calls | Discord, Minecraft | Twitch, YouTube, donations, idle thoughts |
| Streamer | out loud | Twitch, donations, idle thoughts | |

It also fills in her **role** (`persona.role`): a sentence on what she is there to
do, read every turn and kept apart from who she is. A role you wrote yourself is
never replaced.

The same file reads the switches back in plain words, and points out the ones
that cannot work together, such as donations with no way to thank anybody.
