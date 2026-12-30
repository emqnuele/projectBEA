# Skills — the capability layer

← [Back to README](../../README.md) | [Architecture](../architecture.md)

---

## What a skill is

A **skill** is one capability of the single consciousness. There is one loop —
the consciousness — and a skill plugs into it by doing any subset of these:

| Hook | What it does |
|---|---|
| perceive | pushes `Perception` objects onto the bus — this is a *sense* |
| `tools()` | tools armed only while the skill is active |
| `context_section` | static prompt rules mounted while active |
| `context_for(batch)` | prompt content computed from the current batch (e.g. recall) |
| `live_state()` | volatile state injected into every frame (e.g. where she is in the game) |
| `left_undone(batch, acted)` | a word for her when a turn is ending with this skill's world still waiting; the turn gets one more step (Minecraft: she only talked, her hands are empty) |
| `held_back(batch)` | tools not offered on the first step of a turn (Minecraft, told she is standing around: act first, talk after) |
| `picture(batch)` | what she sees right now; sent with that one request and kept nowhere |
| `attachments(batch)` | pictures somebody sent her through this skill |
| `went_blind()` | told that the model refused the picture |
| `start()` / `stop()` | owns infrastructure — a subprocess, a WebSocket, a poller |

**File:** `src/core/skills/base.py`

```python
class Skill:
    name: str                        # unique id, e.g. "voice:discord"
    skill_name: Optional[str] = None # config/UI toggle key; None = core, always on

    def __init__(self, config, bus, expression, context=None)
    def initialize(self) -> None                  # one-time setup, no connections
    async def start(self) -> None                 # gated by `enabled`
    async def stop(self) -> None
```

`enabled` reads `config.skills[skill_name].enabled`. **The UI is the single
source of truth** — Bea can never arm a capability by herself. A skill with
`skill_name = None` is core: always on, never shown as a toggle. A skill reaches
the rest of the engine only through what `SkillContext` lists: `memory`,
`history_manager`, `event_manager`, `skill_registry`, `consciousness`, `stt`,
`llm`, `obs` and `model_for(role)`.

---

## `SkillRegistry`

The catalog. It has no loop and no scheduler: the consciousness iterates it when
it builds a prompt or dispatches a tool.

```python
registry.all()              # every skill
registry.active()           # the ones currently running
registry.toggleable()       # the ones with a config key (what the UI lists)
registry.get(name)          # by `name`
registry.get_by_key(key)    # by `skill_name`
registry.context_sections() # static rules from active skills
registry.dynamic_context(batch)
registry.live_states()
registry.pictures(batch)
registry.tools()            # every tool from every active skill
```

A skill that raises while building its context is logged by name and left out of
that turn; the turn goes on.

The classes are listed in `SKILL_CLASSES` (`src/core/brain.py`).
`AIVtuberBrain._build_consciousness()` instantiates, initializes and registers
each one, and `Consciousness.start()` calls `start()` on them.

---

## The skills

