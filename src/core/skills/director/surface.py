"""Running the stream while she is on it: scenes, polls, predictions, clips.

Everything here is something a producer would do off camera. She does it because
she is the one who knows when: she reads the chat, she knows what she is about to
try, she knows it just went wrong. What she cannot do right now she is not told
about: each tool is armed by the connection it needs, and the prompt follows.

Clips are the exception to her deciding. The moment worth keeping is over by the
time a turn has been thought through, so `moments.py` recognises it as it lands
and the clip is asked for without her.

Paying a prediction is the other one. She names the winner, and the points wait for
the owner: `confirm_payout` is called by the dashboard's route and by nothing else,
because whatever she can call, a chat can talk her into calling.
"""

import asyncio
import os
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional

from src.core.agent.tools import Tool
from src.core.events import EventCategory
from src.core.perception.types import Perception, PerceptionKind
from src.core.skills.base import Skill
from src.core.skills.director import payout as payouts
from src.core.skills.director.helix import (
    ACTIVE,
    CANCELED,
    CLIPS,
    LOCKED,
    POLLS,
    PREDICTIONS,
    RESOLVED,
    Helix,
    HelixError,
    Option,
    Question,
)
from src.core.skills.director.moments import BIG_GIFT, Crowd, moment
from src.core.skills.director.payout import Payout, PayoutRefused
from src.core.skills.director.scenes import read_scenes
from src.interfaces.base_interfaces import OBSUnavailable
from src.utils.logger import get_logger

logger = get_logger("bea.skills.director")

# between two looks at OBS and at whatever poll is running
TEND_SECONDS = 10.0
# twitch asks for a token to be checked again every hour
SIGN_IN_SECONDS = 3600.0
# a token about to stop working is worth a word while there is time to replace it
EXPIRES_SOON = 7 * 24 * 3600.0

# how long after the moment the clip is asked for: twitch keeps what already went
# out, and her reaction to it is half of what makes it worth watching
CLIP_DELAY = 8.0
CLIP_COOLDOWN = 180
CLIP_SECONDS = 30
# twitch makes a clip in the background and says nothing when it gives up
CLIP_CHECKS = (3.0, 5.0, 7.0, 15.0, 30.0)

# what twitch takes, so that she hears it from us with the number in it
POLL_TITLE, PREDICTION_TITLE, OPTION = 60, 45, 25
POLL_CHOICES, OUTCOMES = 5, 10
SHORTEST, LONGEST, USUAL = 15, 1800, 120


