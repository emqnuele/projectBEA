"""Which body the companion screen can draw, decided in one place.

The page, the mirror and the stage settings all ask the same question: is there
a model, are there pictures, or is there nothing to show yet.
"""

from pathlib import Path
from typing import Optional

from src.modules.avatar.factory import backend_key

# the backends that already publish to the stage channel, and the body each draws
_ON_STAGE = {"model": "model", "png:stage": "png"}


def _has_model(config) -> bool:
    path = (getattr(config, "stage", None) or {}).get("model_path")
    return bool(path) and Path(path).is_file()


def _has_pictures(config) -> bool:
    avatar_map = getattr(config, "avatar_map", None) or {}
    return any(
        (slots or {}).get("idle") and (slots or {}).get("talking") and Path(slots["idle"]).is_file()
        for slots in avatar_map.values()
    )


def mirrored_body(config) -> Optional[str]:
    """The stage body to run beside an avatar drawn elsewhere, or None for no mirror."""
    if backend_key(config) in _ON_STAGE:
        return None
    if _has_model(config):
        return "model"
    return "png" if _has_pictures(config) else None


def companion_body(config) -> str:
    """`model`, `png`, or `none` when there is nothing to draw."""
    own = _ON_STAGE.get(backend_key(config))
    if own is None:
        return mirrored_body(config) or "none"
    present = _has_model(config) if own == "model" else _has_pictures(config)
    return own if present else "none"
