import asyncio
import re
import time
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Set, Tuple

from src.core.agent.tools import Tool, ToolRegistry
from src.core.attention.rules import NEARBY_BLOCKS
from src.core.mind.routing import DASHBOARD, conversation_key, is_stage
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.persona import persona_of
from src.core.skills.base import Picture, Skill
from src.core.skills.minecraft.chat import GameChat
from src.core.skills.minecraft.client import MinecraftClient
from src.core.skills.minecraft.goals import Goals
from src.core.skills.minecraft.hurts import cause_id as hurt_cause
from src.core.skills.minecraft.hurts import death_cause
from src.core.skills.minecraft.hurts import describe as describe_hurt
from src.core.skills.minecraft.people import People, find
from src.core.skills.minecraft.places import Places, server_of
from src.core.skills.minecraft.state import count_items, render_state
from src.core.skills.minecraft.tools import COMMAND_TOOL, DEFAULT_TIMEOUT, GAME_CHAT, build_minecraft_tools
from src.utils.logger import get_logger
from src.utils.prompts import prompt_for
from src.utils.text_match import contains_any_word_fuzzy

logger = get_logger("bea.skills.minecraft")

# how long she may stand around doing nothing in the game before she is told.
# 0 turns the nudge off.
IDLE_NUDGE_SECONDS = 30.0

# the shortest gap between two words asked of her while a long action runs,
# and only when something changed in it. 0 turns it off.
COMMENTARY_SECONDS = 20.0

# how long something the game did on its own (eating, getting unstuck) stays in
# her frame: long enough to be seen by the next turn, short enough to be news
REFLEX_MEMORY_SECONDS = 60.0

# how long her hands stay empty before she goes back to whoever she is with
RETURN_SECONDS = 4.0

# after failing to get back to them, the wait before trying again
RETURN_RETRY_SECONDS = 10.0

# the shortest gap between two glances at somebody who wrote to her or hit her
GLANCE_SECONDS = 1.0

# between two looks at her screen, when she can see
VISION_SECONDS = 10.0

# a look older than this many intervals is of a place she has left
VISION_STALE = 3

# the reflexes worth a turn of their own: being in a fight, having died
_LOUD_REFLEXES = ("defend", "respawn")

# the most one clipped line carries into her frame
LINE_LIMIT = 220

# how long after somebody last spoke to her a line of theirs is still taken as
# meant for her: the game has no "reply", so going on talking is the reply
TALKING_WITH_SECONDS = 90.0

# how a vanilla client renders a whisper, in the languages it is likely played in.
# The mod says so outright when it is new enough; this is for the jars that do not
_WHISPER = (
    re.compile(r"^(?P<name>\S+) whispers to you: (?P<text>.*)$", re.S),
    re.compile(r"^(?P<name>\S+) ti sussurra: (?P<text>.*)$", re.S),
)

# where a perception comes from when it is about the game she is in
_GAME_SURFACES = ("game:mc", "chat:mc")

# ways of only talking: the turn that exists to make her move does not open with one
_TALKING = {"speak", "mc_chat", "send_message"}

# measured live: three game turns in a row were one `speak` each ("let me just
# start punching some birch logs"), and a spoken turn is over, so nothing moved
_EMPTY_HANDS = (
    "[Nothing is happening in Minecraft: your hands are empty, and this turn only "
    "talked. Do what you said — call the game action now. Don't say it again. If you "
    "really choose to stand there, stay_silent.]"
)


@dataclass
class Doing:
    """One action of hers in progress: what, since when, and how it is going."""

    name: str
    args: Dict[str, Any]
    started: float = field(default_factory=time.time)
    progress: str = ""

    def describe(self) -> str:
        shown = ", ".join(f"{k}={v}" for k, v in self.args.items() if not isinstance(v, (dict, list)))
        return f"{self.name}({shown})"


