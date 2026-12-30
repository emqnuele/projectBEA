import asyncio
import json
import re
import time
from typing import Any, Dict, List, Optional

from src.core.agent.tools import Tool
from src.core.events import EventCategory
from src.core.expression import outlets
from src.core.floor import FloorController
from src.core.floor.manners import CROWD, Manners, finishes, manners_of, may_cut_in, whole_lines_of
from src.core.perception.types import Author, Guess, Perception, PerceptionKind
from src.core.skills.platform import PlatformSkill
from src.core.skills.voice.channel import VoiceChannel
from src.core.skills.voice.early import UNINTELLIGIBLE, TurnPieces
from src.core.skills.voice.echo import is_echo
from src.core.skills.voice.latency import TRANSPORT, VoiceLatency
from src.core.skills.voice.phantom import is_phantom
from src.core.skills.voice.transport import DiscordTransport, transcribes_here
from src.setup import node, toolchain
from src.utils.logger import get_logger

logger = get_logger("bea.skills.voice")

# how far into an answer somebody going on means they had only paused; past it they
# are talking over her, and the bot decides what to make of that
GIVES_WAY_MS = 700

# how much quieter someone she has not been introduced to arrives
STRANGER_DAMPING = 0.55

# how long after a line of hers a bare "thanks" can be an answer to it
THANKED_WITHIN_S = 30.0

# how many people in the call are named to her before it becomes a list
NAMED = 12

# what only makes sense while she may be in a call
_CALL_TOOLS = {"discord_list_voice_channels", "discord_join_voice", "discord_summon"}


