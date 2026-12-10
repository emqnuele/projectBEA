"""Who is near her: how far, on which side, and whether they are coming or going.

A name and a distance is not enough to be with somebody: she could not tell the
person behind her from the one walking off. The side is read against where she
is looking, the movement against where they were a moment ago.
"""

import math
import time
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Tuple

# what a jar that does not list people scans for entities, and so for players
OLD_RADIUS = 20
# how far back a distance is compared, and how much it must change to be movement
TREND_SECONDS = 2.0
TREND_BLOCKS = 1.0
# forget where somebody was once they have been out of sight this long
FORGET_SECONDS = 10.0

_SIDES = ("in front of you", "ahead on your right", "on your right", "behind you on your right",
          "behind you", "behind you on your left", "on your left", "ahead on your left")


def nearby(state: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The players around her, nearest first, from a new jar's `people` or an old one's entities."""
    state = state or {}
    people = state.get("people")
    if not isinstance(people, list):
        people = [e for e in state.get("entities") or [] if e.get("is_player")]
    return sorted((p for p in people if p.get("name")), key=_distance)


def find(state: Optional[Dict[str, Any]], name: str) -> Optional[Dict[str, Any]]:
    wanted = str(name or "").strip().lower()
    return next((p for p in nearby(state) if str(p["name"]).lower() == wanted), None)


def side(state: Dict[str, Any], person: Dict[str, Any]) -> str:
    """Which side of her they are on, from where she is looking; empty when unknown."""
    me = state.get("player") or {}
    here, there = me.get("position") or {}, person.get("pos") or {}
    yaw = (me.get("rotation") or {}).get("yaw")
    if yaw is None or not {"x", "z"} <= set(here) or not {"x", "z"} <= set(there):
        return ""
    dx, dz = float(there["x"]) - float(here["x"]), float(there["z"]) - float(here["z"])
    if abs(dx) + abs(dz) < 0.1:
        return "right on top of you"
    # minecraft's yaw: 0 looks at +z and grows clockwise, so +90 is on her right
    turn = (math.degrees(math.atan2(-dx, dz)) - float(yaw)) % 360
    where = _SIDES[round(turn / 45) % 8]
    up = float(there.get("y", 0)) - float(here.get("y", 0))
    if abs(up) >= 4:
        where += f", {abs(up):.0f} {'above' if up > 0 else 'below'} you"
    return where


class People:
    """The last few seconds of where everybody was."""

    def __init__(self) -> None:
        self._seen: Dict[str, Deque[Tuple[float, float]]] = {}

    def update(self, state: Dict[str, Any], now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        for p in nearby(state):
            self._seen.setdefault(_key(p), deque(maxlen=8)).append((now, _distance(p)))
        for key in [k for k, v in self._seen.items() if now - v[-1][0] > FORGET_SECONDS]:
            del self._seen[key]

    def trend(self, person: Dict[str, Any]) -> str:
        stamps = self._seen.get(_key(person))
        if not stamps:
            return ""
        last, distance = stamps[-1]
        before = next((d for at, d in reversed(stamps) if last - at >= TREND_SECONDS), None)
        if before is None or abs(distance - before) < TREND_BLOCKS:
            return ""
        return "moving away" if distance > before else "coming closer"

    def lines(self, state: Optional[Dict[str, Any]]) -> List[str]:
        """Everybody near, always: that nobody is there is something she has to know too."""
        if not state or "player" not in state:
            return []
        here = nearby(state)
        radius = state.get("people_radius") or OLD_RADIUS
        out = []
        for p in here:
            pos = p.get("pos") or {}
            parts = [f"{_distance(p):.0f}m"]
            if {"x", "y", "z"} <= set(pos):
                parts[0] += f" at ({float(pos['x']):.0f}, {float(pos['y']):.0f}, {float(pos['z']):.0f})"
            parts += [x for x in (side(state, p), self.trend(p)) if x]
            out.append(f"{p['name']} {', '.join(parts)}")
        lines = [f"- people near you: {'; '.join(out)}" if out else
                 f"- people near you: nobody within {int(radius)} blocks"]
        near = {str(p["name"]).lower() for p in here}
        me = str((state.get("player") or {}).get("name") or "").lower()
        far = [n for n in (str(p.get("name") or "") for p in state.get("players_online") or [])
               if n and n.lower() not in near and n.lower() != me]
        if far:
            lines.append(f"- on the server, too far to see: {', '.join(far[:10])}")
        return lines


def _key(person: Dict[str, Any]) -> str:
    return str(person.get("uuid") or person.get("name") or "")


def _distance(person: Dict[str, Any]) -> float:
    try:
        return float(person.get("distance", 999.0))
    except (TypeError, ValueError):
        return 999.0
