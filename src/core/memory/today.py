"""Remembering the morning in the evening.

Everything she kept used to be written while she slept. In between there was only the
window, and a long day does not fit in it: what somebody told her at ten was gone by
dinner, and came back the day after. This goes over the day while it is going on, a
stretch at a time, and keeps the moments worth keeping as soon as they are over.

The dream still does the rest: who people are, the page of the diary, what it all came
to. Here there is only what happened, close enough to when it did to have its details.
"""

import asyncio
import json
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.core.language import write_in
from src.core.memory.events import keep_event
from src.core.memory.known import planned
from src.core.memory.rag import SOURCE_PERSON
from src.core.memory.transcript import (
    day_of,
    first_at,
    group_by_conversation,
    last_at,
    render_stream,
    spoken_count,
)
from src.core.memory.weight import HOW_MUCH, weighed
from src.core.persona import persona_of
from src.core.timeline import timezone_of
from src.core.usage import spending_on
from src.utils.logger import get_logger

logger = get_logger("bea.memory.today")

MOMENT_SCOPE = "moment"
READ_KEY = "today.read"

# enough was said to be worth going over, with some time since the last look
LINES_FULL = 40
REST_SECONDS = 20 * 60
# or a conversation that has come to its end, however short
LINES_FEW = 8
QUIET_SECONDS = 10 * 60

LINES_READ = 400
LINES_BEFORE = 8
MOMENTS_KEPT = 4
MAX_MOMENT_CHARS = 500
# a stretch no model can make sense of is not asked about all day
MAX_TRIES = 3

# names that are nobody's
NOBODY = {"user", "chat", "chatter", "someone", "audience", "viewer", "you"}

PROMPT = """You are {name}'s memory, at work while her day is still going on. You read the last stretch of it and keep what she will want to find again tonight, in a week, in a year.

It is {date}.

{language}

Each block is one conversation and its header says where it happened. Lines of hers start with `you:`.

- moments: at most 4, and an empty list is a good answer. Something that happened, that somebody told her, that they decided, laughed or fought about. Each stands on its own: one or two sentences with who it was, what it was, and the details that make it that one and no other (the title, the place, the number, the words they used). Never a greeting, small talk, or single steps of a game.
- Write to her as "you", never "{name}". People by name.
- Days by their date, counted from when it was said: "Sunday 4 January", never "tomorrow".
- As sure as they were: an idea is an idea, a plan is a plan. Nothing that was not said.
- What is under BEFORE is only there to understand the rest: nothing in it is news.
- events: only what is going to happen, or has just been, and has a day.

JSON only:
{"moments": [{"text": "...", "weight": 3}], "events": [{"event": 0, "what": "...", "day": "2027-01-03 15:00", "until": "", "who": [], "where": "", "status": "planned", "how_it_went": "", "every_year": false}]}"""

EVENTS_KNOWN = ('EVENTS SHE HAS (use the number in "event" for one of these and 0 for a new one, and '
                'leave out what nobody added anything to. "status" is "planned", "done" once it has '
                'been and they said how it was, or "called_off"):')