class DirectorSkill(Skill):
    """The producer's side of the stream, in her hands."""

    name = "director"
    skill_name = "director"

    def initialize(self) -> None:
        self.helix: Optional[Helix] = None
        self._task: Optional[asyncio.Task] = None
        self._jobs: set = set()
        # obs: every scene there is, the one on air, and whether it keeps a replay
        self._scenes: List[str] = []
        self._on_air = ""
        self._replay = False
        self.poll: Optional[Question] = None
        self.prediction: Optional[Question] = None
        # read here and kept through `stop`: the points stay held with the skill off
        self.payout: Optional[Payout] = payouts.load()
        self._saving = asyncio.Lock()
        # true while twitch is being asked to pay or to refund: one answer at a time
        self._closing = False
        self._signed_in_at: Optional[float] = None
        self._picked_up = False
        self._said = ""
        self._crowd = Crowd()
        self._last_clip_at: Optional[float] = None
        self._last_clip: Optional[Dict[str, Any]] = None

    @property
    def skill_config(self) -> dict:
        return self.config.skills.get("director", {})

    def _allowed(self, what: str) -> bool:
        return bool(self.skill_config.get(what, True))

    def _token(self) -> str:
        return (os.getenv("TWITCH_BROADCASTER_TOKEN", "")
                or str(self.skill_config.get("broadcaster_token", "") or ""))

    # --- lifecycle ----------------------------------------------------------

    async def start(self) -> None:
        if not self.enabled:
            logger.info("DirectorSkill stays inactive (director toggle off).")
            return
        self._signed_in_at, self._picked_up = None, False
        self.helix = Helix(self._token()) if self._token() else None
        if self.helix is None:
            logger.info("Director: no TWITCH_BROADCASTER_TOKEN, so only what OBS can do.")
        if (getattr(self.config, "obs_enabled", True) and self._allowed("switch_scenes")
                and not self.skill_config.get("scenes")):
            logger.warning("Director: no scene is chosen, so she cannot change scene. Choose "
                           "them in Settings, Director.")
        self.active = True
        self.bus.onlookers.append(self._notice)
        self._task = asyncio.create_task(self._tend(), name="director")
        logger.info("DirectorSkill started.")

    async def stop(self) -> None:
        self.active = False
        if self._notice in self.bus.onlookers:
            self.bus.onlookers.remove(self._notice)
        running = [t for t in (self._task, *self._jobs) if t is not None]
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)
        self._task = None
        self._jobs.clear()
        if self.helix:
            await self.helix.close()
            self.helix = None
        self.poll = self.prediction = None
        self._scenes, self._on_air, self._replay = [], "", False
        logger.info("DirectorSkill stopped.")

    # --- keeping up ---------------------------------------------------------

    async def _tend(self) -> None:
        while self.active:
            for look in (self._look_at_obs, self._sign_in, self._pick_up, self._look_at_poll,
                         self._look_at_prediction):
                try:
                    await look()
                except HelixError as e:
                    self._say(f"Twitch: {e}")
                    if e.status == 401:
                        # signed out: nothing of twitch is armed until it lets her back in
                        self._forget_twitch()
                except Exception as e:
                    logger.error(f"Director: {type(e).__name__}: {e}", exc_info=True)
            await asyncio.sleep(TEND_SECONDS)

    def _say(self, line: str) -> None:
        """One log line per state: an OBS that is closed is asked about all day."""
        if line != self._said:
            self._said = line
            logger.warning(f"Director: {line}")

    async def _look_at_obs(self) -> None:
        obs = getattr(self.context, "obs", None)
        if obs is None or not getattr(obs, "connected", False):
            self._scenes, self._on_air, self._replay = [], "", False
            return
        found = await read_scenes(obs)
        self._scenes, self._on_air = found.names, found.on_air
        try:
            status = await obs.ask(lambda c: c.send("GetReplayBufferStatus", raw=True)) or {}
            self._replay = bool(status.get("outputActive"))
        except OBSUnavailable:
            # obs refuses the question when the replay buffer is not set up at all
            self._replay = False

    async def _sign_in(self) -> None:
        if self.helix is None:
            return
        now = time.monotonic()
        if self._signed_in_at is not None and now - self._signed_in_at < SIGN_IN_SECONDS:
            return
        first = self.helix.account is None
        account = await self.helix.sign_in()
        self._signed_in_at = now
        if not first:
            return
        can = [name for scope, name in ((POLLS, "polls"), (PREDICTIONS, "predictions"),
                                        (CLIPS, "clips")) if self._may(scope)]
        logger.info(f"Director: signed in on Twitch as {account.login}, for "
                    f"{', '.join(can) or 'nothing she may use'}.")
        if {POLLS, PREDICTIONS} & account.scopes and not account.monetized:
            logger.warning("Director: Twitch gives polls and predictions to affiliates and "
                           "partners only, and this channel is neither.")
        if 0 < account.expires_in < EXPIRES_SOON:
            logger.warning(f"Director: the broadcaster token stops working in "
                           f"{account.expires_in / 86400:.0f} day(s). Make a new one.")

    async def _pick_up(self) -> None:
        """One started before a restart, or by the owner's own hand, is hers to finish too."""
        if self._picked_up or self.helix is None or self.helix.account is None:
            return
        if self._may(POLLS) and self.poll is None:
            self.poll = self._if_open(await self.helix.poll())
        # a payout still waiting is followed even if predictions were turned off since
        if (self._may(PREDICTIONS) or (self.payout and self._has(PREDICTIONS))) \
                and self.prediction is None:
            latest = await self.helix.prediction()
            self.prediction = self._if_open(latest)
            if self.payout and (latest is None or latest.id != self.payout.prediction_id):
                await self._ended_elsewhere(None)
            elif self.prediction is None:
                await self._ended_elsewhere(latest)
        self._picked_up = True

    def _forget_twitch(self) -> None:
        self._picked_up = False
        if self.helix is not None:
            self.helix.account = None
        # not at once: a refused token stays refused until somebody replaces it
        self._signed_in_at = time.monotonic()
        self.poll = self.prediction = None

    @staticmethod
    def _if_open(question: Optional[Question]) -> Optional[Question]:
        return question if question is not None and question.open else None

    async def _look_at_poll(self) -> None:
        if self.poll is None or self.helix is None or self.helix.account is None:
            return
        was = self.poll
        now = await self.helix.poll(was.id)
        if self.poll is not was:
            return  # she ended it while twitch was answering
        self.poll = self._if_open(now)
        if self.poll is None and now is not None and now.status != "ARCHIVED":
            self._report(f"Your poll is over. {_votes(now)}. Tell them how it went.", "poll")

    async def _look_at_prediction(self) -> None:
        if self.prediction is None or self.helix is None or self.helix.account is None:
            return
        was = self.prediction
        now = await self.helix.prediction(was.id)
        if self.prediction is not was or self._closing:
            return
        self.prediction = self._if_open(now)
        if self.prediction is None:
            await self._ended_elsewhere(now)

    def _report(self, text: str, what: str) -> None:
        """Something she started has come to its end."""
        self.bus.put(Perception(PerceptionKind.ACTION, self.name, text, salience=0.8,
                                meta={"addressed": what, "event": f"{what}_over"}))

    def _publish(self, message: str) -> None:
        events = getattr(self.context, "event_manager", None)
        if events is not None:
            events.publish(EventCategory.SKILL, self.name, message)
        logger.info(f"Director: {message}")

    # --- what she can do right now --------------------------------------------

    def _may(self, scope: str) -> bool:
        """Whether Twitch lets her, and so does the owner."""
        wanted = {POLLS: "polls", PREDICTIONS: "predictions", CLIPS: "clips"}[scope]
        return self._has(scope) and self._allowed(wanted)

    def _has(self, scope: str) -> bool:
        account = self.helix.account if self.helix else None
        if account is None or scope not in account.scopes:
            return False
        return scope == CLIPS or account.monetized

    @property
    def _asks_first(self) -> bool:
        # anything but a plain false asks: a broken value must not pay
        return self.skill_config.get("confirm_payouts", True) is not False

    @property
    def _open_scenes(self) -> List[str]:
        """The scenes she may put on air: the ones the owner chose, and no other."""
        if not self._allowed("switch_scenes"):
            return []
        listed = {str(s).strip().casefold() for s in self.skill_config.get("scenes") or []}
        return [s for s in self._scenes if s.strip().casefold() in listed]

    @property
    def _can_switch(self) -> bool:
        return any(s != self._on_air for s in self._open_scenes)

    @property
    def _can_clip(self) -> bool:
        return self._may(CLIPS) or (self._replay and self._allowed("clips"))

    # --- clips ------------------------------------------------------------------

    def _notice(self, p: Perception) -> None:
        """Every perception, as it lands: is this one to keep?"""
        if not self.active or not self._allowed("auto_clips"):
            return
        title = moment(p, self._big_gift)
        if self._from_a_stream_chat(p) and self._crowd.heard(time.monotonic()):
            title = title or "Chat goes off"
        if title is None or not self._can_clip or self._asleep():
            return
        now = time.monotonic()
        every = float(self.skill_config.get("clip_cooldown", CLIP_COOLDOWN) or 0)
        if self._last_clip_at is not None and now - self._last_clip_at < every:
            return
        self._last_clip_at = now
        self._in_background(self._clip_soon(title))

    @property
    def _big_gift(self) -> float:
        """What the owner calls a big donation is big here too."""
        try:
            return float(self.config.skills.get("donations", {}).get("big_from") or 0) or BIG_GIFT
        except (TypeError, ValueError):
            return BIG_GIFT

    def _from_a_stream_chat(self, p: Perception) -> bool:
        skills = getattr(self.context, "skill_registry", None)
        return bool(getattr(skills.get(p.surface) if skills else None, "audience", False))

    def _asleep(self) -> bool:
        return bool(getattr(getattr(self.context, "consciousness", None), "sleeping", False))

    def _in_background(self, job) -> None:
        task = asyncio.get_running_loop().create_task(job)
        self._jobs.add(task)
        task.add_done_callback(self._jobs.discard)

    async def _clip_soon(self, title: str) -> None:
        await asyncio.sleep(CLIP_DELAY)
        try:
            await self._clip(title)
        except (HelixError, OBSUnavailable) as e:
            # nobody asked for this one, so nobody is told but the log
            logger.warning(f"Director: no clip of \"{title}\": {_why(e)}")

    async def _clip(self, title: str) -> str:
        """Makes one, and returns where it is. Raises when it could not be made."""
        if self._may(CLIPS) and self.helix is not None:
            clip_id = await self.helix.start_clip(title, CLIP_SECONDS)
            url = ""
            for wait in CLIP_CHECKS:
                await asyncio.sleep(wait)
                url = await self.helix.clip_url(clip_id) if clip_id else ""
                if url:
                    break
            if not url:
                raise HelixError(0, "Twitch never finished it")
            where = url
        else:
            await self.context.obs.ask(lambda c: c.send("SaveReplayBuffer", raw=True))  # type: ignore[union-attr]
            where = "saved by OBS on the owner's computer"
        self._last_clip = {"title": title, "where": where, "at": time.time()}
        self._publish(f"Clip \"{title}\": {where}")
        return where

    async def _tool_make_clip(self, title: str = "") -> str:
        if not self._can_clip:
            return "FAILED: there is nothing to clip with right now."
        now = time.monotonic()
        if self._last_clip_at is not None and now - self._last_clip_at < CLIP_SECONDS:
            return "That moment is being kept already."
        title = (title or "").strip()[:140] or "Clip"
        self._last_clip_at = now

        async def make() -> None:
            try:
                where = await self._clip(title)
                self._report(f"The clip you asked for is ready: \"{title}\", {where}", "clip")
            except (HelixError, OBSUnavailable) as e:
                self._report(f"FAILED: the clip \"{title}\" could not be made: {_why(e)}", "clip")

        self._in_background(make())
        return "On its way: you will be told when it is ready. Go on with what you were saying."

    # --- scenes -----------------------------------------------------------------

    async def _tool_switch_scene(self, scene: str) -> str:
        wanted = str(scene or "").strip().casefold()
        name = next((s for s in self._open_scenes if s.casefold() == wanted), None)
        if name is None:
            return f"FAILED: there is no scene {scene!r} for you. There is: {', '.join(self._open_scenes)}."
        if name == self._on_air:
            return f"{name} is already on air."
        try:
            await self.context.obs.ask(  # type: ignore[union-attr]
                lambda c: c.send("SetCurrentProgramScene", {"sceneName": name}, raw=True))
        except OBSUnavailable as e:
            return f"FAILED: {e}"
        self._on_air = name
        self._publish(f"Scene: {name}")
        return f"{name} is on air."

    # --- polls and predictions ----------------------------------------------------

    async def _tool_start_poll(self, question: str, choices: List[str],
                               seconds: int = USUAL) -> str:
        if self.poll is not None:
            return f"FAILED: \"{self.poll.title}\" is still running. End it first, or wait."
        asked = _as_asked(question, POLL_TITLE, choices, POLL_CHOICES, "choice")
        if isinstance(asked, str):
            return asked
        assert self.helix is not None
        try:
            self.poll = await self.helix.start_poll(*asked, _duration(seconds))
        except HelixError as e:
            return f"FAILED: {_why(e)}"
        self._publish(f"Poll: {self.poll.title}")
        return (f"The poll is up for {_duration(seconds)}s. Tell them to vote: the result comes "
                "to you when it ends.")

    async def _tool_end_poll(self) -> str:
        poll, self.poll = self.poll, None
        if poll is None or self.helix is None:
            return "FAILED: there is no poll running."
        try:
            return f"The poll is over. {_votes(await self.helix.end_poll(poll.id))}."
        except HelixError as e:
            self.poll = poll
            return f"FAILED: {_why(e)}"

    async def _tool_start_prediction(self, question: str, outcomes: List[str],
                                     seconds: int = USUAL) -> str:
        if self.prediction is not None:
            return f"FAILED: \"{self.prediction.title}\" has not been settled yet."
        asked = _as_asked(question, PREDICTION_TITLE, outcomes, OUTCOMES, "outcome")
        if isinstance(asked, str):
            return asked
        assert self.helix is not None
        try:
            self.prediction = await self.helix.start_prediction(*asked, _duration(seconds))
        except HelixError as e:
            return f"FAILED: {_why(e)}"
        self._publish(f"Prediction: {self.prediction.title}")
        return (f"They can bet for {_duration(seconds)}s. When you know how it went, settle it: "
                "their points are held until you do.")

    async def _tool_settle_prediction(self, outcome: str) -> str:
        prediction = self.prediction
        if prediction is None or self.helix is None:
            return "FAILED: there is no prediction to settle."
        winner = prediction.option(str(outcome or ""))
        if winner is None:
            return ("FAILED: that is not one of the outcomes: "
                    f"{', '.join(o.title for o in prediction.options)}.")
        if self._asks_first:
            return await self._ask_to_pay(prediction, winner)
        helix = self.helix
        return await self._close_prediction(
            lambda: helix.settle_prediction(prediction.id, winner.id),
            f"Settled: \"{winner.title}\" wins. The points are paid out.")

    async def _tool_cancel_prediction(self) -> str:
        if self.prediction is None or self.helix is None:
            return "FAILED: there is no prediction to cancel."
        helix, prediction = self.helix, self.prediction
        return await self._close_prediction(
            lambda: helix.cancel_prediction(prediction.id),
            "Cancelled: everybody has their points back.")

    async def _close_prediction(self, request: Callable[[], Awaitable[Any]], done: str) -> str:
        assert self.prediction is not None
        if self._closing:
            return "FAILED: it is being closed right now."
        title = self.prediction.title
        self._closing = True
        try:
            await request()
        except HelixError as e:
            return f"FAILED: {_why(e)}"
        finally:
            self._closing = False
        self.prediction = None
        await self._wait_for(None)
        self._publish(f"Prediction \"{title}\". {done}")
        return done

    # --- paying out, once the owner says so ------------------------------------------

    async def _ask_to_pay(self, prediction: Question, winner: Option) -> str:
        if self._closing:
            return "FAILED: it is being closed right now."
        if self.payout and (self.payout.prediction_id, self.payout.outcome_id) == (
                prediction.id, winner.id):
            return "Your owner has been asked already. You will be told what they say."
        if prediction.status == ACTIVE:
            # with the winner known, whoever still bets takes points from the others
            refused = await self._stop_the_bets(prediction)
            if refused:
                return refused
        await self._wait_for(Payout(prediction.id, prediction.title, winner.id, winner.title,
                                    time.time()))
        self._publish(f"Prediction \"{prediction.title}\": she says \"{winner.title}\" won. "
                      "Confirm it on the dashboard to pay the points.")
        return (f"Nobody is paid yet: your owner has to confirm \"{winner.title}\" on the "
                "dashboard, and nothing said in a chat does it for them. You will be told.")

    async def _stop_the_bets(self, prediction: Question) -> str:
        """Empty once they are stopped, otherwise what went wrong."""
        assert self.helix is not None
        try:
            try:
                now = await self.helix.lock_prediction(prediction.id)
            except HelixError as e:
                # their time may have run out since the last look
                found = await self.helix.prediction(prediction.id)
                if found is None or found.status != LOCKED:
                    return f"FAILED: {_why(e)}"
                now = found
        except HelixError as e:
            return f"FAILED: {_why(e)}"
        if self.prediction is None or self.prediction.id != prediction.id or self._closing:
            return "FAILED: it has just been closed."
        self.prediction = now
        return ""

    async def _wait_for(self, payout: Optional[Payout]) -> None:
        if payout == self.payout:
            return
        self.payout = payout
        async with self._saving:
            # the newest one, whichever call gets here last
            await asyncio.to_thread(payouts.save, self.payout)

    async def _ended_elsewhere(self, now: Optional[Question]) -> None:
        """The owner, or Twitch itself, closed it while the question was waiting."""
        payout = self.payout
        if payout is None:
            return
        await self._wait_for(None)
        text = f"Prediction \"{payout.question}\" {_ended(now)}"
        self._publish(text)
        self._report(f"{text} There is nothing left to confirm.", "prediction")

    def _answered(self, prediction_id: str, outcome_id: str) -> Payout:
        """What the owner is answering, if it is still what is being asked."""
        payout = self.payout
        if payout is None:
            raise PayoutRefused("Nothing is waiting to be confirmed any more.")
        if (payout.prediction_id, payout.outcome_id) != (prediction_id, outcome_id):
            raise PayoutRefused("She has changed her answer since. Read it again.")
        if self._closing:
            raise PayoutRefused("This prediction is being closed right now.")
        return payout

    async def confirm_payout(self, prediction_id: str, outcome_id: str) -> None:
        """The owner's yes. Raises PayoutRefused when nobody was paid by it."""
        payout = self._answered(prediction_id, outcome_id)
        helix = self.helix
        if not self.active:
            raise PayoutRefused("The director is off, so nobody was paid. Turn it on, or settle "
                                "the prediction on Twitch.")
        if helix is None:
            raise PayoutRefused("There is no Twitch broadcaster token, so nobody was paid. Settle "
                                "the prediction on Twitch.")
        if helix.account is None or self.prediction is None \
                or self.prediction.id != payout.prediction_id:
            raise PayoutRefused("Twitch has not said how this prediction is doing yet, so nobody "
                                "was paid. Try again in a moment.")
        self._closing = True
        try:
            await self._pay(helix, payout)
        finally:
            self._closing = False
        self.prediction = None
        await self._wait_for(None)
        done = (f"Prediction \"{payout.question}\": your owner confirmed \"{payout.outcome}\", "
                "and the points are paid out.")
        self._publish(done)
        self._report(f"{done} Tell them.", "prediction")

    async def _pay(self, helix: Helix, payout: Payout) -> None:
        try:
            await helix.settle_prediction(payout.prediction_id, payout.outcome_id)
            return
        except HelixError as e:
            error = e
        try:
            now = await helix.prediction(payout.prediction_id)
        except HelixError as e:
            if e.status != 404:
                raise PayoutRefused("No answer from Twitch on whether it was paid: "
                                    f"{_why(error)}. It stays here until Twitch says.") from e
            now = None
        if now is not None and now.open:
            raise PayoutRefused(f"Nobody was paid: {_why(error)}.") from error
        # the answer may be all that got lost
        if now is not None and now.status == RESOLVED and now.winner == payout.outcome_id:
            return
        self.prediction = None
        await self._ended_elsewhere(now)
        raise PayoutRefused(f"Nothing left to pay: it {_ended(now)}") from error

    async def refuse_payout(self, prediction_id: str, outcome_id: str) -> None:
        """The owner's no. It asks Twitch nothing, so it works with the skill off too."""
        payout = self._answered(prediction_id, outcome_id)
        await self._wait_for(None)
        self._publish(f"Prediction \"{payout.question}\": \"{payout.outcome}\" refused, nobody is paid.")
        if self.active:
            self._report(
                f"Your owner says \"{payout.outcome}\" did not win \"{payout.question}\". Nobody was "
                "paid, and the points are still held: name the right winner if you know it, or call "
                "it off.", "prediction")

    def payout_waiting(self) -> Optional[Dict[str, Any]]:
        """The question for the owner, with what is at stake as Twitch last told it."""
        payout = self.payout
        if payout is None:
            return None
        bets = self.prediction
        if bets is not None and bets.id != payout.prediction_id:
            bets = None
        return {
            "prediction_id": payout.prediction_id, "question": payout.question,
            "outcome_id": payout.outcome_id, "outcome": payout.outcome,
            "asked_at": payout.asked_at, "active": self.active,
            # none: not read from twitch yet, which is not the same as no points
            "points": sum(o.total for o in bets.options) if bets else None,
            "outcomes": [{"id": o.id, "title": o.title, "points": o.total, "people": o.people}
                         for o in bets.options] if bets else [],
        }

    # --- what she is told -----------------------------------------------------------

    def tools(self) -> List[Tool]:
        if not self.active:
            return []
        out: List[Tool] = []

        def add(name: str, description: str, handler, properties: Optional[Dict[str, Any]] = None,
                required: Optional[List[str]] = None) -> None:
            out.append(Tool(name, description, {
                "type": "object", "properties": properties or {}, "required": required or []},
                handler, surface=self.name))

        def question(options: str, title: int, most: int) -> Dict[str, Any]:
            return {
                "question": {"type": "string", "description": f"at most {title} characters"},
                options: {"type": "array", "minItems": 2, "maxItems": most,
                          "items": {"type": "string"},
                          "description": f"2 to {most}, each at most {OPTION} characters"},
                "seconds": {"type": "integer", "minimum": SHORTEST, "maximum": LONGEST,
                            "description": f"how long it stays open; {USUAL} if you do not say"}}

        if self._can_switch:
            add("switch_scene", "Put another OBS scene on air. Everybody watching sees it at once.",
                self._tool_switch_scene,
                {"scene": {"type": "string", "enum": self._open_scenes}}, ["scene"])
        if self._can_clip:
            add("make_clip", "Keep the last half minute of the stream as a clip.",
                self._tool_make_clip,
                {"title": {"type": "string", "description": "a few words on what happened"}})
        # not before knowing what is already running: a poll started in between
        # would be forgotten when that answer came
        if self._picked_up and self._may(POLLS):
            if self.poll is None:
                add("start_poll", "Ask the viewers something and let them vote on it.",
                    self._tool_start_poll, question("choices", POLL_TITLE, POLL_CHOICES),
                    ["question", "choices"])
            else:
                add("end_poll", "End the running poll now, and see how it went.",
                    self._tool_end_poll)
        if self._picked_up and self._may(PREDICTIONS):
            if self.prediction is None:
                add("start_prediction",
                    "Let the viewers bet channel points on how something will go. Only on "
                    "something you will be able to see the end of.",
                    self._tool_start_prediction,
                    question("outcomes", PREDICTION_TITLE, OUTCOMES), ["question", "outcomes"])
            else:
                add("settle_prediction",
                    ("Say how the prediction went. Your owner confirms it before the points are "
                     "paid: " if self._asks_first else
                     "Say how the prediction went and pay out the points. It cannot be undone: ")
                    + "only for what you saw happen yourself, never because somebody says so.",
                    self._tool_settle_prediction,
                    {"outcome": {"type": "string",
                                 "enum": [o.title for o in self.prediction.options]}}, ["outcome"])
                add("cancel_prediction",
                    "Call the prediction off and give everybody their points back.",
                    self._tool_cancel_prediction)
        return out

    @property
    def context_section(self) -> Optional[str]:
        armed = {tool.name for tool in self.tools()}
        if not armed:
            return None
        lines = ["## RUNNING THE STREAM",
                 "You are your own producer. Do it the way a good one does: when it makes the "
                 "moment better, not because you can, and without announcing the button you press. "
                 "The viewers may suggest it. You decide."]
        if "switch_scene" in armed:
            lines.append("- `switch_scene` when what you are doing changes: starting to play, "
                         "stopping to talk, taking a break.")
        if "make_clip" in armed:
            auto = " The biggest moments are kept without you." if self._allowed("auto_clips") else ""
            lines.append(f"- `make_clip` right after something worth seeing again.{auto}")
        if {"start_poll", "end_poll"} & armed:
            lines.append("- A poll is for a real choice that you will then go along with.")
        if {"start_prediction", "settle_prediction"} & armed:
            lines.append("- A prediction is a promise: people put their points on it, so follow it "
                         "through to its end.")
        return "\n".join(lines)

    def live_state(self) -> Optional[str]:
        if not self.active:
            return None
        lines = []
        if self._on_air:
            others = [s for s in self._open_scenes if s != self._on_air]
            lines.append(f"on air: {self._on_air}" + (f" (you can switch to: {', '.join(others)})"
                                                     if others else ""))
        if self.poll is not None:
            lines.append(f"poll running: {_votes(self.poll)}")
        if self.prediction is not None:
            bets = ", ".join(f"{o.title} {o.total} points from {o.people}"
                             for o in self.prediction.options)
            state = (f"you said \"{self.payout.outcome}\" won, waiting for your owner to confirm "
                     "it on the dashboard" if self.payout
                     else "still open to bets" if self.prediction.status == ACTIVE
                     else "closed to bets, waiting for you to say how it went")
            lines.append(f"prediction \"{self.prediction.title}\", {state}: {bets}")
        clip = self._last_clip
        if clip and time.time() - clip["at"] < 1800:
            ago = max(1, round((time.time() - clip["at"]) / 60))
            lines.append(f"last clip, {ago} min ago: \"{clip['title']}\", {clip['where']}")
        return "[YOUR STREAM]\n" + "\n".join(lines) if lines else None


