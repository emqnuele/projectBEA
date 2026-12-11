import inspect
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from src.core.agent.types import ToolCall
from src.utils.logger import get_logger

logger = get_logger("bea.agent.tools")

# a handler may be sync or async; it always returns an observation string
ToolHandler = Callable[..., Any]


@dataclass
class Tool:
    """A capability exposed to the model as a callable function.

    `parameters` is a JSON Schema object describing the arguments. `handler`
    receives those arguments as keyword args and returns an observation that is
    fed back into the agent loop.
    """

    name: str
    description: str
    parameters: Dict[str, Any]
    handler: ToolHandler
    long_running: bool = False  # actions that take time: run in the background, not blocking her turn
    # which surface owns it, so the result of a long-running action comes back
    # attributed to the right place instead of a hardcoded guess
    surface: str = ""
    # whether this tool puts something in front of an audience (speak, a chat
    # message, a react). The mind reads it when deciding whether a turn
    # reached anybody: a tool that only *does* something - a plan objective, a
    # game action - must never stand in for the answer she has not given yet.
    reaches: bool = False
    # for a tool that talks in a room of its own (the game chat): which argument
    # holds the words, and the room they land in. The mind keeps what she said
    # there as hers instead of forgetting it the moment the call returns.
    says: str = ""
    room: str = ""
    # puts down whatever her hands are on: what she asks for next starts at once
    frees_hands: bool = False
    # for a tool whose answer is written by strangers or is huge (a web page): what
    # the window keeps in its place once the turn is over
    keep_as: str = ""
    # an action that answers as soon as it has begun and then goes on by itself
    # (following someone): its SUCCESS is a start, not something that finished,
    # so it wakes nobody. Only a failure comes back to her.
    ongoing: bool = False
    # an action that, cut short, leaves things half done (ore left in a
    # furnace): a decision taken later waits for it instead of replacing it
    finish_first: bool = False

    def schema(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    """Holds the tools available to an agent and dispatches calls to them."""

    def __init__(self) -> None:
        self._tools: Dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            logger.warning(f"Tool '{tool.name}' is being overwritten.")
        self._tools[tool.name] = tool

    def add(
        self,
        name: str,
        description: str,
        parameters: Dict[str, Any],
        handler: ToolHandler,
        long_running: bool = False,
        surface: str = "",
        reaches: bool = False,
        says: str = "",
        room: str = "",
        frees_hands: bool = False,
        ongoing: bool = False,
        finish_first: bool = False,
    ) -> None:
        self.register(Tool(name, description, parameters, handler,
                           long_running, surface, reaches, says, room, frees_hands,
                           ongoing=ongoing, finish_first=finish_first))

    def get(self, name: str) -> Optional[Tool]:
        return self._tools.get(name)

    def schemas(self) -> List[Dict[str, Any]]:
        return [t.schema() for t in self._tools.values()]

    def tools(self) -> List[Tool]:
        return list(self._tools.values())

    def __len__(self) -> int:
        return len(self._tools)

    async def dispatch(self, call: ToolCall) -> str:
        """Executes a tool call and returns its observation as a string.

        Errors are caught and returned as observations so the agent can react
        to them instead of crashing the loop.
        """
        tool = self._tools.get(call.name)
        if tool is None:
            return f"ERROR: unknown tool '{call.name}'."

        try:
            result = tool.handler(**call.arguments)
            if inspect.isawaitable(result):
                result = await result
            return "" if result is None else str(result)
        except TypeError as e:
            # almost always wrong/missing arguments from the model
            return f"ERROR: invalid arguments for '{call.name}': {e}"
        except Exception as e:
            logger.error(f"Tool '{call.name}' raised: {e}")
            return f"ERROR: tool '{call.name}' failed: {e}"
