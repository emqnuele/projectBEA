"""Who earns a rich memory, and why.

Pure decisions over the roster tally: no IO, the store does that. Only the
people who made themselves matter earn a card, so the prompt never fills up
with strangers.
"""

import re
import time
from typing import Iterable, List, Optional

from src.core.memory.matters import follow_card
from src.core.memory.store import (
    MAX_FACTS_SHOWN,
    MAX_FACTS_STORED,
    REGULAR_SESSION_THRESHOLD,
    PersonCard,
    RosterEntry,
)
from src.utils.logger import get_logger

logger = get_logger("bea.skills.social.people")

# the identity synthesized for someone known only by a name
NAMED_PREFIX = "named:"

__all__ = [
    "should_promote", "promotion_reason", "record_person", "resolve_or_create_card",
    "promote_entry", "repair_duplicate_cards", "card_for_identity", "is_placeholder",
    "merge_cards", "NAMED_PREFIX", "split_aliases", "unite", "repair_alias_cards",
    "PersonCard", "RosterEntry", "REGULAR_SESSION_THRESHOLD",
    "MAX_FACTS_STORED", "MAX_FACTS_SHOWN",
]


def should_promote(entry: RosterEntry) -> bool:
    """A tally earns a rich card when the person made themselves matter:
    money, becoming a regular, a real 1:1, or Bea deciding so in character."""
    if entry.promoted:
        return False
    return (
        entry.donation_total > 0
        or entry.marked_by_bea
        or entry.had_1on1
        or entry.session_count >= REGULAR_SESSION_THRESHOLD
    )


def promotion_reason(entry: RosterEntry) -> str:
    if entry.donation_total > 0:
        return "donated"
    if entry.marked_by_bea:
        return "you marked them"
    if entry.had_1on1:
        return "had a 1:1 with you"
    if entry.session_count >= REGULAR_SESSION_THRESHOLD:
        return "a regular"
    return "memorable"


def record_person(roster, people, name: str, session_id: Optional[str] = None,
                  *, force: bool = False) -> Optional[PersonCard]:
    """Records a sighting of a named person; returns their card only if earned.

    A `named:<name>` identity is synthesized for people the platform gave no
    stable id for. `force=True` is her explicit decision and promotes at once;
    otherwise the normal thresholds apply.
    """
    name = name.strip()
    if not name:
        return None

    # "mela (tommycommandos)" is one person under two names, not a third
    # person: whatever card either name already has is who this is
    aliases = _other_names(people, name)
    if aliases:
        known = unite(roster, people, None, aliases)
        if known is not None:
            return known
        name = aliases[0]

    card = people.find_by_name(name)
    if card:
        return _with_aliases(roster, people, card, aliases)

    entry = roster.find_by_name(name)
    if entry is None:
        entry = roster.record(
            identity=f"{NAMED_PREFIX}{name.lower()}", display_name=name, platform="named",
            session_id=session_id,
        )
    elif session_id:
        # another sighting in a distinct session grows the "regular" signal
        entry = roster.record(
            identity=entry.identity, display_name=name, platform=entry.platform,
            session_id=session_id,
        )

    if force:
        roster.mark(entry.identity)
    entry = roster.get(entry.identity)
    if entry is None:
        return None

    if should_promote(entry):
        return _with_aliases(roster, people, promote_entry(roster, people, entry), aliases)
    return None


def _with_aliases(roster, people, card: Optional[PersonCard],
                  aliases: List[str]) -> Optional[PersonCard]:
    if card is None or len(aliases) < 2:
        return card
    return unite(roster, people, card, aliases)


def resolve_or_create_card(roster, people, name: str) -> Optional[PersonCard]:
    """Bea decided this person matters: always persist (force-promote)."""
    return record_person(roster, people, name, force=True)


def promote_entry(roster, people, entry: RosterEntry, *, reason: str = "",
                  seed_facts: Optional[List[str]] = None) -> Optional[PersonCard]:
    """The single choke point for minting a card from a roster tally.

    Three callers used to mint three ways — the dream by name, the live prompt
    and a strong reaction by identity — and minting by identity is how one
    human on two surfaces became two cards. So the name is checked first: an
    exact case-insensitive match on a card this tally shared a session with,
    or on a card known only by that name, links the identity to that card
    instead of minting. Exact, never substring or guess: two accounts sharing
    a first name and never an evening stay two cards.
    """
    if entry.promoted:
        return people.get_by_identity(entry.identity)
    twin = _same_person(people, entry)
    if twin is not None:
        roster.set_promoted(entry.identity, twin.person_id)
        logger.info(f"SocialMemory: linked {entry.identity} to {twin.primary_name}.")
        return people.get(twin.person_id)
    card = people.create_from_entry(
        entry, reason=reason or promotion_reason(entry), seed_facts=seed_facts)
    roster.set_promoted(entry.identity, card.person_id)
    logger.info(f"SocialMemory: promoted {entry.display_name} ({card.promoted_reason}).")
    return card


