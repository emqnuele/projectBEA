"""SQLite handle: one file, schema bootstrapped on open.

Operations are serialized by a lock because db work happens both on the event
loop and inside `asyncio.to_thread`. sqlite-vec is loaded when available and
accelerates recall; everything still works without it.
"""

import importlib.util
import os
import sqlite3
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, List, Mapping, Optional, Sequence, Union

from src.core.memory import words
from src.utils.logger import get_logger

logger = get_logger("bea.memory.db")

# what sqlite3 will actually bind. Deliberately not `Iterable`: a generator
# satisfies that and then fails at the driver, which has to be able to count
# the parameters before it runs the statement.
Params = Union[Sequence[Any], Mapping[str, Any]]

SCHEMA_PATH = Path(__file__).parent / "schema.sql"

# how long to wait for another writer before giving up. Without it the default
# is zero: two threads reaching the file at once and one of them simply raises,
# which is a lost memory rather than a slow one
BUSY_TIMEOUT_MS = 5000

# 64MB of page cache, as the negative-kibibyte spelling sqlite wants
CACHE_SIZE_KIB = -65536

# windows is stingier about mapped memory than the others, and a map it will
# not give back is a map that falls back to ordinary reads anyway
MMAP_BYTES = 128 * 1024 * 1024 if sys.platform == "win32" else 256 * 1024 * 1024

# tables no code reads or writes anymore: CREATE TABLE IF NOT EXISTS will not
# remove them, so a file written by an older version keeps them forever
# without this. Dropped on open; nothing stored in them is read back.
_DROPPED_TABLES: List[str] = ["summaries"]

# (table, column, type) for columns added after a table already exists:
# CREATE TABLE IF NOT EXISTS will not add them, so they need a guarded ALTER
_MIGRATIONS: List[tuple] = [
    ("messages", "addressee_identity", "TEXT NOT NULL DEFAULT ''"),
    # what the owner corrected by hand is not the nightly pass's to rewrite
    ("self_facts", "source", "TEXT NOT NULL DEFAULT 'dreamer'"),
    # the stream grew three columns when it stopped being only what was said
    ("messages", "kind", "TEXT NOT NULL DEFAULT 'chat'"),
    ("messages", "surface", "TEXT NOT NULL DEFAULT ''"),
    ("messages", "session_id", "TEXT NOT NULL DEFAULT ''"),
    # in the schema but never here, so any database older than it crashed the
    # profiler on every conversation turn
    ("people", "profiled_count", "INTEGER NOT NULL DEFAULT 0"),
    ("people", "warmth", "REAL NOT NULL DEFAULT 0"),
    ("people", "warmth_at", "REAL NOT NULL DEFAULT 0"),
    ("people", "warmth_why", "TEXT NOT NULL DEFAULT ''"),
    ("people", "warmth_why_private", "INTEGER NOT NULL DEFAULT 0"),
    # her lines are replayed as the speak calls they were, and a call has a mood
    ("context_window", "mood", "TEXT NOT NULL DEFAULT ''"),
    # ...and a written line has the message it quoted
    ("context_window", "reply_to", "TEXT NOT NULL DEFAULT ''"),
    # ...and not every line of hers is spoken or sent: some are typed into a game
    ("context_window", "tool", "TEXT NOT NULL DEFAULT ''"),
    # a consolidation that came back unusable is tried again, a bounded number of times
    ("sessions", "dream_attempts", "INTEGER NOT NULL DEFAULT 0"),
    # not every day and not every memory of it counts the same
    ("sessions", "weight", "REAL NOT NULL DEFAULT 0"),
    ("memories", "importance", "REAL NOT NULL DEFAULT 0.5"),
    ("memories", "recalled", "INTEGER NOT NULL DEFAULT 0"),
    ("memories", "recalled_at", "REAL NOT NULL DEFAULT 0"),
    # calls counted before they were priced keep a cost nobody knows
    ("token_usage", "cost", "REAL NOT NULL DEFAULT 0"),
    ("token_usage", "priced_calls", "INTEGER NOT NULL DEFAULT 0"),
    ("token_jobs", "cost", "REAL NOT NULL DEFAULT 0"),
    ("token_jobs", "priced_calls", "INTEGER NOT NULL DEFAULT 0"),
    # some things she means to do come round again
    ("agenda", "repeat", "TEXT NOT NULL DEFAULT ''"),
    ("agenda", "matter_id", "INTEGER NOT NULL DEFAULT 0"),
    # a fact that stops being true becomes the past instead of disappearing, and is
    # looked for by meaning like any memory
    ("facts", "ended_at", "REAL NOT NULL DEFAULT 0"),
    ("facts", "replaced_by", "INTEGER NOT NULL DEFAULT 0"),
    ("facts", "embedding", "BLOB"),
    ("self_facts", "embedding", "BLOB"),
]

