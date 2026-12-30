"""The part of a dream that goes over what is still open with people.

A pass of its own, with its own prompt: it reads the same sittings after the
consolidation has, and nothing it gets wrong reaches the rest of the dream.
What was said in private is read apart, one person at a time, so a model never
has somebody's secret in front of it while it writes about a public room.
"""

import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from src.core.memory.matters import Matter
from src.core.memory.transcript import MIN_SPOKEN_LINES, day_of, render_stream
from src.core.persona import persona_of
from src.core.skills.dream.journal import silent
from src.core.social.matters import Matters, Refused
from src.core.social.rooms import Room, is_owner_account, known_card, rooms_of
from src.core.timeline import timezone_of
from src.core.usage import spending_on
from src.utils.logger import get_logger
from src.utils.prompts import load_text

logger = get_logger("bea.skills.dream.matters")

DEFAULT_PROMPT_PATH = "data/prompts/matters.md"

# sittings a dream began with and has not gone over yet, and how often each was tried
OWED_KEY = "dream.matters_owed"
MAX_ATTEMPTS = 3

MAX_OPENED = 2

_SCHEMA_KEYS = {"opened", "moved", "closed"}


@dataclass
class Reading:
    """What one call to the model sees: some rooms, and what is open in them."""

    rooms: Dict[str, Room]
    matters: List[Matter]
    # the accounts it is about; None for the public one, which is about everybody
    only: Optional[Set[str]] = None

    @property
    def private(self) -> bool:
        return self.only is not None

    @property
    def rows(self) -> List[Dict[str, Any]]:
        return [row for room in self.rooms.values() for row in room.rows]

    def render(self, timezone: str = "") -> str:
        still = "\n".join(
            f"- id {m.id}, with {m.name}: {m.what} | settled by: {m.settles} | "
            f"last proof: {m.quote}" for m in self.matters) or "(nothing)"
        return f"STILL OPEN:\n{still}\n\nTHE SITTING:\n{render_stream(self.rows, timezone)}"


