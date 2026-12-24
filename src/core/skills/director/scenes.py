"""The scenes OBS has. Asked by her and by the settings page, which needs them with the skill off."""

from dataclasses import dataclass, field
from typing import Any, List

from src.interfaces.base_interfaces import OBSUnavailable
from src.utils.logger import get_logger

logger = get_logger("bea.skills.director")


@dataclass(frozen=True)
class Scenes:
    connected: bool = False
    names: List[str] = field(default_factory=list)
    on_air: str = ""


async def read_scenes(obs: Any) -> Scenes:
    if obs is None or not getattr(obs, "connected", False):
        return Scenes()
    try:
        found = await obs.ask(lambda c: c.send("GetSceneList", raw=True)) or {}
    except OBSUnavailable as e:
        logger.debug(f"reading the scenes failed: {e}")
        return Scenes()
    # obs counts from the bottom of its own list
    return Scenes(True, [str(s.get("sceneName")) for s in reversed(found.get("scenes") or [])],
                  str(found.get("currentProgramSceneName") or ""))