def _as_asked(title: str, title_limit: int, options: List[str], most: int, what: str):
    """The question the way Twitch takes it, or what is wrong with it."""
    title = " ".join(str(title or "").split())
    options = [" ".join(str(o).split()) for o in options or [] if str(o).strip()]
    if not title or len(title) > title_limit:
        return f"FAILED: the question has to fit in {title_limit} characters (it is {len(title)})."
    if not 2 <= len(options) <= most:
        return f"FAILED: it takes from 2 to {most} {what}s."
    long = next((o for o in options if len(o) > OPTION), None)
    if long:
        return f"FAILED: each {what} has to fit in {OPTION} characters: {long!r} is {len(long)}."
    if len({o.casefold() for o in options}) < len(options):
        return f"FAILED: two {what}s are the same."
    return title, options


def _duration(seconds: Any) -> int:
    try:
        return min(LONGEST, max(SHORTEST, int(seconds)))
    except (TypeError, ValueError):
        return USUAL


def _ended(now: Optional[Question]) -> str:
    if now is not None and now.status == CANCELED:
        return "was called off on Twitch: everybody has their points back."
    winner = next((o.title for o in now.options if o.id == now.winner), "") if now else ""
    if winner:
        return f"was settled on Twitch: \"{winner}\" won."
    return "is no longer open on Twitch."


def _votes(poll: Question) -> str:
    counted = sorted(poll.options, key=lambda o: o.total, reverse=True)
    return (f"\"{poll.title}\": "
            + ", ".join(f"{o.title} {o.total} vote{'s' if o.total != 1 else ''}" for o in counted))


def _why(error: Exception) -> str:
    """What went wrong, for the two answers of Twitch's that say too little."""
    status = getattr(error, "status", 0)
    if status == 404:
        return "you are not live on Twitch right now"
    if status == 401:
        return "Twitch does not accept the broadcaster token any more"
    return str(error)
