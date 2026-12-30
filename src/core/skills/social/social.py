import asyncio
import time
from typing import Dict, List, Optional, Set, Tuple

from src.core.agent.tools import Tool
from src.core.memory.facts import Fact, meant
from src.core.memory.store import PersonCard, RosterEntry
from src.core.memory.words import fold, stem, telling
from src.core.mind.routing import STAGE, conversation_key
from src.core.perception.types import PerceptionKind
from src.core.persona import owner_identities, persona_of
from src.core.skills.base import Skill
from src.core.skills.social.people import (
    merge_cards,
    promote_entry,
    promotion_reason,
    resolve_or_create_card,
    should_promote,
    split_aliases,
    unite,
)
from src.core.social.matters import Matters, Refused, render
from src.core.social.rooms import (
    Room,
    alone_with,
    is_owner_here,
    is_private,
    owner_card,
    rooms_of,
)
from src.core.timeline import today_in_timezone
from src.utils.logger import get_logger
from src.utils.text_match import contains_any_word

logger = get_logger("bea.skills.social")

# never describe more than a handful of people at once
MAX_CARDS_INJECTED = 5

# people being talked about who are not in the room, and the shortest name that counts
MAX_MENTIONED = 3
MIN_NAME = 3

# names cost almost nothing each, but a busy twitch chat is a hundred of them
MAX_NAMES_INJECTED = 10


