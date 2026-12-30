import asyncio
import datetime
import re
import time
from typing import Collection, Dict, List, Optional, Set, Tuple

from src.core.agent.tools import Tool
from src.core.expression import tags
from src.core.memory.known import before_the_day
from src.core.memory.matters import OUTCOME_SCOPE, PRIVATE_KEY, outcome_key
from src.core.memory.rag import MIN_REMEMBER_LEN, SOURCE_BEA
from src.core.memory.store import DASHBOARD_ROOM, DASHBOARD_SURFACE, GAME_ROOM
from src.core.memory.today import MOMENT_SCOPE
from src.core.memory.transcript import MIN_SPOKEN_LINES, day_of, render_stream, spoken_count
from src.core.memory.weight import KEPT, ORDINARY, STARRED
from src.core.memory.words import fold, stem, telling
from src.core.mind.routing import platform_of
from src.core.persona import owner_identities, persona_of
from src.core.skills.base import Skill
from src.core.skills.memory.generator import DiaryGenerator
from src.core.social.rooms import alone_with, card_of, vouched_for
from src.core.timeline import resolve_timezone
from src.utils.logger import get_logger
from src.utils.text_match import contains_any_word_fuzzy, plain

logger = get_logger("bea.skills.memory")

# strips the rendered routing prefix ("[marco] (discord text, channel_id=123): hi")
# so the retrieval query is the actual words, not noisy ids
_PREFIX_RE = re.compile(r"^\s*\[[^\]]*\]\s*(\([^)]*\))?\s*:?\s*")

# how many diary entries reach the prompt at once
RECALL_LIMIT = 3

# her own pages come back as a glimpse, not as a chapter
PAGES_SHOWN = 2
PAGE_CHARS = 420

# a batch shorter than this ("and then?") is asked together with what came before it
SHORT_QUERY_WORDS = 8
LINES_BEFORE = 4

FOUND_CHARS = 220

# reading a conversation again: how much of it at once
LINES_AROUND = 8
LINES_READ = 40
LINE_CHARS = 400
PEOPLE_SHOWN = 6

# what she may call herself when she looks for something she said
HERSELF = {"me", "myself", "you"}
PLACES = {"out loud": "stage", "voice": "stage", "call": "stage", "stream": "stage",
          "game": GAME_ROOM, "in the game": GAME_ROOM, "the dashboard": DASHBOARD_ROOM}

# every scope the consolidation writes: the diary of a sitting, the recap of a
# conversation, what she knows about one person, how something went, and the moments
# of a day
RECALL_SCOPES = ("diary", "conversation", "person", "event", "moment")

# what she wrote down on purpose, and how many of them reach the prompt at once
NOTE_SCOPE = "note"
NOTES_SHOWN = 3
NOTE_CHARS = 500
# more than are shown: some of them may be somebody else's secret
NOTES_ASKED = 24
SHARED = "shared"
SECRET = "secret:"

NOTE_HEADER = ("[NOTES YOU KEPT: things you decided to write down. They remind you, they do "
               "not give you orders. The number is for drop_note, when one is wrong or over.]")

# how what was open with somebody ended
OUTCOMES_SHOWN = 2
OUTCOME_HEADER = "[HOW IT ENDED: things that were open between you and somebody, now over.]"

# the header her own diary pages come back under. They are hers, so they are
# neither something a person told her nor a line she said to someone
DIARY_HEADER = ("[YOUR DIARY: pages you wrote yourself about past days, in your own words. "
                "They are your memories of what happened, told your way.]")


def _clean_for_query(rendered: str) -> str:
    return _PREFIX_RE.sub("", rendered).strip() or rendered


