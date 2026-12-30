"""Being somewhere on purpose: reaching people, and meaning to.

Every other skill answers where it was spoken to. This one is what lets her
start something: write to a person wherever they are, and decide to come back
to it later. It is the difference between a chat endpoint and someone who says
"I'll ask you tomorrow" and then does.
"""

import asyncio
import time
from datetime import datetime
from typing import List, Optional, Tuple

from src.core.agent.tools import Tool
from src.core.memory.events import PLANNED, YEARLY, line, remember_ending, when
from src.core.mind.routing import STAGE, conversation_key
from src.core.persona import persona_of
from src.core.skills.base import Skill
from src.core.social.agenda import REPEATS
from src.core.social.reach import Reach
from src.core.timeline import moment, now_in_timezone, resolve_timezone, timezone_of
from src.utils.logger import get_logger

logger = get_logger("bea.skills.presence")

# she is allowed to be forgetful, not to build a backlog she will never clear
MAX_OPEN_INTENTIONS = 20

# a birthday next year is worth holding on to; anything past that is not hers to promise
MAX_DELAY_MINUTES = 366 * 24 * 60

_WHEN = {
    "in_minutes": {"type": "integer", "description": "how long from now"},
    "at": {"type": "string",
           "description": "instead of in_minutes: a clock time (21:30, the next one there "
                          "is) or a day and a time (2026-12-24 21:30)"},
}


_EVENT_DAY = {
    "day": {"type": "string",
            "description": "2026-12-24, or 2026-12-24 21:30 with the hour. If nobody said the "
                           "day, the words they used"},
    "until": {"type": "string", "description": "optional: its last day, when it is more than one"},
}


def _names(who) -> List[str]:
    """Who is in it: a list, or one string with commas in it."""
    if isinstance(who, str):
        who = who.split(",")
    return [str(n).strip() for n in who if str(n or "").strip()] if isinstance(who, list) else []


