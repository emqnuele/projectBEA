import math
from typing import Any, Callable, Dict, Optional, Tuple

from src.core.agent.tools import ToolRegistry
from src.core.skills.minecraft.building import register_building_tools
from src.core.skills.minecraft.chat import GameChat
from src.core.skills.minecraft.client import MinecraftClient
from src.core.skills.minecraft.goals import Goals, register_goal_tool
from src.core.skills.minecraft.places import Places, death_index, normalize, server_of
from src.core.skills.minecraft.recipebook import PLAN_DESC, RecipeBook

# the room she types into with `mc_chat`
GAME_CHAT = "minecraft:chat"

# answered in a moment: they read, speak or stop, and never walk anywhere
_QUICK = {"request_screenshot", "check_death_log", "stop_moving", "mc_chat", "look_at",
          "look_at_player", "scan"}

# typing a server command: offered only while the owner allows it from the dashboard
COMMAND_TOOL = "mc_command"
COMMAND_DESC = (
    "Run a server command by typing it in the game chat, like a player would: /tpa Steve, "
    "/home, /spawn, /msg Alex hi. Give the command with or without the leading slash. What it "
    "can do depends on the server and its plugins; the server's reply reaches you as chat. "
    "Use it when it helps you play, not to talk: talking is mc_chat.")
_COMMANDS_OFF = ("ERROR: server commands are off; the owner has not allowed you to type them. "
                 "Say it in plain words instead.")

# a name saved again within this many blocks is the same place, nudged; further, it is another
SAME_PLACE_BLOCKS = 16

# seconds the brain waits for an answer. Each is longer than the mod's own
# budget for the action, so the mod always gives up first and says why; the
# other way round, the brain moved on while the mod kept going, and its late
# answer landed on whatever was asked next
ACTION_TIMEOUTS: Dict[str, float] = {
    "find_block": 240.0, "build": 900.0, "move_to": 120.0, "smelt_item": 180.0,
    "mine_block": 70.0, "goto_player": 100.0, "give_item": 100.0, "move_away": 70.0,
    "go_to_surface": 130.0,
}
DEFAULT_TIMEOUT = 60.0

# tool name -> (mod action, argument renames). Looking at a person is the same
# mod skill as looking at a coordinate, told who to look at instead of where.
_ALIASES = {
    "look_at_player": ("look_at", {"name": "player"}),
    # beside telegram and discord, a tool called just "chat" says nothing about where it goes
    "mc_chat": ("chat", {}),
    # it finds creatures and items too: "block" told her it was only for blocks
    "scan": ("scan", {"name": "block"}),
}

# parameters worked out in the brain and never sent to the mod as they are:
# `to` turns her line into the `/msg` a player would type
BRAIN_ONLY: Dict[str, set] = {"mc_chat": {"to"}}

_PILLARING = {"type": "boolean",
              "description": "May tower straight up on placed blocks to get there."}
_BRIDGING = {"type": "boolean",
             "description": "May bridge out over a gap to get there."}