class VoiceSurface(PlatformSkill):
    """Discord capability (voice + text). Owns the bot transport (node subprocess).

    Input: voice transcripts and text messages arrive via the HTTP endpoints the
    bot calls -> perceive() / perceive_text(), and land on the bus as perceptions.
    Output: Bea acts on discord through tools() (join/leave/send/reply/dm/...) and
    her voice reaches the call through the push channel (Expression route='call'),
    whenever she decides to speak rather than only when asked.
    """

    name = "voice:discord"
    skill_name = "discord"
    platform = "discord"

    # how long to wait before bringing a crashed bot back up
    restart_backoff: float = 3.0

    # a bot that never gets as far as logging in is not crashing, it is refusing
    # to run: a bad token is the usual reason, and no number of restarts will
    # change that. Restarting it forever buried the one line that said why under
    # a stack trace every three seconds.
    healthy_after: float = 20.0
    max_failed_starts: int = 3

    # how the supervisor tells "it crashed" apart from "it never ran". Class
    # attributes, so a surface is supervisable before it has been initialized.
    _started_at: float = 0.0
    _failed_starts: int = 0
    # set by stop(): whatever dies from here on stays down. Without it a bot
    # killed by the shutdown itself is brought straight back up mid-shutdown.
    _shutting_down: bool = False

    # when she was last offered to cut into somebody, and whose turn was half told
    _offered_at: Optional[float] = None
    _half_told: frozenset = frozenset()

    def initialize(self) -> None:
        super().initialize()
        self.transport = DiscordTransport(self.config)
        # turns that arrive in pieces, one per silence, joined once they are over
        self.pieces = TurnPieces()
        self.pieces.one_at_a_time = lambda: transcribes_here(self.config)
        self._monitor: Optional[asyncio.Task] = None
        self.voice_channel: Optional[str] = None
        self._alone_since: Optional[float] = None
        self.latency = VoiceLatency(events=getattr(self.context, "event_manager", None))

        # the push channel is the audio out; Expression owns it as a sink so that
        # nothing else in the codebase can put sound in a room
        self.channel = VoiceChannel()
        self.channel.on_call_change = self._on_call_change
        self.channel.calls_allowed = lambda: outlets.in_calls(self.config)
        self.channel.on_first_sound = self._on_first_sound
        self.channel.manners = lambda: self.manners
        self.channel.group_size = lambda: self.group_size
        self.channel.bot_manners = lambda: self.bot_manners
        if self.expression is not None:
            self.expression.set_call(self.channel)
            self.expression.latency = self.latency
            # her face and mouth keep time by what the room has actually heard
            self.channel.on_progress = getattr(self.expression, "call_progress", None)

        # the reflex: it decides when the door opens, never what comes through it
        self.floor = FloorController(
            config=self.config, bus=self.bus, channel=self.channel,
            expression=self.expression, surface_name=self.name,
            events=getattr(self.context, "event_manager", None),
        )
        self._floor_task: Optional[asyncio.Task] = None
        self._preparing: Optional[asyncio.Task] = None
        # a batch from the call waits while somebody in it is still talking
        if self.bus is not None and self.holds not in self.bus.holds:
            self.bus.holds.append(self.holds)

    @property
    def call_window(self) -> float:
        """How long a line heard in the call waits for another before she thinks.

        Zero by default: the bot says the moment anybody starts talking, and a
        batch from the call is held while they do (`holds`), so there is
        nothing left for a blind wait to catch.
        """
        cc = getattr(self.config, "consciousness", None) or {}
        try:
            return max(0.0, float(cc.get("call_window", 0.0)))
        except (TypeError, ValueError):
            return 0.0

    def holds(self, items) -> bool:
        """Whether this batch from the call has more of it on its way.

        In a crowd somebody is always talking: only the people already in the
        batch can have more of it coming, and they get a moment, not until
        they stop.
        """
        heard = [p for p in items if p.surface == self.name and p.kind is PerceptionKind.VOICE]
        if not heard:
            return self.channel.busy() and any(p.surface == self.name for p in items)
        # still down as talking until the bot is sure they stopped, and the point
        # of a guess is not waiting for that. Anybody else is waited for
        guessed = {str(p.meta.get("user_id")) for p in heard if p.is_guess}
        heard = [p for p in heard if str(p.meta.get("user_id")) not in guessed]
        everybody = (set(self.channel.talking) | set(self.channel.awaiting)) - guessed
        if guessed and not heard:
            return not self.channel.crowded and self.channel.busy(everybody)
        whole = [p for p in heard if not p.is_partial]
        if not whole:
            # still talking is why it was sent; once they stop, the end is coming
            users = {str(p.meta.get("user_id")) for p in heard}
            return not (users & set(self.channel.talking)) and self.channel.transcribing(users)
        if not self.channel.crowded:
            return self.channel.busy(everybody)
        users = {str(p.meta.get("user_id")) for p in whole}
        if self.channel.transcribing(users):
            return True
        waited = time.time() - min(p.ts for p in whole)
        return waited < self.manners.hold_s and self.channel.busy(users)

    @property
    def manners(self) -> Manners:
        """How she takes her turn among people talking, read live."""
        return manners_of(self._setting("talk_over"))

    def _setting(self, key: str, default: Any = None) -> Any:
        skills = getattr(self.config, "skills", None) or {}
        return (skills.get("discord") or {}).get(key, default)

    def _count(self, key: str, default: int, least: int) -> int:
        try:
            return max(least, int(self._setting(key, default)))
        except (TypeError, ValueError):
            return default

    @property
    def group_size(self) -> int:
        """From how many people on the call is a group."""
        return self._count("group_size", CROWD, 2)

    @property
    def gives_way_ms(self) -> int:
        """How far into her line the person she answers can still take it back. 0 is never."""
        return self._count("give_way_ms", GIVES_WAY_MS, 0)

    @property
    def finishes_her_line(self) -> bool:
        """Whether nobody talking in this call, as it is now, stops a line she has started."""
        return finishes(whole_lines_of(self._setting("finish_lines")), self.channel.crowded)

    @property
    def bot_manners(self) -> Dict[str, Any]:
        """The part of her manners that is applied where the audio is."""
        after = self.manners.cut_in_after_s
        return {"group_size": self.group_size,
                "finish_lines": whole_lines_of(self._setting("finish_lines")),
                "cut_in_after_ms": 0 if after is None else int(after * 1000)}

    def _on_first_sound(self) -> None:
        """Sound actually reached the room: that, and not the send, ends the clock."""
        self.latency.mark(TRANSPORT)
        self.latency.close()

    def _on_call_change(self, channel_id: Optional[str], listeners: int) -> None:
        """The bot is the authority: she can be dragged into a call, or out of one."""
        self.voice_channel = channel_id
        if channel_id is None:
            self._alone_since = None
        elif not self._calls:
            self._leaving = asyncio.ensure_future(self.apply_calls())
        if self.expression is not None:
            # sitting in a call is the one moment she is plainly listening rather
            # than idle, and it is where her face should say so between lines
            self.expression.set_state("listening" if channel_id else "idle")

    @property
    def _calls(self) -> bool:
        return outlets.in_calls(self.config)

    async def apply_calls(self) -> None:
        """Tells the bot whether she joins calls, and walks out of one she may not be in."""
        if not self.active:
            return
        await self.channel.announce_calls()
        if self.voice_channel and not self._calls:
            logger.info("Voice calls are switched off; leaving this one.")
            await self.transport.leave_voice()
            self._forget_call()

    @property
    def standing(self) -> str:
        """Where the bot is on its way to being in a server, for whoever turned it on."""
        if self._preparing is not None and not self._preparing.done():
            return "preparing"
        if not self.active:
            return "failed" if self.enabled and self.trouble else "off"
        return "online" if self.channel.connected else "starting"

    @property
    def trouble(self) -> str:
        return self.transport.trouble

    async def _prepare(self) -> None:
        """Fetches the bot's packages, and node for a machine without one, then starts it.

        In the background: whoever flipped the switch should not hold the
        dashboard, or her whole start, for a download of a few minutes.
        """
        self.transport.trouble = ""
        logger.info("Getting what the discord bot runs on. She comes online when it is here.")
        ok, why = await asyncio.to_thread(node.install, node.named("discord bot"), toolchain.ROOT)
        if not self.enabled or self._shutting_down:
            return
        if not ok:
            self.transport.trouble = f"What the discord bot runs on could not be downloaded: {why}"
            logger.error(self.transport.trouble)
            return
        await self._go_online()

    async def start(self) -> None:
        if not self.enabled:
            logger.info("VoiceSurface inactive (discord skill disabled).")
            return
        self._shutting_down = False
        if self.transport.has_token and not self.transport.installed:
            if self._preparing is None or self._preparing.done():
                self._preparing = asyncio.create_task(self._prepare())
            return
        await self._go_online()

    async def _go_online(self) -> None:
        if self.transport.start():
            self.active = True
            self._started_at = time.time()
            self._failed_starts = 0
            self._monitor = asyncio.create_task(self._watch_transport())
            self._floor_task = asyncio.create_task(self._watch_floor())
            logger.info("VoiceSurface started.")

    @property
    def in_call(self) -> bool:
        """Connected to the bot and sitting in a channel: she can be heard."""
        return self.channel.live

    def begin_shutdown(self) -> None:
        """Stands the supervisor down and asks the bot to leave, right now.

        Sync and non-blocking: this runs the moment shutdown begins (on the
        signal), while the server is still draining its connections and long
        before the skills stop. Without it the bot outlives the server by the
        whole graceful wait, retrying a dead address the entire time.
        """
        self._shutting_down = True
        self.active = False
        self.transport.terminate()

    async def stop(self) -> None:
        self.begin_shutdown()
        self.channel.detach()
        # not the preparing: a download already on its way is what the next start needs
        pending = [t for t in (self._monitor, self._floor_task) if t is not None]
        # both are set in `initialize`, so there is nothing here `getattr` was
        # protecting against — and reading them straight says what they are
        self._monitor = self._floor_task = None
        for task in pending:
            task.cancel()
        # consumed, so a cancelled watch is never reported as never retrieved
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self.transport.stop()
        await self.transport.close()
        logger.info("VoiceSurface stopped.")

    async def supervise_once(self) -> None:
        """One supervision pass: bring the bot back if it died.

        A node process that dies takes voice, DMs and every discord tool with
        it. Going quietly inactive was the wrong answer — she simply vanished
        from discord until someone noticed.
        """
        if self._shutting_down or not self.active:
            return
        if self.transport.poll_exit() is None:
            return

        # it ran long enough to have been working: whatever killed it now is not
        # the reason it would not start, so the count starts again
        if time.time() - self._started_at >= self.healthy_after:
            self._failed_starts = 0
        self._failed_starts += 1

        if self._failed_starts > self.max_failed_starts:
            self._give_up()
            return

        logger.warning(f"Discord bot died; restarting it "
                       f"({self._failed_starts}/{self.max_failed_starts}).")
        await asyncio.sleep(self.restart_backoff)
        if self._shutting_down or not self.active:
            return
        if self.transport.start():
            self._started_at = time.time()
            logger.info("Discord bot is back up.")
            return
        logger.error("Discord bot could not be restarted; the capability is off.")
        self.active = False

    def _give_up(self) -> None:
        """Says the thing the restart loop was drowning out, once, and stops."""
        reason = ("The discord bot has quit immediately every time it was started. "
                  "An invalid bot token (DISCORD_TOKEN) is the usual answer, and its own "
                  "output, in the console or in data/run/discord.log, says for sure. "
                  "Discord is off until that is fixed.")
        self.transport.trouble = reason
        logger.error(reason)
        events = getattr(self.context, "event_manager", None)
        if events is not None:
            events.publish(EventCategory.ERROR, "discord", reason)
        self.active = False

    # --- being left alone ---------------------------------------------------

    @property
    def _auto_leave_seconds(self) -> float:
        return float(self.config.skills.get("discord", {}).get("auto_leave_seconds", 120))

    def _forget_call(self) -> None:
        self.voice_channel = None
        self._alone_since = None

    async def check_solitude(self, now: Optional[float] = None) -> None:
        """Leaves a call everyone else walked out of.

        Sitting alone in an empty channel forever is the most obviously
        non-human thing she can do.

        Read off the socket the bot already pushes on every voice state change,
        not asked for: this runs on a clock of seconds, and a question the bot
        answers unprompted is not worth thirty http round trips a minute.
        """
        if not self.voice_channel or self._auto_leave_seconds <= 0:
            return
        if not self.channel.connected:
            # nothing knows who is in there but the socket; without it she
            # cannot tell an empty room from a quiet one, and walking out of a
            # call full of people is the worse mistake
            self._alone_since = None
            return
        if self.channel.channel_id is None:
            # she is not in it any more, whoever ended it
            self._forget_call()
            return

        now = time.time() if now is None else now
        if self.channel.listeners > 0:
            self._alone_since = None
            return

        if self._alone_since is None:
            self._alone_since = now
            return
        if now - self._alone_since >= self._auto_leave_seconds:
            logger.info("Alone in the voice channel; leaving.")
            await self.transport.leave_voice()
            self._forget_call()

    async def _watch_floor(self) -> None:
        """Ticks on a clock of seconds, not of turns.

        Its own task, and a fast one: the supervision loop polls the bot over
        HTTP, and a silence measured in seconds cannot be watched at that price.
        """
        while self.active:
            try:
                self.floor.tick()
                # settings change mid-call, and the bot applies some of them
                await self.channel.announce_manners()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.error(f"Floor tick failed: {e}")
            await asyncio.sleep(0.5)

    async def _watch_transport(self) -> None:
        while self.active:
            try:
                await self.supervise_once()
                await self.check_solitude()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.error(f"Discord supervision failed: {e}")
            await asyncio.sleep(2)

    # --- transport (what PlatformSkill calls) -------------------------------

    async def send_text(self, channel_id: str, text: str,
                        reply_to: Optional[str] = None) -> bool:
        if reply_to:
            result = await self.transport.reply_message(channel_id, reply_to, text)
            if result.get("ok"):
                return True
            # the message may have been deleted: fall back to a plain send
        return bool((await self.transport.send_message(channel_id, text)).get("ok"))

    def not_a_channel(self, channel_id: str) -> str:
        if re.fullmatch(r"[0-9]+", channel_id):
            return ""
        return f"{channel_id!r} is not a discord channel: a channel id is a number"

    async def send_typing(self, channel_id: str) -> None:
        await self.transport.typing(channel_id)

    async def react(self, channel_id: str, message_id: str, emoji: str) -> bool:
        return bool((await self.transport.react_message(channel_id, message_id, emoji)).get("ok"))

    async def send_dm(self, native_id: str, text: str) -> Optional[str]:
        """A discord DM lives in its own channel, so the bot reports which one."""
        result = await self.transport.send_dm(str(native_id), text)
        if not result.get("ok"):
            logger.warning(f"Discord DM to {native_id} failed: {result.get('error')}")
            return None
        return str(result.get("channelId") or native_id)

    # --- senses (bot -> bus) -----------------------------------------------

    def _author(self, user: str, user_id: Optional[str]) -> Author:
        # native_id is the stable discord user id; display_name can change
        return self.build_author(user_id or user, user)

    def transcribed(self, user_id: Optional[str]) -> None:
        """A turn from the call is transcribed, perceived or not."""
        self.channel.transcribed(user_id)

    def perceive(self, transcript: str, user: str, meta: Optional[Dict[str, Any]] = None,
                 user_id: Optional[str] = None, whitelisted: bool = True,
                 listeners: Optional[int] = None,
                 guess: Optional[Guess] = None) -> Optional[Perception]:
        """One thing heard in the call. None when it was her own voice.

        With a `guess`, one they may not be done saying (see `foresee`).
        """
        # anybody in the call on speakers sends her back to herself, and the
        # transcriber has no way to know it was her. Deposited as a perception
        # she answers it, and the answer comes back too. See voice/echo.py
        if is_echo(transcript, self.channel.recent_texts()):
            logger.info(f"Ignored her own voice coming back from {user}: '{transcript}'")
            return None

        crowded = self.channel.crowded
        if crowded and transcript == UNINTELLIGIBLE:
            return None
        lately = bool(self.channel.recent_texts(within=THANKED_WITHIN_S))
        if is_phantom(transcript, answering_her=lately and not crowded):
            logger.info(f"Ignored words nobody said, from {user}: '{transcript}'")
            return None

        # `listeners` is how many humans are in the call with her. At one, every
        # word is said to her and the gate can stop rolling dice — the rule has
        # always been in attention/rules.py, nobody was ever setting the flag
        extra: Dict[str, Any] = {}
        if listeners is not None:
            extra["listeners"] = listeners
            extra["alone_with_speaker"] = listeners <= 1
        how = ", going on" if str(user_id) in self._half_told else ""
        if guess is None:
            self._half_told = self._half_told - {str(user_id)}
        p = Perception(
            kind=PerceptionKind.VOICE,
            surface=self.name,
            content=f"[{user}] (voice{how}): {transcript}",
            # same reasoning as the text path: a stranger in the room is heard,
            # just not loudly enough to pull her out of what she is doing
            salience=0.85 * (1.0 if whitelisted else STRANGER_DAMPING),
            meta={**(meta or {}), "user": user, "user_id": user_id,
                  "whitelisted": whitelisted, "window": self.call_window, **extra},
            author=self._author(user, user_id),
            guess=guess,
        )
        self.floor.heard()
        self.bus.put(p)
        return p

    @property
    def thinks_ahead(self) -> bool:
        skills = getattr(self.config, "skills", None) or {}
        return bool(skills.get("discord", {}).get("think_ahead", True))

    async def foresee(self, piece: str, user: str, user_id: Optional[str],
                      whitelisted: bool = True,
                      listeners: Optional[int] = None) -> Optional[Perception]:
        """Hands her a turn that is probably over, before the bot is sure it is.

        The hangover is there because a breath sounds like the end, and it costs
        half a second at every turn. Her thinking takes longer than that: started
        now, it is well on its way when the turn is confirmed, and is thrown away
        if they go on. None when there is nothing to guess.
        """
        if not self.thinks_ahead:
            return None
        text = await self.pieces.if_it_ends_here(piece)
        if not text:
            return None
        return self.perceive(text, user, user_id=user_id, whitelisted=whitelisted,
                             listeners=listeners, guess=Guess())

    def foreseen(self, user_id: Optional[str], right: bool) -> None:
        """What came of a guess she had something to do with.

        Right, it was the rest of whatever she had already been told. Wrong but
        already acted on, it is the first half of what comes next.
        """
        them = {str(user_id)}
        self._half_told = self._half_told - them if right else self._half_told | them

    def finished(self, user: str, user_id: Optional[str], whitelisted: bool,
                 listeners: Optional[int]) -> bool:
        """The turn she already heard the words of is over. False if it is not one."""
        if str(user_id) not in self._half_told:
            return False
        self.perceive("(stops there: that was all of it)", user, user_id=user_id,
                      whitelisted=whitelisted, listeners=listeners)
        return True

    async def offer_cut_in(self, piece: str, user: str, user_id: Optional[str],
                           whitelisted: bool = True, listeners: Optional[int] = None) -> bool:
        """Somebody is going on and on: she hears it so far, and may break in.

        A turn reaches her once it is over, so a person who does not stop was a
        person she could not interrupt. True when she was handed the words.
        """
        now = time.monotonic()
        since = None if self._offered_at is None else now - self._offered_at
        if not may_cut_in(talking_for_s=self.channel.talking_for(user_id),
                          manners=self.manners, since_last_s=since):
            return False
        if not self.pieces.going_on(piece) or getattr(self.expression, "is_speaking", False):
            return False
        previously, self._offered_at = self._offered_at, now
        text = await self.pieces.so_far(piece)
        if not text:
            self._offered_at = previously
            return False
        seconds = round(self.channel.talking_for(user_id))
        said = f"[{user}] (voice): {text}…"
        extra = {} if listeners is None else {
            "listeners": listeners, "alone_with_speaker": listeners <= 1}
        self._half_told = self._half_told | {str(user_id)}
        self.channel.offer(user_id)
        self.floor.heard()
        self.bus.put(Perception(
            kind=PerceptionKind.VOICE, surface=self.name,
            content=(f"{said}\n[{user} has been talking for {seconds}s and has NOT finished. "
                     "`speak` now talks over them. Do it if you have something that cannot "
                     "wait: you disagree, it is about you, you have the joke or the answer. "
                     "One short line. Otherwise `stay_silent`: the rest is coming.]"),
            salience=0.85 * (1.0 if whitelisted else STRANGER_DAMPING),
            meta={"user": user, "user_id": user_id, "whitelisted": whitelisted,
                  "window": 0.0, "partial": True, "keep_as": said, **extra},
            author=self._author(user, user_id),
        ))
        return True

    def perceive_text(self, text: str, *, author: Author, channel_id: Any,
                      message_id: Optional[str] = None, is_dm: bool = False,
                      mentions_self: bool = False, reply_to_self: bool = False,
                      salience: Optional[float] = None,
                      meta: Optional[Dict[str, Any]] = None) -> Perception:
        """Discord text, shaped the way discord text has to be.

        Same contract as every other platform — it took a different one for a
        long time, which meant nothing could hand a message to whichever surface
        it came from. What is discord's own is the body: the ids go *into the
        sentence* rather than only into the metadata, because acting on a
        message here means naming its channel back to a tool, and a stranger
        arrives quieter than someone she knows.
        """
        whitelisted = bool((meta or {}).get("whitelisted", True))
        kind = "dm" if is_dm else "text"
        quoted = (meta or {}).get("quoted", "")
        route = f"channel_id={channel_id}"
        if message_id:
            route += f", message_id={message_id}"
        if quoted:
            route += f", {quoted}"

        if salience is None:
            # a stranger is heard, just not loudly: she notices them without
            # them interrupting whatever she is doing. That is what lets the
            # roster promote someone over time instead of never seeing them
            salience = (0.9 if is_dm else 0.8) * (1.0 if whitelisted else STRANGER_DAMPING)

        stopped = self.interrupted_by(
            channel_id, addressed=is_dm or mentions_self or reply_to_self)
        p = Perception(
            kind=PerceptionKind.CHAT,
            surface=self.name,
            content=f"[{author.display_name}] (discord {kind}, {route}): {text}",
            salience=salience,
            meta={**(meta or {}), **stopped, "user": author.display_name,
                  "user_id": author.native_id,
                  "channel_id": str(channel_id), "message_id": message_id,
                  "is_dm": is_dm, "mentions_self": mentions_self,
                  "reply_to_self": reply_to_self, "whitelisted": whitelisted,
                  "conversation_key": self.conversation_key(channel_id)},
            author=author,
        )
        self.bus.put(p)
        return p

    # --- prompt context -----------------------------------------------------

    def live_state(self) -> Optional[str]:
        """Who is in the call and how it is going, as it stands right now."""
        if not self.active or not self.in_call or self.channel.listeners < 1:
            return None
        names = [n for n in self.channel.people.values() if n]
        count = self.channel.listeners
        listed = ", ".join(names[:NAMED]) + (" and others" if len(names) > NAMED else "")
        who = f": {listed}" if listed else ""
        lines = [f"[THE CALL] You are in a voice call with {count} "
                 f"{'person' if count == 1 else 'people'}{who}."]
        talking = [self.channel.people.get(u, "") for u in self.channel.talking]
        if any(talking):
            lines.append(f"Talking right now: {', '.join(n for n in talking if n)}.")
        quiet = self.channel.quiet_for()
        if quiet is None:
            lines.append("You have not said anything in here yet.")
        elif quiet >= 30:
            ago = f"{round(quiet)}s" if quiet < 90 else f"{round(quiet / 60)} min"
            lines.append(f"You last spoke {ago} ago.")
        if self.channel.crowded:
            lines.append(
                "Nobody in a group waits for your turn, and nobody has to: come in when you "
                "have something. Follow ONE thread, talk to one person about what they "
                "actually said, in a line or two. Do not answer everybody, do not sum up "
                "the conversation, and do not keep remarking that they are all talking at "
                "once. What is not for you and does not move you, let go by.")
        return " ".join(lines)

    @property
    def context_section(self) -> Optional[str]:
        if not self.active:
            return None
        return (
            "## DISCORD\n"
            "You are connected to Discord.\n"
            + (
                "- `speak` is your LIVE VOICE in a voice call.\n"
                if self._calls and (self.in_call or outlets.aloud(self.config)) else ""
            )
            + "- `discord_send_message` writes in a channel, `discord_send_dm` messages someone privately"
            + (
                ", `discord_list_voice_channels` to see where people are, `discord_join_voice` "
                "to go hang out, `discord_summon` to call someone in.\n"
                if self._calls else
                ". You do not join voice calls here: you only write.\n"
            )
            + (
                "- You are in a voice call right now. `discord_leave_voice` walks out of "
                "it, and that is yours to decide: you do not have to ask, and nobody has "
                "to dismiss you. Leave when you are bored, when you have had enough, or "
                "when you want to go do something else — say goodbye first if it would "
                "be rude not to.\n"
                if self.voice_channel else ""
            )
            + "- Several people talk in one channel: answer each of them with their own "
            "message, replying to the id of the one you are answering, "
            "so everybody sees who you are talking to.\n"
            "- When you write, every LINE becomes a separate message with a typing pause "
            "in between. One or two short lines are an answer; more is a monologue. "
            "Then wait for them to write back."
        )

    # --- tools (brain -> bot) ----------------------------------------------

    def tools(self) -> List[Tool]:
        if not self.active:
            return []
        tools = [
            Tool(
                "discord_list_voice_channels",
                "List the discord voice channels and who is currently in each. Use this to "
                "see where people are before deciding to join a call.",
                {"type": "object", "properties": {}, "required": []},
                self._tool_list_voice_channels,
            ),
            Tool(
                "discord_join_voice",
                "Join a specific discord voice channel by its id, to talk with the people in it.",
                {"type": "object", "properties": {"channel_id": {"type": "string"}},
                 "required": ["channel_id"]},
                self._tool_join_voice,
            ),
            Tool(
                "discord_send_message",
                "Write a text message in a discord channel (by channel id). Each LINE you "
                "write is sent as its own message, with a typing pause in between — so "
                "write like you text: short lines, one thought each.",
                {"type": "object", "properties": {
                    "channel_id": {"type": "string"}, "text": {"type": "string"}},
                 "required": ["channel_id", "text"]},
                self._tool_send_message,
                reaches=True,
            ),
            Tool(
                "discord_reply",
                "Reply to a specific discord message (by channel id + message id). Each LINE "
                "is sent as its own message; only the first one quotes theirs.",
                {"type": "object", "properties": {
                    "channel_id": {"type": "string"}, "message_id": {"type": "string"},
                    "text": {"type": "string"}},
                 "required": ["channel_id", "message_id", "text"]},
                self._tool_reply,
                reaches=True,
            ),
            Tool(
                "discord_react",
                "React to a discord message with a single emoji (by channel id + message id).",
                {"type": "object", "properties": {
                    "channel_id": {"type": "string"}, "message_id": {"type": "string"},
                    "emoji": {"type": "string"}},
                 "required": ["channel_id", "message_id", "emoji"]},
                self._tool_react,
                reaches=True,
            ),
            Tool(
                "discord_send_dm",
                "Send a private direct message to a discord user (by user id).",
                {"type": "object", "properties": {
                    "user_id": {"type": "string"}, "text": {"type": "string"}},
                 "required": ["user_id", "text"]},
                self._tool_send_dm,
                reaches=True,
            ),
            Tool(
                "discord_summon",
                "Call someone into a voice channel: DMs them an invite link to join you. "
                "A bot cannot ring, so this is how you 'call' a person.",
                {"type": "object", "properties": {
                    "user_id": {"type": "string"}, "channel_id": {"type": "string"},
                    "text": {"type": "string", "description": "optional extra line in the DM"}},
                 "required": ["user_id", "channel_id"]},
                self._tool_summon,
                reaches=True,
            ),
        ]

        if not self._calls:
            tools = [t for t in tools if t.name not in _CALL_TOOLS]

        # only while she is actually in one: an absent tool is a stronger
        # guarantee than a rule in the prompt, and it also stops her being
        # offered a door she is not standing at
        if self.voice_channel:
            tools.append(Tool(
                "discord_leave_voice",
                "Leave the voice call you are in. Yours to decide — you do not need "
                "anyone's permission and you do not owe an explanation. Say goodbye "
                "first if it would be rude not to.",
                {"type": "object", "properties": {
                    "reason": {"type": "string",
                               "description": "optional: why, for your own record"}},
                 "required": []},
                self._tool_leave_voice,
            ))
        return tools

    @staticmethod
    def _fmt(result: Dict[str, Any], ok_msg: str) -> str:
        if result.get("ok"):
            return ok_msg
        return f"FAILED: {result.get('error', 'unknown error')}"

    async def _tool_list_voice_channels(self) -> str:
        res = await self.transport.list_voice_channels()
        if not res.get("ok"):
            return self._fmt(res, "")
        channels = res.get("channels", [])
        if not channels:
            return "No voice channels visible (or nobody is in any)."
        return json.dumps(channels, ensure_ascii=False)

    async def _tool_join_voice(self, channel_id: str) -> str:
        if not self._calls:
            return "FAILED: voice calls are switched off."
        result = await self.transport.join_voice(channel_id)
        if result.get("ok"):
            self.voice_channel = str(channel_id)
            self._alone_since = None
        return self._fmt(result, f"Joined voice channel {channel_id}.")

    async def _tool_leave_voice(self, reason: str = "") -> str:
        result = await self.transport.leave_voice()
        if not result.get("ok"):
            # she is still in it: forgetting the channel here would leave her
            # sitting in a call she believes she walked out of
            return self._fmt(result, "")
        reason = (reason or "").strip()
        self._announce_departure(reason)
        self._forget_call()
        return f"Left the call — {reason}." if reason else "Left the call."

    def _announce_departure(self, reason: str) -> None:
        events = getattr(self, "events", None) or getattr(self.context, "event_manager", None)
        if events is None:
            return
        try:
            events.publish(
                EventCategory.SYSTEM, self.name,
                f"left the voice call{f' — {reason}' if reason else ''}",
                metadata={"reason": reason},
            )
        except Exception as e:
            logger.debug(f"Could not publish the departure: {e}")

    async def _tool_send_message(self, channel_id: str, text: str) -> str:
        sent = await self.deliver(channel_id, text)
        return sent.report("Sent")

    async def _tool_reply(self, channel_id: str, message_id: str, text: str) -> str:
        sent = await self.deliver(channel_id, text, reply_to=message_id)
        return sent.report("Replied")

    async def _tool_react(self, channel_id: str, message_id: str, emoji: str) -> str:
        return self._fmt(await self.transport.react_message(channel_id, message_id, emoji), "Reacted.")

    async def _tool_send_dm(self, user_id: str, text: str) -> str:
        return self._fmt(await self.transport.send_dm(user_id, text), "DM sent.")

    async def _tool_summon(self, user_id: str, channel_id: str, text: str = "") -> str:
        return self._fmt(await self.transport.summon(user_id, channel_id, text or None),
                         f"Summoned user {user_id} to {channel_id}.")
