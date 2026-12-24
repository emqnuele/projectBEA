# Social Memory — who people are

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

Everyone Bea has ever seen gets a **tally**. Only the people who made themselves
matter get a **card**. That split is what lets her recognise a regular in a chat
of thousands without the prompt filling up with strangers.

```
src/core/skills/social/
├── social.py   SocialMemory: the per-batch hook and four tools
└── people.py   pure decisions: should_promote, promotion_reason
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

## Tools

| Tool | Effect |
|---|---|
| `remember_person(name, note, attitude, also_known_as?)` | her own in-character decision. `also_known_as` names the other names the same person goes by and merges their cards. Always persists — if the platform never gave a stable id, a `named:<name>` identity is synthesized so the card exists anyway |
| `recall_person(name)` | what she knows. Falls back to the raw tally ("seen 12 times across 2 sessions") when there is no card |
| `find_people(about)` | who, among the cards, has these words on theirs: "who plays bass?". Up to 5, best match first |
| `link_person(name, speaking_as?)` | declares that whoever is talking right now is someone she knows under another name. Links only, never creates — only when they told her so themselves |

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

A card stores at most 12 facts (`MAX_FACTS_STORED`) and shows the 6 most recent
(`MAX_FACTS_SHOWN`), so a card that keeps growing never eats the prompt.

---

## Configuration

```json
"social_memory": { "enabled": true }
```

The only other key is `instructions`
([your own](overview.md#your-own-instructions)). The thresholds are constants in `store.py` and `people.py`
(`REGULAR_SESSION_THRESHOLD`, `MAX_FACTS_STORED`, `MAX_FACTS_SHOWN`), because
they are design decisions rather than settings.
