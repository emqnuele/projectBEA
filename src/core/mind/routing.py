"""Which conversation a perception belongs to — a tag, not a fork.

One loop, one context: every perception lands in the same frame of the same
turn. The key only says *where it came from* (for the provenance tag, the
follow-up gate and the per-key cooldowns), never which mind answers it.

A PlatformSkill sets `conversation_key` on the perception it emits; what
follows is the fallback for senses that don't.
"""

from typing import Optional

from src.core.perception.types import Perception, PerceptionKind

STAGE = "stage"

# the owner's own chat with her, on the page: a conversation like a telegram DM,
# and never the room she talks in
DASHBOARD_PLATFORM = "dashboard"
DASHBOARD_CHANNEL = "owner"
DASHBOARD = f"{DASHBOARD_PLATFORM}:{DASHBOARD_CHANNEL}"


def conversation_key(p: Perception) -> str:
    """The conversation a perception belongs to, or `STAGE`."""
    explicit = (p.meta or {}).get("conversation_key")
    if explicit:
        return str(explicit)

    # typed or into the page's microphone, it was said to her there
    if p.surface == "chat:ui":
        return DASHBOARD

    # her voice, her body and the console are the stage by nature
    if p.kind in (PerceptionKind.VOICE, PerceptionKind.GAME,
                  PerceptionKind.ACTION, PerceptionKind.IDLE):
        return STAGE

    # written text with a channel is a conversation with a key
    if p.kind is PerceptionKind.CHAT:
        channel = (p.meta or {}).get("channel_id")
        if channel:
            platform = p.author.platform if p.author else p.surface
            return f"{platform}:{channel}"
    return STAGE


def purpose_of(p: Perception) -> str:
    """What a turn about this perception is spent on, for the token count."""
    if p.surface in ("screen", "director"):
        return p.surface
    if p.kind in (PerceptionKind.IDLE, PerceptionKind.SYSTEM):
        return "initiative"
    if p.kind is PerceptionKind.VOICE:
        return "call" if p.surface == "voice:discord" else "dashboard"
    if p.kind is PerceptionKind.ACTION and p.surface == "web":
        return "web"
    undelivered = (p.meta or {}).get("undelivered")
    if undelivered:
        return platform_of(str(undelivered))
    if p.kind in (PerceptionKind.GAME, PerceptionKind.ACTION):
        return "minecraft"
    key = conversation_key(p)
    platform = platform_of(key) if key != STAGE else (p.author.platform if p.author else "")
    return "dashboard" if platform == "ui" else platform or "other"


def is_stage(p: Perception) -> bool:
    return conversation_key(p) == STAGE


def channel_of(key: str) -> Optional[str]:
    """The channel id inside a conversation key, or None."""
    _, sep, channel = key.partition(":")
    return channel if sep and channel else None


def platform_of(key: str) -> str:
    return key.partition(":")[0]