class MinecraftSurface(Skill):
    """Minecraft, lived in: the game's senses in, the game's tools out.

    She plays it herself. The tools are hers the way `send_message` is: an
    action that takes time runs beside her and comes back as what happened,
    and everything she reads about the game is about her.
    """

    name = "game:mc"
    skill_name = "minecraft"

    def initialize(self) -> None:
        persona = persona_of(self.config)
        self._rules = persona.fill(
            prompt_for(self.skill_config, "system_prompt", "data/prompts/minecraft.md"))
        self.client: Optional[MinecraftClient] = None
        self.places: Optional[Places] = None
        self.goals: Optional[Goals] = None
        self._saving: set = set()
        self._registry: Optional[ToolRegistry] = None
        self._poll_task: Optional[asyncio.Task] = None
        self.doing: Optional[Doing] = None
        # the last thing her hands finished, for the dashboard
        self._last: str = ""
        self._idle_since: float = time.time()
        self._last_nudge: float = 0.0
        self._last_commentary: float = 0.0
        # what the last word asked of her was about: the same again is not news
        self._said_about: Optional[Tuple] = None
        self._reflexes: List[Tuple[float, str]] = []
        self.people = People()
        # uuid -> name of every player seen on this run: whoever left is no longer listed
        # anywhere, and a leave read "8dbe006b left the server"
        self._player_names: Dict[str, str] = {}
        # who she is with: she follows them, and goes back to them after anything else
        self.companion: Optional[str] = None
        # whether the mod is walking after them right now
        self._following = False
        self._returning: Optional[asyncio.Task] = None
        self._last_return: float = 0.0
        self._last_glance: float = 0.0
        self._look_task: Optional[asyncio.Task] = None
        # the newest look at her screen: (when, base64 image). Only ever the newest
        self._look: Optional[Tuple[float, str]] = None
        # set when the model refuses images, until she is switched off and on again
        self._blind = False
        # her hands on the keyboard: lines typed out one by one, stopped by an answer
        self.chat: Optional[GameChat] = None
        # who spoke to her lately, by uuid: a line of theirs is an answer to her
        self._talking_with: Dict[str, float] = {}

    @property
    def skill_config(self) -> dict:
        return self.config.skills.get("minecraft", {})

    async def start(self) -> None:
        if not self.enabled:
            logger.info("MinecraftSurface inactive (minecraft skill disabled).")
            return
        url = self.skill_config.get("server_url", "ws://127.0.0.1:8080")
        loop = asyncio.get_running_loop()
        self.client = MinecraftClient(url, loop, on_event=self._on_mod_event)
        self.places = await asyncio.to_thread(Places)
        self.goals = await asyncio.to_thread(Goals)
        self.chat = GameChat(self._type_line, on_lost=self._chat_lost)
        self._registry = build_minecraft_tools(
            self.client, build_scripts=bool(self.skill_config.get("build_scripts", True)),
            places=self.places, goals=self.goals, commands=self._commands_allowed,
            chat=self.chat)
        self.client.connect()
        self.active = True
        self._idle_since = time.time()
        self._blind = False
        self._poll_task = asyncio.create_task(self._perceive_loop())
        self._look_task = asyncio.create_task(self._look_loop())
        logger.info("MinecraftSurface started.")

    async def stop(self) -> None:
        self.active = False
        if self._poll_task:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None
        if self._look_task:
            self._look_task.cancel()
            self._look_task = None
        self._look = None
        if self.chat is not None:
            self.chat.close()
            self.chat = None
        self._talking_with.clear()
        if self.client:
            self.client.stop()
            self.client = None
        self._registry = None
        self.doing = None
        self._part_ways()
        logger.info("MinecraftSurface stopped.")

    async def _perceive_loop(self) -> None:
        """Streams game events onto the bus.

        The periodic snapshot is marked `noise`: the state is always in
        live_state, so only real events (interrupts, deaths) wake the mind.
        """
        if self.client is None:
            return
        await self.client.wait_until_ready()
        self._joined()
        while self.active and self.client is not None:
            await self.client.wait_for_event_or_timeout(10.0)
            if self.client is None:
                break
            events = self.client.drain_events()
            if not events:
                nudge = self._nudge()
                if nudge:
                    self.bus.put(nudge)
                else:
                    # nothing happened: don't pay to serialize 700 lidar blocks
                    self.bus.put(Perception(PerceptionKind.GAME, self.name, "(still playing)",
                                            salience=0.15, meta={"noise": True}))
                continue
            # declared in meta so the gate never has to guess from salience
            interrupted = any(e.startswith("INTERRUPTED") for e in events)
            self.bus.put(Perception(
                PerceptionKind.GAME, self.name, self._snapshot(events),
                salience=0.95 if interrupted else 0.9,
                meta={"event": "interrupted"} if interrupted else {},
            ))

    # --- her eyes ---------------------------------------------------------------

    @property
    def _sees(self) -> bool:
        return bool(self.skill_config.get("vision", False)) and not self._blind

    @property
    def _look_every(self) -> float:
        try:
            return max(2.0, float(self.skill_config.get("vision_seconds", VISION_SECONDS)))
        except (TypeError, ValueError):
            return VISION_SECONDS

    async def _look_loop(self) -> None:
        """Keeps the newest look at her screen, for whichever turn comes next."""
        while self.active:
            try:
                if self._sees and self.client is not None and self.client.is_connected:
                    image = await self.client.screenshot()
                    if image:
                        self._look = (time.time(), image)
                elif not self._sees:
                    self._look = None
            except Exception as e:
                logger.warning(f"Could not look at the game: {e}")
            # read every time: the switch and the pace change while she plays
            await asyncio.sleep(self._look_every if self._sees else 2.0)

    def picture(self, batch) -> Optional[Picture]:
        """Her newest look at the game, for a turn taken while she plays.

        Anybody she is with may ask about it, so a word said out loud, or one from
        the owner's chat, counts as much as one typed in the game; a message on
        telegram does not.
        """
        if not self.active or not self._sees or self._look is None:
            return None
        if not any(is_stage(p) or conversation_key(p) == DASHBOARD for p in batch):
            return None
        at, image = self._look
        age = time.time() - at
        if age > self._look_every * VISION_STALE:
            return None
        kind = "png" if image.startswith("iVBOR") else "jpeg"
        return Picture(
            caption=f"[What you see in Minecraft, {age:.0f}s ago, through your own eyes. It is there "
                    "for you to use: nobody asked you to describe it.]",
            url=f"data:image/{kind};base64,{image}")

    def went_blind(self) -> None:
        if self._blind or not self._sees:
            return
        self._blind = True
        self._look = None
        logger.warning("Minecraft vision is off: the model does not accept images.")

    def _joined(self) -> None:
        self.bus.put(Perception(PerceptionKind.GAME, self.name,
                                "You are in Minecraft now: the world is loaded around you.",
                                salience=0.4, meta={"first_state": True}))

    # --- the two silences worth breaking --------------------------------------

    def _nudge(self) -> Optional[Perception]:
        """Standing around, or deep in something long: the two times a word is asked of her."""
        if self.doing is not None:
            return self._working_nudge(self.doing)
        return self._idle_nudge()

    def _working_nudge(self, doing: Doing) -> Optional[Perception]:
        """A long action with something new in it since she last said a word.

        Measured on a real session: while one find_block ran for two minutes she
        was asked to comment five times on the same stale line, and filled every
        one of them with nothing. Time passing is not news; a change is.
        """
        every = float(self.skill_config.get("commentary_seconds", COMMENTARY_SECONDS))
        if every <= 0 or not self._can_be_heard:
            return None
        now = time.time()
        if now - max(doing.started, self._last_commentary) < every:
            return None
        about = self._about(doing)
        if about == self._said_about:
            return None
        self._last_commentary = now
        self._said_about = about
        return self._word(asked=False)

    @property
    def _can_be_heard(self) -> bool:
        """A word nobody can hear is tokens spent on nothing."""
        return getattr(self.expression, "voice_route", "local") is not None

    def _about(self, doing: Doing) -> Tuple:
        """What a word about this action would be about: the action, how far, what she carries."""
        carried = tuple(sorted(count_items(self._latest_state()).items()))
        return (id(doing), doing.progress, carried)

    def _idle_nudge(self) -> Optional[Perception]:
        """She is standing in a field. With a plan she has somewhere to start; without one, still a game."""
        every = float(self.skill_config.get("idle_nudge_seconds", IDLE_NUDGE_SECONDS))
        if every <= 0 or self.doing is not None:
            return None
        if self._following:
            # being with somebody is doing something: a word on it now and then is enough
            every *= 4
        now = time.time()
        if now - max(self._idle_since, self._last_nudge) < every:
            return None
        self._last_nudge = now
        idle = round(now - self._idle_since)
        pending = self._pending_objectives()
        todo = ""
        goal = self._goal()
        if goal:
            todo = f" Your goal: {goal}."
        if pending:
            todo += " Today's plan still has: " + "; ".join(
                f"#{o.id} {o.text}" for o in pending[:3]) + "."
        return Perception(
            PerceptionKind.GAME, self.name,
            (f"You have been following {self.companion} around for a while.{todo} Do something "
             f"with them, or say something to them." if self._following else
             f"You have been standing around in Minecraft doing nothing for {idle}s.{todo} "
             f"It is your game: do something now, and talk about it after."),
            salience=0.8,
            # declared: a nudge the gate filters out is a player left standing
            meta={"addressed": "idle-in-game", "event": "idle_in_game", "poke": True},
        )

    def ask_for_a_word(self) -> bool:
        """The owner pressing "what are you doing?" on the dashboard."""
        if not self.active or self.client is None:
            return False
        self._last_commentary = time.time()
        self.bus.put(self._word(asked=True))
        return True

    def _word(self, asked: bool) -> Perception:
        """What she is up to, and a request for words rather than a decision."""
        doing = self.doing
        if doing is None:
            lines = ["You are standing still in Minecraft, not doing anything."]
        else:
            lines = [f"You have been at {doing.describe()} for "
                     f"{round(time.time() - doing.started)}s."]
            if doing.progress:
                lines.append(f"Last you heard: {doing.progress}.")
            carried = self._carried_line()
            if carried:
                lines.append(carried)
        lines.append("Someone watching just asked what you are up to. Tell them." if asked else
                     "Say something about it if there is something to say; staying quiet is fine too.")
        return Perception(
            PerceptionKind.GAME, self.name, " ".join(lines), salience=0.5,
            # declared: a question from the dashboard the gate drops is a button that does nothing
            meta={"addressed": "game-word", "event": "game_word", "poke": not asked},
        )

    def _carried_line(self) -> str:
        carried = count_items(self._latest_state())
        if not carried:
            return ""
        top = sorted(carried.items(), key=lambda kv: -kv[1])[:6]
        return "You are carrying " + ", ".join(f"{n} {k}" for k, n in top) + "."

    def _pending_objectives(self) -> list:
        plan = getattr(getattr(self.context, "memory", None), "plan", None)
        if plan is None:
            return []
        try:
            return plan.open()
        except Exception as e:
            logger.error(f"Could not read the stream plan: {e}")
            return []

    # --- the senses -------------------------------------------------------------

    def _on_mod_event(self, kind: str, data: dict) -> None:
        """Typed packets from the mod. Called on the event loop thread."""
        if kind == "chat":
            self._on_chat(data)
        elif kind == "player_event":
            self._on_player_event(data)
        elif kind == "combat":
            self._on_combat(data)
        elif kind == "death_event":
            self._on_death(data)
        elif kind == "auto_action":
            self._on_auto_action(data)
        elif kind == "reflex":
            self._on_reflex(data)
        elif kind == "progress":
            self._on_progress(data)
        elif kind == "activity":
            self._on_activity(data)
        elif kind == "state":
            self._on_state(data)
        elif kind == "connection_lost":
            self._following = False

    def _on_state(self, state: dict) -> None:
        """Once a second: where everybody is, and whether to go back to somebody."""
        self.people.update(state)
        self._learn_names(state)
        if self._should_return(state):
            self._last_return = time.time()
            self._returning = asyncio.get_running_loop().create_task(self._return())

    # --- being with somebody ----------------------------------------------------

    def _should_return(self, state: dict) -> bool:
        """Nothing in her hands, and the one she is with is in sight and not being followed."""
        if self.companion is None or self._following or self.doing is not None:
            return False
        if self._returning is not None and not self._returning.done():
            return False
        now = time.time()
        if now - self._idle_since < RETURN_SECONDS or now - self._last_return < RETURN_RETRY_SECONDS:
            return False
        return find(state, self.companion) is not None

    async def _return(self) -> None:
        """Back to whoever she is with, without being told and without a model call."""
        who, client = self.companion, self.client
        if who is None or client is None:
            return
        result = str(await client.execute("follow_player", {"name": who}))
        if self.companion == who and self.doing is None:
            self._following = result.startswith("SUCCESS")

    def _following_already(self, who: str) -> bool:
        """Already on the heels of this very player, with nothing else in her hands."""
        return (self._following and self.doing is None and bool(who) and self.companion is not None
                and who.strip().lower() == self.companion.lower())

    def _part_ways(self) -> None:
        self.companion = None
        self._following = False
        if self._returning is not None:
            self._returning.cancel()
            self._returning = None

    def _glance_at(self, who: str) -> None:
        """Turns to somebody at once: a model call would have her turn seconds late."""
        now = time.time()
        if (not who or self.client is None or now - self._last_glance < GLANCE_SECONDS
                or find(self._latest_state(), who) is None):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._last_glance = now
        task = loop.create_task(self.client.execute("look_at", {"player": who}))
        self._saving.add(task)
        task.add_done_callback(self._saving.discard)

    def _on_chat(self, data: dict) -> None:
        """Someone talked in game.

        The whole social stack (roster, person cards, attention) is keyed on
        `Author`, so building one here is what switches it on in Minecraft.

        Read the way telegram reads a message: whether it is meant for her (a
        whisper, her name, standing next to her, or somebody going on with a
        conversation she is in) is worked out here, and a line meant for her
        stops whatever she was still typing. She is told which of her lines
        never went out, in the same turn.
        """
        text = str(data.get("text", "")).strip()
        if not text:
            return

        author_data = data.get("author") or {}
        uuid = str(author_data.get("uuid", "") or "")
        name = str(author_data.get("name", "") or "") or (self._name_of(uuid) if uuid else "")

        if data.get("kind") == "system" or not uuid:
            # server lines: joins, deaths, /me. Nobody said them TO her.
            self.bus.put(Perception(
                PerceptionKind.CHAT, "chat:mc", f"(server) {text}", salience=0.3,
                # never what closes a batch early: a player may still be typing
                meta={"conversation_key": "stage", "system": True, "patient": True},
            ))
            return

        if uuid == self._self_uuid():
            return  # her own message coming back
        self._remember_name(uuid, name)

        self._glance_at(name)
        whisper, said = self._whispered(data, text, name)
        distance = data.get("distance")
        distance = float(distance) if distance not in (None, -1) else None
        # her own names the gate finds by itself; the account she plays on it is told
        named = self._named(said)
        mentions = not named and self._mentions_account(said)
        named = named or mentions
        nearby = distance is not None and distance <= NEARBY_BLOCKS
        now = time.time()
        going_on = now - self._talking_with.get(uuid, 0.0) < TALKING_WITH_SECONDS
        addressed = whisper or named or nearby
        if addressed:
            self._talking_with[uuid] = now
        stopped = self._interrupted_by(addressed or going_on)
        where = "whispering to you, in game" if whisper else "in game"
        self.bus.put(Perception(
            kind=PerceptionKind.CHAT,
            surface="chat:mc",
            content=f"[{name}] ({where}): {said}",
            salience=0.9 if whisper else 0.7,
            meta={
                **stopped,
                "uuid": uuid, "whisper": whisper, "mentions_self": mentions,
                "distance": distance,
                # the room she is standing in: she may answer out loud AND in chat
                "conversation_key": "stage", "room": GAME_CHAT,
            },
            author=Author(platform="minecraft", native_id=uuid, display_name=name or uuid[:8]),
        ))

    def _interrupted_by(self, addressed: bool) -> Dict[str, Any]:
        """Somebody wrote to her while she was still typing: she stops.

        Only a line meant for her: two players talking between themselves
        would otherwise cut every answer of hers short.
        """
        if not addressed or self.chat is None:
            return {}
        unsent = self.chat.stop()
        return {"unsent": unsent} if unsent else {}

    def _whispered(self, data: dict, text: str, name: str) -> Tuple[bool, str]:
        """Whether this was whispered to her, and what was said without the frame around it."""
        for pattern in _WHISPER:
            match = pattern.match(text)
            if match and match.group("name").lower() == (name or "").lower():
                return True, match.group("text").strip() or text
        return bool(data.get("whisper")), text

    def _mentions_account(self, text: str) -> bool:
        """The name of the account she plays on, which need not be any of hers."""
        me = str(((self._latest_state() or {}).get("player") or {}).get("name") or "").lower()
        low = (text or "").lower()
        return bool(me) and (f"@{me}" in low or contains_any_word_fuzzy(low, [me]))

    def _named(self, text: str) -> bool:
        """One of her own names in it, a typo included."""
        words = list(persona_of(self.config).trigger_words)
        return bool(words) and contains_any_word_fuzzy((text or "").lower(), words)

    def _type_line(self, line: str):
        """One line into the game chat, through whichever client is connected now."""
        client = self.client
        if client is None:
            async def gone() -> str:
                return "FAILED: not connected to the game; nothing was sent."
            return gone()
        return client.execute("chat", {"message": line}, timeout=DEFAULT_TIMEOUT)

    def _chat_lost(self, lines: List[str], why: str) -> None:
        """Lines `mc_chat` told her were on their way, and that never got there."""
        self.bus.put(Perception(
            PerceptionKind.ACTION, self.name,
            f"[mc_chat] result: {why}\nThese lines of yours did not reach the game chat: "
            f"\"{' / '.join(lines)}\". Do not talk as if they had read them.",
            salience=0.7,
        ))

    def _learn_names(self, state: dict) -> None:
        """Every player the state names, by uuid: the tab list, the people near, old jars' entities."""
        listed = list(state.get("players_online") or []) + list(state.get("people") or [])
        listed += [e for e in state.get("entities") or [] if isinstance(e, dict) and e.get("is_player")]
        for p in listed:
            if isinstance(p, dict):
                self._remember_name(str(p.get("uuid", "") or ""), str(p.get("name", "") or ""))

    def _remember_name(self, uuid: str, name: str) -> None:
        if uuid and name.strip():
            self._player_names[uuid] = name.strip()

    def _name_of(self, uuid: str) -> str:
        """The name a uuid went by, from what she has seen; empty when she never saw it."""
        if uuid in self._player_names:
            return self._player_names[uuid]
        self._learn_names(self._latest_state() or {})
        return self._player_names.get(uuid, "")

    def _on_player_event(self, data: dict) -> None:
        player = data.get("player") or {}
        uuid = str(player.get("uuid", "") or "")
        if not uuid or uuid == self._self_uuid():
            return
        name = str(player.get("name", "") or "").strip()
        if name:
            self._remember_name(uuid, name)
        else:
            # a mod older than 3.2 sends a leave without the name
            name = self._name_of(uuid)
        event = data.get("event", "join")
        who = name or "A player whose name you never saw"
        self.bus.put(Perception(
            PerceptionKind.CHAT, "chat:mc",
            f"{who} {'joined' if event == 'join' else 'left'} the server.",
            salience=0.5,
            meta={"uuid": uuid, "event": f"player_{event}", "conversation_key": "stage",
                  "patient": True},
            author=Author(platform="minecraft", native_id=uuid, display_name=name or uuid[:8]),
        ))

    def _on_combat(self, data: dict) -> None:
        """Being hit. By a person it is a social event, not a number going down.

        The line says what the game says hurt her, and nothing else: a fall
        with somebody nearby is a fall, and a drop the game never explains is
        said to be unexplained, so she has nothing to guess.
        """
        source = str(data.get("source", "environment"))
        by = data.get("by") or {}
        health = data.get("health")

        author = None
        if source == "player":
            name = str(by.get("name", "someone"))
            self._glance_at(name)
            author = Author(platform="minecraft", native_id=str(by.get("uuid", name)),
                            display_name=name)

        self.bus.put(Perception(
            PerceptionKind.GAME, "game:mc", describe_hurt(data),
            salience=0.95 if source == "player" else 0.8,
            meta={"event": "hurt", "source": source, "health": health,
                  "cause": hurt_cause(data) or None},
            author=author,
        ))

    def _on_death(self, data: dict) -> None:
        details = data.get("details") or {}
        pos = details.get("death_pos") or {}
        lost = details.get("lost_items") or []
        kept = self._remember_death(pos, str(details.get("dimension") or "minecraft:overworld"),
                                    str(details.get("cause") or ""), [str(i) for i in lost])

        where = ""
        if pos.get("x") is not None:
            where = f" at ({pos.get('x', 0):.0f}, {pos.get('y', 0):.0f}, {pos.get('z', 0):.0f})"
        lines = [f"YOU DIED{where}. Cause: {details.get('cause', 'unknown')}."]
        screen = death_cause(details)
        if screen:
            lines.append(f"The death screen said: {screen}")
        if lost:
            lines.append("You dropped: " + ", ".join(str(i) for i in lost[:10]))
        if kept:
            lines.append(f"You remember the spot as {kept}; your earlier deaths are still listed with your places.")
        lines.append("You respawned.")

        self.bus.put(Perception(
            PerceptionKind.GAME, "game:mc", "\n".join(lines), salience=1.0,
            meta={"event": "death", "cause": details.get("cause", "unknown")},
        ))

    def _on_auto_action(self, data: dict) -> None:
        event = data.get("event") or {}
        self.bus.put(Perception(
            PerceptionKind.GAME, "game:mc",
            f"You are fighting back against {event.get('attacker', 'something')}.",
            salience=0.85, meta={"event": "hurt", "source": "mob"},
        ))

    def _on_reflex(self, data: dict) -> None:
        """Something the game had her do on its own: eat, fight back, get unstuck.

        A fight and a death are hers to react to now; the rest she only needs to
        know about the next time she looks, so it waits in her frame.
        """
        reflex = str(data.get("reflex") or "reflex")
        message = " ".join(str(data.get("message") or "").split())
        if not message:
            return
        now = time.time()
        self._reflexes = [(at, line) for at, line in self._reflexes
                          if now - at < REFLEX_MEMORY_SECONDS][-7:]
        self._reflexes.append((now, _clip(message)))
        if reflex in _LOUD_REFLEXES and data.get("event") == "started":
            self.bus.put(Perception(
                PerceptionKind.GAME, self.name, f"On reflex: {message}.", salience=0.85,
                meta={"event": "reflex", "reflex": reflex},
            ))

    def _on_progress(self, data: dict) -> None:
        """A long action saying how far it has got (a build, cell by cell)."""
        message = " ".join(str(data.get("message") or "").split())
        if self.doing is not None and message:
            self.doing.progress = _clip(message)

    def _on_activity(self, data: dict) -> None:
        """Something answered when it started, following someone, has ended on its own."""
        if data.get("action") == "follow_player":
            self._following = False
        if data.get("result") == "INTERRUPTED":
            return  # she replaced it or stopped it: she knows
        action = str(data.get("action") or "activity").replace("_", " ")
        message = " ".join(str(data.get("message") or "").split())
        if not message:
            return
        self.bus.put(Perception(
            PerceptionKind.GAME, self.name, f"You stopped {action}: {message}.", salience=0.6,
            meta={"event": "activity_ended", "patient": True},
        ))

    def _self_uuid(self) -> str:
        player = (self._latest_state() or {}).get("player") or {}
        return str(player.get("uuid", "") or "")

    def _snapshot(self, events: Optional[List[str]] = None) -> str:
        parts = []
        if events:
            parts.append("EVENTS:\n" + "\n".join(events))
        parts.append("GAME STATE:\n" + render_state(self._latest_state()))
        return "\n\n".join(parts)

    def _latest_state(self) -> dict:
        return self.client.latest_state if self.client is not None else {}

    def _places_line(self) -> str:
        if self.places is None:
            return ""
        state = self._latest_state() or {}
        pos = (state.get("player") or {}).get("position") or {}
        here = (float(pos["x"]), float(pos["y"]), float(pos["z"])) if {"x", "y", "z"} <= set(pos) else None
        dimension = str((state.get("world") or {}).get("dimension") or "minecraft:overworld")
        return self.places.render(server_of(state), here, dimension)

    def _goal(self) -> str:
        return self.goals.render(server_of(self._latest_state())) if self.goals is not None else ""

    def _remember_death(self, pos: dict, dimension: str, cause: str = "", lost: Optional[List[str]] = None) -> str:
        """Where she died, kept with the deaths before it: what she dropped is lying there.
        Returns the name it is kept under, empty when it could not be."""
        if self.places is None or not {"x", "y", "z"} <= set(pos):
            return ""
        name = self.places.died(server_of(self._latest_state()), float(pos["x"]), float(pos["y"]),
                                float(pos["z"]), dimension=dimension, cause=cause, lost=lost)
        task = asyncio.get_running_loop().create_task(self.places.save())
        # a task nobody holds can be collected before it runs
        self._saving.add(task)
        task.add_done_callback(self._saving.discard)
        return name

    @property
    def context_section(self) -> Optional[str]:
        return self._rules or None

    # --- her hands ---------------------------------------------------------------

    def tools(self) -> List[Tool]:
        if not self.active or self.client is None or self._registry is None:
            return []
        # read on every turn, so the dashboard switch takes effect without a restart
        commands = self._commands_allowed()
        return [self._tracked(t) if t.long_running else
                self._parting(t) if t.frees_hands else t for t in self._registry.tools()
                if commands or t.name != COMMAND_TOOL]

    def _commands_allowed(self) -> bool:
        return bool(self.skill_config.get("chat_commands", False))

    def _parting(self, tool: Tool) -> Tool:
        """Stopping is also leaving whoever she was following, or she would walk right back."""
        async def handler(**kwargs):
            self._part_ways()
            result = tool.handler(**kwargs)
            return await result if asyncio.iscoroutine(result) else result
        return replace(tool, handler=handler)

    def _tracked(self, tool: Tool) -> Tool:
        """The same tool, with what she is in the middle of kept for her frame."""
        async def handler(**kwargs):
            if tool.name == "follow_player" and self._following_already(str(kwargs.get("name") or "")):
                # asked again, the mod used to start the following over: nothing to do
                return (f"SUCCESS: you are already following {self.companion}; nothing changed. "
                        "stop_moving to part ways.")
            doing = Doing(tool.name, dict(kwargs))
            self.doing = doing
            # the body has one thing to do: anything else ends the following
            self._following = False
            # what it is like when she starts is the baseline a word has to beat
            self._said_about = self._about(doing)
            try:
                result = tool.handler(**kwargs)
                if asyncio.iscoroutine(result):
                    result = await result
                self._last = f"{tool.name}: {_clip(str(result))}"
                if tool.name == "follow_player" and str(result).startswith("SUCCESS"):
                    self.companion = str(kwargs.get("name") or "") or None
                    self._following = self.companion is not None
                return result
            finally:
                # a newer action may already hold her hands: only this one's own end clears it
                if self.doing is doing:
                    self.doing = None
                    self._idle_since = time.time()
        return replace(tool, handler=handler, surface=tool.surface or self.name)

    def held_back(self, batch) -> Set[str]:
        """Told she is standing around, she acts first and talks after.

        Given her voice as well she spends the turn saying what she is about to do.
        """
        if not self.active or self.doing is not None or self._following or not batch:
            return set()
        idle = all((p.meta or {}).get("event") == "idle_in_game" for p in batch)
        return set(_TALKING) if idle else set()

    def left_undone(self, batch, acted) -> Optional[str]:
        """A turn about the game that is ending with nothing in her hands.

        Every other world is answered by a reply. This one is answered by
        playing: without this the turn ends on the line where she says she will.
        """
        if not self.active or self.client is None or self._registry is None:
            return None
        if self.doing is not None or self._following:
            return None
        if not any(getattr(p, "surface", "") in _GAME_SURFACES for p in batch):
            return None
        hands = {t.name for t in self._registry.tools() if t.long_running}
        for call in acted:
            if call.get("tool") in hands and not str(call.get("result", "")).startswith(
                    ("ERROR", "FAILED")):
                return None
        return _EMPTY_HANDS

    async def stop_doing(self) -> Optional[str]:
        """The dashboard putting her hands down. None when she is not in the game."""
        if self.client is None or not self.active:
            return None
        self._part_ways()
        return await self.client.execute("stop_moving", {})

    def snapshot(self) -> Dict[str, Any]:
        """What she is doing in the game, for the dashboard."""
        connected = bool(self.client is not None and self.client.is_connected)
        doing = self.doing
        return {
            "active": bool(self.active),
            "connected": connected,
            "mod_version": self.client.mod_version if self.client else "",
            "doing": doing.describe() if doing else "",
            "elapsed": round(time.time() - doing.started, 1) if doing else 0.0,
            "progress": doing.progress if doing else "",
            "last": self._last,
        }

    def live_state(self) -> Optional[str]:
        """Where she is and what her hands are on, in every frame she thinks in."""
        if not self.active:
            return None
        lines = []
        doing = self.doing
        if doing is not None:
            lines.append(f"- you are doing: {doing.describe()}, "
                         f"{round(time.time() - doing.started)}s so far")
            if doing.progress:
                lines.append(f"  last you heard: {doing.progress}")
        elif self._following:
            lines.append(f"- you are with {self.companion}, following them around")
        else:
            lines.append("- you are not doing anything right now")
        if self.companion and not self._following:
            lines.append(f"- you are with {self.companion}: you go back to them once your hands are free")
        lines.extend(self.people.lines(self._latest_state()))
        now = time.time()
        recent = [line for at, line in self._reflexes if now - at < REFLEX_MEMORY_SECONDS]
        if recent:
            lines.append("- on reflex, just now: " + "; ".join(recent))
        state = render_state(self._latest_state())
        if state:
            lines.append(state)
        goal = self._goal()
        lines.append(f"- your goal here: {goal}" if goal else
                     "- you have no goal here yet: pick one with set_goal")
        places = self._places_line()
        if places:
            lines.append(f"- places you remember: {places}")
        return "IN MINECRAFT (right now):\n" + "\n".join(lines)


def _clip(text: str, limit: int = LINE_LIMIT) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
