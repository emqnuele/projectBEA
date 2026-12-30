import time
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeGuard

from src.core.language import write_in
from src.core.memory.events import CALLED_OFF, DONE, keep_event, line
from src.core.memory.known import about_people, ahead, cards_in, planned
from src.core.memory.profiler import as_fact
from src.core.memory.rag import SOURCE_PERSON
from src.core.memory.store import PersonCard
from src.core.memory.transcript import (
    MIN_SPOKEN_LINES,
    day_of,
    first_at,
    group_by_conversation,
    last_at,
    render_stream,
    spoken_count,
)
from src.core.memory.weight import HOW_MUCH, weighed
from src.core.persona import Persona
from src.core.skills.dream.journal import silent
from src.core.skills.social.people import (
    card_for_identity,
    record_person,
    split_aliases,
    unite,
)
from src.core.usage import spending_on
from src.utils.logger import get_logger
from src.utils.prompts import load_text

logger = get_logger("bea.skills.dream.dreamer")

DAY_SECONDS = 86400

DEFAULT_PROMPT_PATH = "data/prompts/dreamer.md"

FALLBACK = "Summarize the conversation as JSON with title, self_facts, people, hot_facts."

# names the LLM tends to invent when nobody real is in the chat
_GENERIC_NAMES = {"user", "chat", "chatter", "someone", "audience", "viewer", "fan", "anon"}

# a reply carrying none of these is not a consolidation, whatever parsed out of it
_SCHEMA_KEYS = {"title", "carry_over", "self_facts", "people", "conversations",
                "hot_facts", "profile"}

# unusable replies a sitting may cost before it is given up on: a provider
# hiccup deserves another night, a sitting that always fails does not deserve
# a model call every night forever
MAX_DREAM_ATTEMPTS = 3

# the newest self-facts shown to the pass as already known: a bound on the
# prompt, which would otherwise grow with every night she has ever had
MAX_KNOWN_SELF_FACTS = 100


# said here and not only in the prompt, which an owner may have rewritten
ALREADY_KNOWN = ('ALREADY KNOWN ABOUT THEM (when one of these is not true any more, write what is '
                 'true now as {"fact": "...", "instead_of": [its number]}):')

EVENTS_KNOWN = ('EVENTS (what is going to happen and what has just been, by number. Write every '
                'thing with a day that this conversation is about in the "events" list of your '
                'answer, as {"event": the number if it is one of these, "what": "...", "day": '
                '"YYYY-MM-DD" or "YYYY-MM-DD HH:MM" or the words they used, "until": "", '
                '"who": [names], "where": "", "status": "planned", "done" or "called_off", '
                '"how_it_went": "", "every_year": false}, and not among the hot_facts):')


