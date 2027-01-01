import asyncio
import threading
import time
from contextlib import contextmanager, suppress
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from src.core import presets, usage
from src.core.affect.state import AffectState
from src.core.agent.registry import BACKGROUND, LiveRole, ModelRegistry, mind_of
from src.core.attention import Attention
from src.core.config import BrainConfig
from src.core.consciousness import Consciousness
from src.core.days import day_to_resume
from src.core.events import EventCategory, EventManager
from src.core.expression import Expression, outlets
from src.core.expression.picker import clip_picker, mood_picker
from src.core.memory.models import ModelChange
from src.core.memory.profiler import Profiler
from src.core.memory.store import MemoryStore
from src.core.memory.today import DayKeeper
from src.core.mind.moods import DEFAULT_MOOD
from src.core.mind.operating import BUILTIN_OPERATING, missing_tools
from src.core.mind.spontaneous import SpontaneousPresence
from src.core.perception.bus import PerceptionBus
from src.core.perception.types import Perception
from src.core.perf import perf_enabled
from src.core.persona import Persona, persona_of
from src.core.skills.base import SkillRegistry
from src.core.skills.chat import ChatSurface
from src.core.skills.clock import ClockSkill
from src.core.skills.director.surface import DirectorSkill
from src.core.skills.donation.surface import DonationSkill
from src.core.skills.dream.surface import DreamSkill
from src.core.skills.idle import IdleSurface
from src.core.skills.memory.memory import MemorySkill
from src.core.skills.minecraft.surface import MinecraftSurface
from src.core.skills.plan.surface import StreamPlanSkill
from src.core.skills.presence.surface import PresenceSkill
from src.core.skills.screen.surface import ScreenSkill
from src.core.skills.social.social import SocialMemory
from src.core.skills.speak import SpeakSkill, speaking_rules
from src.core.skills.telegram.surface import TelegramSkill
from src.core.skills.twitch.surface import TwitchSkill
from src.core.skills.voice.echo import is_echo
from src.core.skills.voice.latency import STT
from src.core.skills.voice.surface import VoiceSurface
from src.core.skills.web.surface import WebSkill
from src.core.skills.youtube.surface import YouTubeSkill
from src.core.social.agenda import AgendaRunner
from src.core.social.nudge import EventNudge, MatterNudge
from src.core.social.reach import Reach
from src.core.social.rhythm import RhythmTick
from src.core.stage import StageChannel, installed_clips, public_config
from src.core.usage import spending_on
from src.interfaces.base_interfaces import OBSInterface, STTInterface, TTSInterface
from src.modules.avatar import build_avatar
from src.modules.avatar.factory import backend_key as avatar_backend
from src.modules.caption import build_caption
from src.modules.caption.factory import backend_name as caption_backend
from src.utils import aio
from src.utils.history_manager import HistoryManager
from src.utils.logger import get_logger
from src.utils.memory import give_back
from src.utils.prompts import compose, load_text
from src.utils.text_match import contains_any_word_fuzzy

logger = get_logger("bea.brain")

# how late something she promised for a time may be
AGENDA_SECONDS = 20.0
# how often she looks whether a stretch of the day is over
DAY_LOOK_SECONDS = 60.0
# how long the turn she is in may hold up the moving of her memory
TURN_ENDS_WITHIN = 60.0


def _settle_line(future: "asyncio.Future", value: str) -> None:
    """Hands one line of stdin back, unless the loop is already gone."""
    if not future.done():
        future.set_result(value)


# every capability the brain wires up. PresenceSkill is core: without it she can
# only ever answer where she was spoken to.
SKILL_CLASSES = (
    SpeakSkill, ChatSurface, VoiceSurface, TelegramSkill, TwitchSkill, YouTubeSkill,
    DonationSkill, IdleSurface, MinecraftSurface, MemorySkill, SocialMemory, DreamSkill,
    StreamPlanSkill, PresenceSkill, ClockSkill, WebSkill, ScreenSkill,
    DirectorSkill,
)


def _from_page(correlation_id: str, client_id: Optional[str]) -> Dict[str, Any]:
    """What a dashboard line carries: who waits for the answer, and which bubble it already is."""
    meta: Dict[str, Any] = {"correlation_id": correlation_id}
    if client_id:
        meta["client_id"] = client_id
    return meta


