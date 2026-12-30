-- Bea's memory, in one transactional file.
--
-- Timestamps are REAL epoch seconds, which is what the rest of the code
-- compares against. No parsing, no timezone.

-- --- people -----------------------------------------------------------------

-- The rich card: only for people who earned one (donors, regulars, 1:1s, or
-- whoever Bea decided to remember).
CREATE TABLE IF NOT EXISTS people (
    person_id       TEXT PRIMARY KEY,
    primary_name    TEXT NOT NULL DEFAULT '',
    attitude        TEXT NOT NULL DEFAULT '',      -- how Bea feels about them
    promoted_reason TEXT NOT NULL DEFAULT '',
    -- their message count at the last profiling pass
    profiled_count  INTEGER NOT NULL DEFAULT 0,
    -- how she stands with them right now, and when that was last true. Decays
    -- toward neutral on read, so a grudge fades without anyone sweeping it.
    warmth          REAL NOT NULL DEFAULT 0,
    warmth_at       REAL NOT NULL DEFAULT 0,
    -- the line that did it, and whether it was said to her alone
    warmth_why         TEXT NOT NULL DEFAULT '',
    warmth_why_private INTEGER NOT NULL DEFAULT 0,
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL
);

-- One row per account. `identity` is "platform:native_id" and is the source of
-- truth; display_name is cosmetic and changes. Several identities may point at
-- the same person — that is the cross-platform merge.
CREATE TABLE IF NOT EXISTS identities (
    identity     TEXT PRIMARY KEY,
    person_id    TEXT REFERENCES people(person_id) ON DELETE SET NULL,
    platform     TEXT NOT NULL,
    native_id    TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    first_seen   REAL NOT NULL,
    last_seen    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_identities_person ON identities(person_id);
CREATE INDEX IF NOT EXISTS idx_identities_name ON identities(display_name);

-- The cheap tally kept for everyone: no generated content, just counts, so it
-- is affordable for thousands of chatters.
CREATE TABLE IF NOT EXISTS roster (
    identity       TEXT PRIMARY KEY REFERENCES identities(identity) ON DELETE CASCADE,
    message_count  INTEGER NOT NULL DEFAULT 0,
    donation_total REAL    NOT NULL DEFAULT 0,
    had_1on1       INTEGER NOT NULL DEFAULT 0,
    marked_by_bea  INTEGER NOT NULL DEFAULT 0,
    promoted       INTEGER NOT NULL DEFAULT 0
);

-- Distinct sessions an identity showed up in. A join table, not a counter:
-- "3+ distinct sessions" promotes a regular, and double-counting would mint
-- cards for one-time visitors.
CREATE TABLE IF NOT EXISTS roster_sessions (
    identity   TEXT NOT NULL REFERENCES identities(identity) ON DELETE CASCADE,
    session_id TEXT NOT NULL,
    PRIMARY KEY (identity, session_id)
);

-- What Bea knows about a person. UNIQUE keeps the dreamer from re-adding the
-- same fact every night. One that stopped being true keeps its row, with when.
CREATE TABLE IF NOT EXISTS facts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id  TEXT NOT NULL REFERENCES people(person_id) ON DELETE CASCADE,
    text       TEXT NOT NULL,
    -- 'dreamer' | 'day' | 'profiler' | 'bea' | 'owner' | 'seed'
    source     TEXT NOT NULL DEFAULT 'dreamer',
    created_at REAL NOT NULL,
    ended_at   REAL NOT NULL DEFAULT 0,          -- 0 while it is still true
    replaced_by INTEGER NOT NULL DEFAULT 0,      -- the fact that took its place, or 0
    embedding  BLOB,
    UNIQUE (person_id, text)
);
CREATE INDEX IF NOT EXISTS idx_facts_person ON facts(person_id, id);

-- --- conversations ----------------------------------------------------------

