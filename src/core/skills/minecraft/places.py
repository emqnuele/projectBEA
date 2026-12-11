"""Places she remembers in a world: home, the mine, the spots where she died.

Kept per server (the address the mod announces in the state's `world.server`),
so a place from one world is never walked to in another. They live in RAM and
reach `data/minecraft/places.json` through `save()`: the text is taken on the
event loop, where the places change, and written in a thread.

Deaths are kept apart from the places she names, the last few of them, newest
first, each with what she dropped there: one death used to overwrite the one
before, and with it where her things were still lying. They are walked to like
any place, as death_1 (the last), death_2 and so on; last_death is death_1.
"""

import asyncio
import json
import math
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PLACES_FILE = Path(__file__).resolve().parents[4] / "data" / "minecraft" / "places.json"
# a handful a world: more is a list nobody reads again
MAX_PLACES = 24
MAX_NAME = 32
DEATH = "last_death"
# enough to go back for what she dropped across a bad evening, few enough to read in one line
MAX_DEATHS = 5
DEATH_PREFIX = "death_"
# items named per death in her frame; the rest are counted
DEATH_ITEMS_SHOWN = 3
FORMAT = 2


def normalize(name: str) -> str:
    """ "My Home " and "my_home" are one place."""
    return "_".join(str(name or "").strip().lower().split())[:MAX_NAME]


def death_index(name: str) -> Optional[int]:
    """0 for last_death and death_1, 1 for death_2...; None for a name that is not a death."""
    key = normalize(name)
    if key == DEATH:
        return 0
    if key.startswith(DEATH_PREFIX) and key[len(DEATH_PREFIX):].isdigit():
        n = int(key[len(DEATH_PREFIX):])
        return n - 1 if n >= 1 else None
    return None


def _ago(seconds: float) -> str:
    if seconds < 90:
        return "just now"
    if seconds < 90 * 60:
        return f"{seconds / 60:.0f} min ago"
    if seconds < 36 * 3600:
        return f"{seconds / 3600:.0f} h ago"
    return f"{seconds / 86400:.0f} days ago"


def server_of(state: Optional[Dict[str, Any]]) -> str:
    return str(((state or {}).get("world") or {}).get("server") or "unknown")


