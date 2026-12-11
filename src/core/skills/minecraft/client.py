import asyncio
import itertools
import json
import secrets
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional

import websocket

from src.utils import aio
from src.utils.logger import get_logger

logger = get_logger("bea.skills.minecraft.client")

# how long to wait for a mod completion event before giving up on an action
ACTION_TIMEOUT = 60.0

# the wire format this client speaks; the mod announces its own on connect
PROTOCOL_VERSION = 2

# how many lines of an action's own log travel with its observation
LOG_LINES = 8

# seconds the brain waits past the mod's own budget for an action
BUDGET_MARGIN = 5.0

# what the mod answers on its next tick or two: a line of chat, a glance, a
# look around. Held to a few seconds, not to the long default: the mod's default
# budget is for walking somewhere, and a chat line that went unanswered kept her
# whole turn waiting a minute. `look_at` waits up to 5 s in the mod for a busy
# head before saying so; `scan` reads up to 64 blocks around her; a screenshot
# goes through the renderer.
QUICK_WAITS: Dict[str, float] = {
    "chat": 5.0, "check_death_log": 5.0, "stop_moving": 5.0,
    "look_at": 7.0, "scan": 8.0, "request_screenshot": 10.0,
}

# what a protocol-1 jar never answers: waiting on these costs the whole timeout
_LEGACY_UNANSWERED = {"request_screenshot", "check_death_log", "stop_moving", "chat"}

# how many unclaimed actions to remember. Only ever a handful in practice; the
# cap is there so a mod that never completes anything cannot grow this forever
MAX_ABANDONED = 32

# statuses the mod sends when a long-running action finishes
_COMPLETION = {"FINISHED", "IDLE"}

# packets that are senses rather than answers: they are handed to the surface.
# `activity`: something answered when it started (following someone) has ended
_TYPED_EVENTS = {"chat", "player_event", "combat", "death_event", "reflex", "progress", "activity"}