-- The whole stream, keyed "platform:channel_id". Every perception the bus
-- carries is written here as it is drained, and so is everything she says
-- back: this is the only complete record of what happened, and the only thing
-- the consolidation reads.
CREATE TABLE IF NOT EXISTS messages (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_key TEXT NOT NULL,
    platform         TEXT NOT NULL DEFAULT '',
    channel_id       TEXT NOT NULL DEFAULT '',
    author_identity  TEXT,
    display_name     TEXT NOT NULL DEFAULT '',
    -- 'user' (somebody spoke) | 'bea' (she answered) | 'world' (something
    -- happened with nobody behind it: a game event, a body action, a system
    -- note). Kept apart so counting what a person said never counts the game.
    role             TEXT NOT NULL,
    -- the PerceptionKind it arrived as, and the surface it arrived on, so the
    -- consolidation can tell a telegram DM from a death in minecraft
    kind             TEXT NOT NULL DEFAULT 'chat',
    surface          TEXT NOT NULL DEFAULT '',
    -- which sitting this belongs to: the dreamer consolidates by session
    session_id       TEXT NOT NULL DEFAULT '',
    -- who she was answering, so "is this person replying to me" is a fact and
    -- not a guess. Empty when she spoke to the room rather than to a person.
    addressee_identity TEXT NOT NULL DEFAULT '',
    content          TEXT NOT NULL,
    ts               REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_key, id);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);

-- The one sliding context window, mirrored as it is written.
--
-- Her working memory, not her history: what was said, who she was answering
-- and which rooms are still alive. Kept on disk so a restart is not amnesia,
-- and emptied by exactly one event — the consolidation she does in her sleep.
-- `seq` is the window's own ordering; the bridge line written by a handoff
-- is seq 0 and sorts first.
-- mood: her lines are read back as the speak calls they were, face included
-- reply_to: the message one of her written lines quoted
CREATE TABLE IF NOT EXISTS context_window (
    seq        INTEGER PRIMARY KEY,
    ts         REAL    NOT NULL,
    tokens     INTEGER NOT NULL DEFAULT 0,
    role       TEXT    NOT NULL,
    content    TEXT    NOT NULL,
    conv_key   TEXT    NOT NULL DEFAULT 'stage',
    author     TEXT    NOT NULL DEFAULT '',
    addressee  TEXT    NOT NULL DEFAULT '',
    mood       TEXT    NOT NULL DEFAULT '',
    reply_to   TEXT    NOT NULL DEFAULT '',
    tool       TEXT    NOT NULL DEFAULT ''
);

-- --- long-term memory -------------------------------------------------------

-- Embedded recollections. `source` separates what someone said from what Bea
-- said: she invents on purpose, so the two are recalled into separate blocks
-- and her own output never comes back as fact.
CREATE TABLE IF NOT EXISTS memories (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    scope        TEXT NOT NULL,                   -- 'diary' | 'conversation' | 'person' | 'matter' | 'event'
                                                  -- | 'moment' | 'note'
    scope_key    TEXT NOT NULL DEFAULT '',
    who_identity TEXT,
    who_name     TEXT NOT NULL DEFAULT '',
    text         TEXT NOT NULL,
    source       TEXT NOT NULL DEFAULT 'person' CHECK (source IN ('person', 'bea')),
    embedding    BLOB,
    tags         TEXT NOT NULL DEFAULT '',
    created_at   REAL NOT NULL,
    -- how much it mattered, 0 to 1, and how often it came back to her (once a day at most)
    importance   REAL NOT NULL DEFAULT 0.5,
    recalled     INTEGER NOT NULL DEFAULT 0,
    recalled_at  REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_memories_scope ON memories(scope, scope_key, id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_memories_dedup ON memories(scope, scope_key, text);

-- Which model produced the vectors in store. Vectors from different models are
-- not comparable, so a change means re-embedding everything.
CREATE TABLE IF NOT EXISTS memory_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- The words of every memory are in `memories_words`, a full text index made in
-- `db.py` because not every sqlite can hold one.

-- --- volatile / self --------------------------------------------------------

-- "Right now" facts that decay on their own. No sweeper job: expired rows are
-- simply not selected, and pruned opportunistically.
CREATE TABLE IF NOT EXISTS hot_facts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL,
    source     TEXT NOT NULL DEFAULT 'dreamer',   -- 'morning_pass' | 'dreamer' | 'live'
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    UNIQUE (text, source)
);

-- What Bea has learned about HERSELF. Separate from her soul, which never moves.
CREATE TABLE IF NOT EXISTS self_facts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL UNIQUE,
    source     TEXT NOT NULL DEFAULT 'dreamer',  -- 'dreamer' | 'owner'
    created_at REAL NOT NULL,
    embedding  BLOB
);