class DayKeeper:
    """Looks once a minute whether there is a stretch of the day to go over."""

    def __init__(self, *, llm, memory, config, clock: Optional[Callable[[], float]] = None):
        self.llm = llm
        self.memory = memory
        self.config = config
        self._clock = clock or time.time
        self._looked_at = 0.0
        self._tries = 0

    @property
    def _on(self) -> bool:
        block = (getattr(self.config, "skills", {}) or {}).get("memory") or {}
        return bool(block.get("enabled", True) and block.get("during_day", True)
                    and self.llm and self.memory.rag is not None)

    async def run_once(self) -> int:
        """How many moments it kept."""
        if not self._on:
            return 0
        day = self.memory.sessions.open_day()
        if day is None:
            return 0
        rows, before = await asyncio.to_thread(self._stretch, day["session_id"])
        if not self._is_time(rows):
            return 0
        self._looked_at = self._clock()
        said = await self._ask(rows, before)
        if said is None:
            self._tries += 1
            if self._tries >= MAX_TRIES:
                logger.warning("Today: this stretch keeps coming back unusable; the dream has it.")
                self._read(day["session_id"], rows)
            return 0
        kept = await asyncio.to_thread(self._keep, day["session_id"], rows, said)
        self._read(day["session_id"], rows)
        if kept:
            logger.info(f"Today: kept {kept} moment(s) of the last {len(rows)} lines.")
        return kept

    def _is_time(self, rows: List[Dict[str, Any]]) -> bool:
        spoken = spoken_count(rows)
        now = self._clock()
        if spoken < LINES_FEW or not any(r["role"] == "user" for r in rows):
            return False
        if now - self._looked_at < REST_SECONDS and (self._tries or spoken < LINES_READ // 2):
            return False
        return spoken >= LINES_FULL or now - last_at(rows) >= QUIET_SECONDS

    # --- what is new ----------------------------------------------------------

    def _stretch(self, session_id: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """What was said since the last look, and the few lines it follows from."""
        after = self._read_until(session_id)
        rows = self.memory.conversations.stretch(session_id, after=after, limit=LINES_READ)
        if not after or not rows:
            return rows, []
        rooms = set(group_by_conversation(rows))
        before = self.memory.conversations.stretch(session_id, until=after, limit=LINES_BEFORE * 3)
        return rows, [r for r in before if r["conversation_key"] in rooms][-LINES_BEFORE:]

    def _read_until(self, session_id: str) -> int:
        try:
            kept = json.loads(self.memory.db.get_setting(READ_KEY) or "{}")
            return int(kept.get(session_id) or 0)
        except (ValueError, TypeError, AttributeError):
            return 0

    def _read(self, session_id: str, rows: List[Dict[str, Any]]) -> None:
        self._tries = 0
        # only the day that is going on: the ones before are the dream's
        self.memory.db.put_setting(READ_KEY, json.dumps({session_id: rows[-1]["id"]}))

    # --- the pass -------------------------------------------------------------

    async def _ask(self, rows, before) -> Optional[Dict[str, Any]]:
        zone = timezone_of(self.config)
        system = (persona_of(self.config).fill(PROMPT)
                  .replace("{date}", day_of(rows, zone))
                  .replace("{language}", write_in(getattr(self.config, "language", ""))))
        parts = [HOW_MUCH, f"{EVENTS_KNOWN}\n"
                 f"{planned(self.memory.events, zone, first_at(rows)) or '(none yet)'}"]
        if before:
            parts.append(f"BEFORE:\n{render_stream(before, zone)}")
        parts.append(f"THE LAST STRETCH:\n{render_stream(rows, zone)}")
        try:
            with spending_on("day"):
                said = await self.llm.complete_json("\n\n".join(parts), system)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"Today: could not go over the last stretch: {type(e).__name__}: {e}")
            return None
        return said if isinstance(said, dict) and {"moments", "events"} & said.keys() else None

    def _keep(self, session_id: str, rows, said: Dict[str, Any]) -> int:
        at, kept = last_at(rows) or None, 0
        moments = said.get("moments")
        for moment in (moments if isinstance(moments, list) else [])[:MOMENTS_KEPT]:
            moment = {"text": moment} if isinstance(moment, str) else moment
            text = " ".join(str(moment.get("text") or "").split()) if isinstance(moment, dict) else ""
            if text and self.memory.rag.remember(
                    scope=MOMENT_SCOPE, scope_key=session_id, text=text[:MAX_MOMENT_CHARS],
                    source=SOURCE_PERSON, created_at=at, importance=weighed(moment.get("weight"))):
                kept += 1
        events = said.get("events")
        for told in events if isinstance(events, list) else []:
            if not isinstance(told, dict):
                continue
            try:
                keep_event(self.memory.events, self.memory.rag, told, source="day",
                           timezone=timezone_of(self.config), said_at=at, nobody=NOBODY)
            except Exception as e:
                logger.warning(f"Today: could not keep an event: {e}")
        return kept
