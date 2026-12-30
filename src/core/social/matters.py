"""What makes a matter one: who may open it, move it and close it, and on what proof.

The dream and her own tools both come through here. The model proposes and this
decides: a line has to exist, in that room, said by one of the two of them, and
after whatever was last said about it. Somebody keeping quiet settles nothing.
"""

import re
import time
import unicodedata
from typing import Callable, Collection, Dict, Iterable, List, Optional, Tuple

from src.core.memory.matters import OUTCOME_SCOPE, Matter, outcome_key
from src.core.memory.store import PersonCard
from src.core.memory.weight import KEPT
from src.core.social.rooms import BEA, Line, Room, is_owner_account, known_card
from src.core.timeline import relative
from src.utils.logger import get_logger
from src.utils.text_match import plain

logger = get_logger("bea.social.matters")

# a shorter piece of a line could be anybody's; a whole line may be as short as it likes
MIN_PIECE_CHARS = 8

HEADER = "[STILL OPEN BETWEEN YOU]"
MANNERS = ("It is background: most of the time you do not mention it. It comes out when they "
           "give you the opening, and then only once.")

# saying that nothing happened, in the languages she is run in the most
_NOTHING_HAPPENED = re.compile(
    r"\b(?:"
    r"no (?:news|updates?|changes?|progress|mentions?|repl(?:y|ies)|answers?|response)"
    r"|no ?(?:one|body) (?:\w+ )?(?:mentioned|talked|spoke|brought|touched|answered|replied|said)"
    r"|nothing (?:new|changed|was said|happened|said)|unchanged"
    r"|(?:was|were|is|has|have|had)?(?: not|n t)(?: been)? "
    r"(?:mentioned|discussed|brought up|touched|addressed|talked|answered|replied|come up)"
    r"|(?:did|does)(?: not|n t) (?:mention|talk|answer|reply|respond|come up|say)"
    r"|never (?:mentioned|answered|replied|responded|came up|came back|talked|said)"
    r"|without (?:an? )?(?:answer|answering|reply|replying)"
    r"|(?:still|remains?) (?:open|pending|unanswered|unresolved|unsettled)"
    r"|(?:kept|stayed|been|went|was) (?:quiet|silent)|silence"
    r"|ness(?:un|una) (?:novita|aggiornament\w+|cambiament\w+|rispost\w+|menzion\w+|notizi\w+)"
    r"|(?:niente|nulla) (?:di nuovo|e cambiato)|invariat\w"
    r"|nessuno (?:\w+ )?(?:ha|hanno) (?:\w+ )?(?:parlat\w|menzionat\w|nominat\w|rispost\w|toccat\w)"
    r"|non (?:se )?(?:ne |lo |la |le |gli )?(?:e |ha |hanno |hai |abbiamo |si e )?(?:stat\w |piu |mai |ancora )*"
    r"(?:parlat\w|menzionat\w|nominat\w|rispost\w|toccat\w|affrontat\w|discuss\w|risponde)"
    r"|(?:ancora|resta|rimane|sempre) (?:apert\w|in sospeso|irrisolt\w|senza risposta)"
    r"|(?:rimast\w|stat\w|resta\w*) (?:\w+ )?zitt\w|(?:in )?silenzio"
    r")\b")
_FILLER = frozenset(
    "about again anything been from have here just more that their them there they this today "
    "tonight with your yours sitting session matter question between other either still while "
    "anche ancora cosa della delle dello durante nella nelle oggi questa questo questione "
    "sera sessione stasera sulla tema tutto argomento".split())


class Refused(ValueError):
    """A proposal that does not hold up. The message says why, in a few words."""