class SocialMemory(Skill):
    """Bea's memory of the people around her.

    Everyone gets a cheap tally; donors, regulars, real 1:1s and whoever she
    decides to remember earn a rich card. Cards for the current batch are
    injected, so she recognises people instead of looking them up.
    """

    name = "social"
    skill_name = "social_memory"

    def initialize(self) -> None:
        # one store: promoting someone is a single transaction
        memory = self.brain.memory
        self.roster = memory.roster
        self.people = memory.people
        self.matters = Matters(memory, self.config)
        # who is in front of her right now, for tools that act on the speaker
        self._last_speakers: List[Tuple[str, str]] = []

    # --- per-batch hook: tally + promote + inject --------------------------

    def context_for(self, batch) -> Optional[str]:
        if not self.active:
            return None

        session_id = getattr(getattr(self.context, "history_manager", None), "session_id", None)
        present_cards: Dict[str, PersonCard] = {}
        # everyone in the room, card or no card: a person she has not met yet
        # used to be invisible in her context, which is how a regular gets made
        present_names: Dict[str, str] = {}

        owners = set(owner_identities(self.config))
        owner_here = is_owner_here(self.config, batch)

        for p in batch:
            author = getattr(p, "author", None)
            if not author or author.is_owner:
                continue
            present_names.setdefault(author.identity, author.display_name)

            if p.meta.get("tallied"):
                # a high-volume surface counts every message itself, including the
                # ones that never reach here: counting again would double them
                card = self.people.get_by_identity(author.identity)
                if card:
                    present_cards[card.person_id] = card
                continue

            is_1on1 = p.kind == PerceptionKind.VOICE or bool(p.meta.get("is_dm"))
            donation = float(author.extra.get("amount", 0) or 0)

            entry = self.roster.record(
                identity=author.identity,
                display_name=author.display_name,
                platform=author.platform,
                session_id=session_id,
                is_1on1=is_1on1,
                donation=donation,
            )
            self._maybe_promote(entry)

            card = self.people.get_by_identity(author.identity)
            if card:
                present_cards[card.person_id] = card

        # somebody she is about to write to first is as present as somebody who wrote
        thought_of = {str(p.meta["with_person"]) for p in batch if p.meta.get("with_person")}
        for person_id in thought_of:
            card = self.people.get(person_id)
            if card:
                present_cards[person_id] = card

        self._last_speakers = list(present_names.items())

        # what is being said, which decides what about them comes to mind
        about = " ".join(p.content for p in batch if p.is_memorable)
        rag = self.brain.memory.rag
        qvec = rag.embed_query(about) if rag is not None and telling(about) else None

        blocks = []
        if owner_here:
            card = self._owner_card()
            if card:
                present_cards = {card.person_id: card, **present_cards}
            blocks.append(self._owner_note(owners, card))

        if present_cards:
            # cap how many people we describe at once so the prompt stays lean
            cards = list(present_cards.values())[:MAX_CARDS_INJECTED]
            alone = alone_with(batch, self.config, self.brain.memory)
            blocks.append("[WHO YOU'RE TALKING TO]\n" + "\n".join(
                c.render(alone=c.person_id == alone, facts=self._facts_now(c, about, qvec))
                for c in cards))
            still = render([m for m in self.brain.memory.matters.open()
                            if m.person_id in present_cards
                            and (not m.private or m.person_id == alone)],
                           time.time(), manners=not thought_of)
            if still:
                blocks.append(still)

        named = self._mentioned(about, set(present_cards))
        if named:
            blocks.append("[WHO THEY ARE TALKING ABOUT]\n" + "\n".join(
                c.render(facts=self._facts_now(c, about, qvec)) for c in named))

        known = {i for c in present_cards.values() for i in c.identities}
        strangers = [name for identity, name in present_names.items() if identity not in known]
        if strangers:
            shown = strangers[:MAX_NAMES_INJECTED]
            line = ", ".join(shown)
            if len(strangers) > len(shown):
                line += f" and {len(strangers) - len(shown)} more"
            blocks.append(
                f"[WHO'S HERE]\n{line} — you don't have a card on any of them yet."
            )

        return "\n\n".join(blocks) or None

    def _facts_now(self, card: PersonCard, about: str, qvec) -> List[Fact]:
        return self.brain.memory.facts.for_card(card.person_id, about, qvec)

    def _mentioned(self, about: str, here: Set[str]) -> List[PersonCard]:
        """The people she knows who are being talked about and are not here."""
        if not about.strip():
            return []
        herself = persona_of(self.config).name
        found: Dict[str, None] = {}
        for person_id, name in self.people.names():
            if (person_id not in here and person_id not in found and len(name) >= MIN_NAME
                    and not contains_any_word(name, [herself]) and contains_any_word(about, [name])):
                found[person_id] = None
        cards = (self.people.get(i) for i in list(found)[:MAX_MENTIONED])
        return [c for c in cards if c is not None]

    def _owner_card(self) -> Optional[PersonCard]:
        """What she knows about the person who runs her, whichever door they used."""
        card = owner_card(self.config, self.brain.memory)
        name = persona_of(self.config).owner
        return card or (self.people.find_by_name(name) if name else None)

    def _owner_note(self, owners, card: Optional[PersonCard]) -> str:
        name = persona_of(self.config).owner or (card.primary_name if card else "")
        doors = ["the dashboard", *(i.split(":")[0] for i in sorted(owners))]
        who = f"{name} is" if name else "The one on the dashboard is"
        note = f"[YOUR OWNER]\n{who} the person who runs you"
        if len(doors) > 1:
            note += (f", and the same person on {', '.join(doors[:-1])} and {doors[-1]}. "
                     "Answer once, where they wrote")
        return note + "."

    def _maybe_promote(self, entry: RosterEntry) -> Optional[PersonCard]:
        if not should_promote(entry):
            return None
        reason = promotion_reason(entry)
        today = today_in_timezone(str(getattr(self.config, "timezone", "") or ""))
        return promote_entry(self.roster, self.people, entry, reason=reason,
                             seed_facts=[f"first noticed {today} ({reason})"])

    # --- tools --------------------------------------------------------------

    def tools(self) -> List[Tool]:
        if not self.active:
            return []
        return [
            Tool(
                "remember_person",
                "Decide to remember someone you're talking to (because they stood out, "
                "you like them, or they annoy you). Give their display name and what to "
                "remember about them. If they go by another name too (a nickname, "
                "their account somewhere else), put it in also_known_as: never inside "
                "name, and never only as a note.",
                {"type": "object", "properties": {
                    "name": {"type": "string", "description": "one name, the one they use here"},
                    "note": {"type": "string", "description": "a fact worth keeping"},
                    "attitude": {"type": "string", "description": "how you feel about them (optional)"},
                    "instead_of": {
                        "type": "string",
                        "description": "what you knew about them that is not true any more "
                                       "now that this is (optional). It is kept as the past.",
                    },
                    "also_known_as": {
                        "type": "string",
                        "description": "other names the same person goes by, comma "
                                       "separated (optional). Only when you know it, "
                                       "never a guess: it merges what you know about them.",
                    },
                }, "required": ["name", "note"]},
                self._tool_remember_person,
            ),
            Tool(
                "recall_person",
                "Everything you know about a specific person, by their display name: more than "
                "what is in front of you, and what used to be true of them too.",
                {"type": "object", "properties": {"name": {"type": "string"}},
                 "required": ["name"]},
                self._tool_recall_person,
            ),
            Tool(
                "find_people",
                "Who, among the people you know, has something to do with this: who plays "
                "a game, who has a cat, who lives somewhere, who you can't stand.",
                {"type": "object", "properties": {
                    "about": {"type": "string",
                              "description": "the words that would be on their card"}},
                 "required": ["about"]},
                self._tool_find_people,
            ),
            Tool(
                "link_person",
                "Declare that someone talking to you right now is a person you "
                "already know under another name (a minecraft player telling "
                "you who they are, a new account of a regular). Only when they "
                "told you so themselves — never a guess.",
                {"type": "object", "properties": {
                    "name": {"type": "string"},
                    "speaking_as": {
                        "type": "string",
                        "description": "the name they appear with right now, "
                                       "to pick among several speakers (optional)",
                    },
                }, "required": ["name"]},
                self._tool_link_person,
            ),
            Tool(
                "open_matter",
                "Keep in mind something left unsettled between you and one person who is "
                "here: a promise, a debt, a bet, a question they never answered, an offence "
                "not made up for. Not for game chores or small talk. One per person: if "
                "there is one already, this brings it up to date.",
                {"type": "object", "properties": {
                    "who": {"type": "string", "description": "the name they use here"},
                    "what": {"type": "string", "description": "who owes what to whom, plainly"},
                    "why": {"type": "string", "description": "why it matters to you (optional)"},
                    "settles": {"type": "string",
                                "description": "the one line or gesture that would settle it"},
                    "quote": {"type": "string",
                              "description": "the exact line, theirs or yours, that proves it, "
                                             "copied from this conversation"},
                }, "required": ["who", "what", "settles", "quote"]},
                self._tool_open_matter,
            ),
            *([Tool(
                "close_matter",
                "Something listed as still open between you and them is settled: the answer "
                "came, the favour was returned, you made up, you let it go. Never because "
                "somebody went quiet.",
                {"type": "object", "properties": {
                    "matter": {"type": "integer", "description": "its number"},
                    "how": {"type": "string", "description": "how it ended, in one line"},
                    "quote": {"type": "string",
                              "description": "the exact line, theirs or yours, that settled it, "
                                             "copied from this conversation"},
                }, "required": ["matter", "how", "quote"]},
                self._tool_close_matter,
            )] if self.brain.memory.matters.open() else []),
        ]

    def _tool_remember_person(self, name: str, note: str, attitude: str = "",
                              also_known_as: str = "", instead_of: str = "") -> str:
        # Bea decided to remember them, so this always persists (creates the card
        # by name if the platform never gave us a stable identity)
        card = resolve_or_create_card(self.roster, self.people, name)
        if not card:
            return f"Couldn't pin down '{name}'."
        others = _names_in(also_known_as)
        if others:
            card = unite(self.roster, self.people, card,
                         split_aliases(name) + others) or card
        facts = [f for f in self.brain.memory.facts.of(card.person_id) if f.current]
        old = meant(instead_of, facts)
        self.people.add_fact(card.person_id, note, source="bea", replaces=[old.id] if old else [])
        if attitude:
            self.people.set_attitude(card.person_id, attitude)
        return (f"Noted about {card.primary_name}: {note}"
                + (f" (it used to be: {old.text})" if old else ""))

    def _tool_recall_person(self, name: str) -> str:
        card = self.people.find_by_name(name)
        if card:
            return card.render_whole(self.brain.memory.facts.of(card.person_id),
                                     str(getattr(self.config, "timezone", "") or ""))
        entry = self.roster.find_by_name(name)
        if entry:
            return (f"{entry.display_name}: seen {entry.message_count} times across "
                    f"{entry.session_count} session(s). Nothing memorable noted yet.")
        return f"You don't know anyone called '{name}'."

    def _tool_find_people(self, about: str) -> str:
        words = [stem(w) for w in telling(about)]
        if not words:
            return "FAILED: give a word or two that would be on their card."
        rag = self.brain.memory.rag
        qvec = rag.embed_query(about) if rag is not None else None
        found = []
        for card in self.people.all():
            known = fold(" ".join([card.bea_attitude, *card.facts, *card.past]))
            hits = sum(w in known for w in words)
            if hits:
                found.append((hits, card))
        if not found:
            return "Nobody you know, as far as you wrote down."
        # the sort is stable, so equals stay in the order the store gave them
        found.sort(key=lambda pair: -pair[0])
        return "\n".join(card.render(facts=self._facts_now(card, about, qvec))
                         for _, card in found[:MAX_CARDS_INJECTED])

    async def _tool_open_matter(self, who: str, what: str, settles: str, quote: str,
                                why: str = "") -> str:
        rooms, batch = self._sitting(), self._batch
        trouble = "nobody has said anything here yet"
        # the live room is more than one, and only one of them holds the line
        for room in self._rooms_here(rooms, batch):
            try:
                matter, new = await asyncio.to_thread(
                    self.matters.open, rooms, who=who, what=what, why=why, settles=settles,
                    quote=quote, where=room.label, private=self._overheard(rooms, batch, who))
            except Refused as e:
                trouble = str(e)
                continue
            return f"Kept in mind as #{matter.id}." if new else f"#{matter.id} is up to date."
        return f"FAILED: {trouble}. Nothing was kept."

    async def _tool_close_matter(self, matter: int, how: str, quote: str) -> str:
        rooms, batch = self._sitting(), self._batch
        here = {room.label: room for room in self._rooms_here(rooms, batch)}
        try:
            known = self.matters.one(matter)
            if known.private and known.person_id != alone_with(
                    batch, self.config, self.brain.memory):
                # the same words as for a number that does not exist
                raise Refused(f"nothing open with number {matter}")
            await asyncio.to_thread(
                self.matters.close, here, known.id, how=how, quote=quote,
                private=self._overheard(rooms, batch, known.name))
        except Refused as e:
            return f"FAILED: {e}. It stays as it was."
        return f"#{known.id} is settled."

    @property
    def _batch(self) -> list:
        return getattr(getattr(self.context, "consciousness", None), "turn_batch", None) or []

    def _sitting(self) -> Dict[str, Room]:
        """What has been said since she woke up, by the room it was said in."""
        memory = self.brain.memory
        session = getattr(getattr(self.context, "history_manager", None), "session_id", None)
        return rooms_of(memory.conversations.stream(str(session or "")), memory)

    @staticmethod
    def _rooms_here(rooms: Dict[str, Room], batch) -> List[Room]:
        """The rooms this turn is in: a tool cannot reach for a line from another one."""
        keys = {conversation_key(p) for p in batch if not p.is_noise} or {STAGE}
        return [room for room in rooms.values() if room.key in keys]

    def _overheard(self, rooms: Dict[str, Room], batch, who: str) -> bool:
        """Whether what she writes about them now may hold something they told her alone.

        Her window is one, so a thing said in private this same day is in front
        of her while she sums up what was said in public.
        """
        return any(is_private(p) for p in batch) or any(
            room.private and self.matters.called(room, who) for room in rooms.values())

    def _tool_link_person(self, name: str, speaking_as: str = "") -> str:
        """Links whoever is in front of her to an existing card.

        Links only, never creates: remembering someone new is remember_person's
        job, and someone she never heard of is a no-op rather than a card.
        """
        name = (name or "").strip()
        card = self.people.find_by_name(name)
        if not card and len(split_aliases(name)) > 1:
            card = unite(self.roster, self.people, None, split_aliases(name))
        if not card:
            return f"You don't know anyone called '{name}'."
        found = self._speaker_identity((speaking_as or "").strip())
        if found is None:
            return "I can't tell who is speaking right now — say who you mean."
        identity, display = found
        previous = self.people.get_by_identity(identity)
        self.roster.link(identity=identity, display_name=display,
                         platform=identity.split(":")[0] if ":" in identity else "",
                         person_id=card.person_id)
        self._fold_if_orphaned(previous, card)
        return f"Noted: {display} is {card.primary_name}."

    def _fold_if_orphaned(self, previous: Optional[PersonCard], card: PersonCard) -> None:
        """The card the speaker was on, folded in once nothing points at it.

        Left behind it keeps its facts and no identity: nothing reads it
        again, the dashboard shows it forever, and the boot repair cannot
        tell which name it belonged with.
        """
        if previous is None or previous.person_id == card.person_id:
            return
        left = self.people.get(previous.person_id)
        if left is not None and not left.identities:
            merge_cards(self.people, card, left)
            logger.info(f"SocialMemory: folded {left.primary_name} into {card.primary_name}.")

    def _speaker_identity(self, speaking_as: str) -> Optional[Tuple[str, str]]:
        """The (identity, display name) talking right now, or None.

        One speaker in front of her needs no disambiguation; several do, by
        the name they appear with.
        """
        speakers = list(getattr(self, "_last_speakers", []) or [])
        if speaking_as:
            low = speaking_as.lower()
            for identity, display in speakers:
                if low in (display or "").lower() or low in identity.lower():
                    return identity, display
            return None
        if len(speakers) == 1:
            return speakers[0]
        return None


def _names_in(text: str) -> List[str]:
    """The names in a free-form "also known as": commas and the usual separators."""
    out: List[str] = []
    for chunk in (text or "").replace(";", ",").split(","):
        out += [n for n in split_aliases(chunk) if n.lower() not in {o.lower() for o in out}]
    return out
