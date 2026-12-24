"""Model pools per role: round-robin to spread load, fallback on failure.

A pool is a list of `provider:model` specs, split on the FIRST `:` so
OpenRouter ids keep their `/` and their `:free` suffix.

- `mind` — the consciousness. Must support tool calling: she speaks only
  through tools, so a model without it would never say anything.
- `background` — diary, dreamer, profiles. Slow and cheap is fine,
  and it must never compete with the mind.
"""

import asyncio
import re
from typing import Any, Callable, Dict, List, Optional

from src.core.agent.llm_client import LLMClient
from src.core.agent.types import AssistantMessage
from src.utils.logger import get_logger

logger = get_logger("bea.agent.registry")

MIND = "mind"
BACKGROUND = "background"

# a configuration mistake, not a hiccup: it fails identically forever
_NO_TOOLS_RE = re.compile(
    r"(tool|function)[\s_-]*(call|use|choice)?.{0,40}(not|un)[\s_-]*(support|available|allowed)"
    r"|does not support tools",
    re.IGNORECASE,
)


class ModelPoolError(RuntimeError):
    """No usable model for a role, or every model in the pool failed."""


class NoMind(LLMClient):
    """What stands in the mind's place until somebody gives her a model.

    The dashboard is where a key is pasted, so it has to open without one: she
    is there, she remembers, and a line written to her is answered with what is
    missing instead of with a process that refused to start.
    """

    missing = True
    model_name = ""

    def __init__(self, why: str) -> None:
        self.why = why

    async def complete(self, messages, tools=None, response_format=None) -> AssistantMessage:
        raise ModelPoolError(self.why)

    async def complete_json(self, user_input, system_prompt=None, history=None):
        raise ModelPoolError(self.why)

    def reload_config(self, config) -> None:
        """Nothing to reload: a key that arrives makes another client."""


def mind_of(registry) -> LLMClient:
    """The mind's client, or its stand-in when there is no usable model."""
    try:
        return registry.get(MIND)
    except ModelPoolError as e:
        return NoMind(str(e))


class LiveRole(LLMClient):
    """A role's client looked up at every call instead of kept.

    What works in the background holds on to its client for as long as she is
    up. Handed the client itself, it went on calling the provider of the day she
    started after another one was chosen in the dashboard, and on a start with
    no key at all it would have waited for one that had already come.
    """

    def __init__(self, pick: Callable[[], Any]) -> None:
        self._pick = pick

    @property
    def model_name(self) -> str:
        return getattr(self._pick(), "model_name", "") or ""

    async def complete(self, messages, tools=None, response_format=None) -> AssistantMessage:
        return await self._pick().complete(messages, tools=tools, response_format=response_format)

    async def stream_complete(self, messages, tools=None, *, on_tool_delta=None):
        return await self._pick().stream_complete(messages, tools=tools, on_tool_delta=on_tool_delta)

    async def complete_json(self, user_input, system_prompt=None, history=None):
        return await self._pick().complete_json(user_input, system_prompt, history)

    def reload_config(self, config) -> None:
        """The registry reloads the client this one looks up."""


def looks_like_missing_tool_support(error: BaseException) -> bool:
    return bool(_NO_TOOLS_RE.search(str(error)))