# name -> (description, json-schema parameters)
_TOOLS: Dict[str, Tuple[str, Dict[str, Any]]] = {
    "mine_block": (
        "Walk into reach of a block and break it, with the rest of its tree or ore vein, then "
        "pick up the drops. The answer says what was mined, what was picked up and what was "
        "left out of reach; FAILURE_WRONG_TOOL names the tool the block needs. Someone's place "
        "is left alone: worked wood (stripped logs), logs with no leaves that grew, and anything "
        "near a door, bed, chest or lantern that is not yours answer FAILURE_SOMEONES_BUILD.", {
        "type": "object",
        "properties": {
            "x": {"type": "integer"}, "y": {"type": "integer"}, "z": {"type": "integer"},
            "anyway": {"type": "boolean",
                       "description": "Mine that one block even though it looks like part of someone's "
                                      "build: only when it is yours, or its owner asked you to."},
        },
        "required": ["x", "y", "z"],
    }),
    "attack_entity": (
        "Fight something until it dies: a player by name, or the nearest mob of a type. You "
        "put on armour and take your best weapon. FAILURE_NOT_FOUND when there is none near, "
        "FAILURE_TARGET_TOO_FAR when it got away.", {
        "type": "object",
        "properties": {"target": {
            "type": "string",
            "description": "A player's name, or a mob type like 'zombie' — the nearest one wins.",
        }},
        "required": ["target"],
    }),
    "move_to": (
        "Walk to coordinates. You first look for a way that breaks nothing (round a wall, "
        "through a door you open); only when there is none do you dig, and never through "
        "doors, chests, beds, glass or torches. `range` is how close counts as there. The "
        "answer says where you stopped; FAILURE means you could not get there.", {
        "type": "object",
        "properties": {
            "x": {"type": "integer"}, "y": {"type": "integer"}, "z": {"type": "integer"},
            "range": {"type": "number", "minimum": 0, "maximum": 32,
                      "description": "Blocks from the target that count as arrived; defaults to 1.5 "
                                     "(the cell, or one next to it)."},
            "allowPillaring": _PILLARING, "allowBridging": _BRIDGING,
        },
        "required": ["x", "y", "z"],
    }),
    "move_away": (
        "Put `distance` blocks between you and where you stand, in whatever direction is open. "
        "FAILURE_BLOCKED says how far you got.", {
        "type": "object",
        "properties": {"distance": {"type": "number", "minimum": 2, "maximum": 64,
                                    "description": "Defaults to 20."}},
    }),
    "go_to_surface": (
        "Get out from underground to where you can see the sky: walking out if there is a way, "
        "else digging a staircase up, away from lava and water. Slow without a pickaxe. "
        "FAILURE_NO_SURFACE in the Nether.", {"type": "object", "properties": {}}),
    "stop_moving": ("Stop whatever you are doing, at once; the answer names what was stopped.",
                    {"type": "object", "properties": {}}),
    "look_at": ("Turn the head to look at coordinates, without stopping what you are doing.", {
        "type": "object",
        "properties": {"x": {"type": "number"}, "y": {"type": "number"}, "z": {"type": "number"}},
        "required": ["x", "y", "z"],
    }),
    "place_block": (
        "Place one block at exact coordinates: you walk into reach, take it from anywhere in "
        "your inventory and places it against a solid neighbour, then checks it is there. A "
        "state like oak_door[facing=south] or oak_log[axis=x] sets how it sits. Fails with "
        "FAILURE_OCCUPIED (something is in the cell; mine it, or pass replace), "
        "FAILURE_NO_SUPPORT (nothing to place it against), FAILURE_NO_ITEM, "
        "FAILURE_OUT_OF_REACH, FAILURE_BODY_IN_THE_WAY or FAILURE_NOT_PLACED.", {
        "type": "object",
        "properties": {
            "x": {"type": "integer"}, "y": {"type": "integer"}, "z": {"type": "integer"},
            "block": {"type": "string",
                      "description": "e.g. cobblestone, oak_stairs[facing=east,half=top]; "
                                     "omit for the block in your hand"},
            "facing": {"type": "string", "enum": ["north", "south", "east", "west", "up", "down"],
                       "description": "Shorthand for [facing=...] in the block name."},
            "replace": {"type": "boolean",
                        "description": "Break whatever is in the cell first. Default false."},
        },
        "required": ["x", "y", "z"],
    }),
    "build": (
        "Build a whole structure in one action: you clear the cells that must be empty, "
        "places the rest bottom-up from what already holds them, walking as you need, and "
        "answers cell by cell with what is still wrong and what was missing. Describe it as "
        "`layers` + `palette` (bottom layer first; each layer is a list of rows along +z, each "
        "row a string of palette characters along +x; a space leaves the cell as it is; a "
        "palette entry 'air' means empty it) and/or `ops`, relative to `origin`. `rotation` "
        "turns it clockwise seen from above. `dry_run` only reports what is already right and "
        "what you are missing. At most 2000 cells.", {
        "type": "object",
        "properties": {
            "origin": {"type": "object", "description": "Where relative (0, 0, 0) goes.",
                       "properties": {"x": {"type": "integer"}, "y": {"type": "integer"},
                                      "z": {"type": "integer"}},
                       "required": ["x", "y", "z"]},
            "rotation": {"type": "integer", "enum": [0, 90, 180, 270]},
            "palette": {"type": "object", "additionalProperties": {"type": "string"},
                        "description": 'One character -> block, e.g. {"#": "cobblestone", '
                                       '"D": "oak_door[facing=north]", ".": "air"}.'},
            "layers": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
            "ops": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "op": {"type": "string", "enum": ["fill", "walls", "set", "roof"],
                           "description": "fill a box (hollow: only its shell), walls = the "
                                          "sides of a box, set one cell, roof = a fill"},
                    "from": {"type": "array", "items": {"type": "integer"}},
                    "to": {"type": "array", "items": {"type": "integer"}},
                    "at": {"type": "array", "items": {"type": "integer"}},
                    "block": {"type": "string"},
                    "hollow": {"type": "boolean"},
                },
                "required": ["op", "block"],
            }},
            "clear": {"type": "boolean",
                      "description": "Left out: only cells meant to be 'air' are emptied. "
                                     "true: also break blocks in the way of a different "
                                     "block. false: break nothing. Doors, chests, beds, "
                                     "furnaces, glass and torches are never broken by a build, nor "
                                     "the rest of someone's house around them: they are reported, "
                                     "and you mine one yourself if it must go. On land where the "
                                     "server refuses your blocks (a claim, spawn protection) the "
                                     "build stops at once with FAILURE_PROTECTED_LAND."},
            "dry_run": {"type": "boolean"},
        },
        "required": ["origin"],
    }),
    "find_block": (
        "Collect `count` items of a block kind: find the nearest ones (open ones first), mine "
        "them and pick up the drops, until you carry that many more. Other people's houses are "
        "skipped (worked wood, trees beside a door, bed or chest that is not yours). "
        "FAILURE_NOT_ENOUGH says how many you got when there is no more nearby; "
        "FAILURE_NONE_REACHABLE and FAILURE_NONE_FOUND mean look somewhere else.",
        {
            "type": "object",
            "properties": {
                "block": {"type": "string"},
                "radius": {"type": "integer", "default": 48, "maximum": 100,
                           "description": "How far to search."},
                "count": {"type": "integer", "description": "How many to gather; defaults to 7."},
            },
            "required": ["block"],
        }),
    "scan": (
        "Where the nearest things of a kind are, up to 64 blocks away, without moving and "
        "without stopping what you are doing: blocks, animals and monsters, players, and "
        "items lying on the ground, nearest first, each with what it is and where. Use the "
        "English game name, singular or plural (iron_ore, log, sheep, skeleton, bones), a "
        "player's name, or a group: animals, mobs, players, items. Block names match like "
        "find_block ('log' is any log). FAILURE_NONE_FOUND means there is none that close; "
        "FAILURE_UNKNOWN_NAME means the game has nothing by that name.",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string",
                         "description": "What to look for: a block, a creature, an item, a player."},
                "radius": {"type": "integer", "maximum": 64, "description": "Defaults to 32."},
                "count": {"type": "integer", "maximum": 20, "description": "How many to list; defaults to 5."},
            },
            "required": ["name"],
        }),
    "pickup_items": (
        "Walk over the items lying on the ground around you, nearest first, and pick them up. "
        "The answer lists what ended up in your inventory.",
        {
            "type": "object",
            "properties": {"radius": {"type": "number", "description": "How far to look; defaults to 6."}},
        }),
    "pillar_up": ("Jump and place blocks under yourself to rise `height` blocks. FAILURE_NO_BLOCKS "
                  "when you carry nothing to stand on.", {
        "type": "object",
        "properties": {"height": {"type": "integer"}, "block": {"type": "string"}},
        "required": ["height"],
    }),
    "mine_down": ("Dig straight down `depth` blocks, falling as you go. You stop before lava, "
                  "fire, water or a drop deeper than 3 (FAILURE_DANGER says which).", {
        "type": "object",
        "properties": {"depth": {"type": "integer"}},
        "required": ["depth"],
    }),
    "bridge": ("From the edge you stand on, build `count` blocks out over a gap, walking backwards "
               "onto them. FAILURE_NO_EDGE when you are not at an edge facing that way, "
               "FAILURE_NO_BLOCKS when you carry nothing to build with.", {
        "type": "object",
        "properties": {
            "direction": {"type": "string", "enum": ["NORTH", "SOUTH", "EAST", "WEST"]},
            "count": {"type": "integer"},
        },
        "required": ["direction", "count"],
    }),
    "craft_item": (
        "Make `count` items (items, not crafts: count 5 sticks is two crafts, 8 sticks). A "
        "recipe that fits the 2x2 grid is made in your inventory; anything bigger at the nearest "
        "crafting table within 16 blocks, walking there, or at the one you carry, set down and "
        "picked back up. Fails with FAILURE_MISSING_INGREDIENTS (says what you are short of), "
        "FAILURE_NO_TABLE, FAILURE_NO_RECIPE (not unlocked yet) or FAILURE_UNREACHABLE; a "
        "failure comes with the crafting_plan from what you carry.", {
        "type": "object",
        "properties": {
            "item": {"type": "string"},
            "count": {"type": "integer", "minimum": 1,
                      "description": "How many items you want; defaults to one craft."},
        },
        "required": ["item"],
    }),
    "use_block": (
        "Right-click a block (a lever, a button, a door, a bed), walking into reach first. The "
        "answer says what changed and what the game said. On a bed you lie down, or get "
        "FAILURE_CANNOT_SLEEP with the game's reason (only at night, monsters nearby). Chests, furnaces and tables have their own tools; a screen "
        "a click opens is closed again. FAILURE_OUT_OF_REACH, FAILURE_NOTHING_THERE.", {
        "type": "object",
        "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}, "z": {"type": "integer"}},
        "required": ["x", "y", "z"],
    }),
    "smelt_item": (
        "Smelt `count` of an item (raw_iron, sand, a log...) and wait for it: at the nearest "
        "furnace within 16 blocks, or at the one you carry, set down and picked back up. You "
        "put in just enough fuel from what you carry (or `fuel`), takes out everything, and "
        "takes back what was not used. About 10 s per item, at most 10 per call. Fails with "
        "FAILURE_NO_FUEL, FAILURE_NO_FURNACE, FAILURE_FURNACE_BUSY (it holds someone else's "
        "smelt), FAILURE_NOT_SMELTABLE or FAILURE_STALLED.", {
        "type": "object",
        "properties": {
            "item": {"type": "string"},
            "count": {"type": "integer", "minimum": 1, "maximum": 10, "description": "Defaults to 1."},
            "fuel": {"type": "string", "description": "What to burn; left out, the least wasteful."},
        },
        "required": ["item"],
    }),
    "store_item": (
        "Put `count` of an item (all of it if left out) into a chest or barrel: the one at x, y, z, "
        "or the nearest within 32 blocks. You walk there, open it, move exactly that item and "
        "close it; the answer says what the chest holds now. Fails with FAILURE_NO_CONTAINER, "
        "FAILURE_CONTAINER_FULL or FAILURE_NO_ITEM.", {
        "type": "object",
        "properties": {
            "item": {"type": "string"},
            "count": {"type": "integer", "minimum": 1},
            "x": {"type": "integer"}, "y": {"type": "integer"}, "z": {"type": "integer"},
        },
        "required": ["item"],
    }),
    "retrieve_item": (
        "Take `count` of an item (all of it if left out) out of a chest or barrel: the one at "
        "x, y, z, or the nearest within 32 blocks. Fails with FAILURE_NOT_IN_CONTAINER, "
        "FAILURE_NOT_ENOUGH (it held fewer), FAILURE_INVENTORY_FULL or FAILURE_NO_CONTAINER.", {
        "type": "object",
        "properties": {
            "item": {"type": "string"},
            "count": {"type": "integer", "minimum": 1},
            "x": {"type": "integer"}, "y": {"type": "integer"}, "z": {"type": "integer"},
        },
        "required": ["item"],
    }),
    "view_container": (
        "Look inside a chest or barrel: the one at x, y, z, or the nearest within 32 blocks. You "
        "walk there and open it, so it takes your hands like any walk.", {
        "type": "object",
        "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}, "z": {"type": "integer"}},
    }),
    "equip_item": (
        "Put something on: a tool in your hand, armour on, a shield in your "
        "off hand. Armour and a shield are what keep you alive — wear them. "
        "FAILURE_ITEM_NOT_FOUND when you have none.",
        {
            "type": "object",
            "properties": {
                "item": {"type": "string"},
                "destination": {
                    "type": "string", "enum": ["mainhand", "armor", "offhand"],
                    "description": "Where it goes; defaults to your main hand.",
                },
            },
            "required": ["item"],
        }),
    "discard_item": ("Throw items on the ground. Omit `count` to drop every one you have. The name "
                     "is exact: 'stone' is stone, never a stone pickaxe. FAILURE_ITEM_NOT_FOUND.", {
        "type": "object",
        "properties": {
            "item": {"type": "string"},
            "count": {"type": "integer", "minimum": 1,
                      "description": "How many to drop; omit for all of them."},
        },
        "required": ["item"],
    }),
    "eat_food": ("Eat the best food you carry. FAILURE_NO_FOOD when there is none.",
                 {"type": "object", "properties": {}}),
    "check_death_log": ("Where, how and when you last died, and what you dropped.",
                        {"type": "object", "properties": {}}),
    # --- playing WITH people, not just near them ---
    "goto_player": (
        "Walk over to a specific player and stop next to them. They move, so you "
        "re-path as they go. FAILURE_NOT_FOUND, FAILURE_UNREACHABLE.",
        {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}),
    "follow_player": (
        "Stay with a player, keeping a few blocks behind them. You hear back only if it fails "
        "(FAILURE_NOT_FOUND if they are not in sight); once you are on your way your state "
        "says who you are following, and asking again changes nothing. From then on you are "
        "with them: anything else you do, you go back to them by yourself when it is over, "
        "until stop_moving. If you lose them you are told (FAILURE_LOST).",
        {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}),
    "look_at_player": (
        "Turn and look at a player. Staring at someone is communication — use it "
        "when you want them to know you noticed.",
        {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}),
    "give_item": (
        "Take something to a player: walk over and drop it at their feet (vanilla "
        "has no direct give). Omit `count` to hand over everything you have of it.",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "item": {"type": "string"},
                "count": {"type": "integer", "description": "how many; omit for all"},
            },
            "required": ["name", "item"],
        }),
    "mc_chat": (
        "TYPE in the game chat: what the people in the game read, and how you answer one of "
        "them. Each LINE becomes its own chat message, typed out one after the other like "
        "you would; keep them short, the way people write in a game. Somebody writing to "
        "you before you finish stops the lines not typed yet. `to` whispers it to one "
        "player only (/msg): answer a whisper that way. On clients with Baritone a line "
        "starting with its command prefix is refused, so say it plainly. A line starting "
        "with / is a server command, not chat: that is mc_command, when you have it.",
        {
            "type": "object",
            "properties": {
                "message": {"type": "string"},
                "to": {"type": "string",
                       "description": "A player name to whisper to; omit to say it to everyone."},
            },
            "required": ["message"],
        }),
}