| Skill | `name` | toggle | What it does |
|---|---|---|---|
| `SpeakSkill` | `speak` | `speak` | [her voice](speak.md): whether she talks out loud, and where |
| `ChatSurface` | `chat:ui` | — (core) | the [owner's chat](../architecture.md#the-owners-chat) on the dashboard, read and written |
| `PresenceSkill` | `social:presence` | — (core) | writing to a person wherever they are, and deciding to do something later |
| `ClockSkill` | `clock` | — (core) | the day, the time and how long she has been up |
| `StreamPlanSkill` | `plan` | — (core) | [today's objectives](plan.md); while the plan is empty, only the tool to add to it |
| `VoiceSurface` | `voice:discord` | `discord` | [Discord](discord.md) voice + text; owns the node subprocess |
| `TelegramSkill` | `chat:telegram` | `telegram` | [Telegram](telegram.md), in-process |
| `TwitchSkill` | `chat:twitch` | `twitch` | [Twitch](twitch.md) chat, read anonymously |
| `YouTubeSkill` | `chat:youtube` | `youtube` | [YouTube](youtube.md) live chat, read without a key |
| `DonationSkill` | `donation` | `donations` | [donations](donations.md) via webhook |
| `MinecraftSurface` | `game:mc` | `minecraft` | [the game body](minecraft.md) |
| `IdleSurface` | `idle` | `monologue` | [the passage of time](monologue.md) |
| `MemorySkill` | `memory` | `memory` | [long-term recall](memory.md) and the diary |
| `SocialMemory` | `social` | `social_memory` | [who people are](social.md) |
| `DreamSkill` | `dream` | `dream` | [sleep, self-lore, consolidation](dream.md) |
| `WebSkill` | `web` | `web` | [searching, and reading pages](web.md) |
| `ScreenSkill` | `screen` | `screen` | [watching your screen](screen.md) while you play or work |
| `DirectorSkill` | `director` | `director` | [running the stream](director.md): scenes, polls, predictions, clips |

---

## Tools by owner

The ways of answering belong to the mind itself (`src/core/mind/tools.py`), not
to a skill. Which of them she has follows [the switches](speak.md). Everything
else is armed by whichever skill is active:

| Owner | Tools |
|---|---|
| the mind | `stay_silent`, `send_message`, `react`, `say_nothing`; `speak` only while she has a voice |
| `plan` | `objective_add`; `objective_started`, `objective_progress`, `objective_done`, `objective_dropped` while there is a plan |
| `social:presence` | `remember_to`, `event_note`; `event_change` and `event_over` while something is ahead or just over; `reminder_move` and `reminder_drop` while something is open; `where_can_i_reach` and `message_person` while `rhythm.cross_platform` is on |
| `clock` | none; it contributes to every turn's state |
| `voice:discord` | `discord_send_message`, `discord_reply`, `discord_react`, `discord_send_dm`, `discord_list_voice_channels`, `discord_join_voice`, `discord_leave_voice`, `discord_summon` |
| `chat:telegram` | `telegram_send_message` |
| `chat:twitch` | `twitch_say` |
| `donation` | `recall_donors` |
| `game:mc` | every game tool: `find_block`, `craft_item`, `move_to`, `attack_entity`, `build_template`, `mc_chat`, `stop_moving`, … (full list in [minecraft](minecraft.md#tools)) |
| `social` | `remember_person`, `recall_person`, `find_people`, `link_person`, `open_matter`; `close_matter` while something is [open](social.md#what-is-still-open) with somebody |
| `dream` | `go_to_sleep` |
| `web` | `web_search`, `web_fetch` |
| `director` | `switch_scene`, `make_clip`, `start_poll` or `end_poll`, `start_prediction` or `settle_prediction` and `cancel_prediction` |
| `memory` | `keep_note`, `drop_note`, `search_memory`, `read_back`; what is relevant is injected every turn via `context_for` |

Some of those are armed by the skill's own state rather than by its toggle:
`discord_join_voice` and `discord_summon` only while she may talk in calls,
`discord_leave_voice` only while she is in one, the `objective_*` tools (all but
`objective_add`) only while there is a plan, `twitch_say` only with a token, the `director` ones only with OBS or a Twitch
token that allows them (`switch_scene` also needs a scene you chose for her), the game tools only while
the mod is connected. So the registry is assembled from the
live skills on **every** read rather than cached — the whole set costs
microseconds, and a prompt naming a tool the schema does not carry is a call
she invents. `unarmed` (`src/core/mind/operating.py`) logs an `ERROR` when the
two disagree.

Written answers go through the unified tools — `send_message(platform,
channel, text)`, `react`, `say_nothing` — with the destination in the
arguments. `send_message` names, and accepts, only the platforms something can
actually deliver to: minecraft is typed into with `mc_chat` and a donation has
no channel to answer in, so neither is a destination. There is no `speak` on a
written channel: answering out loud is impossible by construction, not by a
rule in the prompt. The one exception is the owner's chat on the dashboard, whose
answers can be [read out loud](speak.md) as well.

---

## Your own instructions

Every skill with a switch takes `instructions`: what you want from her there, in
your own words ("on Twitch greet the mods by name", "in calls never talk about
politics"). Each has a **Your instructions** box in its settings.

```json
"twitch": { "enabled": true, "instructions": "greet the mods by name" }
```

They are mounted after the skills' own rules, in one block that says they win
where the two differ, and only while that skill is on. Those of `monologue` are
read only on an idle turn, like the rest of its rules. Up to 2000 characters each
(`OWNER_RULES_CHARS` in `base.py`), and a change applies from her next turn. Core
skills, which have no switch, take none: use her soul or the operating manual.

---

## Reminders

This is for what she has to do. What is going to happen has a place of its own:
[what is coming up](social.md#what-is-coming-up).

`remember_to` is how she keeps a promise. It takes `in_minutes`, or `at` (`21:30`
for the next one there is, `2026-12-24 21:30` for a day, in her configured
timezone), and `repeat` (`daily`, `weekdays`, `weekly`) when it should keep coming
back.

| It was made | It comes back |
|---|---|
| with `who` | in private to them, wherever she can reach them |
| in one written conversation, the owner's chat on the dashboard included | in that conversation |
| in a stream chat she can only read | to her, on stage, where that chat hears her |
| anywhere else: a call, the game | to her, on stage |

What is due is checked every 20 seconds, apart from the slower
[initiative](../configuration.md#rhythm) tick, and not while she sleeps. When the
person or the platform is out of reach it is tried again until it has been due for
a week, then dropped; one that repeats waits for its next time instead.
Open ones are in every prompt under `[YOU MEANT TO]`, each with the number that
`reminder_move` and `reminder_drop` take. You can add, move and close them on the
Memory page.

---

## Two shapes of skill

**A platform** (Discord, Telegram, Twitch, YouTube) extends `PlatformSkill`
(`src/core/skills/platform.py`) instead of `Skill`. It only owes three things —
`platform`, a way to build an `Author`, and a way to send text — and inherits
perception building, the humanizer delivery and the conversation tools.

A stream chat extends `StreamChatSkill` (`src/core/skills/stream_chat.py`), a
platform whose people are watching her. It adds the tally, the texture line and
the events, and sets `audience`: what she says out loud counts as an answer
there. A platform she can only read says so with `can_write`.

**Everything else** extends `Skill` directly.

---

## Adding a skill

1. Create `src/core/skills/my_skill/surface.py`:

```python
from src.core.skills.base import Skill


class MySkill(Skill):
    name = "my:skill"
    skill_name = "my_skill"   # the config/UI toggle key

    def initialize(self) -> None:
        self.setting = self.config.skills.get("my_skill", {}).get("setting", "default")

    def tools(self):
        if not self.active:
            return []
        return [...]
```

2. Add the class to `SKILL_CLASSES` in `src/core/brain.py`.
3. Add its default block to `BrainConfig.skills` (`src/core/config.py`) and to
   `config.example.json` under `skills`.

It appears on the dashboard's Abilities page and can be toggled at runtime. For
a title, icon and description there, add a `CATALOGUE` entry in
`src/web/frontend/src/pages/SkillsPage.jsx`; for a settings page, add a
`Section` to `src/core/settings_schema.py` and its entry in the dashboard's
settings navigation.

If it is a text platform, extend `PlatformSkill` instead and the roster, person
cards and attention priorities work with no extra code —
they are all keyed on `Author` and `conversation_key`.
