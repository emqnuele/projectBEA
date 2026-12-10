"""What she is up to in the game: one goal, who it is with, and the next step.

The conversation is summed up and cut as it grows, and what she was in the
middle of used to go with it. The goal lives outside of it: one per server, in
`data/minecraft/goals.json`, shown with the game state in every turn.
"""

import asyncio
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from src.core.agent.tools import ToolRegistry
from src.core.skills.minecraft.client import MinecraftClient
from src.core.skills.minecraft.places import server_of

GOALS_FILE = Path(__file__).resolve().parents[4] / "data" / "minecraft" / "goals.json"

# one line each: a goal that needs a paragraph is a plan, and it is read every turn
MAX_TEXT = 160

GOAL_DESC = (
    "Set what you are up to in the game: the goal, who it is with, and the very next step. "
    "It stays in front of you in every turn, even long after. Update next_step as you get on, "
    "replace the goal when you want something else, and call it with an empty goal when it is done."
)


class Goals:
    def __init__(self, path: Path = GOALS_FILE):
        self.path = path
        self._data: Dict[str, Dict[str, Any]] = {}
        self._write_lock = threading.Lock()
        self._taken = 0
        self._written = 0
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self._data = {k: v for k, v in loaded.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            pass

    def get(self, server: str) -> Optional[Dict[str, Any]]:
        return self._data.get(server)

    def set(self, server: str, goal: str, with_whom: str = "", next_step: str = "") -> None:
        self._data[server] = {"goal": _line(goal), "with": _line(with_whom),
                              "next": _line(next_step), "since": int(time.time())}

    def clear(self, server: str) -> bool:
        return self._data.pop(server, None) is not None

    def render(self, server: str) -> str:
        """ "build a house, with Marco; next: gather 20 logs"; empty when there is none."""
        g = self.get(server)
        if not g or not g.get("goal"):
            return ""
        text = str(g["goal"])
        if g.get("with"):
            text += f", with {g['with']}"
        if g.get("next"):
            text += f"; next: {g['next']}"
        return text

    def snapshot(self) -> Tuple[int, str]:
        self._taken += 1
        return self._taken, json.dumps(self._data, indent=1, sort_keys=True, ensure_ascii=False)

    def write(self, number: int, text: str) -> None:
        """Write one snapshot atomically; blocking. An older one never lands over a newer."""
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


def _line(text: Any) -> str:
    return " ".join(str(text or "").split())[:MAX_TEXT]


def register_goal_tool(registry: ToolRegistry, client: MinecraftClient, goals: Goals,
                       surface: str = "game:mc") -> None:
    async def set_goal(goal: str = "", with_whom: str = "", next_step: str = "") -> str:
        server = server_of(client.latest_state)
        if not str(goal or "").strip():
            goals.clear(server)
            await goals.save()
            return "You have no goal in the game now."
        goals.set(server, goal, with_whom, next_step)
        await goals.save()
        return f"Your goal: {goals.render(server)}. Setting it does nothing by itself: start on it."

    registry.add("set_goal", GOAL_DESC, {
        "type": "object",
        "properties": {
            "goal": {"type": "string", "description": "In a few words; empty when it is done."},
            "with_whom": {"type": "string", "description": "The player you do it with, if any."},
            "next_step": {"type": "string", "description": "The very next thing to do for it."},
        },
        "required": ["goal"],
    }, set_goal, surface=surface)
