import asyncio
import datetime
import re
import time
from typing import Collection, Dict, List, Optional, Set

from src.core.agent.tools import Tool
from src.core.memory.rag import SOURCE_BEA
from src.core.memory.store import DASHBOARD_SURFACE
from src.core.memory.transcript import MIN_SPOKEN_LINES, render_stream, spoken_count
from src.core.persona import owner_identities, persona_of
from src.core.skills.base import Skill
from src.core.skills.memory.generator import DiaryGenerator
from src.core.skills.social.social import vouched_for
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

# every scope the consolidation writes: the diary of a sitting, the recap of a
# conversation, and what she knows about one person
RECALL_SCOPES = ("diary", "conversation", "person")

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
            "search_memory",
            "Look through everything that was ever said to you and by you, and your own "
            "notes, for something specific: when somebody asks if you remember, or you "
            "need a detail you no longer have. What is relevant already comes to you by "
            "itself, so only when it did not.",
            {"type": "object", "properties": {
                "query": {"type": "string",
                          "description": "the words that would be in it: names, things, places"}},
             "required": ["query"]},
            self._tool_search,
        )]

    async def _tool_search(self, query: str) -> str:
        return await asyncio.to_thread(self.search, query, readers=self._readers())

    def _readers(self) -> Optional[Set[str]]:
        """Whose private rooms the search may open. None opens everything: the owner, alone."""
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
               readers: Optional[Collection[str]] = None) -> str:
        words = [w for w in re.findall(r"\w+", query or "") if len(w) >= 3]
        if not words:
            return "Nothing to look for: give me a few words."
        out = []
        stream = self._stream
        if stream is not None:
            for r in stream.search(words, limit, readers):
                who = "you" if r["role"] == "bea" else r["display_name"] or "someone"
                where = f" on {r['platform']}" if r["platform"] else ""
                out.append(f"- [{_when(r['ts'])}] {who}{where}: "
                           f"{_cut(_clean_for_query(r['content']), FOUND_CHARS)}")
        if self.rag is not None:
            noted = self.retrieve_context(query)
            if noted:
                out.append(noted)
        return "\n".join(out) or "Nothing about that anywhere. Say so rather than guess."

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
        return self.retrieve_context(query, carded=self._carded(batch), about=query) or None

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
                         carded: Collection[str] = (), about: str = "") -> str:
        """Two blocks, explicitly labelled: facts, and things she made up."""
        if self.rag is None:
            return ""
        # one embedding for every scope: the vector is the expensive part,
        # the scoped lookups after it are cheap
        qvec = self.rag.embed_query(query)
        if qvec is None:
            return ""
        facts, hers, pages = [], [], []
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
            if scope == "person" and about:
                # close in meaning is not the same as being about them
                found = [r for r in found if r.scope_key not in carded and _named(r.who, about)]
            facts.extend(found)
            hers.extend(said)
        facts.sort(key=lambda r: r.similarity, reverse=True)
        hers.sort(key=lambda r: r.similarity, reverse=True)
        pages.sort(key=lambda r: r.similarity, reverse=True)

        parts = []
        if pages:
            lines = "\n".join(f"- [{_when(r.created_at)}] {_cut(r.text, PAGE_CHARS)}"
                              for r in pages[:min(limit, PAGES_SHOWN)])
            parts.append(f"{DIARY_HEADER}\n{lines}")
        if facts:
            lines = "\n".join(f"- [{_when(r.created_at)}] {r.render()}" for r in facts[:limit])
            parts.append(f"[LONG TERM MEMORY]\n{lines}")
        if hers:
            lines = "\n".join(f"- [{_when(r.created_at)}] {r.text}" for r in hers[:limit])
            parts.append(
                "[THINGS YOU SAID BEFORE — your own past lines, not established facts. "
                "You made some of them up; don't treat them as true just because you said them.]\n"
                + lines
            )
        return "\n\n".join(parts)

    # --- writing the diary --------------------------------------------------

    @property
    def _stream(self):
        memory = getattr(self.context, "memory", None)
        return getattr(memory, "conversations", None) if memory else None

    def _transcript(self, session_id: str) -> str:
        """One sitting, both sides of it, every surface. Empty when it was quiet."""
        stream = self._stream
        if stream is None:
            return ""
        rows = stream.stream(session_id)
        if spoken_count(rows) < MIN_SPOKEN_LINES:
            return ""
        return render_stream(rows)

    def process_previous_session(self, session_id: str) -> None:
        if not self.enabled or self.rag is None:
            return
        if self.rag.exists("diary", session_id):
            logger.info(f"MemorySkill: diary for {session_id} already exists, skipping.")
            return
        # rendered once and handed over: reading the sitting again inside the
        # task is a second full query and a second render of the same rows,
        # and this runs on the shutdown path where the clock is already short
        transcript = self._transcript(session_id)
        if not transcript:
            logger.info(f"MemorySkill: session {session_id} too short, skipping.")
            return
        self._pending = asyncio.create_task(
            self._process_session_async(session_id, transcript))
        self._writing.add(self._pending)
        self._pending.add_done_callback(self._writing.discard)

    async def _process_session_async(self, session_id: str,
                                     transcript: Optional[str] = None) -> bool:
        """Writes one sitting's page; True only when a new page was saved."""
        if not self.generator or self.rag is None:
            logger.error("MemorySkill: generator not initialized.")
            return False
        if self.rag.exists("diary", session_id):
            return False
        if transcript is None:
            transcript = self._transcript(session_id)
        if not transcript:
            return False
        try:
            diary = await self.generator.generate_diary(transcript)
            if diary:
                # embedding blocks for tens of ms: not on the loop
                return await asyncio.to_thread(self._save_diary, session_id, diary)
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

    def _save_diary(self, session_id: str, diary: Dict) -> bool:
        content = diary.get("diary_content", "")
        if not content or self.rag is None:
            return False
        tags = diary.get("tags", []) or []
        # written by her, about her day: no speaker. Filing it under a name
        # ("owner", or whoever the model guessed) is what made recall read it
        # back as "owner: Caro diario...", a page someone else had said to her
        self.rag.remember(
            scope="diary", scope_key=session_id, text=content,
            source=SOURCE_BEA,
            tags=",".join(str(t) for t in tags), created_at=time.time(),
        )
        logger.info(f"MemorySkill: saved diary for {session_id}. Tags: {tags}")
        return True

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
        """Saves the current session on shutdown. Must be awaited."""
        if not self.enabled or self.rag is None:
            return
        # a page for an earlier session may still be being written
        if self._writing:
            await asyncio.gather(*list(self._writing), return_exceptions=True)
        hm = getattr(self.context, "history_manager", None)
        if not hm or not hm.session_id:
            return
        if self.rag.exists("diary", hm.session_id):
            logger.info(f"MemorySkill: session {hm.session_id} already saved.")
            return
        logger.info(f"MemorySkill: saving final session {hm.session_id}…")
        await self._process_session_async(hm.session_id)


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


def _when(timestamp: float) -> str:
    try:
        return datetime.datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d")
    except (ValueError, OSError):
        return "unknown"
