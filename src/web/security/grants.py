"""Who may call what: the one table, and finding which route a request would reach.

Anything not written here is for the owner only, so a route added tomorrow can
only be too closed. Access for anybody else exists only as a row.
"""

from enum import Enum
from typing import Dict, FrozenSet, Optional, Sequence, Tuple

from fastapi.routing import iter_route_contexts
from starlette.routing import BaseRoute


class Principal(Enum):
    OWNER = "owner"      # a signed-in browser; anybody local while sign-in is off
    BOT = "bot"          # the discord bot's per-process token
    STAGE = "stage"      # the OBS browser source's key
    WEBHOOK = "webhook"  # the donation secret
    PUBLIC = "public"


Grant = FrozenSet[Principal]

OWNER_ONLY: Grant = frozenset({Principal.OWNER})
_PUBLIC: Grant = frozenset({Principal.PUBLIC})
_BOT: Grant = frozenset({Principal.BOT})
_STAGE: Grant = frozenset({Principal.OWNER, Principal.STAGE})

HTTP_GRANTS: Dict[Tuple[str, str], Grant] = {
    ("GET", "/health"): _PUBLIC,
    ("GET", "/auth/session"): _PUBLIC,
    ("POST", "/auth/login"): _PUBLIC,
    ("POST", "/auth/setup"): _PUBLIC,
    ("POST", "/auth/open"): _PUBLIC,
    ("POST", "/stage/session"): _PUBLIC,
    # the static shells: the login screen and the browser source have to load
    ("GET", "/stage"): _PUBLIC,
    ("GET", "/assets"): _PUBLIC,
    ("GET", "/{full_path:path}"): _PUBLIC,

    ("POST", "/discord/chat"): _BOT,
    ("POST", "/discord/audio"): _BOT,
    ("POST", "/voice/transcript"): _BOT,
    ("POST", "/voice/early"): _BOT,
    # the dashboard's stop button and somebody talking over her in the call
    ("POST", "/interrupt"): frozenset({Principal.OWNER, Principal.BOT}),

    ("GET", "/stage/config"): _STAGE,
    ("GET", "/stage/model"): _STAGE,
    ("GET", "/stage/clips"): _STAGE,
    ("GET", "/stage/clips/{name}"): _STAGE,
    ("GET", "/stage/stream"): _STAGE,
    ("GET", "/stage/preview"): _STAGE,

    ("POST", "/webhook/donation"): frozenset({Principal.WEBHOOK}),
}

WEBSOCKET_GRANTS: Dict[str, Grant] = {"/voice/ws": _BOT}

# reads that do something on the way: another site must not be able to fire them
SIDE_EFFECT_READS = frozenset({"/update", "/vts/model"})


def route_template(routes: Sequence[BaseRoute], method: str, path: str) -> Optional[str]:
    """The path template of the first route that fully matches, as the router will pick it.

    A mount answers every method, and is named by its prefix.
    """
    for context in iter_route_contexts(routes):
        regex = getattr(context, "path_regex", None)
        if regex is None or not context.path or not regex.match(path):
            continue
        methods = context.methods
        if methods is None or method in methods:
            return context.path
    return None


def grant_for(routes: Sequence[BaseRoute], method: str, path: str) -> Grant:
    template = route_template(routes, method, path)
    if template is None:
        return OWNER_ONLY
    return HTTP_GRANTS.get((method, template), OWNER_ONLY)
