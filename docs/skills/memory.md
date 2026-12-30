# Memory Skill — long-term recall

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

At the end of a day, when she has dreamt, Bea writes a diary entry about it. On every turn, the
entries that resemble what is happening right now are retrieved and injected
into her prompt. That is the whole loop.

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

### How a result is ranked

`rag.py` embeds the query, computes cosine similarity against the candidates,
and mixes in recency so a recent memory beats a marginally more similar old one.
When `sqlite-vec` is installed it narrows the candidates first: it is asked, by
cosine distance, for everything above `min_similarity` (up to 1024 rows), and
recency then decides the order. If that many come back, or without the
extension, the pure-Python scan runs over the rows and returns the same
thing.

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
- what is still open with somebody, except in private
- her last three pages
- how the same conversations had been left: their last recap and last lines
- older pages and notes that resemble the day

So "see you sunday" is written as the trip that was agreed, not as a "maybe". Nothing
from after the day is in it, secret notes are left out, and a part that cannot be read
is skipped. The transcript says when things were said, and the page is about its own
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

The default is **multilingual** on purpose:
`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`. With an
English-only model, non-English sentences collapse into the same region of the
space and retrieval becomes close to random.

Vectors from two different models are not comparable, so changing
`embedding_model` re-embeds everything: `rag.ensure_model()` checks the recorded
model at startup and rebuilds the store if it moved.

The model (~220 MB) is downloaded from Hugging Face on first use into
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
  "diary_pages": 2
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