-- The few structured bits the morning pass needs (birthday, ...) without
-- parsing prose out of self.md.
CREATE TABLE IF NOT EXISTS self_profile (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- --- sessions ---------------------------------------------------------------

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    title      TEXT NOT NULL DEFAULT '',
    started_at REAL NOT NULL,
    ended_at   REAL,
    dreamed    INTEGER NOT NULL DEFAULT 0,
    dream_attempts INTEGER NOT NULL DEFAULT 0,
    weight     REAL NOT NULL DEFAULT 0              -- how much the day mattered, 0 when nobody said
);

-- --- the stream plan --------------------------------------------------------

-- What the owner asked her to do on stream. Not a memory: it is an instruction
-- she is given, edited from the dashboard and read back into every prompt.
CREATE TABLE IF NOT EXISTS objectives (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT    NOT NULL,
    detail     TEXT    NOT NULL DEFAULT '',
    -- 'todo' | 'doing' | 'done' | 'dropped'
    status     TEXT    NOT NULL DEFAULT 'todo',
    -- how it went, in her words: what she reports back when she closes one
    outcome    TEXT    NOT NULL DEFAULT '',
    position   INTEGER NOT NULL DEFAULT 0,
    created_at REAL    NOT NULL,
    updated_at REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_objectives_order ON objectives(position, id);

-- Small named values that are not memories: the plan's headline ("today you
-- play minecraft with the mod team"), and the engine's own bookkeeping (which
-- night the last dream ran, which version the context window is on).
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- What the models cost, one row per hour, purpose and model: small enough to
-- keep for ever, and enough to draw any day, week or month of it.
CREATE TABLE IF NOT EXISTS token_usage (
    hour              INTEGER NOT NULL,
    purpose           TEXT    NOT NULL,
    model             TEXT    NOT NULL,
    calls             INTEGER NOT NULL DEFAULT 0,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    cached_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    reasoning_tokens  INTEGER NOT NULL DEFAULT 0,
    instructions_tokens INTEGER NOT NULL DEFAULT 0,
    tools_tokens        INTEGER NOT NULL DEFAULT 0,
    briefing_tokens     INTEGER NOT NULL DEFAULT 0,
    -- in dollars, and how many of the calls it covers: not every provider says
    cost                REAL    NOT NULL DEFAULT 0,
    priced_calls        INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (hour, purpose, model)
);