class MinecraftClient:
    """WebSocket bridge to the Minecraft mod: the agent's environment.

    `execute()` sends a command and awaits its completion event, turning the
    async mod protocol into "call tool -> get observation". State mutation
    happens on the loop thread via `call_soon_threadsafe`, so no locks.
    """

    def __init__(self, url: str, loop: asyncio.AbstractEventLoop, on_event=None):
        self.url = url
        self.loop = loop
        # typed packets are senses, not the result of an action she asked for
        self.on_event = on_event
        self.ws: Optional[websocket.WebSocketApp] = None
        self.keep_running = True
        self.is_connected = False

        self.latest_state: Dict[str, Any] = {}
        # filled by the mod's handshake; empty until it has arrived
        self.mod_version: str = "unknown"
        self.mc_version: str = "unknown"
        self.actions: set = set()
        # 0 until the handshake: the wire format the jar speaks
        self.protocol: int = 0
        # actions the mod runs beside the current one instead of stopping it
        self.concurrent: set = set()
        # seconds the mod lets each action run before it gives up and says why
        self.budgets: Dict[str, float] = {}
        # every in-flight action, oldest first. A single slot used to mean the
        # second caller overwrote the first, who then waited out the whole
        # timeout while somebody else's completion resolved the wrong await
        self._waiting: "OrderedDict[str, asyncio.Future]" = OrderedDict()
        # actions nobody is waiting for any more (timed out, or the body was
        # taken off the goal mid-swing). The mod finishes them anyway, and the
        # completion that arrives belongs to them, not to whoever asked next
        self._abandoned: "OrderedDict[str, None]" = OrderedDict()
        self._ids = itertools.count(1)
        # screenshots on their way, by request id: they come back as an image, not an observation
        self._shots: Dict[str, asyncio.Future] = {}
        # the mod answers every connection, so ids carry this client's own mark: "r1" from two
        # brains at once (or a brain and a test harness) would each take the other's answers
        self._session = secrets.token_hex(3)
        self._events: "asyncio.Queue[str]" = asyncio.Queue()
        self._connected = asyncio.Event()
        self._first_state = asyncio.Event()

        self._thread = threading.Thread(target=self._run_forever, daemon=True)

    # --- lifecycle ---

    def connect(self) -> None:
        logger.info(f"Connecting to Minecraft mod at {self.url}")
        self._thread.start()

    def stop(self) -> None:
        self.keep_running = False
        if self.ws:
            self.ws.close()
        if self._thread.is_alive():
            self._thread.join(timeout=0.2)
        logger.info("MinecraftClient stopped.")

    async def wait_until_ready(self) -> None:
        """Resolves once connected and the first game state has arrived."""
        await self._connected.wait()
        await self._first_state.wait()

    # --- agent-facing api ---

    async def execute(self, action: str, params: Dict[str, Any],
                      timeout: Optional[float] = None) -> str:
        """Sends a command and returns the observation that answers it.

        Every action is answered, with its own id, by a mod that speaks
        protocol 2. A protocol-1 jar never answers a few of them, and those
        are sent and left, as they always were.
        """
        # the mod told us what it can do: refuse here rather than wait out the
        # sixty second timeout on a jar that has never heard of this action
        if self.actions and action not in self.actions:
            return (f"FAILED: you cannot '{action}' yet. The installed mod "
                    f"(beacraft {self.mod_version}) is older than the brain — update the jar.")

        payload: Dict[str, Any] = {"action": action, "parameters": params}

        if self.protocol < 2 and action in _LEGACY_UNANSWERED:
            return "SENT" if self._send(payload) else "FAILED: not connected to the game; nothing was sent."

        # the mod echoes it back when it is new enough to know about ids; older
        # jars ignore it and are matched in order instead
        request_id = f"r{next(self._ids)}-{self._session}"
        payload["id"] = request_id
        fut = self.loop.create_future()
        self._waiting[request_id] = fut
        if not self._send(payload):
            # nothing went out, so nothing will ever answer: say so now, not after the whole timeout
            self._waiting.pop(request_id, None)
            return "FAILED: not connected to the game; nothing was sent."
        try:
            return await aio.wait_for(fut, timeout=self.wait_for(action, timeout))
        except asyncio.TimeoutError:
            if action in QUICK_WAITS:
                return (f"TIMEOUT: the game did not answer within {QUICK_WAITS[action]:g} s "
                        "(it may be lagging); it may still happen.")
            return "TIMEOUT: no completion event from the mod (action may still be running)."
        finally:
            self._waiting.pop(request_id, None)
            if not fut.done():
                self._abandon(request_id)

    async def screenshot(self, timeout: float = 8.0) -> Optional[str]:
        """What is on her screen, as a base64 image; None when there is none to be had."""
        if self.protocol < 2 or (self.actions and "request_screenshot" not in self.actions):
            return None
        request_id = f"s{next(self._ids)}-{self._session}"
        fut = self.loop.create_future()
        self._shots[request_id] = fut
        try:
            if not self._send({"action": "request_screenshot", "parameters": {}, "id": request_id}):
                return None
            return await aio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            return None
        finally:
            self._shots.pop(request_id, None)

    def wait_for(self, action: str, timeout: Optional[float] = None) -> float:
        """How long to wait for an answer: never less than the mod's own budget
        plus a margin, so the mod always gives up first and says why.

        A quick action is the exception: it never waits past its own few
        seconds, whatever the caller or the mod's default budget says.
        """
        if action in QUICK_WAITS:
            return min(timeout or QUICK_WAITS[action], QUICK_WAITS[action])
        wait = timeout or ACTION_TIMEOUT
        budget = self.budgets.get(action, self.budgets.get("default", 0.0))
        if budget > 0:
            wait = max(wait, budget + BUDGET_MARGIN)
        return wait

    def drain_events(self) -> List[str]:
        """Returns and clears any notable events (interrupts) seen since last call."""
        events: List[str] = []
        while not self._events.empty():
            events.append(self._events.get_nowait())
        return events

    async def wait_for_event_or_timeout(self, timeout: float) -> None:
        """Blocks until an interrupt event arrives or `timeout` elapses (pacing)."""
        try:
            event = await aio.wait_for(self._events.get(), timeout=timeout)
            self._events.put_nowait(event)  # put it back for drain_events
        except asyncio.TimeoutError:
            pass

    # --- websocket plumbing (runs on background thread) ---

    def _send(self, data: Dict[str, Any]) -> bool:
        """True when it went out on the socket."""
        if self.ws and self.is_connected:
            try:
                self.ws.send(json.dumps(data))
                return True
            except Exception as e:
                logger.error(f"Failed to send: {e}")
                return False
        logger.warning("Tried to send while disconnected.")
        return False

    def _run_forever(self) -> None:
        while self.keep_running:
            try:
                self.ws = websocket.WebSocketApp(
                    self.url,
                    on_open=self._on_open,
                    on_message=self._on_message,
                    on_error=lambda ws, e: logger.error(f"WS error: {e}"),
                    on_close=self._on_close,
                )
                self.ws.run_forever()
                if self.keep_running:
                    logger.warning("Connection lost. Retrying in 5s...")
                    time.sleep(5)
            except Exception as e:
                logger.error(f"Connection loop error: {e}")
                time.sleep(5)

    def _on_open(self, ws) -> None:
        self.is_connected = True
        logger.info("Connected to Minecraft mod.")
        self.loop.call_soon_threadsafe(self._connected.set)

    def _on_close(self, ws, code, msg) -> None:
        self.is_connected = False
        logger.info("Disconnected from Minecraft mod.")
        # no completion can arrive over a closed socket: fail now, not after the timeout
        try:
            self.loop.call_soon_threadsafe(
                self._resolve_pending, "FAILED: the connection to the game dropped mid-action.")
            # nor the end of anything still going on by itself (following someone)
            self.loop.call_soon_threadsafe(self._emit, "connection_lost", {})
        except RuntimeError:
            pass  # the loop is already closed: nobody is waiting

    def _on_message(self, ws, message: str) -> None:
        try:
            data = json.loads(message)
        except json.JSONDecodeError:
            logger.error(f"Invalid JSON from mod: {message[:120]}")
            return
        # hand off to the asyncio loop thread for all state handling
        self.loop.call_soon_threadsafe(self._handle, data)

    def _handle(self, data: Dict[str, Any]) -> None:
        """Dispatches on `type` first, then on `status`."""
        kind = data.get("type")
        if kind in _TYPED_EVENTS:
            self._emit(kind, data)
            # a protocol-1 jar never answers what a death cut short. A newer one does, with ids,
            # and this event comes after the respawn: settling everything here would answer
            # requests sent since then with a death they never saw
            if kind == "death_event" and self.protocol < 2:
                self._resolve_pending("INTERRUPTED: you died.")
            return

        status = data.get("status")

        if status == "CONNECTED":
            self._on_handshake(data)
            return

        # game-state snapshot
        if "player" in data or kind == "game_state":
            self.latest_state = data
            if not self._first_state.is_set():
                self._first_state.set()
            if self.on_event is not None:
                self._emit("state", data)

        if status == "ENGAGED_AUTO_ACTION":
            # protocol 1: self-defence kicked in on its own; she should know she is fighting
            self._emit("auto_action", data)
            return

        if status == "INTERRUPTED":
            # protocol 1: stuck, clutch and death stopped her without naming a request
            reason = data.get("reason") or data.get("event", {}).get("reason", "unknown emergency")
            observation = f"INTERRUPTED: {reason}"
            logger.warning(observation)
            if not self._settle(observation, data.get("id")):
                self._events.put_nowait(observation)
            return

        shot = self._shots.pop(str(data.get("id") or ""), None)
        if shot is not None:
            details = data.get("details")
            image = details.get("data") if isinstance(details, dict) else None
            if not shot.done():
                shot.set_result(str(image) if image else None)
            return

        if status in _COMPLETION:
            observation = _observation(data)
            if self.protocol >= 2 and not data.get("id"):
                # the mod acted on its own and nobody asked for this: an answer
                # without an id was how eating came to answer for her walk
                logger.debug(f"unsolicited completion: {observation}")
                return
            self._settle(observation, data.get("id"))

    def _on_handshake(self, data: Dict[str, Any]) -> None:
        """What the mod says it is, checked before she tries to use it.

        A jar built before this protocol existed announces nothing, connects
        happily, and then silently ignores every action it does not have. That
        is two months of "the console does nothing" with no error anywhere.
        """
        self.mod_version = str(data.get("mod_version", "unknown"))
        self.mc_version = str(data.get("mc_version", "unknown"))
        self.actions = set(data.get("actions") or [])
        self.concurrent = set(data.get("concurrent") or [])
        self.budgets = _budgets(data.get("budgets"))
        protocol = data.get("protocol")
        try:
            self.protocol = int(protocol or 0)
        except (TypeError, ValueError):
            self.protocol = 0

        if protocol is None:
            logger.error(
                "The mod did not announce a protocol version: the installed jar predates "
                "the handshake and is missing actions this brain expects. Update it from "
                "https://modrinth.com/mod/projectbea"
            )
            return

        logger.info(
            f"Mod handshake: beacraft {self.mod_version} on Minecraft {self.mc_version} "
            f"(protocol {protocol}, {len(self.actions)} actions)."
        )
        if self.protocol < PROTOCOL_VERSION:
            logger.error(
                f"The installed jar is outdated: the mod speaks protocol {protocol}, this brain "
                f"speaks {PROTOCOL_VERSION}. It still plays, but its answers are matched by order, "
                "so eating or self-defence can answer for the wrong action, and what went wrong "
                "is never explained. Update it from https://modrinth.com/mod/projectbea"
            )
        elif self.protocol > PROTOCOL_VERSION:
            logger.error(
                f"Protocol mismatch: the mod speaks {protocol}, this brain speaks "
                f"{PROTOCOL_VERSION}. Update the brain before playing."
            )

    def _emit(self, kind: str, data: Dict[str, Any]) -> None:
        if self.on_event is None:
            logger.debug(f"No handler for mod event '{kind}'.")
            return
        try:
            self.on_event(kind, data)
        except Exception as e:
            logger.error(f"Handling mod event '{kind}' failed: {e}")

    def _settle(self, observation: str, request_id: Any = None) -> bool:
        """Hands `observation` to the caller that asked for it.

        By id when the mod names one, and otherwise to the oldest action still
        waiting: the mod finishes what it was told to do in the order it was
        told, so first-in-first-out is right often enough, and it is always
        better than the caller who hangs for sixty seconds.
        """
        key = str(request_id) if request_id not in (None, "") else None
        if key is not None:
            if key in self._abandoned:
                del self._abandoned[key]
                return True
            fut = self._waiting.pop(key, None)
            if fut is not None:
                if not fut.done():
                    fut.set_result(observation)
                return True
        if self.protocol >= 2:
            # a jar that echoes ids is only ever matched by them: an answer
            # nobody is waiting for is dropped, never handed to the next caller
            if key is not None:
                logger.debug(f"answer for {key}, which nobody is waiting for: {observation}")
            return False
        if self._abandoned:
            # the oldest thing still outstanding is one nobody wants the answer
            # to; handing this to the next caller would answer the wrong question
            self._abandoned.popitem(last=False)
            return True
        if not self._waiting:
            return False
        _, fut = self._waiting.popitem(last=False)
        if not fut.done():
            fut.set_result(observation)
        return True

    def _abandon(self, request_id: str) -> None:
        self._abandoned[request_id] = None
        while len(self._abandoned) > MAX_ABANDONED:
            self._abandoned.popitem(last=False)

    def _resolve_pending(self, observation: str) -> None:
        """Something ended everything at once (a death): nothing is still running."""
        self._abandoned.clear()
        while self._waiting:
            _, fut = self._waiting.popitem(last=False)
            if not fut.done():
                fut.set_result(observation)


def _message_of(data: Dict[str, Any]) -> str:
    """Why it ended: protocol 2 says it on top, older jars under `details`."""
    if data.get("message"):
        return str(data["message"])
    details = data.get("details")
    if isinstance(details, dict):
        return str(details.get("message") or details.get("error") or "")
    return ""


def _observation(data: Dict[str, Any]) -> str:
    """`RESULT: message`, then the last few lines of what the action did."""
    result = str(data.get("result", "SUCCESS"))
    message = _message_of(data)
    text = f"{result}: {message}" if message else result
    log = data.get("log")
    if isinstance(log, list) and log:
        text += "\n" + "\n".join(str(line) for line in log[-LOG_LINES:])
    return text


def _budgets(raw: Any) -> Dict[str, float]:
    """The handshake's `budgets`, seconds per action; 0 means the action has none."""
    out: Dict[str, float] = {}
    if isinstance(raw, dict):
        for name, value in raw.items():
            try:
                out[str(name)] = float(value)
            except (TypeError, ValueError):
                continue
    return out