class Places:
    def __init__(self, path: Path = PLACES_FILE):
        self.path = path
        self._data: Dict[str, Dict[str, Dict[str, Any]]] = {}
        # per server, newest first
        self._deaths: Dict[str, List[Dict[str, Any]]] = {}
        # two saves at once used to share one tmp file and serialise the places while the loop
        # changed them: 646 of 1200 concurrent saves failed. Now each write has its own tmp file,
        # one writes at a time, and an older snapshot never lands over a newer one
        self._write_lock = threading.Lock()
        self._taken = 0
        self._written = 0
        if path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self._load(loaded)
            except (OSError, ValueError):
                self._data, self._deaths = {}, {}

    def _load(self, loaded: Dict[str, Any]) -> None:
        if loaded.get("format") == FORMAT:
            self._data = dict(loaded.get("places") or {})
            self._deaths = {k: list(v) for k, v in (loaded.get("deaths") or {}).items()}
            return
        # the first file kept only places, the last death among them as last_death
        self._data = loaded
        for server, places in loaded.items():
            old = places.pop(DEATH, None) if isinstance(places, dict) else None
            if old:
                self._deaths[server] = [{**old, "at": old.get("saved_at", 0), "cause": "", "lost": []}]

    def remember(self, server: str, name: str, x: float, y: float, z: float,
                 dimension: str = "minecraft:overworld") -> str:
        """Store (or move) a place; returns the name it was kept under."""
        key = normalize(name)
        places = self._data.setdefault(server, {})
        places[key] = _point(x, y, z, dimension)
        if len(places) > MAX_PLACES:
            oldest = min(places, key=lambda k: places[k].get("saved_at", 0))
            del places[oldest]
        return key

    def died(self, server: str, x: float, y: float, z: float, dimension: str = "minecraft:overworld",
             cause: str = "", lost: Optional[List[str]] = None) -> str:
        """Keep a death, newest first, with what she dropped; returns its name (death_1)."""
        deaths = self._deaths.setdefault(server, [])
        point = _point(x, y, z, dimension)
        deaths.insert(0, {**point, "at": point["saved_at"], "cause": str(cause or ""),
                          "lost": [str(i) for i in (lost or [])]})
        del deaths[MAX_DEATHS:]
        return DEATH_PREFIX + "1"

    def deaths(self, server: str) -> List[Dict[str, Any]]:
        """Newest first."""
        return list(self._deaths.get(server, []))

    def get(self, server: str, name: str) -> Optional[Dict[str, Any]]:
        n = death_index(name)
        if n is not None:
            deaths = self._deaths.get(server, [])
            return deaths[n] if n < len(deaths) else None
        return self._data.get(server, {}).get(normalize(name))

    def forget(self, server: str, name: str) -> bool:
        n = death_index(name)
        if n is not None:
            deaths = self._deaths.get(server, [])
            return deaths.pop(n) is not None if n < len(deaths) else False
        return self._data.get(server, {}).pop(normalize(name), None) is not None

    def names(self, server: str) -> list:
        """Her named places, then her deaths, last first."""
        deaths = [f"{DEATH_PREFIX}{i + 1}" for i in range(len(self._deaths.get(server, [])))]
        return sorted(self._data.get(server, {})) + deaths

    def render(self, server: str, here: Optional[Tuple[float, float, float]] = None,
               dimension: str = "minecraft:overworld", now: Optional[float] = None) -> str:
        """ "home (10, -57, 3) 12m, portal (0, 70, 0) in the_nether; deaths: death_1 (0, -60, 5) 8m,
        4 min ago, lost Iron Pickaxe x1"; empty when there is nothing."""
        parts = [f"{name} {_where(p, here, dimension)}" for name, p in sorted(self._data.get(server, {}).items())]
        line = ", ".join(parts)
        deaths = self._deaths.get(server, [])
        if deaths:
            now = time.time() if now is None else now
            told = []
            for i, d in enumerate(deaths):
                said = f"{DEATH_PREFIX}{i + 1} {_where(d, here, dimension)}, {_ago(now - d.get('at', now))}"
                lost = d.get("lost") or []
                if lost:
                    shown = ", ".join(lost[:DEATH_ITEMS_SHOWN])
                    more = len(lost) - DEATH_ITEMS_SHOWN
                    said += f", lost {shown}" + (f" and {more} more" if more > 0 else "")
                told.append(said)
            line = (line + "; " if line else "") + "deaths, last first: " + "; ".join(told)
        return line

    def snapshot(self) -> Tuple[int, str]:
        """The places as they are now, as the text to write, numbered in the order taken."""
        self._taken += 1
        return self._taken, json.dumps({"format": FORMAT, "places": self._data, "deaths": self._deaths},
                                       indent=1, sort_keys=True)

    def write(self, number: int, text: str) -> None:
        """Write one snapshot atomically; blocking. A snapshot older than the one on disk is skipped."""
        with self._write_lock:
            if number <= self._written:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(text)
                os.replace(tmp, self.path)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
            self._written = number

    async def save(self) -> None:
        """Snapshot here, on the loop; write in a thread."""
        number, text = self.snapshot()
        await asyncio.to_thread(self.write, number, text)


def _point(x: float, y: float, z: float, dimension: str) -> Dict[str, Any]:
    return {"x": int(math.floor(x)), "y": int(math.floor(y)), "z": int(math.floor(z)),
            "dimension": dimension, "saved_at": int(time.time())}


def _where(p: Dict[str, Any], here: Optional[Tuple[float, float, float]], dimension: str) -> str:
    """ "(10, -57, 3) 12m", or "(0, 70, 0) in the_nether"."""
    where = f"({p['x']}, {p['y']}, {p['z']})"
    if p.get("dimension", dimension) != dimension:
        return where + " in " + str(p.get("dimension", "")).split(":")[-1]
    if here is not None:
        return where + f" {math.dist(here, (p['x'], p['y'], p['z'])):.0f}m"
    return where
