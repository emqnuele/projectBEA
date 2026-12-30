import asyncio
import datetime
import json
import time
from typing import List, Optional, Tuple

from src.core.agent.tools import Tool
from src.core.memory.dreams import DONE, FAILED, INTERRUPTED, WOKEN
from src.core.memory.words import telling
from src.core.mind.handoff import HANDOFF_HEADER
from src.core.mind.routing import DASHBOARD_PLATFORM, STAGE, platform_of
from src.core.persona import persona_of
from src.core.skills.base import Skill
from src.core.skills.dream.dreamer import DAY_SECONDS, Dreamer
from src.core.skills.dream.journal import Journal
from src.core.skills.dream.matters import MattersPass
from src.core.skills.dream.tidy import Tidier
from src.core.skills.memory.memory import MemorySkill
from src.core.social.rooms import card_of
from src.core.timeline import now_in_timezone
from src.utils.logger import get_logger

logger = get_logger("bea.skills.dream")

REGULAR_ABSENCE_DAYS = 10
FORGOTTEN_DAYS = 45
MISSING_SHOWN = 2

# the date of the last nightly pass, so a restart inside the dreaming hour
# neither skips a night nor doubles one
LAST_NIGHT_KEY = "dream.last_night"

# the date of the last pass of any kind, nap or night: what the dashboard shows.
# Kept apart from the nightly guard, which a nap at 00:30 must not satisfy
LAST_DREAM_KEY = "dream.last_dream"

# a night the computer was off for is made up once nobody has said or done a thing
# for this long
QUIET_SECONDS = 600

# sittings a dream cut short had consolidated and not yet written a page for
PAGES_OWED_KEY = "dream.pages_owed"

# a dream that stopped halfway, until another one gets to the end
CUT_SHORT_KEY = "dream.cut_short"

# which dreams end when somebody speaks to her
WOKEN_NEVER, WOKEN_BY_DAY, WOKEN_ALWAYS = "never", "daytime", "always"


