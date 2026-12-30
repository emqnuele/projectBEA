# Social Memory — who people are

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

Everyone Bea has ever seen gets a **tally**. Only the people who made themselves
matter get a **card**. That split is what lets her recognise a regular in a chat
of thousands without the prompt filling up with strangers.

```
src/core/skills/social/
├── social.py   SocialMemory: the per-batch hook and its tools
└── people.py   pure decisions: should_promote, promotion_reason

src/core/social/
├── rooms.py    which room a line was said in, who was there, who can read it
├── matters.py  the rules on what may open, move or close a matter
└── nudge.py    writing first about one
```

The storage is in [`bea.db`](memory.md): `identities`, `roster`,
`roster_sessions`, `people`, `facts`.

---

## The two tiers

**A tally** (`RosterEntry`) is a row of counters: how many messages, how much
donated, whether there was ever a 1:1, how many distinct sessions. It carries no
generated content, so it costs one INSERT per message and is affordable for
every chatter that ever types.

**A card** (`PersonCard`) is real memory: names across platforms, facts, and how
she feels about them. It is generated, so it is only worth minting for someone
who earned it.

```python
def should_promote(entry) -> bool:
    return (
        entry.donation_total > 0                              # money
        or entry.marked_by_bea                                # she decided to
        or entry.had_1on1                                     # a real 1:1
        or entry.session_count >= REGULAR_SESSION_THRESHOLD   # a regular (3+)
    )
```

`session_count` is `COUNT(*)` over `roster_sessions`, a join table rather than a
counter — "three distinct sessions" is what makes a regular, and a counter that
can double-count would mint cards for one-time visitors.

---

## The per-batch hook

`context_for(batch)` does three things at once, on every batch:

```
for each author in the batch (skipping the dashboard):
    ├─ meta["tallied"]?  ──► already counted by a high-volume surface, skip
    ├─ roster.record(...)     the sighting
    ├─ _maybe_promote(entry)  mints a card the moment the rule fires
    └─ collect their card

→ "[WHO YOU'RE TALKING TO]\n- **marco** (you: he's alright): builds redstone…"
```

Capped at `MAX_CARDS_INJECTED` people so a crowded room cannot take over the
prompt. Cards are injected rather than looked up, so she recognises whoever is
in front of her without spending a tool call to ask.

The owner is the same person everywhere. Their Discord (`admin_id`) and Telegram
(`owner_id`) accounts and the dashboard share one card and a `[YOUR OWNER]`
note, with the name set in Settings › Personality. An account counts only when
it arrives from its own platform: a donation that claims to be the owner does not.

The `tallied` flag matters: [Twitch](twitch.md) counts every message itself,
including the ones the attention gate filtered out. Counting again here would
double them.

---

### What she holds against them

