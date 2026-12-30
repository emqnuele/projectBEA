"""Who is in front of her, and who else can hear.

Two readings of the same question. One of the perceptions of a turn, to decide
what may be shown to her now; one of the rows of a sitting, to decide who said
what and whether anybody else was there. In doubt a room is private when a
thing is born in it, and is not when one is about to be shown.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set

from src.core.expression import outlets, tags
from src.core.memory.store import DASHBOARD_ROOM, DASHBOARD_SURFACE, WHISPER, PersonCard
from src.core.mind.routing import DASHBOARD, STAGE, conversation_key, platform_of
from src.core.persona import owner_identities, persona_of
from src.core.skills.social.people import NAMED_PREFIX, promote_entry, should_promote

DASHBOARD_PLATFORM = "ui"

# the chat of a stream: anybody may be reading, however few of them write
AUDIENCES = frozenset({"twitch", "youtube"})

# the live room holds a call with one person, and everybody else. The owner's chat was
# in it too, before it was a conversation of its own
CALL_ROOM = "call"

BEA = "bea"

# --- a turn -----------------------------------------------------------------


def is_owner_here(config, batch) -> bool:
    """Whether the person who runs her wrote any of this, from whichever door."""
    owners = set(owner_identities(config))
    return any(
        p.author is not None and (p.author.is_owner or (
            p.author.identity in owners and vouched_for(p, p.author)))
        for p in batch)


def vouched_for(p, author) -> bool:
    """Whether the account came from its own platform: a donation webhook can claim any."""
    return _vouched(str(p.surface), author.platform)


def _vouched(surface: str, platform: str) -> bool:
    return {"mc": "minecraft"}.get(suffix := surface.rsplit(":", 1)[-1], suffix) == platform


def alone_with(batch, config, memory) -> Optional[str]:
    """The person_id of the one person who can read what comes of this turn, or None.

    Only a written conversation between the two of them counts, and the
    owner's chat on the dashboard is one unless it is read out loud: the stream
    may be listening. A call never is.
    """
    found: Set[tuple] = set()
    for p in batch or []:
        if p.is_noise:
            continue
        meta, key = p.meta or {}, conversation_key(p)
        if key == STAGE or (key == DASHBOARD and not outlets.dashboard_written(config)):
            return None
        if meta.get("with_person"):
            found.add((str(meta["with_person"]), key))
            continue
        if p.author is None or not meta.get("is_dm") or not vouched_for(p, p.author):
            return None
        card = known_card(config, memory, p.author.identity)
        if card is None:
            return None
        found.add((card.person_id, key))
    return next(iter(found))[0] if len(found) == 1 else None


def is_private(p) -> bool:
    """Whether what was said here was said to her and nobody else."""
    meta = p.meta or {}
    return bool(meta.get("is_dm") or meta.get("whisper") or meta.get("alone_with_speaker")
                or p.surface == DASHBOARD_SURFACE)


# --- cards ------------------------------------------------------------------


def is_owner_account(config, identity: str) -> bool:
    return (platform_of(identity) == DASHBOARD_PLATFORM
            or identity in owner_identities(config))


def owner_card(config, memory, *, mint: bool = False, account: str = "",
               name: str = "") -> Optional[PersonCard]:
    """The card of whoever runs her: by their accounts, then by their exact name.

    Nobody counts what the owner writes, so with `mint` the card is made from
    their name, or from the account they are on when she was never told one.
    """
    owners = sorted(owner_identities(config))
    for identity in owners:
        card = memory.people.get_by_identity(identity)
        if card:
            return card
    known = persona_of(config).owner
    if known:
        card = next(iter(memory.people.known_as(known)), None)
        if card or not mint:
            return card
        return _mint(memory, f"{NAMED_PREFIX}{known.lower()}", known)
    if mint and account in owners:
        return _mint(memory, account, name)
    return None


def _mint(memory, identity: str, name: str) -> Optional[PersonCard]:
    if memory.roster.get(identity) is None:
        memory.roster.record(identity=identity, display_name=name,
                             platform=platform_of(identity))
    entry = memory.roster.mark(identity)
    if entry is None or entry.promoted or not should_promote(entry):
        return None
    return promote_entry(memory.roster, memory.people, entry)


def card_of(config, memory, identity: str, *, mint: bool = False,
            name: str = "") -> Optional[PersonCard]:
    """The card behind an account. With `mint`, somebody who made themselves
    matter gets one: an account she never counted still does not."""
    if is_owner_account(config, identity):
        return owner_card(config, memory, mint=mint, account=identity, name=name)
    card = memory.people.get_by_identity(identity)
    if card or not mint or memory.roster.get(identity) is None:
        return card
    return _mint(memory, identity, name)


def known_card(config, memory, identity: str, *, mint: bool = False,
               name: str = "") -> Optional[PersonCard]:
    """`card_of`, for what must not reach the wrong person.

    An account may sit on the owner's card because it wears their name. That is
    enough to recognise somebody and not enough to hand them the owner's secrets.
    """
    card = card_of(config, memory, identity, mint=mint, name=name)
    if card is None or is_owner_account(config, identity):
        return card
    owner = owner_card(config, memory)
    return None if owner is not None and owner.person_id == card.person_id else card


# --- a sitting --------------------------------------------------------------


@dataclass(frozen=True)
class Line:
    """One thing somebody said, in their own words."""

    text: str
    ts: float
    # the account that said it, or BEA; and the account she was answering
    by: str
    to: str = ""


@dataclass
class Room:
    label: str
    private: bool
    # the conversation it happened in, which for the live room is the same for all three
    key: str = STAGE
    rows: List[Dict[str, Any]] = field(default_factory=list)
    lines: List[Line] = field(default_factory=list)
    # account -> the name it wore
    speakers: Dict[str, str] = field(default_factory=dict)


def rooms_of(rows: Iterable[Dict[str, Any]], memory) -> Dict[str, Room]:
    """The rows of a sitting by the room they were said in, first seen first.

    What the world did is left out, and so are whispers. `rows` of each room
    carry its label as their conversation key, ready to be rendered.
    """
    rows = [r for r in rows if r.get("role") in ("user", "bea") and r.get("kind") != WHISPER
            and str(r.get("content") or "").strip()]
    callers = {str(r["author_identity"]) for r in rows
               if r["role"] == "user" and _in_call(r) and r.get("author_identity")}
    caller = next(iter(callers)) if len(callers) == 1 else ""
    rooms: Dict[str, Room] = {}
    for row in rows:
        key = str(row.get("conversation_key") or STAGE)
        label = (_stage_room(row, caller) if key == STAGE
                 else DASHBOARD_ROOM if key == DASHBOARD else key)
        room = rooms.get(label)
        if room is None:
            private = (label in (DASHBOARD_ROOM, CALL_ROOM) if key in (STAGE, DASHBOARD)
                       else not _is_shared(key, memory))
            room = rooms[label] = Room(label, private, key)
        room.rows.append({**row, "conversation_key": label})
        who = str(row.get("author_identity") or "")
        if row["role"] == "bea":
            room.lines.append(Line(own_words(row), float(row["ts"]), BEA,
                                   str(row.get("addressee_identity") or "")))
        elif who and _vouched(str(row.get("surface") or ""), platform_of(who)):
            room.speakers[who] = str(row.get("display_name") or "")
            room.lines.append(Line(own_words(row), float(row["ts"]), who))
    return rooms


def _in_call(row: Dict[str, Any]) -> bool:
    return row.get("kind") == "voice" and row.get("surface") != DASHBOARD_SURFACE


def _stage_room(row: Dict[str, Any], caller: str) -> str:
    """Which of the three the live room was, for this line."""
    who = row.get("author_identity") if row["role"] == "user" else row.get("addressee_identity")
    who = str(who or "")
    if row.get("surface") == DASHBOARD_SURFACE or platform_of(who) == DASHBOARD_PLATFORM:
        return DASHBOARD_ROOM
    if caller and who == caller and (row["role"] == "bea" or _in_call(row)):
        return CALL_ROOM
    return STAGE


def _is_shared(key: str, memory) -> bool:
    """Whether more than one person was ever seen writing there, or anybody can read it."""
    return platform_of(key) in AUDIENCES or int(memory.db.scalar(
        "SELECT COUNT(DISTINCT author_identity) FROM messages "
        "WHERE conversation_key = ? AND role = 'user'", (key,))) > 1


_ROUTE = re.compile(r"^\((?:discord |voice\b|spoken\)|in game\)|whispering |replying to )")


def own_words(row: Dict[str, Any]) -> str:
    """What this person said, without the name and the notes written around it.

    A line that answers another one carries a piece of it in quotes, and that
    piece is somebody else's: it must never pass for something they said.
    """
    text = str(row.get("content") or "").strip()
    if row.get("role") == "bea":
        return tags.strip(text)
    name = f"[{row.get('display_name') or ''}] "
    if text.startswith(name):
        text = text[len(name):]
    if not _ROUTE.match(text):
        return text
    # the last closing mark, not the first: the quoted piece may hold one too
    end = max(text.rfind('"): '), text.rfind('") ')) + 1 if "replying to " in text else 0
    if end <= 0:
        end = text.find(")")
    if text.startswith("(voice"):
        # somebody still talking comes with a note to her underneath
        text = text.split("\n[", 1)[0]
    return text[end + 1:].lstrip(": ") if end >= 0 else text