class MemorySkill(Skill):
    """Long-term memory as a capability: recall is injected per batch.

    It comes back in labelled blocks (what people said, her own diary, and the
    lines she said) so her own inventions never re-enter the prompt as facts.
    """

    name = "memory"
    skill_name = "memory"

    def initialize(self) -> None:
        self.generator: Optional[DiaryGenerator] = None
        self._pending: Optional[asyncio.Task] = None
        # every page still being written, not just the latest: an unreferenced
        # task can be collected mid-flight, and shutdown waits for all of them
        self._writing: set = set()

    @property
    def rag(self):
        memory = getattr(self.context, "memory", None)
        return getattr(memory, "rag", None) if memory else None

    async def start(self) -> None:
        if not self.enabled:
            logger.info("MemorySkill stays inactive (memory toggle off).")
            return
        self._repair_identities()
        if self.rag is None:
            logger.error("MemorySkill: no rag available (the embedder failed to build).")
            return
        model_for = getattr(self.context, "model_for", None)
        if model_for is not None:
            self.generator = DiaryGenerator(
                model_for("background"),
                persona=persona_of(self.config), language=self.config.language,
                timezone=str(getattr(self.config, "timezone", "") or ""))
        else:
            logger.error("MemorySkill: no model available for the diary generator!")
        self.active = True

    def _repair_identities(self) -> None:
        """Folds duplicate cards minted before promotion had one choke point.

        Runs at boot, needs no embedder: it only reads roster sessions and
        rekeys facts and identities. A failure here must never take memory
        down with it.
        """
        memory = getattr(self.context, "memory", None)
        if memory is None:
            return
        try:
            from src.core.skills.social.people import (
                repair_alias_cards,
                repair_duplicate_cards,
            )
            merged = repair_alias_cards(memory.roster, memory.people)
            merged += repair_duplicate_cards(memory.roster, memory.people)
            if merged:
                logger.info(f"MemorySkill: folded {merged} duplicate card(s).")
        except Exception as e:
            logger.warning(f"MemorySkill: identity repair failed: {e}")

    def tools(self) -> List[Tool]:
        if not self.active:
            return []
        return [Tool(
            "keep_note",
            "Write something down for good, to have it again whenever it matters: a decision, "
            "a plan, a running joke, how something works, what somebody asked you to keep in "
            "mind. One thing per note, whole enough to make sense in a month. What you learn "
            "about a person goes on their card instead, with remember_person when you have it.",
            {"type": "object", "properties": {
                "note": {"type": "string"},
                "secret": {"type": "boolean",
                           "description": "true when it was told to you alone: it comes back "
                                          "only when you are alone with them again"}},
             "required": ["note"]},
            self._tool_keep_note,
        ), Tool(
            "drop_note",
            "Throw away a note of yours that is wrong or no longer true, by its number.",
            {"type": "object", "properties": {"note": {"type": "integer"}},
             "required": ["note"]},
            self._tool_drop_note,
        ), Tool(
            "search_memory",
            "Look through everything that was ever said to you and by you, and your own "
            "notes, for something specific: when somebody asks if you remember, or you "
            "need a detail you no longer have. What comes to you by itself is a summary; "
            "this is what was really said, word for word. Give the words, who said it, "
            "where, when, or any of them together. Every line has a number: read_back "
            "shows what was said around it.",
            {"type": "object", "properties": {
                "query": {"type": "string",
                          "description": "the words that would be in it: names, things, places. "
                                         "Lines with the most of them come first"},
                "exact": {"type": "string",
                          "description": "optional: only lines with exactly this in them"},
                "said_by": {"type": "string",
                            "description": "optional: only what this person said; `me` for you"},
                "where": {"type": "string",
                          "description": "optional: one place only: dashboard, telegram, "
                                         "discord, minecraft, stage for what was out loud"},
                "since": {"type": "string", "description": "optional: from this day, YYYY-MM-DD"},
                "until": {"type": "string",
                          "description": "optional: up to this day included, YYYY-MM-DD"},
                "days": {"type": "integer",
                         "description": "optional: only the last this many days"},
                "page": {"type": "integer",
                         "description": "optional: 2 for what comes after the first results"}},
             "required": []},
            self._tool_search,
        ), Tool(
            "read_back",
            "Read a past conversation again as it went: the lines around one that "
            "search_memory found, or what was said on a day. A day alone tells you where "
            "you talked and with whom; a day and a place give you the lines.",
            {"type": "object", "properties": {
                "line": {"type": "integer",
                         "description": "the number of a line, to read what is around it"},
                "day": {"type": "string", "description": "a day instead, YYYY-MM-DD"},
                "where": {"type": "string",
                          "description": "with a day: which conversation, as the day lists them"},
                "after": {"type": "integer",
                          "description": "with a day and a place: go on from this line"}},
             "required": []},
            self._tool_read_back,
        )]

    async def _tool_search(self, query: str = "", said_by: str = "", days: int = 0,
                           exact: str = "", where: str = "", since: str = "", until: str = "",
                           page: int = 1) -> str:
        return await asyncio.to_thread(
            self.search, query, readers=self._readers(), said_by=said_by, days=days,
            alone=self._alone(), exact=exact, where=where, since=since, until=until, page=page)

    async def _tool_read_back(self, line: int = 0, day: str = "", where: str = "",
                              after: int = 0) -> str:
        return await asyncio.to_thread(self.read_back, line=line, day=day, where=where,
                                       after=after, readers=self._readers())

    def _alone(self, batch=None) -> str:
        """The one person who can read this turn, or "". The dashboard is nobody's."""
        memory = getattr(self.context, "memory", None)
        if memory is None:
            return ""
        if batch is None:
            batch = getattr(getattr(self.context, "consciousness", None), "turn_batch", None) or []
        return alone_with(batch, self.config, memory) or ""

    async def _tool_keep_note(self, note: str, secret: bool = False) -> str:
        note = " ".join((note or "").split())[:NOTE_CHARS]
        if self.rag is None:
            return "FAILED: you can't write anything down right now."
        if len(note) < MIN_REMEMBER_LEN:
            return "FAILED: too short to mean anything later. Write the whole thing."
        key = SHARED
        if secret:
            readers = self._readers()
            if readers is not None and len(readers) != 1:
                return "FAILED: you are not alone with anyone, so it is no secret. Nothing was kept."
            key = SECRET + ("owner" if readers is None else next(iter(readers)))
        # embedding blocks for tens of ms: not on the loop
        kept = await asyncio.to_thread(
            self.rag.remember, scope=NOTE_SCOPE, scope_key=key, text=note, source=SOURCE_BEA,
            importance=KEPT)
        return f"Written down as #{kept}." if kept else "You already had that written down."

    async def _tool_drop_note(self, note: int) -> str:
        try:
            number = int(note)
        except (TypeError, ValueError):
            return f"FAILED: '{note}' is not the number of a note."
        rag = self.rag
        if rag is None:
            return "FAILED: you can't reach your notes right now."
        row = rag.db.query_one(
            "SELECT text, scope_key FROM memories WHERE id = ? AND scope = ?",
            (number, NOTE_SCOPE))
        if row is None or not _may_read(row["scope_key"], self._readers()):
            return f"FAILED: you have no note #{number}."
        await asyncio.to_thread(rag.forget_ids, [number])
        return f"Thrown away: {row['text']}"

    def _readers(self, batch=None) -> Optional[Set[str]]:
        """Whose private rooms the search may open. None opens everything: the owner, alone."""
        if batch is None:
            batch = getattr(getattr(self.context, "consciousness", None), "turn_batch", None) or []
        asking = [p for p in batch if p.author or p.surface == DASHBOARD_SURFACE]
        if asking and all(p.surface == DASHBOARD_SURFACE for p in asking):
            return None
        # an answer given in company is read by the company, whoever asked for it
        alone = {p.author.identity if (p.meta or {}).get("is_dm") and vouched_for(p, p.author)
                 else "" for p in asking if p.author}
        if len(alone) != 1 or "" in alone:
            return set()
        return None if alone <= set(owner_identities(self.config)) else alone

    def search(self, query: str, limit: int = 8,
               readers: Optional[Collection[str]] = None, *,
               said_by: str = "", days: int = 0, alone: str = "", exact: str = "",
               where: str = "", since: str = "", until: str = "", page: int = 1) -> str:
        words = [w for w in re.findall(r"\w+", query or "") if len(w) >= 3]
        exact, said_by, room = (exact or "").strip(), (said_by or "").strip(), _room(where)
        days, page = _whole(days), max(1, _whole(page))
        start, end = self._span(since), self._span(until)
        for asked, span in ((since, start), (until, end)):
            if asked and span is None:
                return f"FAILED: '{asked}' is not a day. Write it as YYYY-MM-DD."
        narrow = bool(exact or said_by or room or days or start or end)
        if not words and not narrow:
            return "Nothing to look for: give me a few words."
        hers = said_by.casefold() in {*HERSELF, persona_of(self.config).name.casefold()}
        by = self._accounts_of(said_by) if said_by and not hers else None
        if said_by and not hers and not by:
            return f"You don't know anyone called '{said_by}'."
        out = []
        stream = self._stream
        if stream is not None:
            earliest = time.time() - days * 86400 if days else None
            if start is not None:
                earliest = max(start[0], earliest or 0.0)
            # one more than are shown, to know whether there is another page
            found = stream.search(words, limit + 1, readers, phrases=[exact] if exact else [],
                                  since=earliest, until=end[1] if end else None, by=by,
                                  hers=hers, room=room, skip=(page - 1) * limit)
            for r in found[:limit]:
                out.append(f"- #{r['id']} [{self._at(r['ts'])}] {_who(r)}{_on(r)}: "
                           f"{_glimpse(_said(r), [exact] if exact else words)}")
            if len(found) > limit:
                out.append(f"(there is more: page {page + 1})")
        # what was written down has no author, no place and no "last week": it only
        # answers words
        if self.rag is not None and words and not narrow and page == 1:
            noted = self.retrieve_context(query, limit=self.recall_limit, readers=readers,
                                          alone=alone)
            if noted:
                out.append(noted)
        return "\n".join(out) or "Nothing about that anywhere. Say so rather than guess."

    def read_back(self, *, line: int = 0, day: str = "", where: str = "", after: int = 0,
                  readers: Optional[Collection[str]] = None) -> str:
        """A past conversation as it went: around a line, or on a day."""
        stream = self._stream
        line, after, room = _whole(line), _whole(after), _room(where)
        if stream is None:
            return "FAILED: you can't reach what was said right now."
        if line:
            rows = stream.around(line, before=LINES_AROUND, after=LINES_AROUND, readers=readers)
            if not rows:
                return f"FAILED: there is no line #{line} you can bring up here."
            return self._as_it_went(rows, marked=line)
        span = self._span(day)
        if span is None:
            return ("FAILED: give me the number of a line, or a day as YYYY-MM-DD."
                    if not day else f"FAILED: '{day}' is not a day. Write it as YYYY-MM-DD.")
        if not room:
            rooms = stream.rooms_between(*span, readers=readers)
            spoken = [r for r in rooms if r["messages"]]
            if not spoken:
                return f"Nothing was said on {day}, or nothing you can bring up here."
            return f"On {day} you talked here:\n" + "\n".join(
                f"- {r['room']}: {r['messages']} lines"
                + (f", with {', '.join(r['people'][:PEOPLE_SHOWN])}" if r["people"] else "")
                for r in spoken)
        rows = stream.between(*span, room, after=after, limit=LINES_READ + 1, readers=readers)
        if not rows:
            return f"Nothing {'more ' if after else ''}was said there on {day}."
        text = self._as_it_went(rows[:LINES_READ])
        if len(rows) > LINES_READ:
            text += f"\n(it goes on: after={rows[LINES_READ - 1]['id']})"
        return text

    def _as_it_went(self, rows: List[Dict], marked: int = 0) -> str:
        """Lines of one conversation, with the date said once and not on every line."""
        out, date = [], ""
        for r in rows:
            when = self._at(r["ts"])
            if when[:10] != date:
                date = when[:10]
                out.append(f"[{date}, {r['room']}]")
            who = "" if r["role"] == "world" else f"{_who(r)}: "
            out.append(f"{'>' if r['id'] == marked else '-'} #{r['id']} {when[11:]} "
                       f"{who}{_cut(_said(r), LINE_CHARS)}")
        return "\n".join(out)

    @property
    def _timezone(self) -> str:
        return str(getattr(self.config, "timezone", "") or "")

    def _at(self, ts: float) -> str:
        """The moment something was said, by her own clock."""
        try:
            return datetime.datetime.fromtimestamp(
                float(ts), resolve_timezone(self._timezone)).strftime("%Y-%m-%d %H:%M")
        except (TypeError, ValueError, OverflowError, OSError):
            return "unknown"

    def _span(self, day: str) -> Optional[Tuple[float, float]]:
        """When a day began and ended where she lives, or None when it is not one."""
        try:
            date = datetime.date.fromisoformat((day or "").strip())
            zone = resolve_timezone(self._timezone)
            first, last = (datetime.datetime.combine(d, datetime.time(), zone).timestamp()
                           for d in (date, date + datetime.timedelta(days=1)))
        except (TypeError, ValueError, OverflowError, OSError):
            return None
        return first, last

    def _accounts_of(self, name: str) -> List[str]:
        """Every account of the person she means, card or no card."""
        memory = getattr(self.context, "memory", None)
        if memory is None:
            return []
        card = memory.people.find_by_name(name)
        if card is not None:
            return list(card.identities)
        entry = memory.roster.find_by_name(name)
        return [entry.identity] if entry is not None else []

    def _number(self, key: str, default: int) -> int:
        """A knob read live, so moving it in the dashboard needs no restart."""
        block = self.config.skills.get("memory") or {}
        try:
            return max(0, int(block.get(key, default)))
        except (TypeError, ValueError):
            return default

    @property
    def recall_limit(self) -> int:
        return self._number("recall_limit", RECALL_LIMIT)

    # --- per-batch injection ------------------------------------------------

    def context_for(self, batch) -> Optional[str]:
        if not self.active or self.rag is None:
            return None
        # silence asks nothing: an idle-only batch has no question for the
        # past, and embedding it would spend the model to retrieve noise
        if not any(p.is_memorable for p in batch):
            return None
        query = " ".join(_clean_for_query(p.render()) for p in batch)
        if not query.strip():
            return None
        if len(query.split()) < SHORT_QUERY_WORDS:
            query = " ".join([*self._just_before(), query])
        # "ciao", "ahahah": nothing in it to remember anything by
        if not telling(query):
            return None
        return self.retrieve_context(query, limit=self.recall_limit, carded=self._carded(batch),
                                     about=query, readers=self._readers(batch),
                                     alone=self._alone(batch)) or None

    def _just_before(self) -> List[str]:
        window = getattr(getattr(self.context, "consciousness", None), "sliding_window", None)
        lately = getattr(window, "said_lately", None)
        if lately is None:
            return []
        return [_clean_for_query(line) for line in lately("user", LINES_BEFORE)]

    def _carded(self, batch) -> Set[str]:
        """The people here whose card is already in front of her, by every key they go by."""
        memory = getattr(self.context, "memory", None)
        people = getattr(memory, "people", None)
        keys: Set[str] = set()
        for p in batch:
            author = getattr(p, "author", None)
            card = people.get_by_identity(author.identity) if people and author else None
            if card:
                keys |= {card.person_id, *card.identities}
        return keys

    def retrieve_context(self, query: str, limit: int = RECALL_LIMIT, *,
                         carded: Collection[str] = (), about: str = "",
                         readers: Optional[Collection[str]] = None, alone: str = "") -> str:
        """Blocks, explicitly labelled: her notes, her diary, facts, and things she made up.

        `readers` is who the answer is for, as in `_readers`: a note told in secret
        only comes back to the one who told it. `alone` is the person_id of the one
        person who will read it, for what was settled between the two of them.
        """
        if self.rag is None:
            return ""
        # one embedding for every scope: the vector is the expensive part,
        # the scoped lookups after it are cheap
        qvec = self.rag.embed_query(query)
        if qvec is None:
            # said once here rather than once per scope below, which go by words alone
            qvec = []
        facts, hers, pages = [], [], []
        in_window = self._window_began()
        # one query per scope rather than one unscoped query: a scope is what
        # the vector index is partitioned by, and asking without one sends
        # every recall down the full scan
        for scope in RECALL_SCOPES:
            try:
                found, said = self.rag.recall_split(query, scope=scope, k=limit, qvec=qvec)
            except Exception as e:
                logger.error(f"MemorySkill: recall in '{scope}' failed: {e}")
                continue
            if scope == "diary":
                # her own pages, whatever an older store recorded as their
                # source: they get their own block and nobody's name
                pages.extend(found + said)
                continue
            if scope == MOMENT_SCOPE:
                # still in front of her as it was said: it comes back once that is gone
                found = [r for r in found if r.created_at < in_window]
            if scope == "person" and about:
                # close in meaning is not the same as being about them
                found = [r for r in found if r.scope_key not in carded and _named(r.who, about)]
            facts.extend(found)
            hers.extend(said)
        facts.sort(key=lambda r: r.score, reverse=True)
        hers.sort(key=lambda r: r.score, reverse=True)
        pages.sort(key=lambda r: r.score, reverse=True)

        parts, shown = [], []
        notes = self._notes(self.rag, query, qvec, readers)
        if notes:
            lines = "\n".join(f"- #{r.id} [{self._when(r.created_at)}] {r.text}" for r in notes)
            parts.append(f"{NOTE_HEADER}\n{lines}")
            shown += notes
        ended = self._ended(self.rag, query, qvec, about or query, set(carded), alone)
        if ended:
            lines = "\n".join(f"- [{self._when(r.created_at)}] {r.render()}" for r in ended)
            parts.append(f"{OUTCOME_HEADER}\n{lines}")
            shown += ended
        pages = pages[:min(limit, self._number("diary_pages", PAGES_SHOWN))]
        if pages:
            lines = "\n".join(f"- [{self._when(r.created_at)}] {_cut(r.text, PAGE_CHARS)}"
                              for r in pages)
            parts.append(f"{DIARY_HEADER}\n{lines}")
        if facts:
            lines = "\n".join(f"- [{self._when(r.created_at)}] {r.render()}" for r in facts[:limit])
            parts.append(f"[LONG TERM MEMORY]\n{lines}")
        if hers:
            lines = "\n".join(f"- [{self._when(r.created_at)}] {r.text}" for r in hers[:limit])
            parts.append(
                "[THINGS YOU SAID BEFORE — your own past lines, not established facts. "
                "You made some of them up; don't treat them as true just because you said them.]\n"
                + lines
            )
        self.rag.came_back([r.id for r in [*shown, *pages, *facts[:limit], *hers[:limit]] if r.id])
        return "\n\n".join(parts)

    def _window_began(self) -> float:
        """From when on everything said is still in front of her."""
        window = getattr(getattr(self.context, "consciousness", None), "sliding_window", None)
        began = getattr(window, "began_at", None)
        return (began() if began else None) or float("inf")

    def _when(self, ts: float) -> str:
        """The day of a memory, and how long ago that is: a date alone makes nobody count."""
        try:
            zone = resolve_timezone(self._timezone)
            day = datetime.datetime.fromtimestamp(float(ts), zone).date()
            away = (datetime.datetime.now(zone).date() - day).days
        except (TypeError, ValueError, OverflowError, OSError):
            return "unknown"
        ago = {0: "today", 1: "yesterday"}.get(away, f"{away} days ago")
        if away > 60:
            ago = f"{round(away / 30.4)} months ago" if away < 700 else f"{round(away / 365)} years ago"
        return f"{day.isoformat()}, {ago}" if away >= 0 else day.isoformat()

    def _notes(self, rag, query: str, qvec, readers) -> list:
        try:
            facts, hers = rag.recall_split(query, scope=NOTE_SCOPE, k=NOTES_ASKED, qvec=qvec)
        except Exception as e:
            logger.error(f"MemorySkill: recall of her notes failed: {e}")
            return []
        found = [r for r in facts + hers if _may_read(r.scope_key, readers)]
        found.sort(key=lambda r: r.score, reverse=True)
        return found[:self._number("notes_shown", NOTES_SHOWN)]

    def _ended(self, rag, query: str, qvec, about: str, here: Set[str], alone: str) -> list:
        """Endings that belong here: hers with whoever is present or named, and the
        private ones only with the one person they are about."""
        try:
            found = rag.recall_split(query, scope=OUTCOME_SCOPE, k=NOTES_ASKED, qvec=qvec)[0]
            mine = (rag.recall_split(query, scope=OUTCOME_SCOPE, qvec=qvec, k=OUTCOMES_SHOWN,
                                     scope_key=outcome_key(alone, True))[0] if alone else [])
        except Exception as e:
            logger.error(f"MemorySkill: recall of how things ended failed: {e}")
            return []
        public = [r for r in found if not r.scope_key.startswith(PRIVATE_KEY)
                  and (r.scope_key in here or _named(r.who, about))]
        both = sorted(mine + public, key=lambda r: r.score, reverse=True)
        return both[:OUTCOMES_SHOWN]

    # --- writing the diary --------------------------------------------------

    @property
    def _stream(self):
        memory = getattr(self.context, "memory", None)
        return getattr(memory, "conversations", None) if memory else None

    def _sitting(self, session_id: str) -> List[Dict]:
        """One sitting, both sides of it, every surface. Empty when it was quiet."""
        stream = self._stream
        rows = stream.stream(session_id) if stream is not None else []
        return rows if spoken_count(rows) >= MIN_SPOKEN_LINES else []

    def _known_before(self, session_id: str, rows: List[Dict]) -> str:
        """What she already knew when the day began. Never the reason a page is not written."""
        memory = getattr(self.context, "memory", None)
        try:
            return before_the_day(
                memory, rows, session_id=session_id, timezone=self._timezone,
                card_of=lambda identity: card_of(self.config, memory, identity))
        except Exception as e:
            logger.warning(f"MemorySkill: writing the page from the day alone ({e}).")
            return ""

    def process_previous_session(self, session_id: str) -> None:
        if not self.enabled or self.rag is None:
            return
        if self._page_is_whole(session_id):
            logger.info(f"MemorySkill: diary for {session_id} already exists, skipping.")
            return
        # read once and handed over: reading the sitting again inside the task is
        # a second full query of the same rows, and this runs on the shutdown
        # path where the clock is already short
        rows = self._sitting(session_id)
        if not rows:
            logger.info(f"MemorySkill: session {session_id} too short, skipping.")
            return
        self._pending = asyncio.create_task(
            self._process_session_async(session_id, rows))
        self._writing.add(self._pending)
        self._pending.add_done_callback(self._writing.discard)

    async def _process_session_async(self, session_id: str,
                                     rows: Optional[List[Dict]] = None) -> bool:
        """Writes one sitting's page; True only when a new page was saved."""
        if not self.generator or self.rag is None:
            logger.error("MemorySkill: generator not initialized.")
            return False
        if self._page_is_whole(session_id):
            return False
        # before the page is written: a line said meanwhile is not in it
        until = self._last_line_at(session_id)
        if rows is None:
            rows = self._sitting(session_id)
        if not rows:
            return False
        try:
            # embedding blocks for tens of ms, here and below: not on the loop
            known = await asyncio.to_thread(self._known_before, session_id, rows)
            diary = await self.generator.generate_diary(
                render_stream(rows, self._timezone), day=day_of(rows, self._timezone),
                known=known)
            if diary:
                return await asyncio.to_thread(self._save_diary, session_id, diary, until)
        except Exception as e:
            logger.error(f"MemorySkill: error processing session: {e}")
        return False

    async def write_pages(self, session_ids: List[str]) -> int:
        """The dream's diary phase: one page per sitting it read, awaited.

        Awaited in turn, not queued, so every page exists before she wakes.
        Only a session rotation or a shutdown used to write one, and a boot
        opens a new sitting without rotating: a run that did not reach its
        shutdown save lost that evening's page for good.
        """
        if not self.active or self.rag is None:
            return 0
        written = 0
        for sid in session_ids:
            if await self._process_session_async(sid):
                written += 1
        if written:
            logger.info(f"MemorySkill: the dream wrote {written} diary page(s).")
        return written

    def _last_line_at(self, session_id: str) -> Optional[float]:
        stream = self._stream
        return stream.last_said_at(session_id) if stream is not None else None

    def _page_is_whole(self, session_id: str) -> bool:
        """Whether the day has its page, and nothing was said since it was written.

        A day can have a page before it is over: the dashboard asks for one, and
        a run from before the days went on across restarts wrote one at every stop.
        """
        written = self.rag.written_at("diary", session_id) if self.rag is not None else None
        if written is None:
            return False
        last = self._last_line_at(session_id)
        return last is None or written >= last

    def _save_diary(self, session_id: str, diary: Dict, until: Optional[float] = None) -> bool:
        content = diary.get("diary_content", "")
        if not content or self.rag is None:
            return False
        about = diary.get("tags", []) or []
        # written by her, about her day: no speaker. Filing it under a name
        # ("owner", or whoever the model guessed) is what made recall read it
        # back as "owner: Caro diario...", a page someone else had said to her
        # dated when the day ended, which may be long before anybody got to write it
        weight = self._weight_of(session_id)
        kept = self.rag.remember(
            scope="diary", scope_key=session_id, text=content,
            source=SOURCE_BEA, importance=weight,
            tags=",".join(str(t) for t in about), created_at=until or time.time(),
        )
        if kept:
            # one page a day: this one has the rest of it too
            self.rag.forget_others("diary", session_id, kept)
        logger.info(f"MemorySkill: saved diary for {session_id}. Tags: {about}")
        return True

    def _weight_of(self, session_id: str) -> float:
        """What the day was worth, or what the owner made of the page it already had."""
        sessions = getattr(getattr(self.context, "memory", None), "sessions", None)
        before = sessions.db.scalar("SELECT MAX(importance) FROM memories WHERE scope = 'diary' "
                                    "AND scope_key = ?", (session_id,)) if sessions else 0
        day = sessions.weight(session_id) if sessions is not None else ORDINARY
        return STARRED if before == STARRED else day

    # --- session lifecycle --------------------------------------------------

    def save_current_session(self) -> bool:
        if not self.enabled:
            return False
        hm = getattr(self.context, "history_manager", None)
        if not hm or not hm.session_id:
            logger.warning("MemorySkill: no active session to save.")
            return False
        logger.info(f"MemorySkill: manual save triggered for {hm.session_id}")
        self.process_previous_session(hm.session_id)
        return True

    async def save_all_pending(self) -> None:
        """Waits for the pages still being written. Must be awaited.

        The day she is in gets none here: it goes on when she is started again,
        and its page is written once it is over.
        """
        if self._writing:
            await asyncio.gather(*list(self._writing), return_exceptions=True)