class RotatingClient(LLMClient):
    """Rotates through a pool on each call; on failure, tries the next one."""

    def __init__(self, clients: List[LLMClient], *, name: str = "") -> None:
        if not clients:
            raise ModelPoolError("RotatingClient needs at least one client")
        self._clients = clients
        self._index = 0
        self.name = name or f"pool[{len(clients)}]"
        # who answered the most recent call, for anything that wants to know
        # which model a turn was actually served by
        self._last_client: Optional[LLMClient] = None

    @property
    def clients(self) -> List[LLMClient]:
        return list(self._clients)

    @property
    def model_name(self) -> str:
        used = self._last_client
        return getattr(used, "model_name", "") if used is not None else ""

    def _order(self) -> List[LLMClient]:
        """The pool starting at the next client, then everyone else as fallback."""
        n = len(self._clients)
        start = self._index
        # advancing here, not on success, is what spreads the load
        self._index = (start + 1) % n
        return [self._clients[(start + i) % n] for i in range(n)]

    async def complete(self, messages, tools=None, response_format=None) -> AssistantMessage:
        return await self._attempt(
            lambda c: c.complete(messages, tools=tools, response_format=response_format),
            tools_needed=bool(tools),
        )

    async def stream_complete(self, messages, tools=None, *, on_tool_delta=None):
        # on a failure the fallback says the turn whole: a client that died
        # mid-stream may already have handed a line to the room, and blending a
        # second voice onto that same line reads as one sentence from two people
        return await self._attempt(
            lambda c: c.stream_complete(messages, tools=tools, on_tool_delta=on_tool_delta),
            tools_needed=bool(tools),
            fallback=lambda c: c.complete(messages, tools=tools),
        )

    async def complete_json(self, user_input, system_prompt=None, history=None):
        return await self._attempt(
            lambda c: c.complete_json(user_input, system_prompt, history),
            tools_needed=False,
        )

    async def _attempt(self, call, *, tools_needed: bool, fallback=None):
        last: Optional[BaseException] = None
        for client in self._order():
            label = _label(client)
            try:
                # the first one is allowed to stream; anyone picking up after a
                # failure must produce a whole, self-contained answer
                task = call if last is None or fallback is None else fallback
                result = await task(client)
                self._last_client = client
                return result
            except asyncio.CancelledError:
                raise
            except Exception as e:
                last = e
                if tools_needed and looks_like_missing_tool_support(e):
                    logger.error(
                        f"Model {label} does not support tool calling and cannot serve the "
                        f"mind. Remove it from the 'mind' pool."
                    )
                else:
                    logger.warning(f"Model {label} failed, trying the next one: {e}")
        raise ModelPoolError(f"every model in {self.name} failed. Last error: {last}")

    def reload_config(self, config) -> None:
        for client in self._clients:
            try:
                client.reload_config(config)
            except Exception as e:
                logger.error(f"Reload failed for {_label(client)}: {e}")


class ModelRegistry:
    """Builds and caches one client (or pool) per role."""

    def __init__(self, config) -> None:
        self.config = config
        self._cache: Dict[str, LLMClient] = {}

    def get(self, role: str = MIND) -> LLMClient:
        cached = self._cache.get(role)
        if cached is not None:
            return cached

        clients = [c for spec in self._specs(role) if (c := self._build(spec)) is not None]
        if not clients:
            raise ModelPoolError(
                f"No usable model for role '{role}'. Check config.models['{role}'] "
                f"and the matching API keys."
            )
        client = clients[0] if len(clients) == 1 else RotatingClient(
            clients, name=f"{role}[{', '.join(_label(c) for c in clients)}]"
        )
        self._cache[role] = client
        logger.info(f"Role '{role}': {len(clients)} model(s) — {_label(client)}")
        return client

    def reload_config(self, config) -> None:
        """Config changed: drop the cache so new specs and keys take effect."""
        self.config = config
        for client in self._cache.values():
            try:
                client.reload_config(config)
            except Exception as e:
                logger.error(f"Reload failed for {_label(client)}: {e}")
        self._cache.clear()

    # --- spec resolution ----------------------------------------------------

    def _specs(self, role: str) -> List[str]:
        specs = (getattr(self.config, "models", None) or {}).get(role) or []
        if specs:
            return [s for s in specs if s]
        return self._legacy_specs(role)

    def fallback(self) -> str:
        """What a role with no pool of its own thinks with, or nothing."""
        provider = getattr(self.config, "llm_provider", "openrouter")
        model = getattr(self.config, f"{provider}_model", "")
        return f"{provider}:{model}" if model else ""

    def _legacy_specs(self, role: str) -> List[str]:
        """Falls back to the pre-pool `llm_provider` + `<provider>_model` fields."""
        spec = self.fallback()
        if not spec:
            return []
        logger.info(f"Role '{role}': no pool configured, using {spec}")
        return [spec]

    def _build(self, spec: str) -> Optional[LLMClient]:
        provider, sep, model = spec.partition(":")
        provider, model = provider.strip().lower(), model.strip()
        if not sep or not model:
            logger.warning(f"Invalid model spec (expected 'provider:model'): {spec!r}")
            return None

        from src.modules.llm.factory import LLMConfigError, build_client
        try:
            return build_client(provider, model, self.config)
        except LLMConfigError as e:
            logger.warning(f"Skipping {spec}: {e}")
            return None


def _label(client: Any) -> str:
    name = getattr(client, "name", "")
    if name:
        return str(name)
    model = getattr(client, "model_name", "")
    return f"{type(client).__name__}({model})" if model else type(client).__name__


__all__ = [
    "ModelRegistry", "RotatingClient", "ModelPoolError", "NoMind", "LiveRole", "mind_of", "MIND", "BACKGROUND",
    "looks_like_missing_tool_support",
]