def card_for_identity(roster, people, entry: RosterEntry) -> Optional[PersonCard]:
    """The card an account already belongs to, or the one it has just earned.

    What the dream needs once it knows exactly who spoke: never a second
    sighting (the live path already counted it), only the card. An account
    that has not earned one yet still lands on a card known only by its
    exact name, because that card is about this person and the facts the
    dream is holding belong on it.
    """
    card = people.get_by_identity(entry.identity)
    if card is not None:
        return card
    if should_promote(entry):
        return promote_entry(roster, people, entry)
    placeholder = _placeholder_named(people, entry.display_name)
    if placeholder is None:
        return None
    roster.set_promoted(entry.identity, placeholder.person_id)
    logger.info(f"SocialMemory: linked {entry.identity} to {placeholder.primary_name}.")
    return people.get(placeholder.person_id)


def is_placeholder(card: PersonCard) -> bool:
    """A card known only by a name: no account on any platform behind it.

    Minted by `remember_person` or the dream for someone she only heard
    about, or left with no identity at all by a relink. It has no sessions
    to prove who it is, so the first account wearing exactly its name is
    taken to be that person.
    """
    return all(i.startswith(NAMED_PREFIX) for i in card.identities)


def _placeholder_named(people, name: str) -> Optional[PersonCard]:
    name = (name or "").strip()
    if len(name) < 2:
        return None
    return next((c for c in people.named_exactly(name) if is_placeholder(c)), None)


def _same_person(people, entry: RosterEntry) -> Optional[PersonCard]:
    """A card this tally already belongs to, or None.

    Same display name spelled exactly the same, and either a session in
    common — the same human reaches her from two surfaces in one sitting far
    more often than two homonyms share both a name and an evening — or a
    card with no account behind it, which has no sessions to share.
    """
    name = (entry.display_name or "").strip()
    if len(name) < 2:
        return None
    cards = people.named_exactly(name)
    for card in cards:
        if entry.identity in (card.identities or []):
            return card
    for card in cards:
        if _shared_session(people.db, entry.identity, set(card.identities or [])):
            return card
    return next((c for c in cards if is_placeholder(c)), None)


def _shared_session(db, identity: str, known: set) -> bool:
    """Did this identity show up in a session one of the card's did?"""
    if not known:
        return False
    mine = {r["session_id"] for r in db.query(
        "SELECT session_id FROM roster_sessions WHERE identity = ?", (identity,))}
    if not mine:
        return False
    placeholders = ",".join("?" for _ in known)
    theirs = {r["session_id"] for r in db.query(
        f"SELECT DISTINCT session_id FROM roster_sessions "
        f"WHERE identity IN ({placeholders})", tuple(known))}
    return bool(mine & theirs)


def repair_duplicate_cards(roster, people) -> int:
    """Merges cards sharing one exact name that are provably one person.

    Runs at every boot, not once: it is cheap (a GROUP BY over the cards) and
    idempotent, and a duplicate can still arrive from a restored backup or a
    database written by an older version. Provably means a shared session,
    or one of the two being known only by name (see `is_placeholder`). The
    card with more facts survives; facts move over (UNIQUE drops the dupes),
    identities repoint at the survivor, an empty attitude fills in, warmth
    and profile counters keep the max. Returns how many cards were folded.
    Two accounts that never shared a session are left alone: they may be two
    homonyms, and merging those is worse than a duplicate.
    """
    merged = 0
    for low in _duplicate_names(people):
        cards = people.named_exactly(low)
        if len(cards) < 2:
            continue
        cards.sort(key=lambda c: (-len(c.facts), c.created_at))
        survivor = cards[0]
        for loser in cards[1:]:
            if loser.person_id == survivor.person_id:
                continue
            if not _provably_one(people, survivor, loser):
                continue
            _fold(people, survivor, loser)
            updated = people.get(survivor.person_id)
            survivor = updated if updated is not None else survivor
            merged += 1
    return merged


def _provably_one(people, survivor: PersonCard, loser: PersonCard) -> bool:
    if is_placeholder(survivor) or is_placeholder(loser):
        return True
    return any(_shared_session(people.db, i, set(survivor.identities))
               for i in loser.identities)