-- The same tokens one job at a time, so a spike can be traced to what caused it.
-- Pruned to the last month: the hourly rows above are what stays.
CREATE TABLE IF NOT EXISTS token_jobs (
    id                TEXT PRIMARY KEY,
    at                REAL NOT NULL,
    purpose           TEXT NOT NULL,
    about             TEXT NOT NULL DEFAULT '',
    did               TEXT NOT NULL DEFAULT '',
    model             TEXT NOT NULL,
    calls             INTEGER NOT NULL DEFAULT 0,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    cached_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    reasoning_tokens  INTEGER NOT NULL DEFAULT 0,
    instructions_tokens INTEGER NOT NULL DEFAULT 0,
    tools_tokens        INTEGER NOT NULL DEFAULT 0,
    briefing_tokens     INTEGER NOT NULL DEFAULT 0,
    cost                REAL    NOT NULL DEFAULT 0,
    priced_calls        INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_token_jobs_at ON token_jobs(at);

-- Things she means to do later. Thin on purpose: a note and a time, so what to
-- actually say is decided with the conversation in front of her.
CREATE TABLE IF NOT EXISTS agenda (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    note             TEXT NOT NULL,
    person_id        TEXT NOT NULL DEFAULT '',
    conversation_key TEXT NOT NULL DEFAULT '',
    due_ts           REAL NOT NULL,
    created_at       REAL NOT NULL,
    done             INTEGER NOT NULL DEFAULT 0,
    -- '' (once) | 'daily' | 'weekdays' | 'weekly'
    repeat           TEXT NOT NULL DEFAULT '',
    -- the open matter she is writing first about: never shown with the rest
    matter_id        INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_agenda_due ON agenda(done, due_ts);

-- What is going to happen, and how it went. The row stays once it is over.
CREATE TABLE IF NOT EXISTS events (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    what             TEXT NOT NULL,
    starts_at        REAL NOT NULL DEFAULT 0,       -- 0 when nobody said when
    ends_at          REAL NOT NULL DEFAULT 0,       -- when it is surely over
    all_day          INTEGER NOT NULL DEFAULT 0,    -- a day with no hour
    when_text        TEXT NOT NULL DEFAULT '',      -- "after the exam", with no day
    place            TEXT NOT NULL DEFAULT '',
    -- 'planned' | 'done' | 'called_off' | 'lapsed' (nobody ever said how it went)
    status           TEXT NOT NULL DEFAULT 'planned',
    outcome          TEXT NOT NULL DEFAULT '',
    repeat           TEXT NOT NULL DEFAULT '',      -- '' (once) | 'yearly'
    -- 'bea' | 'dreamer' | 'day' | 'owner'
    source           TEXT NOT NULL DEFAULT 'bea',
    conversation_key TEXT NOT NULL DEFAULT '',
    created_at       REAL NOT NULL,
    updated_at       REAL NOT NULL,
    asked_at         REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_events_when ON events(status, starts_at);

-- Who is in it, by the name that was said and by card when they have one.
CREATE TABLE IF NOT EXISTS event_people (
    event_id  INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    name      TEXT NOT NULL,
    person_id TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_event_people ON event_people(event_id);

-- What is still open between her and one person: a promise, a debt, a question
-- left hanging. One open per person, and the row stays once it is over.
CREATE TABLE IF NOT EXISTS matters (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id        TEXT NOT NULL REFERENCES people(person_id) ON DELETE CASCADE,
    what             TEXT NOT NULL,
    why              TEXT NOT NULL DEFAULT '',
    settles          TEXT NOT NULL DEFAULT '',    -- what would close it
    quote            TEXT NOT NULL DEFAULT '',    -- the line that proves it
    conversation_key TEXT NOT NULL DEFAULT '',    -- where it was born
    -- 1 when only the two of them could hear it: it never shows anywhere else
    private          INTEGER NOT NULL DEFAULT 1,
    -- 'open' | 'settled' | 'lapsed' (nothing new for too long) | 'dropped' (by hand)
    status           TEXT NOT NULL DEFAULT 'open',
    opened_at        REAL NOT NULL,
    updated_at       REAL NOT NULL,
    asked_at         REAL NOT NULL DEFAULT 0,
    aired_at         REAL NOT NULL DEFAULT 0,
    closed_at        REAL NOT NULL DEFAULT 0,
    outcome          TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_matters_one_open ON matters(person_id)
    WHERE status = 'open';

-- What she did in her sleep, kept so whoever runs her can read it in the morning.
CREATE TABLE IF NOT EXISTS dreams (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at REAL NOT NULL,
    ended_at   REAL,
    -- 'night' (the hour came) | 'herself' (she chose to) | 'asked' (the owner did)
    trigger    TEXT NOT NULL DEFAULT '',
    reason     TEXT NOT NULL DEFAULT '',
    -- 'running' | 'done' | 'failed' | 'woken' | 'interrupted'
    status     TEXT NOT NULL DEFAULT 'running',
    error      TEXT NOT NULL DEFAULT ''
);

-- One thing done in a dream: `line` is for people, `data` (json) for the page.
CREATE TABLE IF NOT EXISTS dream_steps (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    dream_id INTEGER NOT NULL REFERENCES dreams(id) ON DELETE CASCADE,
    at       REAL NOT NULL,
    kind     TEXT NOT NULL,
    line     TEXT NOT NULL DEFAULT '',
    data     TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_dream_steps_dream ON dream_steps(dream_id, id);