class Matters:
    """The rules over the list, for one store and one configuration."""

    def __init__(self, memory, config, clock: Optional[Callable[[], float]] = None):
        self.memory = memory
        self.config = config
        self._clock = clock or time.time

    @property
    def store(self):
        return self.memory.matters

    # --- proposals ----------------------------------------------------------

    def open(self, rooms: Dict[str, Room], *, who: str, what: str, settles: str, quote: str,
             why: str = "", where: str = "", private: bool = False,
             only: Optional[Collection[str]] = None) -> Tuple[Matter, bool]:
        """Opens one, or updates the one there is with them. The bool is True when it is new.

        `private` says that something private was in sight, whatever room the line
        is from. `only` are the accounts it may be about, when not everybody's.
        """
        if not plain(what):
            raise Refused("it does not say what is open")
        if not plain(settles):
            raise Refused("it does not say what would settle it")
        room = _room(rooms, where)
        name = " ".join(str(who or "").split()).lstrip("@")
        accounts = [a for a in self.called(room, name) if only is None or a in only]
        if not accounts:
            raise Refused(f"{name or 'nobody'} was not in {room.label}")
        line = self._proof([room], quote, accounts)
        card = self._card(accounts, mint=True, name=name)
        if card is None:
            raise Refused(f"there is no telling who {name} is")
        now = self._clock()
        known = self.store.of(card.person_id, now)
        if line.ts <= max(self.store.last_closed_at(card.person_id),
                          known.updated_at if known else 0.0):
            raise Refused("that line is already accounted for")
        if known and known.private and not (room.private or private):
            raise Refused("there is already one with them")
        kept = self.store.keep(
            card.person_id, what=what, why=why, settles=settles, quote=line.text,
            conversation_key=room.key, private=room.private or private, said_at=line.ts, now=now)
        if kept is None:
            # either the list is full, or the line is older than she holds on to things
            raise Refused("there is no room for another one")
        return kept, known is None

    def move(self, rooms: Dict[str, Room], matter_id, *, now_is: str, quote: str,
             settles: str = "", private: bool = False) -> Matter:
        matter = self.one(matter_id)
        if not plain(now_is):
            raise Refused("it does not say what is new")
        if says_nothing_new(now_is, matter.what):
            raise Refused("it only says nobody touched it")
        line, room = self._said_since(rooms, matter, quote)
        moved = self.store.move(
            matter.id, what=now_is, settles=settles, quote=line.text, conversation_key=room.key,
            private=room.private or private, said_at=line.ts, now=self._clock())
        if moved is None:
            raise Refused("it is not open any more")
        return moved

    def close(self, rooms: Dict[str, Room], matter_id, *, how: str, quote: str,
              private: bool = False) -> Matter:
        """It is over: how it ended becomes something she remembers."""
        matter = self.one(matter_id)
        if not plain(how):
            raise Refused("it does not say how it ended")
        if _NOTHING_HAPPENED.search(_folded(how)):
            raise Refused("silence settles nothing")
        line, room = self._said_since(rooms, matter, quote)
        private = matter.private or room.private or private
        self.store.settle(matter.id, how, private=private, said_at=line.ts)
        self._remember(matter, how, private)
        return matter

    # --- the checks ---------------------------------------------------------

    def one(self, matter_id) -> Matter:
        """The open one with this number, or a refusal."""
        try:
            matter = self.store.get(int(matter_id), self._clock())
        except (TypeError, ValueError):
            matter = None
        if matter is None:
            raise Refused(f"nothing open with number {matter_id}")
        return matter

    def called(self, room: Room, name: str) -> List[str]:
        """The accounts in this room that go by exactly this name."""
        low = name.lower()
        if not low:
            return []
        found = []
        for identity, worn in room.speakers.items():
            card = known_card(self.config, self.memory, identity)
            names = {worn.lower(), *(n.lower() for n in card.display_names)} if card else {
                worn.lower()}
            if low in names:
                found.append(identity)
        return found

    def _card(self, accounts: Iterable[str], *, mint: bool = False,
              name: str = "") -> Optional[PersonCard]:
        """The one person behind these accounts. Two people with one name are nobody."""
        cards = {}
        for identity in accounts:
            card = known_card(self.config, self.memory, identity, mint=mint, name=name)
            if card is None:
                return None
            cards[card.person_id] = card
        return next(iter(cards.values())) if len(cards) == 1 else None

    def _said_since(self, rooms: Dict[str, Room], matter: Matter,
                    quote: str) -> Tuple[Line, Room]:
        """The quoted line, said by one of the two after the last thing that counted."""
        theirs = {label: accounts for label, room in rooms.items()
                  if (accounts := self._accounts_of(room, matter.person_id))}
        if not theirs:
            raise Refused(f"{matter.name} was not there")
        for label, accounts in theirs.items():
            try:
                line = self._proof([rooms[label]], quote, accounts, after=matter.updated_at)
            except Refused:
                continue
            return line, rooms[label]
        raise Refused(f"no such line, new, by {matter.name} or by her")

    def _accounts_of(self, room: Room, person_id: str) -> List[str]:
        return [identity for identity in room.speakers
                if (card := known_card(self.config, self.memory, identity))
                and card.person_id == person_id]

    def _proof(self, rooms: List[Room], quote: str, accounts: Iterable[str],
               after: float = 0.0) -> Line:
        theirs = set(accounts)
        # the dashboard has one account on record and answers to another
        owner = any(is_owner_account(self.config, i) for i in theirs)
        for room in rooms:
            for line in reversed(room.lines):
                if line.ts <= after or not _is_quote(quote, line.text):
                    continue
                if line.by in theirs:
                    return line
                if line.by == BEA and (
                        not line.to or line.to in theirs
                        or (owner and is_owner_account(self.config, line.to))):
                    return line
        raise Refused("no such line by either of them there")

    # --- the end ------------------------------------------------------------

    def _remember(self, matter: Matter, how: str, private: bool) -> None:
        rag = self.memory.rag
        if rag is None:
            return
        try:
            rag.remember(scope=OUTCOME_SCOPE, scope_key=outcome_key(matter.person_id, private),
                         text=f"{matter.what}: {' '.join(how.split())}", who=matter.name,
                         importance=KEPT)
        except Exception as e:
            logger.warning(f"Could not remember how #{matter.id} ended: {e}")