class PresenceSkill(Skill):
    """Her address book and her own intentions, as tools."""

    name = "social:presence"
    skill_name = None  # core: without it she can only ever answer

    def initialize(self) -> None:
        memory = self.brain.memory
        self.agenda = memory.agenda
        self.events = memory.events
        # the registry itself, not a snapshot: skills register one after another
        # and this one is built in the middle of that loop
        self.reach = Reach(memory=memory, surfaces=self.brain.skill_registry,
                           persona=persona_of(self.config))

    @property
    def _cross_platform(self) -> bool:
        return bool(getattr(self.config, "rhythm", {}).get("cross_platform", True))

    # --- what she is reminded of --------------------------------------------

    def live_state(self) -> Optional[str]:
        if not self.active:
            return None
        return "\n\n".join(t for t in (self.events.render(timezone_of(self.config)),
                                      self.agenda.render()) if t) or None

    @property
    def context_section(self) -> Optional[str]:
        if not self.active:
            return None
        lines = [
            "## PEOPLE, NOT CHANNELS",
            "You know people, and people are in more than one place. The same person "
            "can be on Discord and on Telegram, and it is the same person.",
            "- `remember_to` is how you hold on to something past the end of a "
            "conversation. Use it the way you would say 'I'll ask you tomorrow' — and "
            "then you actually will, because it comes back to you. Somebody asks to be "
            "reminded of something? Same thing: promise it only if you call it.",
            "- `event_note` is for what is going to happen: going out on sunday, an exam, a "
            "trip, a birthday, a stream with somebody. The moment a day comes up, write it "
            "down. What is ahead stays in front of you, and it is yours to look forward to, "
            "to bring up, to get ready for. When it is over, ask how it went.",
        ]
        if self._cross_platform:
            lines.insert(2, (
                "- `message_person` writes to someone privately, wherever you can reach "
                "them. Leaving a call and then texting them about it is a normal thing "
                "to do, not a trick."
            ))
            lines.insert(3, "- `where_can_i_reach` tells you where someone is before you try.")
        return "\n".join(lines)

    # --- tools ---------------------------------------------------------------

    def tools(self) -> List[Tool]:
        if not self.active:
            return []
        tools = [Tool(
            "remember_to",
            "Decide to do something later, or keep a promise to remind somebody. It comes "
            "back to you when the time comes, in the conversation you are in now, and you "
            "decide then what to actually say. Say when with in_minutes or with at.",
            {"type": "object", "properties": {
                "what": {"type": "string", "description": "a note to yourself"},
                **_WHEN,
                "repeat": {"type": "string", "enum": [r for r in REPEATS if r],
                           "description": "optional: only when it should keep coming back"},
                "who": {"type": "string",
                        "description": "optional: who to write to about it, in private"}},
             "required": ["what"]},
            self._tool_remember_to,
        )]
        tools.extend(self._event_tools())
        if self.agenda.pending():
            tools.extend([
                Tool(
                    "reminder_move",
                    "Put off something you meant to do, or bring it forward. The number is "
                    "the one next to it in [YOU MEANT TO].",
                    {"type": "object", "properties": {"reminder": {"type": "integer"}, **_WHEN},
                     "required": ["reminder"]},
                    self._tool_move,
                ),
                Tool(
                    "reminder_drop",
                    "Let go of something you meant to do: it is done already, it no longer "
                    "matters, or it should stop coming back.",
                    {"type": "object", "properties": {"reminder": {"type": "integer"}},
                     "required": ["reminder"]},
                    self._tool_drop,
                ),
            ])
        if self._cross_platform:
            tools.extend([
                Tool(
                    "where_can_i_reach",
                    "Where you can write to someone: every account of theirs you know, "
                    "and whether that platform is on right now.",
                    {"type": "object", "properties": {"who": {"type": "string"}},
                     "required": ["who"]},
                    self._tool_where,
                ),
                Tool(
                    "message_person",
                    "Write to someone privately, wherever you can reach them. Each LINE "
                    "becomes its own message.",
                    {"type": "object", "properties": {
                        "who": {"type": "string"},
                        "text": {"type": "string"},
                        "platform": {"type": "string",
                                     "description": "optional: discord, telegram…"}},
                     "required": ["who", "text"]},
                    self._tool_message,
                    reaches=True,
                ),
            ])
        return tools

    def _event_tools(self) -> List[Tool]:
        tools = [Tool(
            "event_note",
            "Write down something that is going to happen, yours or somebody else's, with "
            "its day. Saying it again with more in it (the hour, the place, who else comes) "
            "adds to the one you already have.",
            {"type": "object", "properties": {
                "what": {"type": "string", "description": "a few words, without the day"},
                **_EVENT_DAY,
                "who": {"type": "array", "items": {"type": "string"},
                        "description": "the names of the people in it, besides you"},
                "where": {"type": "string"},
                "every_year": {"type": "boolean", "description": "a birthday, an anniversary"}},
             "required": ["what"]},
            self._tool_event_note,
        )]
        if self.events.open():
            number = {"type": "integer", "description": "the number next to it"}
            tools.extend([
                Tool(
                    "event_change",
                    "Something about an event is different now: another day, another place, "
                    "somebody else in it.",
                    {"type": "object", "properties": {
                        "event": number, "what": {"type": "string"}, **_EVENT_DAY,
                        "who": {"type": "array", "items": {"type": "string"},
                                "description": "who else is in it"},
                        "where": {"type": "string"}},
                     "required": ["event"]},
                    self._tool_event_change,
                ),
                Tool(
                    "event_over",
                    "An event is over and you know how it went, or it is not happening any "
                    "more. How it went is what you will remember of it.",
                    {"type": "object", "properties": {
                        "event": number,
                        "how_it_went": {"type": "string",
                                        "description": "one or two sentences, with what is "
                                                       "worth telling again"},
                        "called_off": {"type": "boolean"}},
                     "required": ["event", "how_it_went"]},
                    self._tool_event_over,
                ),
            ])
        return tools

    async def _tool_event_note(self, what: str, day: str = "", until: str = "", who=None,
                               where: str = "", every_year: bool = False) -> str:
        zone = timezone_of(self.config)
        event, change = self.events.note(
            what, when(day, zone, until=until), place=where, people=_names(who),
            repeat=YEARLY if every_year else "", conversation_key=self._here())
        if event is None:
            return "FAILED: say what it is."
        said = {"new": "Written down", "changed": "Brought up to date"}.get(
            change, "You already had it")
        return f"{said} as #{event.id}. {line(event, zone)}"

    async def _tool_event_change(self, event: int, what: str = "", day: str = "",
                                 until: str = "", who=None, where: str = "") -> str:
        zone = timezone_of(self.config)
        known = self._event(event)
        if known is None:
            return f"FAILED: there is no event with number {event}."
        changed, _ = self.events.note(what, when(day, zone, until=until), event_id=known.id,
                                      place=where, people=_names(who))
        return f"#{known.id} is now: {line(changed or known, zone)}"

    async def _tool_event_over(self, event: int, how_it_went: str = "",
                               called_off: bool = False) -> str:
        zone = timezone_of(self.config)
        known = self._event(event)
        if known is None:
            return f"FAILED: there is no event with number {event}."
        if called_off is not True and known.starts_at > time.time():
            return (f"FAILED: it has not happened yet ({line(known, zone)}). If it is off, say "
                    "so with called_off; if the day changed, use event_change.")
        closed = self.events.close(known.id, how_it_went, called_off=called_off is True,
                                   timezone=zone)
        try:
            await asyncio.to_thread(remember_ending, self.brain.memory.rag, closed, zone)
        except Exception as e:
            logger.warning(f"Could not file how #{known.id} went: {e}")
        return f"Closed: {known.what}. You will remember how it went."

    def _event(self, number):
        try:
            found = self.events.get(int(number))
        except (TypeError, ValueError):
            return None
        return found if found is not None and found.status == PLANNED else None

    async def _tool_where(self, who: str) -> str:
        return self.reach.describe(who)

    async def _tool_message(self, who: str, text: str, platform: str = "") -> str:
        result = await self.reach.message(who, text, platform=platform)
        if not result.ok:
            return f"FAILED: {result.error}"
        return f"Written to {who} on {result.platform}."

    async def _tool_remember_to(self, what: str, in_minutes: Optional[int] = None,
                                who: str = "", at: str = "", repeat: str = "") -> str:
        due, problem = self._due(in_minutes, at)
        if problem:
            return problem
        repeat = (repeat or "").strip().lower()
        if repeat not in REPEATS:
            return f"FAILED: repeat is one of {', '.join(r for r in REPEATS if r)}, or nothing."

        person_id = ""
        if who:
            card = self.reach.find(who)
            if card is None:
                return f"FAILED: you don't know anyone called '{who}'."
            person_id = card.person_id

        if len(self.agenda.pending()) >= MAX_OPEN_INTENTIONS:
            return ("FAILED: you already have more open intentions than you will get to. "
                    "Drop one with reminder_drop first.")

        item = self.agenda.add(what, due_ts=due, person_id=person_id, repeat=repeat,
                               conversation_key="" if person_id else self._here())
        if item is None:
            return "FAILED: nothing to remember."
        return f"Noted as #{item}. It comes back to you {self._said(due)}."

    async def _tool_move(self, reminder: int, in_minutes: Optional[int] = None,
                         at: str = "") -> str:
        item = self._open(reminder)
        if item is None:
            return f"FAILED: there is nothing open with number {reminder}."
        due, problem = self._due(in_minutes, at)
        if problem:
            return problem
        self.agenda.move(item.id, due)
        return f"#{item.id} moved. It comes back to you {self._said(due)}."

    async def _tool_drop(self, reminder: int) -> str:
        item = self._open(reminder)
        if item is None:
            return f"FAILED: there is nothing open with number {reminder}."
        self.agenda.cancel(item.id)
        return f"Let go: {item.note}"

    def _open(self, reminder):
        try:
            return self.agenda.get(int(reminder))
        except (TypeError, ValueError):
            return None

    def _due(self, in_minutes, at: str) -> Tuple[float, str]:
        """When she means, as a timestamp, or what is wrong with it."""
        now = now_in_timezone(timezone_of(self.config))
        if str(at or "").strip():
            when = moment(str(at), now)
            if when is None:
                return 0.0, "FAILED: at is a time like 21:30, or a day and a time like 2026-12-24 21:30."
            due = when.timestamp()
        elif in_minutes is None:
            return 0.0, "FAILED: say when, with in_minutes or with at."
        else:
            try:
                due = now.timestamp() + int(in_minutes) * 60
            except (TypeError, ValueError):
                return 0.0, "FAILED: in_minutes must be a number."
        if due <= now.timestamp():
            return 0.0, "FAILED: that is in the past. Just do it now."
        if due - now.timestamp() > MAX_DELAY_MINUTES * 60:
            return 0.0, "FAILED: that is too far off to hold on to."
        return due, ""

    def _said(self, due: float) -> str:
        at = datetime.fromtimestamp(due, resolve_timezone(timezone_of(self.config)))
        minutes = max(1, round((due - time.time()) / 60))
        return f"in {minutes} minutes, at {at:%H:%M}" if minutes < 120 else f"on {at:%A %Y-%m-%d at %H:%M}"

    def _here(self) -> str:
        """The written conversation she is in, when it is only one: a promise made in a
        chat is kept in that chat. Anywhere else it comes back to her on stage."""
        batch = getattr(getattr(self.context, "consciousness", None), "turn_batch", None) or []
        keys = {conversation_key(p) for p in batch if p.author}
        return next(iter(keys)) if len(keys) == 1 else STAGE