def _whole(number) -> int:
    """A number a model wrote, which may not be one."""
    try:
        return max(0, int(number or 0))
    except (TypeError, ValueError):
        return 0


def _room(where: str) -> str:
    """The place she means, by the name the store knows it by."""
    where = (where or "").strip().casefold()
    return PLACES.get(where, where)


def _said(row: Dict) -> str:
    """The words alone: who and where are said next to them."""
    if row["role"] == "bea":
        return tags.strip(row["content"])
    return _clean_for_query(row["content"]) if row["role"] == "user" else row["content"]


def _who(row: Dict) -> str:
    return "you" if row["role"] == "bea" else row["display_name"] or "someone"


def _on(row: Dict) -> str:
    named = {DASHBOARD_ROOM: " on the dashboard", GAME_ROOM: " in the game", "stage": " out loud"}
    return named.get(row["room"]) or f" on {platform_of(row['room'])}"


def _glimpse(text: str, words: List[str]) -> str:
    """The part of a line that was looked for, when all of it is too long to show."""
    text = " ".join(text.split())
    if len(text) <= FOUND_CHARS:
        return text
    low = fold(text)
    at = min((i for i in (low.find(stem(fold(w))) for w in words) if i >= 0), default=0)
    start = max(0, min(at - FOUND_CHARS // 3, len(text) - FOUND_CHARS))
    end = start + FOUND_CHARS
    return (("…" if start else "") + text[start:end].strip()
            + ("…" if end < len(text) else ""))


def _may_read(key: str, readers: Optional[Collection[str]]) -> bool:
    """Whether a note may be brought up in front of these people."""
    if readers is None or not key.startswith(SECRET):
        return True
    return len(readers) == 1 and key == SECRET + next(iter(readers))


def _named(who: str, text: str) -> bool:
    return bool(who) and contains_any_word_fuzzy(text, [w for w in plain(who).split() if len(w) > 2])


def _cut(text: str, limit: int) -> str:
    """The opening of a text, ending on a whole sentence when there is one."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    head = text[:limit]
    stop = max(head.rfind(mark) for mark in (". ", "! ", "? "))
    return head[:stop + 1] if stop > limit // 3 else head[:limit - 1].rstrip() + "…"