def merge_cards(people, survivor: PersonCard, loser: PersonCard) -> Optional[PersonCard]:
    """Folds `loser` into `survivor` and returns the survivor as it is now."""
    if survivor.person_id == loser.person_id:
        return survivor
    _fold(people, survivor, loser)
    return people.get(survivor.person_id)


def _duplicate_names(people) -> List[str]:
    """Lowercased primary names held by more than one card."""
    return [r["low"] for r in people.db.query(
        "SELECT LOWER(primary_name) AS low FROM people "
        "GROUP BY low HAVING COUNT(*) > 1")]


def _fold(people, survivor: PersonCard, loser: PersonCard) -> None:
    """Folds a duplicate card into its survivor."""
    now = time.time()
    with people.db.cursor() as cur:
        cur.execute(
            "INSERT OR IGNORE INTO facts (person_id, text, source, created_at) "
            "SELECT ?, text, source, created_at FROM facts WHERE person_id = ?",
            (survivor.person_id, loser.person_id),
        )
        cur.execute("UPDATE identities SET person_id = ? WHERE person_id = ?",
                    (survivor.person_id, loser.person_id))
        if not (survivor.bea_attitude or "").strip() and (loser.bea_attitude or "").strip():
            cur.execute("UPDATE people SET attitude = ? WHERE person_id = ?",
                        (loser.bea_attitude, survivor.person_id))
        # warmth comes off the card already decayed to now, so the clock has
        # to move with it: left where it was, inherited warmth would keep
        # decaying from a reading taken weeks ago and fade far too fast
        cur.execute(
            "UPDATE people SET "
            "warmth_why = CASE WHEN ? > warmth THEN ? ELSE warmth_why END, "
            "warmth_why_private = CASE WHEN ? > warmth THEN ? ELSE warmth_why_private END, "
            "warmth = MAX(warmth, ?), warmth_at = ?, "
            "profiled_count = MAX(profiled_count, ?), updated_at = ? "
            "WHERE person_id = ?",
            (loser.warmth, loser.warmth_why, loser.warmth, int(loser.warmth_why_private),
             loser.warmth, now, _profiled_count(people, loser.person_id), now,
             survivor.person_id),
        )
        follow_card(cur, survivor.person_id, loser.person_id)
        cur.execute("DELETE FROM facts WHERE person_id = ?", (loser.person_id,))
        cur.execute("DELETE FROM people WHERE person_id = ?", (loser.person_id,))
    _prune_facts(people, survivor.person_id)


def _profiled_count(people, person_id: str) -> int:
    return int(people.db.scalar(
        "SELECT profiled_count FROM people WHERE person_id = ?", (person_id,),
        default=0))


def _prune_facts(people, person_id: str) -> None:
    """A merged card keeps the newest facts, never more than the cap."""
    people.db.execute(
        "DELETE FROM facts WHERE person_id = ? AND id NOT IN ("
        "  SELECT id FROM facts WHERE person_id = ? ORDER BY id DESC LIMIT ?)",
        (person_id, person_id, MAX_FACTS_STORED),
    )


# --- one person, several names ----------------------------------------------

# what separates two names for one person when she, or the dream, writes them
# in one go: "mela (tommycommandos)", "mela aka tommy", "mela / tommy",
# "mela, detta tommy". Never a plain space or comma: "Mario Rossi" is one name.
_ALIAS_SPLIT = re.compile(
    r"\s*(?:[()\[\]|/=]|\ba\.?k\.?a\.?(?=\s|$)|\balias\b|\bdett[oa]\b"
    r"|\bovvero\b|\bknown as\b|\bconosciut[oa] come\b)\s*",
    re.IGNORECASE,
)
_ALIAS_TRIM = " \t\r\n-–—:;,.@\"'`*"


def split_aliases(name: str) -> List[str]:
    """The names one string holds, in order, each once (case ignored).

    "mela (tommycommandos)" is ["mela", "tommycommandos"]; a plain name is a
    list of itself. Fragments shorter than two characters are not names.
    """
    out: List[str] = []
    for part in _ALIAS_SPLIT.split(name or ""):
        part = part.strip(_ALIAS_TRIM)
        if len(part) >= 2 and part.lower() not in {o.lower() for o in out}:
            out.append(part)
    if not out and (name or "").strip():
        out.append(name.strip())
    return out


def _other_names(people, name: str) -> List[str]:
    """The names in `name` when it holds more than one and is not itself known.

    A display name may contain a bracket ("Mario (work)" on telegram): when
    a card already answers to the whole string, it is a name, not two.
    """
    parts = split_aliases(name)
    if len(parts) < 2 or people.known_as(name):
        return []
    return parts


