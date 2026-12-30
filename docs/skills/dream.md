# Dream — sleep, self-lore, consolidation

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

Three things that belong together because they are all about Bea knowing
herself:

- **self-lore** — what she has learned about *herself*, always in her prompt
- **hot facts** — a few "right now" things that decay on their own
- **the dreamer** — the offline pass that turns raw days into durable memory

```
src/core/skills/dream/
├── surface.py   DreamSkill — context, the morning pass, the nightly job
├── dreamer.py   Dreamer — the consolidation itself
├── tidy.py      Tidier — merges the lists that have grown
├── matters.py   MattersPass — what is still open with people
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
same pass. `skills.dream.catch_up` turns this off.

**Talking to her while she dreams** follows `skills.dream.interrupt`:

| Value | A person who speaks to her |
|---|---|
| `daytime` (default) | ends a night she is making up by day, and gets an answer. At her own hour, or when she went to sleep by herself, she dreams on |
| `always` | ends any dream |
| `never` | is not answered until she has finished |

The button on the dashboard and `bea dream wake` wake her in every case.

**A dream cut short** loses nothing. The days it had not read stay undreamt,
and the diary pages and open matters it owed are written down
(`dream.pages_owed`, `dream.matters_owed`). `dream.cut_short` stays set until a
dream gets to the end, and the rest is taken up after the next ten quiet minutes,
or at the next night when `catch_up` is off.

Two dates are kept in `settings`. `dream.last_night` is the nightly guard and is
only written by the nightly job, so a nap after midnight does not stand in for
the night. `dream.last_dream` is written by every successful pass, nightly or
not; the dashboard shows the later of the two.

For every un-dreamed [day](../architecture.md#her-days) the dreamer asks the background model to extract a
title, self-facts, per-person facts, what has a day and hot facts, then writes them into the
live stores. Processed days are marked (`sessions.dreamed`), so re-dreaming
is a no-op.

A reply that carries none of the expected keys — an error, an empty object, or
some other JSON the parser found in the reply — is not a consolidation. The
day stays un-dreamed and the next pass tries it again; after
`MAX_DREAM_ATTEMPTS` (3) unusable replies (`sessions.dream_attempts`) it is
marked done and logged as an error, so a day that always fails does not
cost a call every night.

**Self-facts** are what is now true about her own life — something that
happened to her, a decision, something she learned about her own world — and
never her character, which is the soul's. The measure is whether she would still
tell it in a month: coordinates, crafting, inventory, deaths and single steps of a
game are left out, and so is anything still open with one person. The pass is shown the self-facts she
already has (the newest `MAX_KNOWN_SELF_FACTS`) above the transcript, so a night
does not write the same thing again in new words.

**What she already knew** of the people in the day, and what is already planned, is
shown to the pass above the transcript, so a passing "see you sunday" does not become
a second and vaguer note. The day is dated by when it happened, not by when she dreams
it: facts carry a date ("Sunday 4 January", never "Sunday"), and recaps are filed on
the day they are about.

**What stopped being true.** The pass sees the facts of the people in the day, and says
which of them a new one replaces: "moved to Turin" ends "lives in Milan". The old one is
[kept as the past](social.md#facts-now-and-before), not deleted.

**What has a day** goes among the [events](social.md#what-is-coming-up): a new one, one
that was moved or called off, and how one went.

**How much it mattered** is said from 1 to 5 for the day and for each conversation, and
the recaps and the diary page are kept with
[that weight](memory.md#how-much-it-mattered).

**People** are resolved against the stream, which records which account said
each line. A name that exactly one account spoke under in that day resolves
to that account's card (`card_for_identity`): the card the live prompt reads.
A name nobody spoke under — someone talked about — goes through the name path
(`record_person`), which only mints a card at the usual thresholds.

**Waking up** from a finished dream closes the day, starts the next one and empties
the conversation window. A day goes from one dream to the next, however many times
she is started in between. What she keeps of the evening is what the pass said to
carry over, placed at the top of the new window. This is the only place the window
is emptied.

**The diary** is a phase of the pass. Every day the dreamer read with
something said in it gets its page from the [memory](memory.md) skill, awaited
before she wakes (`MemorySkill.write_pages`). A page that already
covers the whole day is left as it is.

**Tidying up** comes after the reading. A pass that only added would leave six
versions of the same plan, so each list that has grown is read as a whole and
handed back shorter: self-facts from 10 notes, a person's from 5, hot facts from
4. It is a model rewriting her memory, so it is kept on a short lead:

- every note must cite the ones it was made from, or it is dropped
- a list never grows and never comes back empty; an unusable answer changes nothing
- what the owner wrote and what she chose to remember herself are never touched
- the list before and after is kept in the dream's record

**What is still open with people** is a step of its own, with its own prompt
(`data/prompts/matters.md`): it reads the days of the night again after the
consolidation, opens at most two [matters](social.md#what-is-still-open) a day,
brings the known ones up to date and closes the settled ones. An error here leaves
the rest of the dream as it is.

- The model proposes and the code decides. Every change carries the exact line that
  proves it, and the line is looked up in the day. An opening needs a line that
  exists in a room that person was in; a closing needs a line of that person or of
  hers, in a room they share, said after the matter was last touched; an update that
  only says nobody brought it up is refused.
- An unusable answer changes nothing.
- Public rooms are read together. What was said in private is read apart, in one
  extra model call for each person who has something in a private room, so nobody's
  secret is in front of the model while it writes about a public one.
- The days to go over are written in `dream.matters_owed` before the dream reads
  anything, so one that is cut short is taken up by the next dream. After three
  unusable answers a day is left alone.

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
one in `dream_steps` for each thing she did: a day reread, a fact about
someone, a recap, a page of the diary. Steps are written as they happen, so the
Dreams page follows a dream live and a dream cut short still shows how far it
got. A dream she was woken from is `woken`, and one the process died in is marked
`interrupted` at the next start.

Each step carries a `line` for people and `data` for the page:

| `kind` | What it records |
|---|---|
| `reading` | a day she starts on: how many lines, which rooms, who was there |
| `title`, `recap`, `carry_over`, `hot_fact`, `profile` | what she concluded from it |
| `self_fact` | something about herself; `new` is false when she already knew it |
| `person` | what a card gained (`learned`), that is not true any more (`forgot`) and how her attitude changed; `card` is null for someone who has not earned one |
| `matter` | something open with a person; `change` is `opened`, `moved`, `closed`, `refused` (with `why`), `lapsed` or `unusable` |
| `event` | something with a day; `change` is `new`, `changed`, `done` or `called_off`, with its `outcome` |
| `tidied` | a list that was merged: `was` and `now` |
| `unusable` | the model's reply could not be used: why, and whether she gave up |
| `diary`, `page` | the diary phase, and each page written |
| `fresh`, `morning` | the new day, and the facts she wakes up with |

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
so a conversation picks up as it was. Every day already consolidated stays
so, and the rest waits for the next dream. Two things are settled on the way out:

- the day she is in, if already consolidated, is closed and a new one opened,
  since a dreamed day is never read again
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