class AIVtuberBrain:
    """Composition root for the single-brain stack.

    Builds the perception bus, the surfaces, the expression sink and the one
    consciousness loop, then wires the HTTP/CLI entrypoints to deposit
    perceptions and wait for Bea's spoken reply via correlation. There is no
    separate reactive chat path anymore: the consciousness is the only mind.
    """

    def __init__(
        self,
        config: BrainConfig,
        registry: ModelRegistry,
        tts: TTSInterface,
        stt: Optional[STTInterface],
        obs: OBSInterface,
    ):
        self.config = config
        self.registry = registry
        # the mind's client; skills reach for `registry.get("background")` instead
        self.llm = mind_of(registry)
        # the roles already said to be missing: once each, not at every call
        self._without_a_model: Set[str] = set()
        self.tts = tts
        self.stt = stt
        self.obs = obs

        # what the browser source is told, when there is one
        self.stage = StageChannel()

        # how she appears and how her words are shown: two ports, so the engine
        # never learns whether that is a PNG, a 3D model or VTube Studio
        self.avatar = build_avatar(config, obs, self.stage)
        self.caption = build_caption(config, obs, self.stage)
        self._backends = (avatar_backend(config), caption_backend(config))
        self.soul = ""           # shared persona, prepended to the operating manual
        self.system_prompt = ""  # composed: soul + operating manual
        self.history_manager = HistoryManager()

        self.event_manager = EventManager()

        # single output sink (VOICE actuator + barge-in)
        self.expression = Expression(config, tts, self.avatar, self.caption, self.event_manager)

        # everything Bea remembers, in one transactional file
        self.memory = self._build_memory()

        # how a word she writes inline becomes something she actually has
        self._install_matchers()

        # unified consciousness (built in initialize, always started)
        self.perception_bus: Optional[PerceptionBus] = None
        self.skill_registry: Optional[SkillRegistry] = None
        self.attention: Optional[Attention] = None
        self.affect: Optional[AffectState] = None
        self.profiler: Optional[Profiler] = None
        self.spontaneous: Optional[SpontaneousPresence] = None
        self.reach: Optional[Reach] = None
        self.rhythm: Optional[RhythmTick] = None
        self._rhythm_task: Optional[asyncio.Task] = None
        self.day_keeper: Optional[DayKeeper] = None
        self.model_change = ModelChange()
        self._warmup_task: Optional[asyncio.Task] = None
        self.consciousness: Optional[Consciousness] = None

    @property
    def persona(self) -> Persona:
        """Her name and pronouns, read fresh so a rename applies on reload."""
        return persona_of(self.config)

    @property
    def is_speaking(self) -> bool:
        return self.expression.is_speaking

    @property
    def memory_skill(self) -> Optional[MemorySkill]:
        skill = self.skill_registry.get("memory") if self.skill_registry else None
        return skill if isinstance(skill, MemorySkill) else None

    @property
    def dream_skill(self) -> Optional[DreamSkill]:
        skill = self.skill_registry.get("dream") if self.skill_registry else None
        return skill if isinstance(skill, DreamSkill) else None

    async def run_dream(self) -> dict:
        """Trigger a dream/consolidation pass (from the UI or a schedule)."""
        if not self.dream_skill or not self.dream_skill.active:
            return {"ok": False, "error": "dream skill not active"}
        return await self.dream_skill.run_dream()

    def wake_up(self) -> None:
        """Force Bea awake (UI button), leaving any dream unfinished.

        Not while her memory is moved: that ends by itself, and halfway is nowhere."""
        if self.moving_memory:
            return
        if self.dream_skill:
            self.dream_skill.wake_up()
        if self.consciousness:
            self.consciousness.wake()

    @property
    def plan(self):
        """The owner's plan for the stream."""
        return self.memory.plan

    @property
    def is_sleeping(self) -> bool:
        return bool(self.consciousness and self.consciousness.sleeping)

    def _build_memory(self) -> MemoryStore:
        """Opens `bea.db` and wires the embedder.

        The embedder is optional on purpose: if the model cannot be loaded, Bea
        keeps her roster, her people and her hot facts — she just loses recall
        until it comes back. Losing everything over a missing download would be
        a far worse failure.
        """
        cfg = self.config.skills.get("memory", {})
        embedder = None
        try:
            from src.core.memory.embedder import FastEmbedEmbedder
            embedder = FastEmbedEmbedder(
                cfg.get("embedding_model"),
                cfg.get("embedding_cache_dir", "data/embeddings_cache"),
            )
        except Exception as e:
            logger.error(f"Embedder unavailable ({e}); long-term recall is disabled.")

        store = MemoryStore(
            cfg.get("db_path", "data/bea.db"),
            embedder=embedder,
            min_similarity=float(cfg.get("min_similarity", 0.35)),
        )
        if store.rag is not None and embedder is not None:
            try:
                if store.rag.model in ("", embedder.identity) or not store.rag.count():
                    if store.rag.model not in ("", embedder.identity):
                        store.facts.forget_vectors()
                    store.rag.ensure_model(embedder.identity)
                else:
                    # vectors from two models are not comparable, so it is all read again:
                    # once she is up, where it can be seen, and not before anybody can look
                    logger.warning(f"Her memory was read by {store.rag.model}: {embedder.identity} "
                                   "goes over it again as soon as she is up.")
                    store.facts.forget_vectors()
                    store.rag.stale = True
            except Exception as e:
                logger.error(f"Could not verify the embedding model: {e}")
        return store

    def change_memory_model(self, model: str) -> bool:
        """Has another model read her memory from now on. False when a change is going on.

        It is fetched while she goes on, and she stands still while it reads.
        """
        if self.memory.rag is None:
            raise RuntimeError("Her long-term memory is not running")
        block = self.config.skills.setdefault("memory", {})

        def took_over(embedder) -> None:
            block["embedding_model"] = model
            self._install_matchers()
            for picker in self._pickers:
                picker.warm()
            try:
                self.config.save_to_file()
            except Exception as e:
                # it has taken over all the same; the next start would go back to the old one
                logger.error(f"Could not write the new memory model in the settings: {e}")

        return self.model_change.start(model, self.memory, block.get("embedding_cache_dir"),
                                       took_over, self._standing_still)

    def _read_it_again(self) -> None:
        """What the last start left owed: a store whose vectors another model made."""
        rag = self.memory.rag
        if rag is not None and rag.stale:
            self.change_memory_model(str(rag.embedder.model_name))

    @contextmanager
    def _standing_still(self) -> Iterator[None]:
        """No turn and no dream until it is over. For a thread, not for the loop."""
        mind = self.consciousness
        loop = getattr(mind, "_loop", None)
        if mind is None or loop is None:
            yield
            return
        try:
            asyncio.run_coroutine_threadsafe(self._stand_still(), loop).result()
            yield
        finally:
            with suppress(RuntimeError):  # she was turned off meanwhile
                loop.call_soon_threadsafe(self._move_again)

    async def _stand_still(self) -> None:
        mind = self.consciousness
        assert mind is not None
        while mind.sleeping:
            await asyncio.sleep(0.5)
        self.moving_memory = True
        mind.sleep("her memory is being moved")
        # nothing new starts from here: what she was in the middle of is let through
        until = time.monotonic() + TURN_ENDS_WITHIN
        while mind.thinking and time.monotonic() < until:
            await asyncio.sleep(0.1)

    def _move_again(self) -> None:
        if self.moving_memory:
            self.moving_memory = False
            if self.consciousness:
                self.consciousness.wake()

    def _install_matchers(self) -> None:
        """Teaches the sink to read the direction she writes inside a line.

        Both matchers share the embedder the memory already loaded — a mood is
        one short word, so the cost of a miss is one `embed` of it and nothing
        after that, since the answer is remembered. Without an embedder they
        fall back to the fixed tables, which is where the project already was.
        """
        embedder = self.memory.embedder
        pickers = [mood_picker(embedder),
                   clip_picker(installed_clips(self.config), embedder)]
        self.expression.set_matchers(mood=pickers[0].pick, clip=pickers[1].pick)
        self._pickers = pickers

    def _read_ahead(self) -> None:
        """What her first line needs and the start did not.

        Loading the model is a download on a machine that has never run her. That belongs
        on a thread nobody is waiting on, and not on the first word she invents, which lands
        in the middle of a line already going out to the room."""
        def work() -> None:
            read_ahead = getattr(self.tts, "read_ahead", None)
            if read_ahead is not None:
                read_ahead()
            for picker in self._pickers:
                picker.warm()
            self.memory.facts.fill()
            logger.info(f"perf: {self._perf_line()}")

        threading.Thread(target=work, daemon=True, name="warm-up").start()

    def _load_operating_rules(self) -> str:
        """The operating manual, with a floor under it.

        The file is meant to be edited; it is not meant to be able to vanish.
        Without the built-in copy a deleted file left her with no
        inner-monologue rule.
        """
        rules = load_text(self.config.operating_prompt_path)
        if not rules:
            rules = load_text(self.config.system_prompt_path, fallback=BUILTIN_OPERATING)
        return self.persona.fill(rules)

    def check_prompt_integrity(self) -> List[str]:
        """Does the prompt in force still name the tools the mind owns?

        The manual is an editable file, so it can fall behind a rename or a bad
        save. Reporting that on the dashboard is the difference between finding
        out at startup and finding out mid-stream.
        """
        # the voice is only explained while she has one
        expected = set(Consciousness._ANSWER_TOOLS)
        prompt = self.system_prompt
        if outlets.enabled(self.config):
            prompt = compose(prompt, speaking_rules(self.config))
        else:
            expected.discard("speak")
        missing = missing_tools(prompt, sorted(expected))
        if missing:
            self.event_manager.publish(
                EventCategory.ERROR, "prompt",
                f"The operating manual never mentions: {', '.join(missing)}. "
                f"She may not know how to use them.",
                metadata={"missing": missing},
            )
        return missing

    def initialize(self):
        """Loads resources and connects to services."""
        logger.info("Initializing Brain...")

        self.soul = self.persona.fill(load_text(self.config.soul_path))
        self.system_prompt = compose(self.soul, self._load_operating_rules())
        logger.info(f"Loaded soul + operating manual ({len(self.system_prompt)} chars).")
        self.check_prompt_integrity()

        self._obs_connect()

        self._open_the_day()
        logger.info(f"Brain Initialized. Day: {self.history_manager.session_id}")

        self._build_consciousness()
        usage.listen(self.memory.usage.record)

    def _perf_line(self) -> str:
        """The resolved performance configuration, in one log line.

        Built defensively: the startup log must never be the thing that
        breaks a startup.
        """
        from src.core import perf as perf_module

        try:
            db = self.memory.db
            if db.vec_enabled:
                row = db.query_one(
                    "SELECT value FROM memory_meta WHERE key = 'vec_schema'")
                schema = (row["value"] if row else "?").split(":")[0]
                vec = f"on(schema={schema})"
            else:
                vec = "off"
            try:
                memories = db.scalar("SELECT COUNT(*) FROM memories")
            except Exception:
                memories = "?"
            status = getattr(getattr(self, "stt", None), "status", None)
            ears = status() if status is not None else {}
            if ears.get("compute_type"):
                # resolved at load: cuda when the probe saw it, cpu otherwise
                whisper = f"{ears['device']}/{ears['compute_type']}"
            else:
                whisper = (f"{self.config.faster_whisper_device or 'auto'}"
                           f"/{self.config.faster_whisper_compute_type or 'auto'}")
            line = perf_module.describe(
                vec=vec, providers=perf_module.onnx_providers(),
                threads=perf_module.physical_cores(),
                whisper=whisper, memories=memories)
            return line if perf_module.perf_enabled() else line + " perf=off"
        except Exception as e:
            return f"unavailable ({e})"

    def _build_consciousness(self):
        """Wires the single-brain stack. The mind is always on: there is no
        separate reactive path, so there is nothing an off switch could leave
        running."""
        cc = self.config.consciousness
        self.perception_bus = PerceptionBus(
            window=cc.get("window", 0.3),
            text_window=cc.get("text_window", 1.2),
            max_window=cc.get("max_window", 8.0),
        )
        self.skill_registry = SkillRegistry()

        for skill_cls in SKILL_CLASSES:
            skill = skill_cls(self.config, self.perception_bus, self.expression, self)
            skill.initialize()
            self.skill_registry.register(skill)

        # background pass that keeps the cards fresh between dreams
        self.profiler = Profiler(self.model_for(BACKGROUND), self.memory,
                                 language=self.config.language)

        # and the one that remembers the day while it is still going on
        self.day_keeper = DayKeeper(llm=self.model_for(BACKGROUND), memory=self.memory,
                                    config=self.config)

        # how she has been feeling, read by the prompt and by her voice alike
        self.affect = AffectState(self.config, self.memory, events=self.event_manager)
        self.expression.set_affect(self.affect)

        social = self.skill_registry.get("social")
        self.attention = Attention(
            self.config,
            roster=getattr(social, "roster", None),
        )

        self.consciousness = Consciousness(
            config=self.config,
            llm=self.llm,
            bus=self.perception_bus,
            expression=self.expression,
            surfaces=self.skill_registry,
            history_manager=self.history_manager,
            event_manager=self.event_manager,
            soul_getter=lambda: self.soul,
            warm_ears=self._warm_ears,
            operating_getter=self._load_operating_rules,
            memory=self.memory,
            profiler=self.profiler,
            attention=self.attention,
            affect=self.affect,
        )

        # handoff is background work: it must never compete with the mind
        self.consciousness.background_llm = self.model_for(BACKGROUND)

        self.reach = Reach(memory=self.memory, surfaces=self.skill_registry,
                           persona=self.persona,
                           day=lambda: self.history_manager.session_id)
        self.spontaneous = SpontaneousPresence(
            config=self.config, memory=self.memory, bus=self.perception_bus,
            window=self.consciousness.sliding_window if self.consciousness else None,
        )
        def sees_what_is_open() -> bool:
            social = self.skill_registry.get("social") if self.skill_registry else None
            return bool(social and social.active)

        nudge = MatterNudge(config=self.config, memory=self.memory, reach=self.reach,
                            ready=sees_what_is_open)
        self.rhythm = RhythmTick(
            matters=nudge,
            events=EventNudge(config=self.config, memory=self.memory, reach=self.reach),
            agenda=AgendaRunner(
                agenda=self.memory.agenda, bus=self.perception_bus,
                reach=self.reach, config=self.config, nudge=nudge,
            ),
            spontaneous=self.spontaneous,
        )

    def model_for(self, role: str = BACKGROUND):
        """A client for `role`, falling back to the mind's if the pool is empty.

        Background work (diary, dreamer, profiles) must not run on the mind's
        model, but a missing background pool should degrade, not crash.
        """
        return LiveRole(lambda: self._client_of(role))

    def _client_of(self, role: str):
        try:
            return self.registry.get(role)
        except Exception as e:
            if role not in self._without_a_model:
                self._without_a_model.add(role)
                logger.warning(f"No '{role}' model ({e}); falling back to the mind's.")
            return self.llm

    async def set_skill_enabled(self, name: str, state: bool) -> bool:
        """Single source of truth: the UI toggles a skill (by its config key) and
        the matching capability is armed/disarmed live in the consciousness. Bea
        can only ever use what is toggled on here — she never enables anything."""
        skill = self.skill_registry.get_by_key(name) if self.skill_registry else None
        if not skill:
            return False
        self.config.skills.setdefault(name, {})["enabled"] = state
        self.config.save_to_file()

        mind = self.consciousness
        if mind is not None and mind.alive:
            await mind.set_surface_active(skill.name, state)
            await self.apply_outlets()
        return True

    async def apply_preset(self, preset: presets.Preset, voice: str = "") -> None:
        """Sets the switches a preset is made of, live."""
        presets.configure(self.config, preset, voice)
        self.config.save_to_file()
        self.reload_configuration()
        # the voice first: a preset that silences her must not wait for a bot to connect
        wanted = {outlets.KEY: outlets.enabled(self.config), **presets.switches(preset)}
        for key, state in wanted.items():
            try:
                await self.set_skill_enabled(key, state)
            except Exception as e:
                logger.error(f"Toggling {key} failed: {e}")
        await self.apply_outlets()

    async def apply_outlets(self) -> None:
        """Makes where she may be heard true right now, not from her next line on."""
        await self.expression.silence_unwanted()
        voice = self._surface("voice:discord")
        if voice is not None:
            await voice.apply_calls()

    def reload_configuration(self):
        """Hot-reloads configuration for all components after config.json changes."""
        logger.info("Hot Reloading Configuration")

        self.soul = self.persona.fill(load_text(self.config.soul_path))
        new_prompt = compose(self.soul, self._load_operating_rules())
        if new_prompt != self.system_prompt:
            self.system_prompt = new_prompt
            logger.info("Updated soul + operating manual.")
            self.check_prompt_integrity()

        self.registry.reload_config(self.config)
        self.llm = mind_of(self.registry)
        self._without_a_model.clear()
        if self.consciousness:
            self.consciousness.llm = self.llm
            # the window is the one thing every skill shares: a ceiling changed
            # in the dashboard has to reach the live one, or the setting says
            # it is applied while the mind keeps the size it started with
            self.consciousness.apply_budget()
        self.tts.reload_config(self.config)
        self.obs.reload_config(self.config)
        self.reload_stage()
        if self.stt:
            self.stt.reload_config(self.config)
        self._reload_language()

        logger.info("Hot Reload Complete")

    def _reload_language(self) -> None:
        """Point the background passes at the language now configured.

        The mind reads `config.language` on the turn it builds, but these four
        copied it when they were built. Without this a language changed in the
        dashboard kept writing memory in the old one until the next restart,
        and memory injected every turn is exactly what pulls her back.
        """
        for holder in (self.profiler,
                       getattr(self.consciousness, "_handoff", None),
                       getattr(self.dream_skill, "dreamer", None),
                       getattr(self.memory_skill, "generator", None)):
            if holder is not None:
                holder.language = self.config.language

    def reload_stage(self) -> None:
        """Re-points the avatar and caption, rebuilding only what changed.

        Picking a different backend in the dashboard has to take effect without
        a restart, and rebuilding a port that did not change would drop the
        state it holds — a loaded model, an authenticated socket.
        """
        wanted = (avatar_backend(self.config), caption_backend(self.config))
        if wanted[0] != self._backends[0]:
            self.avatar.close()
            self.avatar = build_avatar(self.config, self.obs, self.stage)
        if wanted[1] != self._backends[1]:
            self.caption = build_caption(self.config, self.obs, self.stage)
        if wanted != self._backends:
            self.expression.set_ports(self.avatar, self.caption)
            self._backends = wanted
        self.expression.reload_config(self.config)
        # a behaviour dropped into the folder, or a different backend, changes
        # what `<do:…>` can land on
        self._install_matchers()
        # the browser source is told rather than left to be reloaded by hand,
        # so a shot or a model changed mid-stream takes effect where it shows
        self.stage.publish({"config": public_config(self.config)})

    def _obs_connect(self):
        self.obs.source_name = self.config.obs_avatar_source
        self.obs.connect()

    # --- her days --------------------------------------------------------------

    _day_task: Optional[asyncio.Task] = None

    # another model is reading everything she has, and she stands still meanwhile
    moving_memory = False

    # a day that was over when she started, with its page of the diary still to write
    _day_before = ""

    @property
    def _dreams(self) -> bool:
        """Whether a dream will ever close the day she is in."""
        return bool((self.config.skills.get("dream") or {}).get("enabled", False))

    @property
    def _timezone(self) -> str:
        return str(getattr(self.config, "timezone", "") or "")

    def _open_the_day(self) -> None:
        """Goes on in the day she was in, or starts one if a dream has closed it."""
        last = self.memory.sessions.open_day()
        still = day_to_resume(last, dreams=self._dreams, now=time.time(),
                              timezone=self._timezone)
        if still:
            self.history_manager.resume_session(still)
            return
        self.history_manager.create_session()
        self.memory.sessions.record(self.history_manager.session_id)
        self._day_before = str(last["session_id"]) if last else ""

    def _turn_the_day(self) -> None:
        """Without dreams it is midnight that ends a day, once something was said in it."""
        if self._dreams or self.is_sleeping:
            return
        last = self.memory.sessions.open_day()
        if last and not day_to_resume(last, dreams=False, now=time.time(),
                                      timezone=self._timezone):
            self.create_new_session()

    def create_new_session(self):
        """Closes the day and starts the next one: waking from a dream does this."""
        prev_session_id = self.history_manager.session_id

        self.history_manager.create_session()
        self.memory.sessions.record(self.history_manager.session_id)
        logger.info(f"A new day: {self.history_manager.session_id}")

        # the page is written from the stream of that session, so the id is
        # everything the skill needs: what was said is already on disk
        if prev_session_id and self.memory_skill:
            self.memory_skill.process_previous_session(prev_session_id)

        return self.history_manager.session_id

    # --- input entrypoints: deposit a perception, await Bea's reply ----------

    async def _perceive_and_wait(self, putter, route: str):
        """Deposits a perception (via `putter(correlation_id)`) and waits for the reply.

        Nothing to wait on before there is a mind: this is reachable from the
        HTTP entrypoints, which answer the moment the server binds.
        """
        mind = self.consciousness
        if mind is None:
            return None
        cid, fut = mind.register_correlation(route)
        putter(cid)
        try:
            return await aio.wait_for(fut, timeout=mind.correlation_timeout)
        except asyncio.TimeoutError:
            logger.info("Correlation timed out (Bea did not respond).")
            return None

    async def interrupt(self):
        """Barge-in: stops current speech via Expression and logs it."""
        result = await self.expression.interrupt()
        self.history_manager.add_message("system", "[Interrupted by User]")
        return result

    def _surface(self, name: str) -> Any:
        """A skill by name, or None when the brain has not been initialized yet.

        The HTTP entrypoints are reachable the moment the server binds; without
        this guard an early request raises AttributeError instead of a 503.

        Deliberately untyped beyond `Any`: the registry is keyed by name and
        every name has its own interface — what `chat:ui` accepts to perceive
        is not what `voice:discord` does. The caller knows which one it asked
        for; the registry cannot.
        """
        return self.skill_registry.get(name) if self.skill_registry else None

    async def generate_response(self, user_text: str, system_prompt: Optional[str] = None,
                                client_id: Optional[str] = None) -> Tuple[str, str, Dict[str, Any]]:
        """Deposits a chat perception and waits for Bea to decide to reply.

        Last comes which line it was, as the live `said` message names it: a page
        gets her words both ways and has to know they are the same ones.
        """
        chat = self._surface("chat:ui")
        if not chat or not self.consciousness:
            logger.warning("generate_response called before initialize().")
            return DEFAULT_MOOD, "", {}
        payload = await self._perceive_and_wait(
            lambda cid: chat.perceive(user_text, meta=_from_page(cid, client_id)),
            route="local",
        )
        if not payload:
            return DEFAULT_MOOD, "", {}
        return payload.get("mood", DEFAULT_MOOD), payload.get("message", ""), payload.get("line", {})

    def _warm_ears(self) -> None:
        # read on every call: a reload may have swapped the transcriber
        warm = getattr(self.stt, "warm", None)
        if warm is not None:
            warm()

    async def generate_audio_response(self, audio_path: str,
                                      client_id: Optional[str] = None,
                                      ) -> Tuple[str, str, str, Dict[str, Any]]:
        """Transcribes audio, deposits a voice perception, waits for the reply.

        A take with no words in it, or with only her own in it, is nobody talking
        to her: it is not perceived, and the reply is empty.
        """
        # off the loop: whisper is hundreds of milliseconds, and holding the
        # loop through it freezes playback and barge-in mid-sentence
        transcript = await asyncio.to_thread(self.stt.transcribe, audio_path) if self.stt else ""
        # the dashboard's own microphone, not discord's: handing it to the
        # discord surface made the owner arrive as a stranger in a call she was
        # not in, which the attention gate was free to ignore — and did
        chat = self._surface("chat:ui")
        if not chat or not self.consciousness:
            logger.warning("generate_audio_response called before initialize().")
            return DEFAULT_MOOD, "", transcript, {}
        if not transcript.strip():
            return DEFAULT_MOOD, "", "", {}
        if is_echo(transcript, self.expression.recent_texts()):
            logger.info(f"Ignored her own voice coming back: '{transcript}'")
            return DEFAULT_MOOD, "", "", {}
        payload = await self._perceive_and_wait(
            lambda cid: chat.perceive_voice(transcript, meta=_from_page(cid, client_id)),
            route="local",
        )
        if not payload:
            return DEFAULT_MOOD, "", transcript, {}
        return payload.get("mood", DEFAULT_MOOD), payload.get("message", ""), transcript, payload.get("line", {})

    async def process_discord_interaction(self, audio_path: str, username: str,
                                          user_id: Optional[str] = None,
                                          whitelisted: bool = True,
                                          listeners: Optional[int] = None,
                                          ended_ms_ago: Optional[float] = None,
                                          early_id: Optional[str] = None,
                                          follows: Optional[str] = None) -> str:
        """Discord voice: transcribe and hand the mind a perception; returns the transcript.

        Nothing is awaited: her voice reaches the call over the push channel, when
        she decides to open her mouth rather than only when she is asked something.
        `ended_ms_ago` is how long ago the bot heard them stop, which is where the
        stopwatch of the turn starts. `early_id` marks a piece of a turn sent
        before the turn was over, and `follows` the piece before this one: each
        is transcribed at once, and the mind hears the joined line when the bot
        says the turn ended (see `src/core/skills/voice/early.py`).
        """
        voice = self._surface("voice:discord")
        latency = getattr(voice, "latency", None)
        clock = latency.open(username, ended_ms_ago) if latency is not None else None
        pieces = getattr(voice, "pieces", None) if (early_id or follows) else None
        piece = early_id or f"{follows}+rest"
        if pieces is not None:
            pieces.begin(piece, follows)

        transcript = ""
        guess: Optional[Perception] = None
        try:
            try:
                if self.stt:
                    # blocking HTTP: on the loop it froze the whole brain for the length
                    # of every transcription, and worst exactly when several people talk
                    transcript = await (
                        pieces.transcribe(piece, self.stt.transcribe, audio_path)
                        if pieces is not None else
                        asyncio.to_thread(self.stt.transcribe, audio_path))
                    logger.info(f"Transcript from {username}: '{transcript}'")
            finally:
                # at once, failed or not: the piece after this one may be waiting on it
                if pieces is not None:
                    pieces.heard(piece, transcript)
            # only on its own clock: a piece may have been overtaken by the next
            if latency is not None and latency.turn is clock:
                latency.mark(STT)

            if not voice or not self.consciousness:
                return transcript
            if pieces is not None:
                if early_id and self.consciousness.free_to_guess:
                    guess = await voice.foresee(piece, username, user_id,
                                                whitelisted=whitelisted, listeners=listeners)
                whole = await pieces.finish(piece, wait=bool(early_id))
                if guess is not None and whole:
                    self.consciousness.confirm(guess)
                    voice.foreseen(user_id, right=True)
                    guess = None
                    return whole
                if guess is not None:
                    if not self.consciousness.withdraw(guess):
                        voice.foreseen(user_id, right=False)
                        if pieces.going_on(piece):
                            # she has these words: the rest comes without them
                            await pieces.so_far(piece)
                    guess = None
                if whole is None:
                    if early_id and pieces.going_on(piece):
                        await voice.offer_cut_in(piece, username, user_id,
                                                 whitelisted=whitelisted, listeners=listeners)
                    # not the end of the turn: the clock running may be the next piece's
                    if latency is not None and latency.turn is clock:
                        latency.abandon()
                    return ""
                transcript = whole
                if not whole and voice.finished(username, user_id, whitelisted, listeners):
                    return ""

            heard = voice.perceive(transcript or "[Unintelligible]", username, user_id=user_id,
                                   whitelisted=whitelisted, listeners=listeners)
            if heard is None:
                # a sound that was no words: whoever she stopped or waited for is done
                voice.finished(username, user_id, whitelisted, listeners)
            return transcript
        finally:
            if guess is not None and self.consciousness:
                self.consciousness.withdraw(guess)
            # after the perception is on the bus, never before: released first,
            # the batch waiting for the rest of the sentence could close without it
            if voice is not None:
                voice.transcribed(user_id)

    @property
    def donation_skill(self) -> Optional[DonationSkill]:
        skill = self.skill_registry.get("donation") if self.skill_registry else None
        return skill if isinstance(skill, DonationSkill) else None

    def ask_minecraft_for_a_word(self) -> bool:
        """The dashboard asking her what she is up to in the game, right now.

        Says whether it landed: the caller turns a False into a 409 rather than
        a button that quietly does nothing while she is out of the game.
        """
        surface = self._surface("game:mc")
        return bool(surface is not None and surface.ask_for_a_word())

    def minecraft_now(self) -> Optional[Dict[str, Any]]:
        """What she is doing in the game, for the dashboard. None when she is not in."""
        surface = self._surface("game:mc")
        return surface.snapshot() if surface is not None and surface.active else None

    async def stop_minecraft(self) -> Optional[str]:
        """The dashboard putting her hands down. None when she is not in the game."""
        surface = self._surface("game:mc")
        if surface is None or not surface.active:
            return None
        return await surface.stop_doing()

    def perceive_discord_text(self, text: str, username: str, channel_id: str,
                              message_id: Optional[str] = None, user_id: Optional[str] = None,
                              is_dm: bool = False, whitelisted: bool = True,
                              mentions_self: bool = False, reply_to_self: bool = False,
                              quoted: str = "", to_someone_else: bool = False,
                              pictures: Optional[List[Dict[str, str]]] = None) -> None:
        """Discord text: deposit a CHAT perception on the bus and return immediately.
        Bea decides on her own whether/how to answer, using the discord tools
        (reply/send_message/react) with the ids carried in the perception. This is
        the 'one mind' path: no synchronous request-reply, full autonomy."""
        surface = self._surface("voice:discord")
        if surface:
            surface.perceive_text(
                text, author=surface.build_author(user_id or username, username),
                channel_id=channel_id, message_id=message_id, is_dm=is_dm,
                mentions_self=mentions_self, reply_to_self=reply_to_self,
                meta={"whitelisted": whitelisted, "quoted": quoted,
                      "to_someone_else": to_someone_else,
                      **({"pictures": pictures} if pictures else {})},
            )

    def discord_calls(self, text: str) -> bool:
        """Whether a line on discord says her name."""
        return contains_any_word_fuzzy(text, persona_of(self.config).trigger_words)

    def discord_follows(self, user_id: str, channel_id: str) -> bool:
        """Whether this person, writing there without naming her, is answering her."""
        return bool(self.attention and self.attention.follows(
            f"discord:{user_id}", f"discord:{channel_id}"))

    def discord_overheard(self, channel_id: str) -> None:
        """Server chat that is not for her, counted and dropped."""
        if self.attention:
            self.attention.overheard(f"discord:{channel_id}")

    def discord_sees(self) -> bool:
        """Whether a picture sent on discord is worth fetching for the model."""
        surface = self._surface("voice:discord")
        return bool(surface is not None and getattr(surface, "sees", False))

    async def _read_line(self, prompt: str) -> str:
        """One line of stdin, without parking a thread the loop has to join.

        `asyncio.to_thread` runs on the default executor, and `asyncio.run`
        joins that executor on its way out. A thread blocked in `input()` never
        returns, so ctrl+c ran the whole shutdown and then hung the process on
        that join: the engine stopped, but the program would not exit. A daemon
        thread the loop does not own is abandoned at exit instead.
        """
        loop = asyncio.get_running_loop()
        future: "asyncio.Future[str]" = loop.create_future()

        def read() -> None:
            try:
                line = input(prompt)
            except KeyboardInterrupt:
                line = "exit"
            except Exception:
                # a closed stdin is a stop, not a crash
                line = "exit"
            try:
                loop.call_soon_threadsafe(_settle_line, future, line)
            except RuntimeError:
                pass  # the loop is gone; the process is already on its way out

        threading.Thread(target=read, daemon=True, name="cli-input").start()
        return await future

    async def run_loop(self):
        logger.info("Starting interactive loop. Type 'exit' to quit.")
        logger.info("To send audio, type 'audio:path/to/file.wav'")

        while True:
            user_text = (await self._read_line("You > ")).strip()

            if user_text.lower() in ("exit", "quit"):
                break
            if not user_text:
                continue

            if user_text.lower().startswith("audio:"):
                audio_path = user_text[6:].strip()
                logger.info(f"I will process audio from: {audio_path}")
                await self.generate_audio_response(audio_path)
            else:
                await self.generate_response(user_text)

    async def _rhythm_loop(self):
        """The slow clock: every so often, does she want to start something?

        Nothing here is on the hot path — it is what makes her a person with a
        day rather than a process reacting to events.
        """
        since = 0.0
        while True:
            rhythm = getattr(self.config, "rhythm", {}) or {}
            interval = float(rhythm.get("tick_seconds", 900))
            # "in five minutes" is a promise about a time, so what is due is looked
            # at far more often than whether she feels like talking
            pause = min(AGENDA_SECONDS, max(1.0, interval - since))
            await asyncio.sleep(pause)
            since += pause
            whole = since >= interval
            if whole:
                since = 0.0
            if perf_enabled() and not self.is_speaking:
                # what the last turns and the start are done with
                await asyncio.to_thread(give_back)
            try:
                self._turn_the_day()
            except Exception as e:
                logger.error(f"Could not start a new day: {e}")
            if self.is_sleeping or self.rhythm is None:
                continue
            try:
                started = await (self.rhythm.run_once() if whole else self.rhythm.run_due())
                if started:
                    logger.info(f"Rhythm: opened {started} conversation(s) unprompted.")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.error(f"Rhythm tick failed: {e}")

    async def _day_loop(self):
        """Goes over the day while it goes on, a stretch at a time. Never while she sleeps:
        the dream reads it whole."""
        while True:
            await asyncio.sleep(DAY_LOOK_SECONDS)
            if self.is_sleeping or self.day_keeper is None:
                continue
            try:
                await self.day_keeper.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.error(f"Could not go over the day so far: {e}")

    async def start_skills(self):
        """Starts the consciousness loop (which starts every enabled skill)."""
        if self.consciousness:
            await self.consciousness.start()
            logger.info("Single-brain consciousness is active.")
            if self._day_before and self.memory_skill:
                self.memory_skill.process_previous_session(self._day_before)
                self._day_before = ""
            # prime cold network paths so the FIRST real message doesn't pay
            # dns/tls/model-routing latency (the 'slow only at first' symptom)
            self._warmup_task = asyncio.create_task(self._warmup())
            if (getattr(self.config, "rhythm", {}) or {}).get("enabled", True):
                self._rhythm_task = asyncio.create_task(self._rhythm_loop())
            self._day_task = asyncio.create_task(self._day_loop())
            self._read_it_again()

    async def _warmup(self):
        """Background priming of the LLM connection and the embedding endpoint.

        It runs from the first moment the loop is free, which is when she is up: any
        earlier it would only slow the start down, reading the same disk and the same cores.
        """
        self._read_ahead()
        if self.memory.rag is not None:
            # first embed pays the model load; do it before the first real message
            try:
                await asyncio.to_thread(self.memory.rag.recall, "warmup", scope="diary")
            except Exception as e:
                logger.debug(f"memory warmup skipped: {e}")
        try:
            with spending_on("upkeep"):
                await self.llm.complete([{"role": "user", "content": "hi"}])
        except Exception as e:
            logger.debug(f"llm warmup skipped: {e}")
        logger.info("Warmup complete (LLM + memory primed).")

    async def stop_skills(self):
        tasks = [t for t in (self._warmup_task, self._rhythm_task, self._day_task) if t is not None]
        self._warmup_task = self._rhythm_task = self._day_task = None
        for task in tasks:
            task.cancel()
        # waited on rather than left to the loop's own cancel: a warmup call
        # still in flight would otherwise hold the model pool shutdown is about
        # to close, and a rhythm tick mid-message would speak into a stopping
        # surface. `return_exceptions` keeps a failed one from stopping the rest.
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self.consciousness:
            await self.consciousness.stop()

    def shutdown(self):
        self.history_manager.flush()
        # everything still going out is stopped before the ports it goes
        # through are closed, not left to the loop's final cancellation
        self.expression.close()
        self.stage.close()
        self.event_manager.close()
        self.avatar.close()
        self.obs.disconnect()
        usage.listen(None)
        self.memory.close()