class MattersPass:
    """Opens, moves and closes, one sitting at a time."""

    def __init__(self, llm, memory, config, *, note: Callable[..., None] = silent,
                 prompt_path: str = DEFAULT_PROMPT_PATH):
        self.llm = llm
        self.memory = memory
        self.config = config
        self.note = note
        self.prompt_path = prompt_path
        self.rules = Matters(memory, config)

    # --- what is owed -------------------------------------------------------

    def owe(self, session_ids: List[str]) -> None:
        """Written down before the dream reads anything: one cut short is taken up again."""
        owed = self._owed()
        self._save({**{sid: 0 for sid in session_ids}, **owed})

    def _owed(self) -> Dict[str, int]:
        try:
            owed = json.loads(self.memory.db.get_setting(OWED_KEY) or "{}")
            return {str(sid): int(n) for sid, n in owed.items()}
        except (AttributeError, TypeError, ValueError):
            return {}

    def _save(self, owed: Dict[str, int]) -> None:
        self.memory.db.put_setting(OWED_KEY, json.dumps(owed))

    # --- the pass -----------------------------------------------------------

    async def run(self) -> int:
        """Goes over every sitting that is owed. Returns how many matters changed."""
        for matter in self.memory.matters.lapse():
            self.note("matter", f"Let it go with {matter.name}: {matter.what}",
                      change="lapsed", **_shown(matter))
        changed = 0
        owed = self._owed()
        # oldest first, and one that is not in the stream any more has nothing to say
        order = self.memory.conversations.sessions_with_content(exclude_dreamed=False)
        for sid in [s for s in order if s in owed]:
            done, count = await self._sitting(sid)
            changed += count
            owed[sid] += 1
            if done or owed[sid] >= MAX_ATTEMPTS:
                del owed[sid]
            self._save(owed)
        self._save({sid: n for sid, n in owed.items() if sid in order})
        return changed

    async def _sitting(self, sid: str) -> Tuple[bool, int]:
        """One sitting: whether every reading of it could be used, and what changed."""
        rooms = rooms_of(self.memory.conversations.stream(sid), self.memory)
        done, changed, opened = True, 0, 0
        for reading in self._readings(rooms):
            answer = await self._ask(reading, sid)
            if answer is None:
                done = False
                continue
            here, new = self._apply(answer, reading, sid, MAX_OPENED - opened)
            changed += here
            opened += new
        return done, changed

    def _readings(self, rooms: Dict[str, Room]) -> List[Reading]:
        """The public rooms together, and each person's private ones by themselves."""
        still = self.memory.matters.open()
        public = {label: room for label, room in rooms.items() if not room.private}
        readings = [Reading(public, [m for m in still if not m.private])]

        def rooms_with(who: str, among: Dict[str, Room]) -> Dict[str, Room]:
            return {label: room for label, room in among.items()
                    if any(self._who(i) == who for i in room.speakers)}

        secret = {m.person_id for m in still if m.private}
        apart = {label: room for label, room in rooms.items() if room.private}
        talked = [self._who(i) for room in apart.values() for i in room.speakers]
        for who in dict.fromkeys([*talked, *sorted(secret)]):
            # something private may well be settled in front of everybody
            theirs = {**rooms_with(who, apart), **(rooms_with(who, public) if who in secret else {})}
            readings.append(Reading(
                theirs, [m for m in still if m.person_id == who],
                only={i for room in theirs.values() for i in room.speakers
                      if self._who(i) == who}))
        return [r for r in readings
                if sum(len(room.lines) for room in r.rooms.values()) >= MIN_SPOKEN_LINES]

    def _who(self, identity: str) -> str:
        """The person behind an account: their card, or the account itself without one."""
        card = known_card(self.config, self.memory, identity)
        if card is not None:
            return card.person_id
        # all the owner's doors are one person, card or no card
        return "owner" if is_owner_account(self.config, identity) else identity

    async def _ask(self, reading: Reading, sid: str) -> Optional[Dict[str, Any]]:
        timezone = timezone_of(self.config)
        system = (persona_of(self.config).fill(load_text(self.prompt_path))
                  .replace("{date}", day_of(reading.rows, timezone)))
        why = "the model's answer was not a usable one"
        try:
            if not system:
                raise FileNotFoundError(self.prompt_path)
            with spending_on("dream"):
                answer = await self.llm.complete_json(reading.render(timezone), system)
            if isinstance(answer, dict) and _SCHEMA_KEYS & answer.keys():
                return answer
        except Exception as e:
            why = f"{type(e).__name__}: {e}"
        logger.warning(f"MattersPass: nothing to use for {sid} ({why})")
        self.note("matter", "Could not tell what is still open with people. Nothing changed.",
                  change="unusable", session=sid, why=why)
        return None

    # --- applying -----------------------------------------------------------

    def _apply(self, answer: Dict[str, Any], reading: Reading, sid: str,
               room_for: int) -> Tuple[int, int]:
        """Closings first: they are what makes room for the rest."""
        listed = {m.id: m for m in reading.matters}
        changed = opened = 0

        def tried(what: str, item: Dict[str, Any], act: Callable[[], Matter], line: str) -> bool:
            try:
                matter = act()
            except Refused as e:
                self.note("matter", f"Left a matter as it was: {e}.", change="refused",
                          session=sid, wanted=what, why=str(e), proposal=item)
                return False
            self.note("matter", line.format(name=matter.name, what=matter.what),
                      change=what, session=sid, **_shown(matter),
                      **({"how": _text(item, "how")} if what == "closed" else {}))
            return True

        def known(item: Dict[str, Any]) -> int:
            number = item.get("id")
            if not isinstance(number, (int, str)) or not str(number).strip("# ").isdigit() \
                    or int(str(number).strip("# ")) not in listed:
                raise Refused(f"nothing open with number {number}")
            return int(str(number).strip("# "))

        for item in _items(answer, "closed"):
            changed += tried("closed", item, lambda item=item: self.rules.close(
                reading.rooms, known(item), how=_text(item, "how"), quote=_text(item, "quote"),
                private=reading.private), "Settled with {name}: {what}")
        for item in _items(answer, "moved"):
            changed += tried("moved", item, lambda item=item: self.rules.move(
                reading.rooms, known(item), now_is=_text(item, "now"),
                settles=_text(item, "next"), quote=_text(item, "quote"),
                private=reading.private), "Further on with {name}: {what}")
        for item in _items(answer, "opened"):
            new = tried("opened", item, lambda item=item, left=room_for - opened: self._open(
                item, reading, left), "Still open with {name}: {what}")
            opened += new
            changed += new
        return changed, opened

    def _open(self, item: Dict[str, Any], reading: Reading, room_for: int) -> Matter:
        if room_for <= 0:
            raise Refused("that is enough new ones for a sitting")
        matter, _ = self.rules.open(
            reading.rooms, who=_text(item, "who"), what=_text(item, "what"),
            why=_text(item, "why"), settles=_text(item, "next"), quote=_text(item, "quote"),
            where=_text(item, "where"), private=reading.private, only=reading.only)
        return matter


def _items(answer: Dict[str, Any], key: str) -> List[Dict[str, Any]]:
    found = answer.get(key)
    return [i for i in found if isinstance(i, dict)] if isinstance(found, list) else []


def _text(item: Dict[str, Any], key: str) -> str:
    value = item.get(key)
    return " ".join(value.split()) if isinstance(value, str) else ""


def _shown(matter: Matter) -> Dict[str, Any]:
    return {"id": matter.id, "name": matter.name, "card": matter.person_id,
            "what": matter.what, "private": matter.private}