Next to the card is how she stands with that person lately, and the line of theirs
that did it: `(you: they've rubbed you the wrong way lately, over "you sing like a goat")`. The
reason belongs to the person and lasts exactly as long as the feeling shows
([mood](../architecture.md#mood)). One said to her in private is shown only when she
is alone with them; elsewhere the card says how she feels and not why. The owner is
a person like the others here, whichever door they came through.

---

## What is still open

A promise, a debt, a bet, a question nobody answered, an offence not made up for. Each
is a row of `matters` in `bea.db`: who it is with, what it is, why it matters to her,
what would settle it, the line that proves it, the conversation it was born in, its
state, its dates and how it ended.

- At most 5 open (`MAX_OPEN`), and one per person: a new one with the same person
  updates the one there is.
- The [dream](dream.md) opens, updates and closes them, and so can she while she
  talks, with `open_matter` and `close_matter`. The same rules hold for both, in
  `src/core/social/matters.py`: the quoted line has to exist in that conversation,
  the person has to have been there, and a closing takes a line said by that person
  or by her. Silence closes nothing.
- After 14 days with nothing new (`LAPSE_AFTER`) one is let go, without a memory.

### When it comes back

| Where | When |
|---|---|
| `[STILL OPEN BETWEEN YOU]`, under the card | that person is there. It tells her it is background, to bring up only when they give her the opening |
| a [monologue](monologue.md#something-to-start-from) | it was born in public; before any other spark, once a day |
| a message of hers | at most one a day in all. See below |

She writes first through the agenda, like a reminder. A matter can go out when it has
been still for a day, the person has not been around for three hours and she can
write to them in private. It follows `attention.quiet_hours` and `rhythm.enabled`;
with `rhythm.cross_platform` off she only writes in the private chat it was born in.
One she has written about is not asked about again until something new is said about
it.

### Who gets to see it

A matter born in private exists only in private with that person: never in a
monologue, on stream, in a call, in a group or in the game chat. Being alone with her
means a direct message, one author, and no other room in the same turn. The owner's
chat on the dashboard counts as one only while her answers there are written and not
read out loud, since a stream may be listening. This is decided in code
(`alone_with` in `src/core/social/rooms.py`), not in the prompt.

What is born in a call or on the dashboard is private too. A call never counts as
being alone, so what is left open there comes back in a direct message with that
person, or in the owner's chat while it is only written. A matter that was ever private stays private.

### How it ends

The outcome becomes a [memory](memory.md#how-things-ended) with the same privacy. The
Memory page lists what is open, under Intentions, and can close one by hand: that
leaves no memory.

---

## Tools

| Tool | Effect |
|---|---|
| `remember_person(name, note, attitude, also_known_as?)` | her own in-character decision. `also_known_as` names the other names the same person goes by and merges their cards. Always persists — if the platform never gave a stable id, a `named:<name>` identity is synthesized so the card exists anyway |
| `recall_person(name)` | what she knows. Falls back to the raw tally ("seen 12 times across 2 sessions") when there is no card |
| `find_people(about)` | who, among the cards, has these words on theirs: "who plays bass?". Up to 5, best match first |
| `link_person(name, speaking_as?)` | declares that whoever is talking right now is someone she knows under another name. Links only, never creates — only when they told her so themselves |
| `open_matter(who, what, settles, quote, why?)` | keeps in mind something [still open](#what-is-still-open) with someone who is here, or updates it |
| `close_matter(matter, how, quote)` | settles one. Only there while one is open |

---

## Where cards come from

| Source | When |
|---|---|
| promotion | the rule above fires during a batch |
| donation | immediately, on the webhook — money does not wait for a dreamer |
| `remember_person` | she decided to |
| the profiler (`src/core/memory/profiler.py`) | a background pass: first at 20 of someone's messages, then every 50 |
| the [dreamer](dream.md) | overnight, from the whole session |

Every source except the donation webhook mints through one function
(`promote_entry` in `people.py`): an identity whose display name exactly matches a card links to that card
instead of minting a second one, when either

- the identity shared a session with the card, or
- the card is **known only by name** (`is_placeholder`): every identity on it is
  a synthesized `named:<name>`, or it has none left. It has no sessions to
  share, so the first account wearing exactly its name is taken to be that
  person. Once it has an account behind it, it is no longer a placeholder.

Near matches, and two accounts that never shared a session, stay separate —
two different humans with one first name must not become one card.
`repair_duplicate_cards` folds existing duplicates at boot on the same
condition. `link_person` folds the card the speaker was on into the one they
named, once no identity points at it any more.

When two cards do share a name, name lookups answer with the oldest.

### One person, several names

A name with two names written in it (`mela (tommycommandos)`, `mela aka tommy`,
`mela / tommy`, `mela, detta tommy`) is read as one person under both, not as a
third person: `split_aliases` takes it apart, and `unite` folds every card that
answers to one of the names into one. The survivor is the card with a real
account behind it, then the one with a clean name, then the one that knows most.
The other names stay on it as aliases (`named:<name>` identities, so every
lookup by name finds them) and the prompt shows them as "also known as". A name
an account really wears on its platform is never split. The dream's `aka` field
and `remember_person`'s `also_known_as` go through the same `unite`;
`repair_alias_cards` does the same at boot for cards that are split. The dashboard can merge cards by hand with `POST /memory/people/merge`.

### Facts, now and before

Nothing leaves a card by itself (`src/core/memory/facts.py`). In front of her it shows
at most 8 facts: the 3 she learned last, and those that have to do with what is being
said. The rest is one `recall_person` away, so a card that keeps growing never eats the
prompt.

A fact that stops being true is not wrong, it is over. It is kept with the day it ended
and what took its place, so she still knows that somebody used to live in Rome after
they have moved. The person page shows both and can move a fact from one to the other.

---

## What is coming up

An exam, a trip, a birthday: what has a day, the people in it and an ending is an event
(`src/core/memory/events.py`). She writes one down with `event_note` when somebody tells
her, the dream and the pass of the day add what she missed, and you can add yours on the
Memory page, under *Plans*. Two wordings of one plan on the same days are one event.

- Before it, the next two weeks are in front of her under `[WHAT IS COMING UP]`.
- Once it is over she wonders how it went (`[HOW DID IT GO? ...]`) for up to ten days.
  Whoever comes back is asked in the conversation they are having. One who has not been
  heard since is asked once, in private, through the same
  [initiative](../architecture.md#initiative) as everything she starts herself.
- `event_over` keeps how it went, which becomes a [memory](memory.md#how-things-went), or
  that it was called off. `event_change` moves it.
- One that comes every year is set again for the next when it is over.
- One nobody ever spoke of again lapses.

---

## Configuration

```json
"social_memory": { "enabled": true }
```

The only other key is `instructions`
([your own](overview.md#your-own-instructions)). The thresholds are constants in `store.py` and `people.py`
(`REGULAR_SESSION_THRESHOLD`) and `facts.py` (`FACTS_SHOWN`, `NEWEST_SHOWN`), because
they are design decisions rather than settings.