class Dreamer:
    """The consolidation pass: turns the stream into durable memory.

    For each un-dreamed session it reads everything that happened in it — every
    surface, every person, the game and her own answers alike — hands it to the
    LLM (Bea's subconscious) segmented by conversation, and writes back a title,
    self-facts, per-person facts and hot facts. Idempotent: processed sessions
    are tracked so re-dreaming is a no-op.

    The session she is standing in is consolidated like any other, and last:
    the evening she just had is the one she will be asked about tomorrow.
    """

    def __init__(self, *, llm, history_manager, roster, people, selflore, recent,
                 sessions, conversations, rag=None, persona=None, language: str = "",
                 timezone: str = "", events=None, card_of: Optional[Callable[[str], Optional[PersonCard]]] = None,
                 prompt_path: str = DEFAULT_PROMPT_PATH):
        self.llm = llm
        self.history = history_manager
        self.roster = roster
        self.people = people
        self.selflore = selflore
        self.recent = recent
        self.sessions = sessions
        self.conversations = conversations
        # optional: without an embedder there is no retrieval, and the cards
        # and self-lore the pass writes are worth having either way
        self.rag = rag
        self.events = events
        self.persona = persona or Persona()
        self.language = language
        self.timezone = timezone or ""
        self.prompt_path = prompt_path or DEFAULT_PROMPT_PATH
        # whose card an account is: the owner has doors only the config knows
        self.card_of = card_of or (lambda identity: self.people.get_by_identity(identity))
        # told of everything she does, as she does it
        self.note: Callable[..., None] = silent
        # the cards there were when this pass began: one not among them was
        # made by it. Compared by id, not by age: on a clock that ticks in
        # 15ms steps (windows) a card minted just before the pass carries the
        # very timestamp the pass began at
        self._cards_before: set = set()
        self._trouble = ""

    @property
    def _prompt(self) -> str:
        """Read per pass, not cached: it is an editable file like every other."""
        return self.persona.fill(load_text(self.prompt_path, fallback=FALLBACK))

    def _processed(self) -> set:
        return self.sessions.dreamed()

    def _mark_processed(self, session_id: str) -> None:
        self.sessions.mark_dreamed(session_id)

    def pending(self) -> List[str]:
        """Un-dreamed sessions with something in them, the active one last.

        Ordered by when they started, which puts the one she is in at the end:
        whatever she carries into tomorrow should come from tonight, not from
        a session three days old that happens to sort after it.
        """
        done = self._processed()
        return [sid for sid in self.conversations.sessions_with_content()
                if sid not in done]

    async def run(self) -> Dict[str, Any]:
        """Consolidate every un-dreamed session, the one she is in included.

        `sittings` lists every session with something said in it that this
        pass read, consolidated or not: they are the pages the diary owes.
        """
        if not self.llm:
            return {"ok": False, "error": "no llm"}

        summary: Dict[str, Any] = {"sessions": 0, "people": 0, "self_facts": 0,
                                   "hot_facts": 0, "events": 0, "failed": 0, "carry_over": "",
                                   "sittings": []}

        self._cards_before = self._card_ids()
        for sid in self.pending():
            rows = self.conversations.stream(sid)
            if spoken_count(rows) < MIN_SPOKEN_LINES:
                self._mark_processed(sid)
                continue
            summary["sittings"].append(sid)
            self._note_reading(sid, rows)

            result = await self._dream_session(rows)
            if not _usable(result):
                given_up = self._give_up(sid)
                if given_up:
                    self._mark_processed(sid)
                summary["failed"] += 1
                self.note("unusable", "Could not make sense of it, and will not try again."
                          if given_up else "Could not make sense of it. The next dream tries again.",
                          session=sid, given_up=given_up, why=self._trouble)
                continue

            self._apply(sid, result, summary, rows)
            self._mark_processed(sid)
            summary["sessions"] += 1

        return {"ok": True, **summary}

    def _note_reading(self, sid: str, rows: List[Dict]) -> None:
        rooms = [{"key": key, "with": _names(group), "lines": spoken_count(group)}
                 for key, group in group_by_conversation(rows).items() if spoken_count(group)]
        people = list(dict.fromkeys(name for room in rooms for name in room["with"]))
        lines = spoken_count(rows)
        self.note("reading", f"Going back over {_count(lines, 'line')}"
                  + (f" with {_listed(people)}." if people else "."),
                  session=sid, lines=lines, rooms=rooms,
                  from_ts=rows[0].get("ts"), to_ts=rows[-1].get("ts"),
                  left_out=self.conversations.stream_overflow(sid))

    def _give_up(self, sid: str) -> bool:
        """Whether a sitting that came back unusable is left for good.

        Marked done on the first failure, a provider that had a bad minute
        cost that evening its cards, its recap and its facts for ever.
        """
        attempts = self.sessions.dream_failed(sid)
        if attempts >= MAX_DREAM_ATTEMPTS:
            logger.error(f"Dreamer: {sid} came back unusable {attempts} times; "
                         f"leaving it unconsolidated.")
            return True
        logger.warning(f"Dreamer: {sid} came back unusable ({attempts}/"
                       f"{MAX_DREAM_ATTEMPTS}); the next dream tries it again.")
        return False

    async def _dream_session(self, rows: List[Dict]) -> Optional[Dict]:
        convo = render_stream(rows, self.timezone)
        system = (self._prompt
                  .replace("{date}", day_of(rows, self.timezone))
                  .replace("{language}", write_in(self.language)))
        self._trouble = "the model's answer was not a usable one"
        try:
            with spending_on("dream"):
                res = await self.llm.complete_json(
                    f"{self._known_self()}{self._known_around(rows)}{HOW_MUCH} One for the whole "
                    f"sitting, and one in each conversation.\n\nCONVERSATION:\n{convo}", system)
            return res if isinstance(res, dict) else None
        except Exception as e:
            # a timeout's message is empty: the type is then all there is
            self._trouble = f"{type(e).__name__}: {e}"
            logger.error(f"Dreamer: generation failed: {e}")
            return None

    def _known_self(self) -> str:
        """What she already worked out about herself, so a night does not repeat it.

        Blind to it, the pass rediscovers the same thing about her every night
        in new words, and the exact-text dedup lets each wording in.
        """
        facts = self.selflore.facts()[-MAX_KNOWN_SELF_FACTS:] if self.selflore is not None else []
        if not facts:
            return ""
        return "ALREADY KNOWN ABOUT YOU:\n" + "\n".join(f"- {f}" for f in facts) + "\n\n"

    def _known_around(self, rows: List[Dict]) -> str:
        """What she knows of the people in it and what is planned.

        Blind to it, "see you sunday" became a new and vaguer fact next to the one
        that already said where they were going.
        """
        try:
            people = about_people(self.people.db, cards_in(rows, self.card_of), self.timezone,
                                  numbered=True)
            plans = ahead(self.recent, timezone=self.timezone)
        except Exception as e:
            logger.warning(f"Dreamer: reading the sitting without what she knew: {e}")
            return ""
        out = f"{ALREADY_KNOWN}\n{people}\n\n" if people else ""
        if self.events is not None:
            known = planned(self.events, self.timezone, first_at(rows))
            out += f"{EVENTS_KNOWN}\n{known or '(none yet)'}\n\n"
        return out + (f"ALREADY PLANNED:\n{plans}\n\n" if plans else "")

    def _apply(self, sid: str, result: Dict, summary: Dict,
               rows: Optional[List[Dict]] = None) -> None:
        # the last session consolidated is the freshest one: what it says to
        # carry is what opens the window she wakes up in
        carry = str(result.get("carry_over") or "").strip()
        if carry:
            summary["carry_over"] = carry
            self.note("carry_over", f"Keeping in mind: {carry}", session=sid, text=carry)

        title = (result.get("title") or "").strip()
        if title:
            self.history.set_session_title(sid, title)
            self.sessions.set_title(sid, title)
            self.note("title", f"Called it “{title}”.", session=sid, title=title)

        self.sessions.set_weight(sid, weighed(result.get("weight")))

        # structured profile bits (e.g. birthday) the morning pass needs
        profile = result.get("profile") or {}
        known = self.selflore.profile()
        self.selflore.update_profile(profile)
        for key, value in self.selflore.profile().items():
            if known.get(key) != value:
                self.note("profile", f"Her {key} is {value}.", session=sid, key=key, value=value)

        for fact in result.get("self_facts", []) or []:
            text = as_fact(fact)[0]
            new = self.selflore.append_fact(text)
            if new:
                summary["self_facts"] += 1
            if text:
                self.note("self_fact", f"About herself: {text}" if new
                          else f"Already knew about herself: {text}",
                          session=sid, text=text, new=new)

        speakers = _speakers(rows or [])
        # when it happened, not when it was dreamt: the two can be days apart
        when = last_at(rows or []) or None
        for person in result.get("people", []) or []:
            if self._apply_person(person, sid, speakers, when):
                summary["people"] += 1

        for conversation in result.get("conversations", []) or []:
            kept = self._remember_conversation(conversation, when)
            recap = str(conversation.get("recap", "")).strip()
            if recap:
                self.note("recap", f"How it was left: {recap}", session=sid,
                          key=str(conversation.get("key", "")).strip(), text=recap, kept=kept)

        for told in result.get("events") or []:
            if isinstance(told, dict) and self._keep_event(told, sid, when):
                summary["events"] += 1

        for hot in result.get("hot_facts", []) or []:
            text = str(hot.get("text", "")).strip()
            ttl_days = float(hot.get("ttl_days", 3) or 3)
            if text:
                self.recent.add(text, ttl_days * DAY_SECONDS, source="dreamer")
                summary["hot_facts"] += 1
                self.note("hot_fact", f"For the next few days: {text}", session=sid,
                          text=text, until=time.time() + ttl_days * DAY_SECONDS)

    def _keep_event(self, told: Dict, sid: str, at: Optional[float]) -> bool:
        """One thing with a day in it: written down, moved, or closed with how it went."""
        if self.events is None:
            return False
        try:
            kept = keep_event(self.events, self.rag, told, source="dreamer",
                              timezone=self.timezone, said_at=at, nobody=_GENERIC_NAMES)
        except Exception as e:
            logger.warning(f"Dreamer: could not keep an event: {e}")
            return False
        if kept is None:
            return False
        event, change = kept
        how = {"new": "Coming up", "changed": "Changed", DONE: "It happened",
               CALLED_OFF: "Called off"}[change]
        self.note("event", f"{how}: {line(event, self.timezone, at)}"
                  + (f". {event.outcome}" if event.outcome else ""), session=sid,
                  event=event.id, what=event.what, change=change, outcome=event.outcome,
                  starts_at=event.starts_at, all_day=event.all_day, who=list(event.people))
        return True

    def _remember_conversation(self, conversation: Dict,
                               when: Optional[float] = None) -> bool:
        """One recap per conversation, recallable on its own. Whether it was kept.

        Scoped by conversation key rather than by session: "what did marco and
        I talk about" is a question about a thread, and a session is a sitting
        that may hold four of them.
        """
        if self.rag is None:
            return False
        key = str(conversation.get("key", "")).strip()
        recap = str(conversation.get("recap", "")).strip()
        if not key or not recap:
            return False
        try:
            self.rag.remember(scope="conversation", scope_key=key, text=recap,
                              source=SOURCE_PERSON, created_at=when,
                              importance=weighed(conversation.get("weight")))
        except Exception as e:
            logger.warning(f"Dreamer: could not keep the recap for {key}: {e}")
            return False
        return True

    def _remember_person(self, key: str, name: str, facts: List[str],
                         attitude: str, when: Optional[float] = None) -> None:
        """What she learned about someone, as something she can be reminded of.

        Written whether or not they earned a card, which is the whole point:
        a card is what goes in the prompt for the regulars, and this is for
        everyone else — the person she met once and meets again in six weeks,
        who would otherwise be a stranger both times.
        """
        if self.rag is None or not key:
            return
        text = "; ".join([f for f in facts if f] + ([attitude] if attitude else []))
        if not text:
            return
        try:
            self.rag.remember(scope="person", scope_key=key, text=f"{name}: {text}",
                              who=name, source=SOURCE_PERSON, created_at=when)
        except Exception as e:
            logger.warning(f"Dreamer: could not keep what it learned about them: {e}")

    def _apply_person(self, person: Dict, session_id: str,
                      speakers: Optional[Dict[str, set]] = None,
                      when: Optional[float] = None) -> bool:
        name = str(person.get("name", "")).strip()
        if not name or name.lower() in _GENERIC_NAMES:
            return False
        learned = [(t, over) for t, over in map(as_fact, person.get("facts") or []) if t]
        facts = [t for t, _ in learned]
        attitude = str(person.get("attitude", "")).strip()

        card, key = self._card_for(name, session_id, speakers or {})
        aka = _aka(person.get("aka"))
        if card is not None and aka:
            # the sitting said who else they are: one card, whatever it was before
            card = unite(self.roster, self.people, card, split_aliases(name) + aka) or card
        self._remember_person(card.person_id if card else key, name, facts, attitude,
                              when)
        if not card:
            if facts or attitude:
                self.note("person", f"{name} has not earned a card yet.", session=session_id,
                          name=name, card=None, learned=facts, attitude=attitude)
            return False

        for text, over in learned:
            # a number that is not on this card touches nothing: the store checks
            self.people.add_fact(card.person_id, text, replaces=over)
        if attitude:
            self.people.set_attitude(card.person_id, attitude)
        self._note_person(card, facts, attitude, session_id)
        return True

    def _card_ids(self) -> set:
        db = getattr(self.people, "db", None)
        if db is None:
            return set()
        return {r["person_id"] for r in db.query("SELECT person_id FROM people")}

    def _note_person(self, before: PersonCard, facts: List[str], attitude: str,
                     session_id: str) -> None:
        """What a card gained and lost, against how it was before the pass touched it."""
        after = self.people.get(before.person_id)
        if after is None:
            return
        new_card = before.person_id not in self._cards_before
        learned = [f for f in after.facts if f in facts and f not in before.facts]
        changed = bool(attitude) and attitude != before.bea_attitude
        over = [f for f in before.facts if f in after.past]
        if not (new_card or learned or changed or over):
            return
        line = f"{before.primary_name}: " + ("; ".join(learned) or attitude or "nothing new") + "."
        if over:
            line += f" Not true any more: {'; '.join(over)}."
        self.note("person", f"Wrote down someone new. {line}" if new_card else line,
                  session=session_id, name=before.primary_name, card=before.person_id,
                  new_card=new_card, learned=learned, forgot=over,
                  attitude=attitude if changed else "",
                  attitude_was=before.bea_attitude if changed else "")

    def _card_for(self, name: str, session_id: str,
                  speakers: Dict[str, set]) -> Tuple[Optional[PersonCard], str]:
        """The card a name from the pass belongs on, and the key to recall it by.

        The sitting knows exactly which account said what, so a name that one
        account spoke under resolves to that account's card: by name alone the
        pass wrote to whichever card came back first for it, while the live
        prompt read the account's own, and one person became two half-cards.
        A name nobody in the stream spoke under (someone talked about, or a
        speaker she never tallied) keeps the name path, which only earns a
        card at the real thresholds.
        """
        identities = speakers.get(name.lower()) or set()
        if len(identities) == 1:
            entry = self.roster.get(next(iter(identities)))
            if entry is not None:
                return card_for_identity(self.roster, self.people, entry), entry.identity
        card = record_person(self.roster, self.people, name, session_id=session_id)
        entry = self.roster.find_by_name(name)
        return card, (entry.identity if entry else "")