# rows written wrong by an older version, put right on open. Each one is an
# idempotent UPDATE: once a row is fixed it no longer matches, so a store that
# is already clean costs one indexed lookup per entry and changes nothing.
_REPAIRS: List[tuple] = [
    # diary pages were filed as something a person said ("owner", or whatever
    # name the model put in `user_id`), so recall read them back to her as
    # "owner: Caro diario...". A page is hers and has no speaker.
    ("diary pages filed under a speaker",
     "UPDATE memories SET source = 'bea', who_name = '', who_identity = NULL "
     "WHERE scope = 'diary' AND (source != 'bea' OR who_name != '' "
     "OR who_identity IS NOT NULL)"),
    # the owner's chat used to be part of the stage, so what she promised there comes
    # back out loud and never reaches the chat. The line she was answering says which
    # ones: only an older version filed a dashboard line under the stage.
    ("reminders promised in the owner's chat",
     "UPDATE agenda SET conversation_key = 'dashboard:owner' "
     "WHERE done = 0 AND matter_id = 0 AND person_id = '' AND conversation_key = 'stage' "
     "AND (SELECT m.conversation_key = 'stage' AND m.surface = 'chat:ui' FROM messages m "
     "     WHERE m.role = 'user' AND m.ts BETWEEN agenda.created_at - 600 AND agenda.created_at "
     "     ORDER BY m.ts DESC LIMIT 1)"),
]


# keeps the word index in step with the memories. Temporary, so they belong to this
# connection: `bea_words` is a python function, and a trigger left in the file would
# stop anything else from writing to it
_WORD_TRIGGERS = """
CREATE TEMP TRIGGER IF NOT EXISTS memories_words_new AFTER INSERT ON main.memories BEGIN
    INSERT INTO memories_words (rowid, body) VALUES (new.id, bea_words(new.text, new.who_name));
END;
CREATE TEMP TRIGGER IF NOT EXISTS memories_words_gone AFTER DELETE ON main.memories BEGIN
    DELETE FROM memories_words WHERE rowid = old.id;
END;
CREATE TEMP TRIGGER IF NOT EXISTS memories_words_changed
AFTER UPDATE OF text, who_name ON main.memories BEGIN
    DELETE FROM memories_words WHERE rowid = old.id;
    INSERT INTO memories_words (rowid, body) VALUES (new.id, bea_words(new.text, new.who_name));
END;
"""


