# Memory Skill — long-term recall

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

While a day goes on she keeps the moments worth keeping, and when she has dreamt she
writes a diary page about it. On every turn, the memories that have to do with what is
happening right now are brought back into her prompt. That is the whole loop.

Everything Bea remembers lives in one transactional SQLite file,
`data/bea.db`. Embeddings are computed locally by `fastembed` and stored as
float32 blobs in the `memories` table.

```
src/core/skills/memory/
├── memory.py      MemorySkill — the capability
└── generator.py   DiaryGenerator — one LLM call, JSON out

src/core/memory/           (the storage layer, shared with everything else)
├── db.py          SQLite in WAL + a lock; loads sqlite-vec when available
├── known.py       what she knew before a day, for the passes that read one
├── rag.py         embed, recall, recall_split, forget
├── words.py       the words of a line, and the full text index
├── weight.py      how much a memory counts, and for how long
├── today.py       going over the day while it goes on
├── facts.py       what is known about people, now and before
├── events.py      what has a day, and how it went
├── models.py      changing the embedding model while she runs
├── embedder.py    fastembed / ONNX on CPU, lazy
└── schema.sql
```

---

## Recall — two blocks, never one

`context_for(batch)` runs on every batch and returns what she remembers. It
comes back **split by who said it**:

```
[LONG TERM MEMORY]
- [3 days ago] marco said he's building a redstone farm

[THINGS YOU SAID BEFORE — your own past lines, not established facts.
 You made some of them up; don't treat them as true just because you said them.]
- [yesterday] you told chat you own four ferraris
```

Her diary pages come back in a third block of their own, `[YOUR DIARY: ...]`,
with a date and no name in front: a page is hers, not something a person told
her, and not a line she said to someone. They are stored with `source = 'bea'`
and no `who_name`; older stores that filed them under `owner` are put right
when the database opens (`_REPAIRS` in `db.py`).

Bea invents on purpose. Without that split her own inventions come back as
retrieved facts, she builds on them as if they were true, and the fiction
compounds into incoherence. `memories.source` is `'person'` or `'bea'`, and
`rag.recall_split()` returns two lists.

What reaches her is kept small: at most two diary pages (`diary_pages`), cut on a sentence at
420 characters, and nothing about a person whose card is already in front of her
or who was not named. A batch of a few words ("and then?") is searched together
with the lines just before it.

### Looking for something on purpose

Recall is injected on every turn, so she rarely has to ask. Two tools are for when it did not
bring what she needs.

`search_memory` looks for the words in everything ever said to her or by her, then in
her notes. Each of these narrows it, and with any of them the words can be left out
("what did Marco say this week") and only the lines themselves are searched:

| Argument | Keeps only |
|---|---|
| `exact` | lines with exactly this in them, like `grep -i` |
| `said_by` | what one person wrote, on any of their accounts; `me` for her own lines |
| `where` | one place: `dashboard`, `telegram`, `discord`, `minecraft`, `stage` for what was out loud |
| `since`, `until` | from and up to a day, `YYYY-MM-DD` |
| `days` | the last this many days |
| `page` | what comes after the first results |

Every line found carries its number. `read_back(line)` opens the conversation around
it, as it went. `read_back(day)` says which conversations that day had, and with
`where` it reads one of them; `after` goes on from a line. A summary says that they
argued; this is what was said.