class DreamSkill(Skill):
    """Sleep and dream: self-knowledge, hot facts, offline consolidation.

    While active her self-lore and a few "right now" facts are always in
    context. `go_to_sleep` runs the dreamer and wakes her up again; the UI can
    trigger the same pass.
    """

    name = "dream"
    skill_name = "dream"

    # the part of a dream that can be cut short, while one is going
    _work: Optional[asyncio.Task] = None
    _woken = False
    # the first person who speaks to her ends the dream she is in
    light = False
    _woken_at = 0.0

    def initialize(self) -> None:
        memory = self.brain.memory
        self.selflore = memory.selflore
        self.recent = memory.hot
        self.sessions = memory.sessions
        self.dreamer: Optional[Dreamer] = None
        self._dreaming = False
        self._night_task: Optional[asyncio.Task] = None
        # held, not fired and forgotten: the loop keeps only a weak reference,
        # so an unheld dream can be collected in the middle of consolidating
        self._dream_task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        await super().start()
        if not self.active:
            return
        self._build_dreamer()
        # a dream the last run died in the middle of
        if not self._dreaming:
            self.brain.memory.dreams.close_orphans()
        # morning pass: refresh derived 'right now' facts at wake-up
        try:
            self.morning_pass()
        except Exception as e:
            logger.error(f"DreamSkill: morning pass failed: {e}")
        self._night_task = asyncio.create_task(self._nightly())

    async def stop(self) -> None:
        if self._night_task:
            self._night_task.cancel()
            self._night_task = None
        # a consolidation in progress is writing memory and using the background
        # model pool: left running it would race the final save in `cli.shutdown`
        # and keep a model busy that same shutdown is about to close. Cancelled
        # and consumed here rather than left to the loop's own cancel.
        dream = self._dream_task
        if dream is not None and not dream.done():
            dream.cancel()
            try:
                await dream
            except (asyncio.CancelledError, Exception):
                pass
        self._dream_task = None
        # a dream the dashboard asked for is held by its request, not by this skill
        work = self._work
        if work is not None and not work.done():
            work.cancel()
            await asyncio.gather(work, return_exceptions=True)
        await super().stop()

    async def _nightly(self) -> None:
        """Dreams once a night, on its own.

        The hour is checked rather than a timer set, so a restart neither skips
        a night nor doubles one. A night she was switched off for is made up
        later: a home computer is off at four, and she would never dream at all.
        """
        settings = self.config.skills.get("dream", {})
        hour = int(settings.get("hour", 4))
        timezone = str(getattr(self.config, "timezone", "") or "")
        started = time.time()
        while self.active:
            await asyncio.sleep(300)
            if self._memory_moving:
                continue
            now = now_in_timezone(timezone)
            if now.hour != hour:
                if settings.get("catch_up", True):
                    await self._make_up(now, hour, started)
                continue
            if self._dreamed_tonight(now.date()):
                continue
            self._mark_dreamed_tonight(now.date())
            logger.info("DreamSkill: nightly consolidation starting.")
            try:
                await self.run_dream(trigger="night")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.error(f"DreamSkill: nightly dream failed: {e}")

    async def _make_up(self, now: datetime.datetime, hour: int, started: float) -> None:
        """The night she missed, if there is one and nobody is around to mind."""
        try:
            night = self._missed_night(now, hour)
            if night is None or not self._quiet_since(started):
                return
            logger.info("DreamSkill: making up for the night she missed.")
            result = await self.run_dream(trigger="late")
            # woken by somebody: the rest of it waits for the next quiet moment
            if not result.get("woken"):
                self._mark_dreamed_tonight(night)
        except Exception as e:
            logger.error(f"DreamSkill: could not make up for a missed night: {e}")

    def _missed_night(self, now: datetime.datetime, hour: int) -> Optional[datetime.date]:
        """The last night that went by without a dream, or with half of one."""
        last = now.replace(hour=hour, minute=0, second=0, microsecond=0)
        if last > now:
            last -= datetime.timedelta(days=1)
        cut_short = self._cut_short_before()
        if not cut_short and self._last_night() >= last.date().isoformat():
            return None
        # with no key yet a dream would only use up the attempts these sittings have
        mind = getattr(getattr(self.context, "consciousness", None), "llm", None)
        if self.dreamer is None or getattr(mind, "missing", False):
            return None
        # what it still owes may be pages alone, with every sitting already read
        if cut_short:
            return last.date()
        oldest = self.brain.memory.conversations.oldest_undreamt()
        return last.date() if oldest is not None and oldest < last.timestamp() else None

    def _quiet_since(self, started: float) -> bool:
        """Nobody has spoken, and she has done nothing, for a while."""
        last = self.brain.memory.conversations.last_at() or 0.0
        return time.time() - max(started, last, self._woken_at) >= QUIET_SECONDS

    def _is_light(self, trigger: str) -> bool:
        """Whether a word is enough to end a dream that began this way."""
        woken_by = self.config.skills.get("dream", {}).get("interrupt", WOKEN_BY_DAY)
        return woken_by == WOKEN_ALWAYS or (woken_by != WOKEN_NEVER and trigger == "late")

    def _cut_short_before(self) -> bool:
        return self.brain.memory.db.get_setting(CUT_SHORT_KEY) == "1"

    def _social(self):
        reg = getattr(self.context, "skill_registry", None)
        return reg.get("social") if reg else None

    def _build_dreamer(self) -> None:
        social = self._social()
        # the background pool: a dream pass is dozens of calls in a row and must
        # never take the mind's model (or its rate limit) hostage
        model_for = getattr(self.context, "model_for", None)
        llm = model_for("background") if model_for else None
        hm = getattr(self.context, "history_manager", None)
        if not (social and llm and hm):
            logger.warning("DreamSkill: dreamer not fully wired (need social + llm + history).")
            return
        self.dreamer = Dreamer(
            llm=llm, history_manager=hm,
            roster=social.roster, people=social.people,
            selflore=self.selflore, recent=self.recent, sessions=self.sessions,
            conversations=self.brain.memory.conversations,
            events=self.brain.memory.events,
            rag=getattr(self.brain.memory, "rag", None),
            persona=persona_of(self.config), language=self.config.language,
            timezone=str(getattr(self.config, "timezone", "") or ""),
            card_of=lambda identity: card_of(self.config, self.brain.memory, identity),
        )

    # --- always-in-context --------------------------------------------------

    @property
    def context_section(self) -> Optional[str]:
        if not self.active:
            return None
        lore = self.selflore.render_for_prompt(max_facts=15)
        return f"## ABOUT YOU (your own evolving memory)\n{lore}" if lore else None

    def context_for(self, batch) -> Optional[str]:
        """What she knows about herself that is not always there and belongs here."""
        if not self.active:
            return None
        about = " ".join(p.content for p in batch if p.is_memorable)
        if not telling(about):
            return None
        memory = self.brain.memory
        qvec = memory.rag.embed_query(about) if memory.rag is not None else None
        found = memory.facts.about_her(about, qvec, but=self.selflore.shown())
        if not found:
            return None
        return "[MORE ABOUT YOU, THAT THIS REMINDS YOU OF]\n" + "\n".join(f"- {f.text}" for f in found)

    def live_state(self) -> Optional[str]:
        if not self.active:
            return None
        return self.recent.render() or None

    # --- morning pass: derive volatile 'now' facts --------------------------

    def morning_pass(self) -> None:
        self.recent.clear_source("morning_pass")
        ttl = 1.2 * DAY_SECONDS  # refreshed every wake-up

        # 1. birthday countdown (from the structured profile)
        bday = self.selflore.profile().get("birthday")  # "MM-DD"
        timezone = str(getattr(self.config, "timezone", "") or "")
        days = _days_until(bday, timezone) if bday else None
        if days is not None:
            if days == 0:
                self.recent.add("today is your birthday!", ttl, "morning_pass")
            elif days <= 14:
                self.recent.add(f"your birthday is in {days} days", ttl, "morning_pass")

        # 2. how long since anybody was around
        gap = self._days_since_last_session()
        if gap is not None and gap >= 1:
            self.recent.add(f"nobody has been around for {gap} day{'s' if gap > 1 else ''}", ttl, "morning_pass")

        # 3. what happened the last time round, from the dream's conversation
        # recaps: she should be able to pick a conversation up, not restart it
        # every day
        for line in self._yesterday():
            self.recent.add(line, ttl, "morning_pass")

        # 4. regulars who've gone missing
        social = self._social()
        if social:
            now = time.time()
            missing = []
            for entry in social.roster.all():
                if not entry.promoted:
                    continue
                away = (now - entry.last_seen) / DAY_SECONDS
                if REGULAR_ABSENCE_DAYS <= away < FORGOTTEN_DAYS:
                    missing.append((away, entry.display_name))
            # the ones who only just stopped coming: after that it is not news
            for away, name in sorted(missing)[:MISSING_SHOWN]:
                self.recent.add(f"{name} hasn't shown up in {int(away)} days",
                                ttl, "morning_pass")

    def _yesterday(self, limit: int = 2) -> List[str]:
        """One line per conversation that was going somewhere recently.

        Reads the recaps the dreamer keeps per conversation key, newest first:
        the same thread the consolidation wrote last night is what the morning
        picks back up.
        """
        memory = getattr(self.context, "memory", None)
        if memory is None:
            return []
        try:
            rows = memory.db.query(
                "SELECT scope_key, text FROM memories "
                "WHERE scope = 'conversation' AND text != '' "
                "ORDER BY created_at DESC LIMIT ?", (limit,),
            )
        except Exception as e:
            logger.warning(f"DreamSkill: could not read the recaps: {e}")
            return []
        return [f"last time {_place(r['scope_key'])}: {_first_line(r['text'])}"
                for r in rows]

    def _days_since_last_session(self) -> Optional[int]:
        active = getattr(getattr(self.context, "history_manager", None), "session_id", None)
        last = self.sessions.last_ended_at(exclude=active)
        if last is None:
            return None
        return int((time.time() - last) / DAY_SECONDS)

    # --- sleep & dream ------------------------------------------------------

    def tools(self) -> List[Tool]:
        if not self.active:
            return []
        return [Tool(
            "go_to_sleep",
            "Go to sleep. You stop reacting, your avatar shows you sleeping, and while "
            "you dream you tidy up your memories. Use it when you're tired, bored, or the "
            "stream is winding down.",
            {"type": "object", "properties": {
                "reason": {"type": "string", "description": "why you're going to sleep"}},
             "required": []},
            self._tool_go_to_sleep,
        )]

    async def _tool_go_to_sleep(self, reason: str = "") -> str:
        # falling asleep belongs to `run_dream` alone. Sleeping here and
        # queueing the dream separately meant a request that arrived mid-dream
        # bailed at the guard and then ran a second consolidation the moment
        # the first one released it
        if self._dreaming:
            return "Already asleep, dreaming."
        self._dream_task = asyncio.create_task(self.run_dream(reason or "tired", "herself"))
        self._dream_task.add_done_callback(self._dream_finished)
        return "Zzz... going to sleep."

    def _dream_finished(self, task: asyncio.Task) -> None:
        self._dream_task = None
        if not task.cancelled() and task.exception() is not None:
            logger.error(f"DreamSkill: the dream task died: {task.exception()}")

    async def run_dream(self, reason: str = "dreaming", trigger: str = "asked") -> dict:
        """Sleep -> consolidate -> refresh hot facts -> wake. Safe to call from UI."""
        if self._dreaming:
            return {"ok": False, "error": "already dreaming"}
        if self._memory_moving:
            return {"ok": False, "error": "her memory is being moved to another model"}
        before = self.sessions.dreamed()
        self._dreaming, self._woken, self.light = True, False, self._is_light(trigger)
        consc = getattr(self.context, "consciousness", None)
        if consc:
            consc.sleep(reason)
        journal = Journal(self.brain.memory.dreams, getattr(self.context, "event_manager", None))
        journal.open(trigger, "" if reason == "dreaming" else reason)
        status, trouble = INTERRUPTED, ""
        self._work = asyncio.create_task(self._consolidate(journal))
        try:
            summary, trouble = await self._work
            status = FAILED if trouble else DONE
        except asyncio.CancelledError:
            self._cut_short(self.sessions.dreamed() - before, journal)
            task = asyncio.current_task()
            # cancelled itself, rather than only the work it was waiting on
            if task is not None and task.cancelling():
                raise
            if self._woken:
                status, summary = WOKEN, {"ok": True, "woken": True}
            else:
                summary = {"ok": False, "error": "the dream was stopped"}
        except Exception as e:
            logger.error(f"DreamSkill: dream failed: {e}")
            summary = {"ok": False, "error": str(e)}
            status, trouble = FAILED, f"{type(e).__name__}: {e}"
        finally:
            journal.close(status, trouble)
            self._dreaming, self._work, self.light = False, None, False
            if consc:
                consc.wake()
        return summary

    def wake_up(self) -> None:
        """Ends the dream she is in, without the new morning a finished one gives her."""
        # false once the work is over: that dream ended by itself
        if self._work is not None and self._work.cancel():
            self._woken = True
            self._woken_at = time.time()

    async def _consolidate(self, journal: Journal) -> Tuple[dict, str]:
        """The dream itself: what it came to, and what went wrong with it."""
        summary: dict = {"ok": True}
        trouble = ""
        if self.dreamer:
            self.dreamer.note = journal.note
            matters = self._matters_pass(journal)
            summary = await self.dreamer.run()
            summary["matters"] = await self._go_over(matters)
            summary["tidied"] = await self._tidy(journal)
            summary["pages"] = await self._write_pages(summary.get("sittings") or [], journal)
            await asyncio.to_thread(self.brain.memory.facts.fill)
            if summary.get("ok"):
                self._mark_dreamed()
            else:
                trouble = str(summary.get("error") or "")
        else:
            trouble = "the social skill and a background model are both needed to dream"
        # something below may have swallowed the cancel: she is awake all the same
        if self._woken:
            raise asyncio.CancelledError
        carry_over = str(summary.get("carry_over") or "")
        # the rest of a dream cut short has nothing new to hand over: emptying the
        # window would only lose what was said since she was woken
        if self._cut_short_before() and not carry_over:
            self._rotate()
        else:
            self._start_over(carry_over)
        self.brain.memory.db.put_setting(CUT_SHORT_KEY, "")
        journal.note("fresh", "Closed the day and started a new one.")
        self.morning_pass()
        self._note_morning(journal)
        return summary, trouble

    def _matters_pass(self, journal: Journal) -> Optional[MattersPass]:
        """Owes itself tonight's sittings before the consolidation marks them read."""
        if self.dreamer is None:
            return None
        try:
            if self.dreamer.llm is None:
                return None
            going = MattersPass(self.dreamer.llm, self.brain.memory, self.config,
                                note=journal.note)
            going.owe(self.dreamer.pending())
            return going
        except Exception as e:
            logger.error(f"DreamSkill: could not get to what is open with people: {e}")
            return None

    async def _go_over(self, matters: Optional[MattersPass]) -> int:
        """What is still open with people. Never the reason a dream fails."""
        if matters is None:
            return 0
        try:
            return await matters.run()
        except Exception as e:
            logger.error(f"DreamSkill: could not go over what is open with people: {e}")
            return 0

    async def _tidy(self, journal: Journal) -> int:
        """Merges what has piled up. Never the reason a dream fails."""
        llm = self.dreamer.llm if self.dreamer else None
        if llm is None:
            return 0
        try:
            return await Tidier(llm, self.brain.memory.db, name=persona_of(self.config).name,
                                language=self.config.language).run(journal.note)
        except Exception as e:
            logger.error(f"DreamSkill: could not tidy her notes: {e}")
            return 0

    def _cut_short(self, consolidated: set, journal: Journal) -> None:
        """What a dream that will not finish still owes the sittings it did consolidate."""
        try:
            self.brain.memory.db.put_setting(CUT_SHORT_KEY, "1")
            self._owe_pages(self._pages_owed() | consolidated)
            current = getattr(getattr(self.context, "history_manager", None), "session_id", None)
            # a dreamed sitting is never read again: going on in it, whatever is
            # said from here would never be consolidated
            if self._woken and current in consolidated and self._rotate():
                journal.note("fresh", "Woken early: went on in a new day, "
                             "with nothing forgotten.")
        except Exception as e:
            logger.error(f"DreamSkill: could not tidy up after a dream cut short: {e}")

    def _pages_owed(self) -> set:
        try:
            return set(json.loads(self.brain.memory.db.get_setting(PAGES_OWED_KEY) or "[]"))
        except ValueError:
            return set()

    def _owe_pages(self, session_ids: set) -> None:
        self.brain.memory.db.put_setting(PAGES_OWED_KEY, json.dumps(sorted(session_ids)))

    def _note_morning(self, journal: Journal) -> None:
        facts = [f.text for f in self.recent.active() if f.source == "morning_pass"]
        if facts:
            journal.note("morning", f"Woke up knowing: {'; '.join(facts)}.", facts=facts)

    async def _write_pages(self, session_ids: List[str], journal: Journal) -> int:
        """The diary phase: a page for every sitting the pass read.

        Before waking, so the rotation in `_start_over` finds the page of the
        sitting she slept in already written and has nothing left to queue.
        """
        reg = getattr(self.context, "skill_registry", None)
        memory = reg.get("memory") if reg else None
        if not isinstance(memory, MemorySkill) or not memory.active:
            return 0
        session_ids = sorted(self._pages_owed() - set(session_ids)) + session_ids
        if not session_ids:
            return 0
        journal.note("diary", "Writing the diary.")
        written = 0
        for sid in session_ids:
            try:
                if not await memory.write_pages([sid]):
                    continue
            except Exception as e:
                logger.error(f"DreamSkill: the diary phase failed: {e}")
                continue
            written += 1
            journal.note("page", "Wrote a page of the diary.", session=sid,
                         text=str(self.brain.memory.db.scalar(
                             "SELECT text FROM memories WHERE scope = 'diary' AND scope_key = ? "
                             "ORDER BY id DESC LIMIT 1", (sid,), default="")))
        self._owe_pages(set())
        return written

    def _start_over(self, carry_over: str = "") -> None:
        """A new day and an empty window: waking up is the one reset.

        This is the only place the window is emptied. Everything in it has
        just been consolidated into cards, self-lore and the diary, so what
        she needs from the evening is what the pass said to carry — not the
        evening itself, replayed verbatim into a fresh morning.
        """
        self._rotate()

        consc = getattr(self.context, "consciousness", None)
        forget = getattr(consc, "forget_window", None)
        if callable(forget):
            forget(f"{HANDOFF_HEADER}\n{carry_over}" if carry_over else "")

    def _rotate(self) -> bool:
        rotate = getattr(self.context, "create_new_session", None)
        if not callable(rotate):
            return False
        try:
            rotate()
        except Exception as e:
            logger.error(f"DreamSkill: could not start a new day: {e}")
            return False
        return True

    # --- once a night, across restarts --------------------------------------

    def _dreamed_tonight(self, today: Optional[datetime.date] = None) -> bool:
        """Whether tonight's pass already ran.

        On disk rather than in a local: the hour is checked every five minutes,
        so a restart at 4:30 used to find an empty variable and dream the same
        night a second time.
        """
        if today is None:
            today = now_in_timezone(str(getattr(self.config, "timezone", "") or "")).date()
        return self._last_night() == today.isoformat()

    def _mark_dreamed_tonight(self, today: Optional[datetime.date] = None) -> None:
        if today is None:
            today = now_in_timezone(str(getattr(self.config, "timezone", "") or "")).date()
        memory = getattr(self.context, "memory", None)
        if memory is None:
            return
        memory.db.put_setting(LAST_NIGHT_KEY, today.isoformat())

    @property
    def _memory_moving(self) -> bool:
        """Between two models there is nothing to dream with, and she stands still already."""
        return getattr(self.brain, "moving_memory", False) is True

    def _mark_dreamed(self) -> None:
        """Every pass, not only the nightly one: a nap is a dream too."""
        memory = getattr(self.context, "memory", None)
        if memory is None:
            return
        today = now_in_timezone(str(getattr(self.config, "timezone", "") or "")).date()
        memory.db.put_setting(LAST_DREAM_KEY, today.isoformat())

    def last_night(self) -> str:
        """The date of the last consolidation pass, `""` when she never dreamt."""
        memory = getattr(self.context, "memory", None)
        dreamt = str(memory.db.get_setting(LAST_DREAM_KEY)) if memory is not None else ""
        # both are ISO dates, so the later one is the larger string
        return max(dreamt, self._last_night())

    def _last_night(self) -> str:
        memory = getattr(self.context, "memory", None)
        if memory is None:
            return ""
        return str(memory.db.get_setting(LAST_NIGHT_KEY))


def _place(key: str) -> str:
    """A conversation key as somewhere a person would say they were."""
    platform = platform_of(key)
    if platform == DASHBOARD_PLATFORM:
        return "with your owner on the dashboard"
    return "out loud" if platform == STAGE else f"on {platform}"


def _first_line(text: str, limit: int = 120) -> str:
    line = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    return line if len(line) <= limit else line[: limit - 1] + "…"


def _days_until(mm_dd: str, timezone: str = "") -> Optional[int]:
    try:
        month, day = [int(x) for x in mm_dd.split("-")]
        today = now_in_timezone(timezone).date()
        target = datetime.date(today.year, month, day)
        if target < today:
            target = datetime.date(today.year + 1, month, day)
        return (target - today).days
    except Exception:
        return None