def build_minecraft_tools(client: MinecraftClient, surface: str = "game:mc",
                          build_scripts: bool = True,
                          places: Optional[Places] = None,
                          goals: Optional[Goals] = None,
                          commands: Callable[[], bool] = lambda: False,
                          chat: Optional[GameChat] = None) -> ToolRegistry:
    """Builds a registry whose handlers drive the mod and return observations.

    Given `chat`, `mc_chat` types through it, line by line and stoppable;
    without one each call is a single line handed straight to the mod.

    Also registers what is worked out in the brain: `crafting_plan`, the
    building tools (`build_script` only when `build_scripts`) and, given a
    place book, `remember_place` and `go_to_place`; given the goals, `set_goal`.
    `mc_command` is always registered, and answers only while `commands()` says
    she may; while it does not, `mc_chat` refuses a line that would be one.
    """
    registry = ToolRegistry()

    book = RecipeBook(client)

    def make_handler(tool_name: str):
        action, renames = _ALIASES.get(tool_name, (tool_name, {}))
        timeout = ACTION_TIMEOUTS.get(action, DEFAULT_TIMEOUT)

        async def handler(**kwargs):
            args = {renames.get(k, k): v for k, v in kwargs.items()}
            if tool_name == "mc_chat":
                message = str(args.get("message", ""))
                # a slash line runs on the server: the same switch as mc_command
                if not commands() and any(line.lstrip().startswith("/")
                                          for line in message.splitlines()):
                    return _COMMANDS_OFF
                if chat is not None:
                    return await chat.say(message, to=str(args.get("to") or ""))
                if args.get("to"):
                    args = {"message": f"/msg {args['to']} {message}"}
                else:
                    args.pop("to", None)
            observation = await client.execute(action, args, timeout=timeout)
            if action == "craft_item" and str(observation).startswith("FAILURE"):
                # the mod sees one step; the plan shows the chain from what she carries
                plan = book.plan(str(args.get("item", "")), int(args.get("count") or 1))
                observation = f"{observation}\ncrafting_plan:\n{plan}"
            return observation
        return handler

    for name, (description, parameters) in _TOOLS.items():
        registry.add(name, description, parameters, make_handler(name),
                     long_running=name not in _QUICK, surface=surface,
                     reaches=name == "mc_chat",
                     says="message" if name == "mc_chat" else "",
                     room=GAME_CHAT if name == "mc_chat" else "",
                     frees_hands=name == "stop_moving",
                     ongoing=name == "follow_player",
                     finish_first=name == "smelt_item")
    registry.add(
        "crafting_plan",
        PLAN_DESC,
        {
            "type": "object",
            "properties": {"item": {"type": "string"},
                           "count": {"type": "integer", "minimum": 1, "description": "Defaults to 1."}},
            "required": ["item"],
        },
        lambda item="", count=1: book.plan(item, count),
        surface=surface,
    )
    register_command_tool(registry, client, commands, surface)
    register_building_tools(registry, client, surface, build_scripts)
    if places is not None:
        register_place_tools(registry, client, places, surface)
    if goals is not None:
        register_goal_tool(registry, client, goals, surface)

    return registry


