# Monologue — the passage of time

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

When nothing has happened for a while, Bea says something anyway — a streamer
filling dead air. "Time passed with nothing in it" is a first-class perception,
and she reacts to it the way she reacts to anything else.

**File:** `src/core/skills/idle.py`. The timer belongs to the bus; the skill
decides how long the wait is, how many silences in a row are worth breaking and
what she is handed to start from.

---

## How it actually fires

```
Consciousness.run()
    │
    ├─ idle skill active?   ──► bus.wait_or_idle(interval_seconds, or idle_after)
    │                             └─ nothing for that many seconds
    │                                → Perception(kind=IDLE, surface="idle")
    │
    └─ idle skill off?      ──► bus.drain()
                                  └─ blocks forever until something real happens
```

Two consequences worth knowing:

- **The timer is the gate.** An `IDLE` perception enters the one frame like
  anything else — the bus only emits one after that many seconds of true
  silence, so it arrives with low priority and she speaks only if something is
  genuinely worth saying.
- **Texture does not count as silence broken.** A surface that heartbeats marks
  it `noise`, and a batch of nothing but noise is swallowed without restarting
  the timer. The game body ticks every few seconds, so without this rule
  Minecraft alone would be enough to keep her from ever noticing a silence.
- **With the toggle off she never self-triggers.** The loop blocks on
  `bus.drain()` instead, so nothing but a real input can wake her.

---

## What the skill contributes

The prompt rules and [something to start from](#something-to-start-from), and only
on a **pure-idle turn**. The rules are left out of the system prompt and added to that turn's briefing:

```python
if is_idle:  # every perception in the batch is IDLE
    idle = self.surfaces.get("idle")
    if idle is not None and idle.active and idle.context_section:
        parts.append(idle.context_section)
```

If a real message arrives in the same batch, the monologue rules are not
mounted at all: she answers the person instead of narrating to an empty room.
The rules live in `data/prompts/monologue.md` and say, in short: keep it short,
stay grounded, ask nobody anything, don't repeat yourself, and saying almost
nothing is fine. The file is read when the skill is set up.

The turn ends the way any turn ends: a step in which she calls nothing, or
`stay_silent`.

With [no voice to use](speak.md) a silence starts no turn at all: there would be
nobody to say it to, so it costs nothing.

This skill is about saying something into a silence. Writing to people first is
[initiative](../architecture.md#initiative).

---

### Something to start from

Left to an empty prompt she makes the same small remark all night. So an idle turn
may carry one thing to start from. Something [still open](social.md#what-is-still-open)
with somebody comes first, if it was born in public, once a day unless there is news.
Otherwise it is picked at random from:

- your `topics`
- what she has learned about herself
- the [notes](memory.md#notes) she keeps in the open
- days that were: diary pages, moments, how things went, the ones that
  [mattered](memory.md#how-much-it-mattered) more often than the others
- what she was doing on this same day, one or more years ago
- what is [coming up](social.md#what-is-coming-up), and what she still does not know the
  ending of

What to say of it, and whether to say it, is up to her. A secret note and a matter born
in private are never here. None of the last 12 comes back.

### An empty room

`in_a_row` stops her after that many thoughts with nothing happening in between.
She then waits, at no cost, for a message, a voice or a game event, and the count
starts over. The game heartbeat does not count as something happening.

---

## Configuration

```json
"monologue": {
  "enabled": false,
  "interval_seconds": 0,
  "in_a_row": 0,
  "topics": [],
  "sparks": true
}
```

| Key | Where | Default | Description |
|---|---|---|---|
| `enabled` | `skills.monologue` | `false` | Whether she may self-trigger at all |
| `interval_seconds` | `skills.monologue` | `0` | Seconds of silence before she speaks. `0` follows `idle_after` |
| `in_a_row` | `skills.monologue` | `0` | Thoughts to an empty room before she waits. `0` for no limit |
| `topics` | `skills.monologue` | `[]` | Things she can go on about |
| `sparks` | `skills.monologue` | `true` | Whether she may start from what she knows and remembers, or only from `topics` |
| `instructions` | `skills.monologue` | none | [Your own instructions](overview.md#your-own-instructions) |
| `prompt_path` | `skills.monologue` | `data/prompts/monologue.md` | The idle rules |
| `idle_after` | `consciousness` | `240.0` | The wait when `interval_seconds` is `0` |
