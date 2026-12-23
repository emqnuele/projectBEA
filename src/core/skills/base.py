from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Protocol, Sequence, Set, runtime_checkable

from src.core.agent.tools import Tool
from src.utils.logger import get_logger

logger = get_logger("bea.skills")

# what the owner may add to one skill's rules: a few lines, not a second soul
OWNER_RULES_CHARS = 2000


@dataclass(frozen=True)
class Picture:
    """Something she sees: the image as a data url, and the words that go with it."""

    caption: str
    url: str


@runtime_checkable
class SkillContext(Protocol):
    """The brain, as much of it as a skill is allowed to reach for.

    A protocol rather than the class itself: skills are built by the brain and
    hold a reference back to it, so naming the concrete type here would be a
    cycle. This also says plainly what that reference is for — everything a
    skill reads is on this list, and anything that is not is a skill reaching
    past what it was given.
    """

    memory: Any
    history_manager: Any
    event_manager: Any
    skill_registry: Any
    consciousness: Any
    stt: Any
    llm: Any
    obs: Any

    def model_for(self, role: str) -> Any:
        ...


# not an ABC: every hook below is optional, a skill overrides only what it supports
class Skill:
    """A toggleable capability of the one consciousness.

    A skill may do any subset of these — all optional:
    - perceive: push `Perception`s onto the bus (the senses: chat, voice, game)
    - expose tools: `tools()` armed only while the skill is active
    - contribute static prompt rules: `context_section` (e.g. game survival rules)
    - contribute dynamic context per batch: `context_for(batch)` (e.g. memory RAG)
    - own infrastructure: `start`/`stop` (a bot process, a WS client, a vector store)

    This single abstraction replaces the old Surface/BaseSkill split. The
    `skill_name` is the config/UI toggle key; `None` means a core skill that is
    always on and not shown as a toggle (e.g. the UI chat input).
    """

    name: str = "skill"
    skill_name: Optional[str] = None  # config.skills[...] toggle key; None = core/always-on

    def __init__(self, config, bus, expression, context: Optional[SkillContext] = None):
        self.config = config
        self.bus = bus
        self.expression = expression
        self.context = context
        self.active = False

    @property
    def brain(self) -> SkillContext:
        """The brain this skill belongs to, for the skills that cannot work without one.

        Most of what a skill reads off `context` is optional and asked for with
        `getattr`. Memory is not: a skill built around it is broken without one,
        and saying so here is better than the `NoneType has no attribute` four
        lines later that names neither the skill nor what it was missing.
        """
        if self.context is None:
            raise RuntimeError(
                f"skill '{self.name}' needs the brain it is part of, and was built without one")
        return self.context

    @property
    def enabled(self) -> bool:
        """The UI is the single source of truth: on only when its toggle is on."""
        if self.skill_name is None:
            return True
        return bool(self.config.skills.get(self.skill_name, {}).get("enabled", False))

    def initialize(self) -> None:
        """One-time setup (no connections/processes yet)."""

    async def start(self) -> None:
        """Open connections/processes and begin contributing. Gated by `enabled`."""
        if not self.enabled:
            logger.info(f"Skill '{self.name}' stays inactive (toggle '{self.skill_name}' off).")
            return
        self.active = True

    async def stop(self) -> None:
        self.active = False

    # --- context contributed while this skill is active --------------------

    @property
    def context_section(self) -> Optional[str]:
        """Static prompt rules injected while active (e.g. minecraft survival)."""
        return None

    @property
    def owner_rules(self) -> str:
        """What the owner wrote for this one skill (`skills.<key>.instructions`)."""
        if self.skill_name is None:
            return ""
        block = self.config.skills.get(self.skill_name) or {}
        return str(block.get("instructions") or "").strip()[:OWNER_RULES_CHARS]

    def context_for(self, batch) -> Optional[str]:
        """Dynamic context computed from the current perception batch (e.g. RAG)."""
        return None

    def tools(self) -> List[Tool]:
        """Tools armed only while active (e.g. in-game actions, recall_memory)."""
        return []

    def live_state(self) -> Optional[str]:
        """Volatile state injected into every perception frame (e.g. where she is in the game)."""
        return None

    def left_undone(self, batch, acted) -> Optional[str]:
        """A word for her when a turn is about to end with this skill's world left waiting.

        Most skills are answered by a reply and have nothing to say here. A
        game is not: a turn that only talked about playing leaves nothing
        happening in it. `acted` is the turn's tool calls so far, each with its
        `tool` and `result`.
        """
        return None

    def held_back(self, batch) -> Set[str]:
        """Tools she does not get on the first step of a turn about this batch.

        For the turn that exists to make her do something: handed her voice
        too, she says she is about to, and the turn is spent.
        """
        return set()

    def picture(self, batch) -> Optional[Picture]:
        """What she sees right now, for a turn about this batch."""
        return None

    def attachments(self, batch) -> List[Picture]:
        """Pictures somebody sent her in this batch, through this skill."""
        return []

    def went_blind(self) -> None:
        """The model turned out not to see images: stop offering them."""