def unite(roster, people, card: Optional[PersonCard],
          names: Iterable[str]) -> Optional[PersonCard]:
    """One card for a person known by several names, or None if none is known.

    Every card that answers to one of `names` (and `card`, when given) is
    folded into one, the survivor answers to all of the names afterwards, and
    a primary name that was really two names is put right. A name is only
    ever told to belong here by her, the dream or the owner, which is what
    makes merging on it safe where a shared name alone is not.
    """
    names = [n for n in (str(x or "").strip() for x in names) if n]
    found = {}
    if card is not None:
        found[card.person_id] = card
    for name in names:
        for match in people.known_as(name):
            found.setdefault(match.person_id, match)
    if not found:
        return None

    cards = sorted(found.values(), key=_survivor_rank)
    survivor = cards[0]
    for loser in cards[1:]:
        # the name the folded card went by is one of theirs too: its accounts
        # move over with their own names, but a card's own name lives on it
        names += [n for n in split_aliases(loser.primary_name) if n not in names]
        _fold(people, survivor, loser)
        logger.info(f"SocialMemory: {loser.primary_name} is {survivor.primary_name}, merged.")
    survivor = people.get(survivor.person_id) or survivor

    have = {n.lower() for n in survivor.display_names}
    for name in names:
        if name.lower() not in have and len(split_aliases(name)) == 1:
            people.add_alias(survivor.person_id, name)
            have.add(name.lower())
    return _tidy(people, survivor.person_id)


def _survivor_rank(card: PersonCard):
    """Who keeps the card: a real account over a name, a clean name over a
    composite one, then the card that knows the most, then the oldest."""
    return (is_placeholder(card), _is_composite(card.primary_name),
            -len(card.facts), card.created_at)


def _is_composite(name: str) -> bool:
    return len(split_aliases(name)) > 1


def _account_names(people, person_id: str) -> List[str]:
    return [r["display_name"] for r in people.db.query(
        "SELECT display_name FROM identities WHERE person_id = ? AND platform != 'named' "
        "AND display_name != '' ORDER BY last_seen DESC", (person_id,))]


def _tidy(people, person_id: str) -> Optional[PersonCard]:
    """A card whose name is really several names gets one, and keeps the rest.

    "mela (tommycommandos)" becomes "mela" with tommycommandos as an alias,
    unless one of its accounts really is called that on its platform, in
    which case it is a name and stays. Composite `named:` rows go: each name
    in them is an alias of its own now, and the composite would show up on
    the card as one more name.
    """
    card = people.get(person_id)
    if card is None:
        return None
    accounts = {n.lower() for n in _account_names(people, person_id)}
    composites = [card.primary_name] if (
        _is_composite(card.primary_name) and card.primary_name.lower() not in accounts) else []
    rows = people.db.query(
        "SELECT identity, display_name FROM identities WHERE person_id = ? AND platform = 'named'",
        (person_id,))
    stale = [r for r in rows if _is_composite(r["display_name"] or "")]
    if not composites and not stale:
        return card

    parts: List[str] = []
    for name in composites + [r["display_name"] for r in stale]:
        parts += [p for p in split_aliases(name) if p.lower() not in {x.lower() for x in parts}]
    if composites:
        # the name they actually wear somewhere wins, then the first one written
        first = next((p for p in parts if p.lower() in accounts), parts[0])
        people.rename(person_id, first)
    for r in stale:
        people.drop_identity(r["identity"])
    have = {n.lower() for n in (people.get(person_id) or card).display_names}
    for p in parts:
        if p.lower() not in have:
            people.add_alias(person_id, p)
            have.add(p.lower())
    return people.get(person_id)


def repair_alias_cards(roster, people) -> int:
    """Puts back together a person split across cards by a name with two names in it.

    "mela (tommycommandos)" next to "TommyCommandos" and "mela": the name
    said all along they were one person, the cards just never listened.
    Runs at boot with `repair_duplicate_cards`, idempotent. Returns how many
    cards were folded away.
    """
    before = people.count()
    for card in people.all():
        if people.get(card.person_id) is None:
            continue  # folded already, earlier in this pass
        accounts = {a.lower() for a in _account_names(people, card.person_id)}
        named = [r["display_name"] or "" for r in people.db.query(
            "SELECT display_name FROM identities WHERE person_id = ? AND platform = 'named'",
            (card.person_id,))]
        composite = [n for n in [card.primary_name] + named
                     if _is_composite(n) and n.lower() not in accounts]
        if not composite:
            continue
        parts: List[str] = []
        for n in composite:
            parts += [p for p in split_aliases(n) if p not in parts]
        unite(roster, people, card, parts)
    return before - people.count()