class Database:
    def __init__(self, path: str = "data/bea.db") -> None:
        self.path = str(path)
        self.vec_enabled = False
        # whether memories can be looked for by their words, not only by meaning
        self.words_enabled = False
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = threading.RLock()

    # --- lifecycle ----------------------------------------------------------

    def connect(self) -> sqlite3.Connection:
        if self._conn is not None:
            return self._conn
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        conn.execute(f"PRAGMA cache_size={CACHE_SIZE_KIB}")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute(f"PRAGMA mmap_size={MMAP_BYTES}")
        conn.create_function("bea_fold", 1, words.fold, deterministic=True)
        conn.create_function("bea_words", 2, words.indexed, deterministic=True)
        self._try_load_vec(conn)
        self._conn = conn
        return conn

    def _try_load_vec(self, conn: sqlite3.Connection) -> None:
        try:
            conn.enable_load_extension(True)
            # found and not imported: the package reads all of numpy to name a type
            package = importlib.util.find_spec("sqlite_vec")
            if package is None or not package.submodule_search_locations:
                raise ImportError("sqlite-vec is not installed")
            conn.load_extension(os.path.join(package.submodule_search_locations[0], "vec0"))
            conn.enable_load_extension(False)
            self.vec_enabled = True
            logger.info("sqlite-vec loaded: accelerated recall available.")
        except Exception as e:
            self.vec_enabled = False
            logger.info(f"sqlite-vec unavailable ({e}); recall falls back to python cosine.")

    def init(self) -> "Database":
        conn = self.connect()
        # columns before the script, not after: the script creates indexes, an
        # index names columns, and an index over a column an older file does
        # not have yet makes sqlite raise instead of skipping the statement.
        # On a fresh file there is nothing to migrate and the script does it all.
        self._apply_migrations()
        with self._lock:
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            conn.commit()
        self._drop_retired()
        self._repair_rows()
        self._init_words()
        logger.info(f"Memory schema ready ({self.path}).")
        return self

    def _apply_migrations(self) -> None:
        """Adds missing columns to tables that already exist. Idempotent."""
        for table, column, ctype in _MIGRATIONS:
            with self._lock:
                conn = self.connect()
                existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
                if not existing or column in existing:
                    continue
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ctype}")
                conn.commit()
                logger.info(f"Migration: added {table}.{column}")

    def _repair_rows(self) -> None:
        """Puts right rows an older version wrote wrong. Idempotent, never fatal."""
        for what, sql in _REPAIRS:
            with self._lock:
                conn = self.connect()
                try:
                    fixed = conn.execute(sql).rowcount
                    conn.commit()
                except sqlite3.Error as e:
                    conn.rollback()
                    logger.warning(f"Migration: could not repair {what} ({e})")
                    continue
                if fixed:
                    logger.info(f"Migration: repaired {fixed} row(s): {what}")

    def _init_words(self) -> None:
        """The word index, filled again when it is missing, old, or behind the memories.

        Derived from `memories.text` like the vector index is from its embeddings, so
        losing it loses nothing. Never fatal: without it recall goes by meaning alone.
        """
        with self._lock:
            conn = self.connect()
            try:
                conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS memories_words "
                             "USING fts5(body, tokenize = 'unicode61')")
                conn.executescript(_WORD_TRIGGERS)
                made = conn.execute(
                    "SELECT value FROM memory_meta WHERE key = 'words_schema'").fetchone()
                here, there = (conn.execute(f"SELECT COUNT(*), COALESCE(MAX({key}), 0) FROM {table}")
                               .fetchone() for key, table in (("id", "memories"),
                                                              ("rowid", "memories_words")))
                if made is None or made[0] != words.WORDS_SCHEMA or tuple(here) != tuple(there):
                    conn.execute("DELETE FROM memories_words")
                    conn.execute("INSERT INTO memories_words (rowid, body) "
                                 "SELECT id, bea_words(text, who_name) FROM memories")
                    conn.execute("INSERT INTO memory_meta (key, value) VALUES ('words_schema', ?) "
                                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                                 (words.WORDS_SCHEMA,))
                    if here[0]:
                        logger.info(f"Word index filled with {here[0]} memories.")
                conn.commit()
                self.words_enabled = True
            except sqlite3.Error as e:
                conn.rollback()
                self.words_enabled = False
                logger.warning(f"No word index ({e}); recall goes by meaning alone.")

    def _drop_retired(self) -> None:
        """Drops tables no code reads or writes anymore. Idempotent."""
        for table in _DROPPED_TABLES:
            with self._lock:
                conn = self.connect()
                exists = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                    (table,),
                ).fetchone()
                if not exists:
                    continue
                conn.execute(f"DROP TABLE IF EXISTS {table}")
                conn.commit()
                logger.info(f"Migration: dropped retired table {table}")

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # --- serialized access --------------------------------------------------

    @contextmanager
    def cursor(self):
        """A cursor for writing: commits on the way out, rolls back on a raise."""
        conn = self.connect()
        with self._lock:
            cur = conn.cursor()
            try:
                yield cur
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                cur.close()

    @contextmanager
    def reading(self):
        """A cursor for reading. No commit, because there is nothing to commit.

        Worth almost nothing in time — 1.3µs a read became 1.1µs — and worth
        having anyway: committing after a SELECT says the statement might have
        written something, and the next person to read this code deserves to be
        told the truth about which of these two helpers changes the file.
        """
        conn = self.connect()
        with self._lock:
            cur = conn.cursor()
            try:
                yield cur
            finally:
                cur.close()

    def execute(self, sql: str, params: Params = ()) -> int:
        """Runs a write; returns the new rowid, or 0 when the statement made none."""
        with self.cursor() as cur:
            cur.execute(sql, params)
            # only an INSERT has one; an UPDATE or a DELETE leaves it undefined
            return cur.lastrowid or 0

    def executemany(self, sql: str, seq: Iterable[Params]) -> int:
        """Bulk write: one commit for the whole batch."""
        with self.cursor() as cur:
            cur.executemany(sql, seq)
            return cur.rowcount

    def query(self, sql: str, params: Params = ()) -> List[sqlite3.Row]:
        with self.reading() as cur:
            cur.execute(sql, params)
            return cur.fetchall()

    def query_one(self, sql: str, params: Params = ()) -> Optional[sqlite3.Row]:
        with self.reading() as cur:
            cur.execute(sql, params)
            return cur.fetchone()

    def scalar(self, sql: str, params: Params = (), default: Any = 0) -> Any:
        row = self.query_one(sql, params)
        if row is None:
            return default
        value = row[0]
        return default if value is None else value

    # --- the key/value table every store keeps its odds and ends in ---------

    def get_setting(self, key: str, default: Any = "") -> Any:
        return self.scalar("SELECT value FROM settings WHERE key = ?", (key,), default=default)

    def put_setting(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def drop_setting(self, key: str) -> None:
        self.execute("DELETE FROM settings WHERE key = ?", (key,))