Lines from a private conversation stay private, in both tools. A room only one person ever
wrote in is searched only when that person asks in a direct message. Whispers in
the game, and what she and the owner said to each other from the dashboard, are
searched only when the owner asks alone, in the dashboard or a direct message.
This covers the lines themselves: the notes and diary pages that recall brings
back are not split by who is listening, except for secret notes and for
[how things ended](#how-things-ended).

### Notes

`keep_note(note, secret)` writes something down on purpose: a decision, a running
joke, what somebody asked her to keep in mind. The notes that resemble what is
happening come back on every turn in a block of their own, each with the number
`drop_note` takes.

A note kept with `secret` belongs to the person she is alone with, in a direct
message or on the dashboard. It comes back only when she is alone with them again,
and only they can have it thrown away. The owner, alone with her, reads all of them.
In company the tool refuses to keep a secret. Whether to mark one as secret is her
call.

They are rows in `memories` with `scope = 'note'`, so the dashboard's notebook shows,
edits and deletes them, and you can write one for her there.

### How things ended

When something [open with a person](social.md#what-is-still-open) is settled, how it
went is a memory with `scope = 'matter'`. It comes back under `[HOW IT ENDED: ...]`,
at most two at a time, when it resembles what is happening and that person is there or
is named. One settled in private is kept under a key of its own and comes back only
when she is alone with that person, and `search_memory` follows the same rule. The
notebook shows and deletes them; they are not written by hand.

### How things went

Something [with a day](social.md#what-is-coming-up) that is over leaves how it went as a
memory with `scope = 'event'`, dated the day it happened. It comes back like the others.

### What happened this morning

The window does not hold a long day, and the dream comes at night. So the day is gone
over while it goes on (`src/core/memory/today.py`): after 40 new lines and at least 20
minutes, or once a conversation of 8 lines or more has been quiet for ten, the
background model reads that stretch and keeps at most four moments (`scope = 'moment'`)
and whatever has a day. One is not brought back while its lines are still in the window.
`during_day` turns this off, and then only the dream remembers.

### How a result is ranked

A memory is looked for in two ways at once. `rag.py` embeds the query and compares
meanings, and a full text index (`words.py`) looks for its words, each worth more the
rarer it is among her memories: a vector is poor at the one name that settles which
evening is meant. The two add up to one `relevance`, and a memory the model cannot read
is still found by its words. Messages with nothing to look for ("ahah ok") bring
back far less than they used to.

Among those relevant enough, the order also weighs how recent a memory is and
[how much it mattered](#how-much-it-mattered).

With `sqlite-vec` the index is asked for everything above the floor (up to 1024 rows).
If that many come back, or without the extension, a scan of the rows returns the same.

`tools/recall_bench.py` measures all of this on forty invented pages and
seventy-eight questions about them.

### How much it mattered

Each memory is kept with a weight (`memories.importance`), which the dream and the pass
of the day give from 1 to 5: an evening like any other, or one she would still tell in
ten years. What she writes down on purpose and how things ended start above the
ordinary. What weighs more comes back first and stays fresh for longer, and so does what
keeps coming back (`recalled`). What was small, is older than 90 days and never came up
fades: it is there only for whoever asks about exactly that. Nothing is deleted.

The star in the notebook says that one matters, whatever she thought of it.

`min_similarity` (default `0.35`) is the floor below which a result is not a
recollection, just noise.

---

## The diary

A page is written from the stream of one [day](../architecture.md#her-days), and there
is one page per day. Three paths write it; each checks first whether there is a page
that covers the day to its last line, so none of them writes one twice, and one
written halfway through is replaced:

```
DreamSkill.run_dream()                      the main path
    └─ memory_skill.write_pages(sittings)     every day the dream read, awaited
Brain.create_new_session()                  the day turned
    └─ memory_skill.process_previous_session(session_id)
start()
    └─ memory_skill.process_previous_session(session_id)   a day that ended while she was off

each of them:
    ├─ before_the_day(rows)                 what she knew when the day began
    └─ DiaryGenerator.generate_diary(transcript, day, known)
            ├─ background model, JSON mode
            └─ {"diary_content", "tags"}
    └─ rag.remember(text, scope="diary", source="bea")   her own page, no speaker
```

The writer does not get the day alone. `src/core/memory/known.py` puts in front of it,
each thing with its date:

- the facts and the attitude on the cards of the people in that day
- what is planned: hot facts and what she meant to do
- what is still open with somebody
- her last three pages
- how the same conversations had been left: their last recap and last lines
- older pages, recaps and notes that resemble the day

So "see you sunday" is written as the trip that was agreed, not as a "maybe". Nothing
from after the day is in it, and a part that cannot be read is skipped. The transcript says when things were said, and the page is about its own
day, not the one it is written on.

Turning her off writes no page: the day goes on when she is started again.

The generator runs on the **`background`** model pool, never on the mind's — a
diary is not worth the good model, and it must not compete with the part of her
that talks to people.

On shutdown, `save_all_pending()` is awaited by `shutdown()` in `src/cli.py`, so a
page already being written is finished on a clean stop, a crash **and** a Ctrl+C.

Every shutdown step runs through `run_to_completion()`, which shields it from
the cancellation Ctrl+C aims at `main` and bounds it with its own deadline
(`SAVE_GRACE`, 30s — the save talks to an LLM). A step that is interrupted or
runs out of time is logged and skipped; the steps after it still run, because
the last of them is what stops the skills and kills their subprocesses.

`POST /memory/save` writes a page for the day so far. It is written again once the
day is over.

---

## The embedding model

*Settings → Memory* offers two, and changes from one to the other while she runs:

| | Room | Right memory in the first three | A search |
|---|---|---|---|
| **Balanced**, the default: multilingual MiniLM | 240 MB | 87% | 14 ms |
| **Best memory**: `google/embeddinggemma-300m` | 1.2 GB | 96% | 23 ms |

A change (`models.py`) has two halves. The new model is downloaded while she goes on with
the old one. Then it reads everything she has, and until it is done **she stands still**,
as in her sleep: no turn, no dream, and nobody can write to her or wake her. What people
say meanwhile elsewhere stays on her stream, as it does while she sleeps. A dream going on is
waited for. The dashboard says what is happening on every page, with how many memories
are done, and she comes back by herself.

How long it takes depends on how much she has: on a four core machine about 20 pages a
second with the best memory and 65 with the balanced one, so a thousand memories are a
minute or fifteen seconds. If anything goes wrong on the way she stays as she was: the
texts are never touched, and the vectors change all together or not at all.

The numbers are `tools/recall_bench.py` on a four core machine.

The default is **multilingual** on purpose:
`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`. With an
English-only model, non-English sentences collapse into the same region of the
space and retrieval becomes close to random.

Any other fastembed model id can be written in `config.json` as `embedding_model`.
Vectors from two different models are not comparable, so the store records which model
made its own. When it is another one at startup (the id was changed by hand, or fastembed
was updated) the same change runs as soon as she is up, in sight. Until it has finished
she recalls by words alone, and one that is cut short is taken up again at the next start.

The model (~240 MB) is downloaded from Hugging Face on first use into
`embedding_cache_dir`, not at startup — so on a fresh install it is the first
thing she remembers that pays for it. `uv run bea --setup` offers to fetch it at
the end, which is the same download with a progress bar in front of it.

No account and no key: the repo is public. When the download is refused anyway
— a shared IP hitting Hugging Face's anonymous rate limit — the log says so once
and names `HF_TOKEN`, which `.env` is read for like any other secret.

If the model cannot be loaded at all, the brain logs the error and keeps going:
the roster, the person cards and the hot facts still work — only recall is
lost.

---

## Configuration

```json
"memory": {
  "enabled": true,
  "db_path": "data/bea.db",
  "embedding_model": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
  "embedding_cache_dir": "data/embeddings_cache",
  "min_similarity": 0.35,
  "recall_limit": 3,
  "notes_shown": 3,
  "diary_pages": 2,
  "during_day": true
}
```

| Key | Default | Description |
|---|---|---|
| `db_path` | `data/bea.db` | The one file that holds everything she remembers |
| `embedding_model` | multilingual MiniLM | Any fastembed model id |
| `embedding_cache_dir` | `data/embeddings_cache` | Where the ONNX model is cached |
| `min_similarity` | `0.35` | Below this, a match is not a recollection |
| `recall_limit` | `3` | Memories of each kind on a turn |
| `notes_shown` | `3` | Notes on a turn |
| `diary_pages` | `2` | Diary pages on a turn, never more than `recall_limit` |
| `during_day` | `true` | Whether she keeps moments while the day goes on |
| `instructions` | none | [Your own instructions](overview.md#your-own-instructions) |

`"local"`, `"default"` and an empty string as `embedding_model` resolve to the
default model (`embedder.resolve_model`), because fastembed rejects those
names.

---

## Importing a Chroma-era store

`tools/migrate_to_sqlite.py` lifts a Chroma diary and the JSON roster, people,
recent-facts and self-lore files into `bea.db`.

```bash
make migrate
```

runs it with `--dry-run`. To apply, run the script without the flag:

```bash
uv run --with chromadb python tools/migrate_to_sqlite.py
```

`chromadb` is fetched for that command only; it is not a project dependency.

---

## Related

- [Social memory](social.md) — who people are, on top of the same database
- [Dream](dream.md) — the nightly pass that turns raw days into durable memory
- [Architecture → Memory](../architecture.md#memory)