def _aka(value: Any) -> List[str]:
    """The other names a person entry says they go by: a list, or one string."""
    items = value if isinstance(value, list) else [value] if value else []
    out: List[str] = []
    for item in items:
        for name in split_aliases(str(item or "")):
            if name.lower() not in {o.lower() for o in out}:
                out.append(name)
    return out


def _usable(result: Any) -> TypeGuard[Dict]:
    return isinstance(result, dict) and bool(_SCHEMA_KEYS & result.keys())


def _names(rows: List[Dict]) -> List[str]:
    """Who spoke in these rows, in the order they first did."""
    names = (str(r.get("display_name") or "").strip() for r in rows if r.get("role") == "user")
    return list(dict.fromkeys(n for n in names if n))


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _listed(names: List[str], most: int = 3) -> str:
    shown = names[:most]
    if len(names) > most:
        shown.append(f"{len(names) - most} more")
    return shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}"


def _speakers(rows: List[Dict]) -> Dict[str, set]:
    """Lowercased display name -> the accounts that spoke under it in this sitting."""
    found: Dict[str, set] = {}
    for row in rows:
        identity = str(row.get("author_identity") or "")
        name = str(row.get("display_name") or "").strip().lower()
        if row.get("role") == "user" and identity and name:
            found.setdefault(name, set()).add(identity)
    return found