def _room(rooms: Dict[str, Room], where: str) -> Room:
    # the model sometimes copies the whole header instead of the key in it
    label = str(where or "").strip(" -").split(" | ")[0].split(" (")[0].strip().lower()
    for room in rooms.values():
        if room.label.lower() == label:
            return room
    if not label and len(rooms) == 1:
        return next(iter(rooms.values()))
    raise Refused(f"no conversation called '{where}'")


def _is_quote(quote: str, said: str) -> bool:
    said = plain(said)
    if not said:
        return False
    whole = str(quote or "").strip()
    for text in (whole, _unlabelled(whole)):
        text = plain(text)
        if text and (text == said or (len(text) >= MIN_PIECE_CHARS
                                      and f" {text} " in f" {said} ")):
            return True
    return False


def _unlabelled(quote: str) -> str:
    """The quote without the `you:` or the `[name]` it was copied with."""
    text = re.sub(r"^(?:you:|\[[^\]]*\])\s*", "", quote, flags=re.IGNORECASE)
    return re.sub(r"^\([^)]*\):?\s*", "", text)


def _folded(text: str) -> str:
    """`plain`, with the accents off: "novità" and "novita" are one word here."""
    bare = "".join(c for c in unicodedata.normalize("NFKD", text or "")
                   if not unicodedata.combining(c))
    return plain(bare)


def says_nothing_new(text: str, about: str = "") -> bool:
    """Whether all this says is that nobody touched it."""
    folded = _folded(text)
    rest, found = _NOTHING_HAPPENED.subn(" ", folded)
    if not found:
        return folded == _folded(about)
    known = set(_folded(about).split()) | _FILLER
    return len([w for w in rest.split() if len(w) > 3 and w not in known]) < 3


# --- in the prompt ----------------------------------------------------------


def render(matters: List[Matter], now: float, *, manners: bool = True) -> str:
    """The block next to the cards. Empty when nothing is open with whoever is here."""
    if not matters:
        return ""
    lines = [describe(m, now) for m in matters]
    return "\n".join([HEADER, *lines, *([MANNERS] if manners else [])])


def describe(matter: Matter, now: float) -> str:
    line = f"- #{matter.id} {matter.name} ({relative(now - matter.opened_at)}): {matter.what}"
    if matter.why:
        line += f" | why it matters to you: {matter.why}"
    if matter.settles:
        line += f" | it is over when: {matter.settles}"
    return line
