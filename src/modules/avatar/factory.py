"""The one place that knows how to build an avatar backend.

Same shape as `llm/factory.py`: the engine asks for a backend by name and never
imports a concrete one, so giving Bea a new kind of body is a branch here and
nothing else.
"""

from typing import Callable, Dict

from src.interfaces.base_interfaces import AvatarInterface, OBSInterface
from src.utils.logger import get_logger

logger = get_logger("bea.avatar.factory")

DEFAULT_BACKEND = "png"


def png_render(config) -> str:
    """Where the png avatar is drawn: an OBS source, or the browser source."""
    render = (getattr(config, "stage", None) or {}).get("png_render", "obs")
    return render if render in ("obs", "stage") else "obs"


def _png(config, obs, publisher):
    if png_render(config) == "stage":
        if publisher is not None:
            from src.modules.avatar.png_stage import PngStageAvatar
            return PngStageAvatar(config, publisher)
        logger.warning("The browser-source png avatar needs a stage channel; drawing it in OBS instead.")
    from src.modules.avatar.png import PngAvatar
    return PngAvatar(config, obs)


def _model(config, obs, publisher):
    from src.modules.avatar.model3d import Model3DAvatar
    return Model3DAvatar(config, publisher)


def _vtube_studio(config, obs, publisher):
    from src.modules.avatar.vtube_studio import VTubeStudioAvatar
    return VTubeStudioAvatar(config)


# name -> builder. Imports live inside the builders so that choosing the PNG
# backend never pays for the ones it is not using.
BUILDERS: Dict[str, Callable[..., AvatarInterface]] = {
    "png": _png,
    "model": _model,
    "vtube_studio": _vtube_studio,
}

# backends that cannot work without somewhere to publish to
NEEDS_PUBLISHER = frozenset({"model"})


def backend_name(config) -> str:
    """The configured backend, or the default when it is not one we have."""
    name = (getattr(config, "stage", None) or {}).get("avatar_backend", DEFAULT_BACKEND)
    if name in BUILDERS:
        return name
    # a typo in config.json must not leave her invisible for a whole stream
    logger.warning(
        f"Unknown avatar backend {name!r}; falling back to {DEFAULT_BACKEND!r}. "
        f"Valid: {', '.join(sorted(BUILDERS))}."
    )
    return DEFAULT_BACKEND


def backend_key(config) -> str:
    """The backend plus the choice that changes which class draws it, so a switch rebuilds it."""
    name = backend_name(config)
    if name == "png" and png_render(config) == "stage":
        return "png:stage"
    return name


def build_avatar(config, obs: OBSInterface, publisher=None) -> AvatarInterface:
    """The avatar described by `stage.avatar_backend`.

    `publisher` is how a backend reaches the browser source. A backend that is
    drawn elsewhere is mirrored to it, so the dashboard can show her too.
    """
    name = backend_name(config)
    if name in NEEDS_PUBLISHER and publisher is None:
        logger.warning(f"The {name!r} avatar needs a stage channel; using {DEFAULT_BACKEND!r}.")
        name = DEFAULT_BACKEND
    avatar = BUILDERS[name](config, obs, publisher)
    logger.info(f"Avatar backend: {name}")
    if publisher is not None and backend_key(config) not in ("model", "png:stage"):
        from src.modules.avatar.mirror import MirroredAvatar
        return MirroredAvatar(avatar, config, publisher)
    return avatar
