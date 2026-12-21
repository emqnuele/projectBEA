# Monologue — the passage of time

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

When nothing has happened for a while, Bea says something anyway — a streamer
filling dead air. "Time passed with nothing in it" is a first-class perception,
and she reacts to it the way she reacts to anything else.

**File:** `src/core/skills/idle.py`. It is very small, because almost none of the
work belongs to the skill.

---

## How it actually fires

```
Consciousness.run()
    │
    ├─ idle skill active?   ──► bus.wait_or_idle(idle_after)
    │                             └─ nothing for `idle_after` seconds
    │                                → Perception(kind=IDLE, surface="idle")
    │
    └─ idle skill off?      ──► bus.drain()
                                  └─ blocks forever until something real happens
```

Two consequences worth knowing:

- **The timer is the gate.** An `IDLE` perception enters the one frame like
  anything else — the bus only emits one after `idle_after` seconds of true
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

Only the prompt rules, and only on a **pure-idle turn**. They are left out of
the system prompt and added to that turn's briefing:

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

## Configuration

The toggle is `skills.monologue.enabled`. The timing knob is **not** in that
block:

```json
"consciousness": {
  "idle_after": 240.0
}
```

| Key | Where | Default | Description |
|---|---|---|---|
| `enabled` | `skills.monologue` | `false` | Whether she may self-trigger at all |
| `prompt_path` | `skills.monologue` | `data/prompts/monologue.md` | The idle rules |
| `idle_after` | `consciousness` | `240.0` | Seconds of silence before an IDLE perception |
