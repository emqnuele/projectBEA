"""A voice made of several: `af_heart:60+af_bella:40`.

An engine whose voices are vectors can speak in any point between them, and
the average of two is a voice nobody else has. It is written in the same field
as a plain voice, so everything that stores, shows or plans for a voice id
keeps working, and a single id is simply a blend of one.
"""

from typing import Any, Callable, List, Tuple

Part = Tuple[str, float]

MAX_PARTS = 4


def parse(spec: str) -> List[Part]:
    """`[(voice id, share)]`, shares adding up to 1. Empty when nothing was named.

    A missing or unreadable weight counts like every other one, so
    `af_heart+af_bella` is half and half.
    """
    parts: List[Part] = []
    for piece in str(spec or "").split("+"):
        name, _, weight = piece.partition(":")
        name = name.strip()
        if not name:
            continue
        try:
            share = float(weight) if weight.strip() else 1.0
        except ValueError:
            share = 1.0
        if share > 0:
            parts.append((name, share))
    parts = parts[:MAX_PARTS]
    total = sum(share for _, share in parts)
    return [(name, share / total) for name, share in parts]


def is_blend(spec: str) -> bool:
    return len(parse(spec)) > 1


def main_voice(spec: str) -> str:
    """The voice that carries the blend: the language and the accent are its own."""
    parts = parse(spec)
    return max(parts, key=lambda part: part[1])[0] if parts else ""


def mix(spec: str, style_of: Callable[[str], Any]) -> Any:
    """The weighted average of the named styles. `style_of` raises on an unknown one."""
    parts = parse(spec)
    if not parts:
        raise KeyError("no voice was named")
    if len(parts) == 1:
        return style_of(parts[0][0])
    return sum(style_of(name) * share for name, share in parts)