def register_command_tool(registry: ToolRegistry, client: MinecraftClient,
                          commands: Callable[[], bool], surface: str = "game:mc") -> None:
    """mc_command: a server command, sent as the chat line a player would type."""

    async def mc_command(command: str = "") -> str:
        if not commands():
            return _COMMANDS_OFF
        # one line, one command: a newline would be a second message the server reads
        line = " ".join(str(command or "").split()).lstrip("/").strip()
        if not line:
            return "ERROR: name the command to run, e.g. tpa Steve."
        return await client.execute("chat", {"message": "/" + line}, timeout=DEFAULT_TIMEOUT)

    registry.add(COMMAND_TOOL, COMMAND_DESC, {
        "type": "object",
        "properties": {"command": {"type": "string",
                                   "description": "e.g. tpa Steve, or /home"}},
        "required": ["command"],
    }, mc_command, surface=surface)


def register_place_tools(registry: ToolRegistry, client: MinecraftClient, places: Places,
                         surface: str = "game:mc") -> None:
    """remember_place and go_to_place, over the places of the server she is on."""

    def where() -> Tuple[Optional[Tuple[float, float, float]], str, str]:
        state = client.latest_state or {}
        pos = (state.get("player") or {}).get("position") or {}
        world = state.get("world") or {}
        here = (float(pos["x"]), float(pos["y"]), float(pos["z"])) if {"x", "y", "z"} <= set(pos) else None
        return here, server_of(state), str(world.get("dimension") or "minecraft:overworld")

    async def remember_place(name: str, replace: bool = False) -> str:
        here, server, dimension = where()
        if here is None:
            return "ERROR: the game has not said where you are yet."
        if not str(name or "").strip():
            return "ERROR: a place needs a name."
        if death_index(name) is not None:
            return (f"ERROR: {normalize(name)} is kept for where you died; give this place "
                    "a name of its own.")
        old = places.get(server, name)
        if old is not None and not replace:
            # casa_pietra became Scopa's bed without a word: a name far from here is another place
            there = (old["x"], old["y"], old["z"])
            other_world = old.get("dimension", dimension) != dimension
            far = math.dist(here, there)
            if other_world or far > SAME_PLACE_BLOCKS:
                key = normalize(name)
                where_it_is = (f"in {str(old['dimension']).split(':')[-1]}" if other_world
                               else f"{far:.0f}m from here")
                return (f"FAILURE_NAME_TAKEN: {key} is already a place, at ({old['x']}, {old['y']}, "
                        f"{old['z']}), {where_it_is}. Is this the same place? If it is another one, "
                        f"remember it under its own name; if {key} has really moved here, call "
                        f"remember_place again with replace=true.")
        key = places.remember(server, name, *here, dimension=dimension)
        await places.save()
        p = places.get(server, key) or {}
        return f"remembered {key} at ({p.get('x')}, {p.get('y')}, {p.get('z')})."

    async def go_to_place(name: str, range: float = 0.0) -> str:
        here, server, dimension = where()
        p = places.get(server, name)
        if p is None:
            known = ", ".join(places.names(server)) or "none yet"
            return f"ERROR: you remember no place called {name}; you know: {known}."
        if p.get("dimension", dimension) != dimension:
            return (f"FAILURE_OTHER_DIMENSION: {name} is in {str(p['dimension']).split(':')[-1]}, "
                    f"and you are in {dimension.split(':')[-1]}.")
        args: Dict[str, Any] = {"x": p["x"], "y": p["y"], "z": p["z"]}
        if range:
            args["range"] = range
        return await client.execute("move_to", args, timeout=ACTION_TIMEOUTS["move_to"])

    registry.add("remember_place", (
        "Remember where you stand under a name (home, mine, the village), for this world. "
        "Your places are listed with the game state. A name you already use for a place "
        f"further than {SAME_PLACE_BLOCKS} blocks away is refused (FAILURE_NAME_TAKEN), so one "
        "place never replaces another by mistake: pick a new name, or pass replace=true when it "
        "really has moved. Where you died is remembered for you, the last few times with what "
        "you dropped: death_1 is the last (also last_death), death_2 the one before. Dropped "
        "things vanish about five minutes after you die while someone is near."), {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "replace": {"type": "boolean",
                        "description": "Move a place you already have under this name to here."},
        },
        "required": ["name"],
    }, remember_place, surface=surface)
    registry.add("go_to_place", (
        "Walk to a place you remembered (see remember_place), the way move_to walks."), {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "range": {"type": "number", "minimum": 0, "maximum": 32,
                      "description": "Blocks from it that count as arrived; defaults to 1.5."},
        },
        "required": ["name"],
    }, go_to_place, long_running=True, surface=surface)