class SkillRegistry:
    """The single catalog of capabilities. The UI reads it; the consciousness
    iterates it for active tools, prompt sections and dynamic context."""

    def __init__(self):
        self._skills: Dict[str, Skill] = {}

    def register(self, skill: Skill) -> None:
        self._skills[skill.name] = skill

    def get(self, name: str) -> Optional[Skill]:
        return self._skills.get(name)

    def get_by_key(self, skill_name: str) -> Optional[Skill]:
        """Looks up a skill by its config/UI toggle key (skill_name)."""
        for s in self._skills.values():
            if s.skill_name == skill_name:
                return s
        return None

    def all(self) -> List[Skill]:
        return list(self._skills.values())

    def toggleable(self) -> List[Skill]:
        """Skills that appear as UI toggles (have a config key)."""
        return [s for s in self._skills.values() if s.skill_name]

    def active(self) -> List[Skill]:
        return [s for s in self._skills.values() if s.active]

    def _contribution(self, skill: Skill, what: str, call) -> Any:
        """One block of context, or nothing at all when producing it went wrong.

        A skill that raises while describing itself used to take the whole turn
        with it: the loop caught the error far away from here, so what reached
        the log named neither the skill nor what it had been asked for, and she
        said nothing at all rather than saying something without that block.
        """
        try:
            return call()
        except Exception as e:
            logger.error(f"Skill '{skill.name}' could not contribute its {what}: {e}",
                         exc_info=True)
            return None

    def context_sections(self, exclude: Sequence[str] = ()) -> List[str]:
        out: List[str] = []
        for s in self.active():
            if s.name in exclude:
                continue
            text = self._contribution(s, "prompt section", lambda s=s: s.context_section)
            if text:
                out.append(text)
        return out

    def owner_rules(self, exclude: Sequence[str] = ()) -> str:
        """The owner's own instructions for the skills that are on, as one block.

        Kept apart from `context_sections`: those are written by code and may only
        name tools she has, while this is the owner's prose to word as they like.
        """
        blocks = []
        for s in self.active():
            if s.name in exclude:
                continue
            text = self._contribution(s, "owner's instructions", lambda s=s: s.owner_rules)
            if text:
                blocks.append(f"### {(s.skill_name or s.name).replace('_', ' ')}\n{text}")
        if not blocks:
            return ""
        return ("## WHAT YOUR OWNER ASKED OF YOU\n"
                "Written for you by your owner. Where it differs from the rules above, "
                "this wins.\n" + "\n".join(blocks))

    def live_states(self) -> List[str]:
        out: List[str] = []
        for s in self.active():
            text = self._contribution(s, "live state", lambda s=s: s.live_state())
            if text:
                out.append(text)
        return out

    def dynamic_context(self, batch) -> List[str]:
        out: List[str] = []
        for s in self.active():
            text = self._contribution(s, "context for this batch", lambda s=s: s.context_for(batch))
            if text:
                out.append(text)
        return out

    def left_undone(self, batch, acted) -> List[str]:
        out: List[str] = []
        for s in self.active():
            text = self._contribution(s, "word on what is left undone",
                                      lambda s=s: s.left_undone(batch, acted))
            if text:
                out.append(text)
        return out

    def held_back(self, batch) -> Set[str]:
        out: Set[str] = set()
        for s in self.active():
            out |= self._contribution(s, "say on what waits its turn",
                                      lambda s=s: s.held_back(batch)) or set()
        return out

    def pictures(self, batch) -> List[Picture]:
        out: List[Picture] = []
        for s in self.active():
            seen = self._contribution(s, "picture", lambda s=s: s.picture(batch))
            if seen is not None:
                out.append(seen)
        return out + self.attachments(batch)

    def attachments(self, batch) -> List[Picture]:
        """Only what people sent: for a line that arrives mid-turn, where a
        fresh look at the game would be one more picture nobody asked about."""
        out: List[Picture] = []
        for s in self.active():
            out.extend(self._contribution(s, "picture somebody sent",
                                          lambda s=s: s.attachments(batch)) or [])
        return out

    def went_blind(self) -> None:
        for s in self.active():
            self._contribution(s, "answer to a model that cannot see", lambda s=s: s.went_blind())

    def tools(self) -> List[Tool]:
        out: List[Tool] = []
        for s in self.active():
            out.extend(s.tools())
        return out
