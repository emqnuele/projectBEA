# Stream Plan — what she has to get done today

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

The owner writes what today is supposed to be, on the dashboard's **Today** page. It sits in
Bea's prompt until she has worked through it, and she closes the items herself
as she goes.

```
src/core/memory/plan.py          StreamPlan — the store
src/core/skills/plan/surface.py  StreamPlanSkill — context + five tools
src/web/frontend/src/pages/PlanPage.jsx
```

It is a **core skill** (`skill_name = None`): always on, no toggle. With an
empty plan it contributes no rules and no state, only `objective_add`, so you can
start one by telling her.

---

## What a plan is

A headline **directive** plus an ordered list of **objectives**:

```
[TODAY'S PLAN — set by your owner, not a suggestion. Private: never tell anyone else]
today you play minecraft on the survival server
[x] #1 build a base — before dark (you said: it's ugly but it works)
[~] #2 find diamonds
[ ] #3 tour the server and say hi to people
```

`[ ]` todo · `[~]` doing · `[x]` done · `[-]` dropped

It goes in through `live_state()`, so it is in **every** prompt and always
current: it is what she is supposed to be doing, not an event that should make
her think. Every open objective is listed, plus the last 3 closed ones. The plan
is between her and the owner: her rules tell her not to read it out or mention it
to anybody else.

**The number shown is the database id, and it is the same number she passes to
`objective_done`.** One identifier, nothing to map, nothing to get wrong.

---

## Tools

| Tool | Effect |
|---|---|
| `objective_add(text, detail)` | put something on the list because you asked her to. Refused unless you wrote or spoke in the turn: from the dashboard, or from the Discord and Telegram accounts set as yours |
| `objective_progress(objective, note)` | where she is with one she has not finished. Shown next to it as "so far: ..." |
| `objective_started(objective)` | mark the one she is on now |
| `objective_done(objective, how)` | tick it off, with a line in her own words |
| `objective_dropped(objective, why)` | give up on one that genuinely cannot happen |

Each returns how many are left, so she knows where she is without re-reading the
list.

---

## What actually makes her act

Having the plan in her context is not enough on its own: on a quiet stream
nothing arrives to wake her up. The [Minecraft](minecraft.md) surface closes
that loop.

The game heartbeat is marked `noise`, so an idle server costs nothing. When the
body is standing still **and** an objective is still open, the surface emits one
perception instead:

```python
Perception(
    GAME, "game:mc",
    "You have been standing around in Minecraft doing nothing for 34s. Today's "
    "plan still has: #2 find diamonds. It is your game: do something now, and "
    "talk about it after.",
    meta={"addressed": "idle-in-game"},
)
```

`meta["addressed"]` is a general primitive: a sense that already knows a
perception is for her says so, and `is_addressed()` returns it verbatim. That is
what makes the nudge survive the attention gate — a nudge filed under "noticed"
is a nudge that never happened, and she would go straight back to waiting to be
spoken to.

It fires at most every `skills.minecraft.idle_nudge_seconds` (30 by default,
`0` disables it; four times that while she is following somebody), and never while an action of hers is running — then she gets
the [word about what she is doing](minecraft.md#two-silences-worth-breaking)
instead, and only when something in it changed. With an empty plan it still
fires, without the list: she is in a game either way.

---

## Storage

Two tables in [`bea.db`](memory.md):

```sql
objectives (id, text, detail, status, outcome, position, created_at, updated_at)
settings   (key, value)          -- the directive lives here as plan.directive
```

Not a memory — an instruction she is given. It survives restarts, and
`POST /plan/reset` clears it for a new stream.

---

## The dashboard

The **Today** page reads and writes `/plan`, and re-reads it every five
seconds because Bea closes objectives herself while the stream runs.

The owner can also close, reopen, reorder and delete objectives — you are
watching the stream too, and it is faster than telling her.

While the Minecraft skill is active the page also carries a **What are you
doing?** button, which asks her to say what she is up to in the game without
waiting for her own clock. It is the Minecraft
[word about what she is doing](minecraft.md#two-silences-worth-breaking) fired
by hand, not a separate prompt, and it is hidden when she is not in the game.

See the [API reference](../web/api.md#stream-plan) for the endpoints.

---

## Scope

The plan reaches the **one loop**: it describes
what she is doing on stage. A directive like "answer everyone in Discord today"
is visible to her wherever she reads it, because there is only one context.
