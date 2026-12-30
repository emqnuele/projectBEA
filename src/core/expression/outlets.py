"""Where her voice is allowed to come out.

Two switches under one: out loud on this machine (the speakers, a dashboard
page, the stream) and inside a Discord call. Every place that decides whether
she may be heard asks here, so "she never talks" has one definition.
"""

from typing import Any, Dict

KEY = "speak"

VOICE = "voice"
WRITTEN = "written"


def block(config: Any) -> Dict[str, Any]:
    skills = getattr(config, "skills", None) or {}
    return skills.get(KEY) or {}


def enabled(config: Any) -> bool:
    return bool(block(config).get("enabled", True))


def aloud(config: Any) -> bool:
    """Whether she may be heard on this machine."""
    return enabled(config) and bool(block(config).get("aloud", True))


def in_calls(config: Any) -> bool:
    """Whether she may be heard in a Discord call."""
    return enabled(config) and bool(block(config).get("calls", True))


def allowed(config: Any, route: str) -> bool:
    return in_calls(config) if route == "call" else aloud(config)


def dashboard_written(config: Any) -> bool:
    """Whether the dashboard chat is only written, rather than read out loud as well."""
    return not aloud(config) or block(config).get("dashboard", VOICE) == WRITTEN
