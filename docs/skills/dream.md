# Dream — sleep, self-lore, consolidation

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

Three things that belong together because they are all about Bea knowing
herself:

- **self-lore** — what she has learned about *herself*, always in her prompt
- **hot facts** — a few "right now" things that decay on their own
- **the dreamer** — the offline pass that turns raw sessions into durable memory

```
src/core/skills/dream/
├── surface.py   DreamSkill — context, the morning pass, the nightly job
├── dreamer.py   Dreamer — the consolidation itself
├── tidy.py      Tidier — merges the lists that have grown
└── journal.py   Journal — tells the dashboard what she is doing, as she does it
```

Self-lore is separate from her **soul** (`data/prompts/soul.md`), which never
moves. The soul is who she is; self-lore is what she has picked up since.

---

## Always in context

| Hook | What it adds |
|---|---|
| `context_section` | `## ABOUT YOU` — up to 15 self-facts, capped so a growing lore never takes over |
| `live_state()` | `[HOT FACTS]` — up to 6 live hot facts |

Hot facts have a TTL and prune themselves: an expired row is simply not
selected, so there is no sweeper job.

---

## The morning pass

Runs once at startup, after `clear_source("morning_pass")` so it never
accumulates. It derives volatile facts she would otherwise have no way to know:

- how many days until her birthday, from two weeks before (the structured
  `self_profile`)
- how long it has been since anybody was around
- where each conversation was left, and on which platform, from the recaps of
  the last dream
- up to two people she knows who have been away for 10 to 45 days

---

## The nightly dream

```python
while self.active:
    await asyncio.sleep(300)
    if now.hour != hour or last_dreamed_on == now.date():
        continue
    await self.run_dream()
```

The **hour is checked** rather than a timer being set, so restarting the process
neither skips a night nor doubles one.

**A night she was switched off for** is made up later. A computer at home is off
at four in the morning, and she would never dream at all. When the last night
went by without a dream and left something undreamt, she dreams as soon as
nobody has spoken, and she has said and done nothing, for ten minutes. It is the
same pass, except that the first person who speaks to her ends it and gets an
answer: what was left waits for the next quiet moment. `skills.dream.catch_up`
turns this off.

Two dates are kept in `settings`. `dream.last_night` is the nightly guard and is
only written by the nightly job, so a nap after midnight does not stand in for
the night. `dream.last_dream` is written by every successful pass, nightly or
not; the dashboard shows the later of the two.

For every un-dreamed session the dreamer asks the background model to extract a
title, self-facts, per-person facts and hot facts, then writes them into the
live stores. Processed sessions are marked (`sessions.dreamed`), so re-dreaming
is a no-op.

A reply that carries none of the expected keys — an error, an empty object, or
some other JSON the parser found in the reply — is not a consolidation. The
session stays un-dreamed and the next pass tries it again; after
`MAX_DREAM_ATTEMPTS` (3) unusable replies (`sessions.dream_attempts`) it is
marked done and logged as an error, so a session that always fails does not
cost a call every night.

**Self-facts** are what is now true about her own life — something that
happened to her, a decision, something she learned about her own world — and
never her character, which is the soul's. The pass is shown the self-facts she
already has (the newest `MAX_KNOWN_SELF_FACTS`) above the transcript, so a night
does not write the same thing again in new words.

**People** are resolved against the stream, which records which account said
each line. A name that exactly one account spoke under in that session resolves
to that account's card (`card_for_identity`): the card the live prompt reads.
A name nobody spoke under — someone talked about — goes through the name path
(`record_person`), which only mints a card at the usual thresholds.

**Waking up** from a finished dream starts a new session and empties the
conversation window. What she keeps of the evening is what the pass said to
carry over, placed at the top of the new window. This is the only place the
window is emptied.

**The diary** is a phase of the pass. Every session the dreamer read with
something said in it gets its page from the [memory](memory.md) skill, awaited
before she wakes (`MemorySkill.write_pages`). Pages that already exist are
skipped.

**Tidying up** comes after the reading. A pass that only added would leave six
versions of the same plan, so each list that has grown is read as a whole and
handed back shorter: self-facts from 10 notes, a person's from 5, hot facts from
4. It is a model rewriting her memory, so it is kept on a short lead:

- every note must cite the ones it was made from, or it is dropped
- a list never grows and never comes back empty; an unusable answer changes nothing
- what the owner wrote and what she chose to remember herself are never touched
- the list before and after is kept in the dream's record

It runs on the **`background`** pool, never the mind's: a dream pass is dozens
of calls in a row and must not take the mind's model — or its rate limit —
hostage.

> Waiting for the nightly dreamer would leave a regular a stranger all evening,
> which is why the [profiler](memory.md) also builds person cards during the
> day, on a message count. Per-conversation continuity needs no such pass:
> the dreamer keeps one recap per conversation key, and the morning reads
> those back.

---

## The record of a dream

Every dream leaves a row in `dreams` (when, what started it, how it ended) and
one in `dream_steps` for each thing she did: a sitting reread, a fact about
someone, a recap, a page of the diary. Steps are written as they happen, so the
Dreams page follows a dream live and a dream cut short still shows how far it
got. A dream she was woken from is `woken`, and one the process died in is marked
`interrupted` at the next start.

Each step carries a `line` for people and `data` for the page:

| `kind` | What it records |
|---|---|
| `reading` | a sitting she starts on: how many lines, which rooms, who was there |
| `title`, `recap`, `carry_over`, `hot_fact`, `profile` | what she concluded from it |
| `self_fact` | something about herself; `new` is false when she already knew it |
| `person` | what a card gained (`learned`), lost to make room (`forgot`) and how her attitude changed; `card` is null for someone who has not earned one |
| `tidied` | a list that was merged: `was` and `now` |
| `unusable` | the model's reply could not be used: why, and whether she gave up |
| `diary`, `page` | the diary phase, and each page written |
| `fresh`, `morning` | the new conversation, and the facts she wakes up with |

The same lines go out on the event stream with source `dream`. A record that
cannot be written is logged and never stops the dream.

---

## Sleeping

| Tool | Effect |
|---|---|
| `go_to_sleep(reason)` | she stops reacting, the avatar switches to `sleeping`, the dreamer runs, then she wakes |

While asleep the consciousness loop still drains the bus and frees any waiting
HTTP caller — it just does not think about any of it.

Waking her (`wake_up`) ends the dream where it is and leaves her window alone,
so a conversation picks up as it was. Every sitting already consolidated stays
so, and the rest waits for the next dream. Two things are settled on the way out:

- the sitting she is in, if already consolidated, is closed and a new one opened,
  since a dreamed sitting is never read again
- pages not written yet are kept in `dream.pages_owed`, and the next dream
  writes them

The dashboard asks before it wakes her.

The dashboard can trigger the same pass (`POST /dream/run`) and
wake her (`POST /dream/wake`).

---

## Configuration

```json
"dream": {
  "enabled": true,
  "hour": 4
}
```

| Key | Default | Description |
|---|---|---|
| `hour` | `4` | Local hour at which the nightly consolidation runs |

The dreamer needs the [social](social.md) skill, a background model and the
history manager. If any is missing it logs a warning and stays unwired rather
than failing at startup.
