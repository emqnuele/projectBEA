"""Reading a YouTube live chat the way a browser does: no key, no quota.

The official API charges for every look at a chat, and its free allowance runs
out in under three hours of stream. The page anybody can open costs nothing, so
that is what she reads; writing is the half that needs an account (`api.py`).

One loop: find what the channel is streaming, follow its chat until it ends,
look for the next stream. A connection that drops picks up where it left off.
"""

import asyncio
import time
from collections import OrderedDict
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

import aiohttp

from src.core.skills.youtube import parse
from src.utils.logger import get_logger

logger = get_logger("bea.skills.youtube.live")

SITE = "https://www.youtube.com"

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    # the few events told apart by their words are read in one language
    "Accept-Language": "en-US,en;q=0.9",
}
# without it, a visitor from the EU is sent to a consent page instead of the stream
COOKIES = {"SOCS": "CAI"}

# between two looks at the chat. A browser is pushed what is new; asking this
# often is what it takes to answer somebody while they still remember asking
POLL_SECONDS = 2.5
# between two looks at a channel that is not live
OFFLINE_SECONDS = 60.0
# a chat silent for this long may belong to a stream that is over
QUIET_SECONDS = 300.0
RETRY_SECONDS = 2.0
RETRY_CEILING = 60.0
REQUEST_TIMEOUT = 20.0

# ids remembered so that nothing is read twice across a reconnection
SEEN_LIMIT = 3000


class NoChat(Exception):
    """The stream is there and its chat is not."""


class LiveChat:
    """Follows whatever a channel is streaming, and hands over what is new in its chat."""

    def __init__(self, target: Callable[[], str],
                 on_item: Callable[[parse.Item], Awaitable[None]], *,
                 site: str = SITE) -> None:
        # asked every time, so a channel changed in the dashboard is followed at once
        self._target = target
        self._on_item = on_item
        self._site = site.rstrip("/")
        # the stream being followed, or empty between two
        self.video = ""
        self._task: Optional[asyncio.Task] = None
        self._session: Optional[aiohttp.ClientSession] = None
        self._said = ""
        self._version = ""
        # everything up to here was in the chat before she was
        self._since = 0
        self._followed = ""
        self._seen: "OrderedDict[str, None]" = OrderedDict()

    @property
    def connected(self) -> bool:
        return bool(self.video)

    def _open(self) -> None:
        self._session = aiohttp.ClientSession(
            headers=HEADERS, cookies=COOKIES, trust_env=True,
            timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT))

    async def start(self) -> None:
        self._open()
        self._task = asyncio.create_task(self._loop(), name="youtube-chat")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        if self._session:
            await self._session.close()
            self._session = None
        self.video = ""

    async def look(self) -> str:
        """One look, following nothing: the stream there is to read now, or empty.

        Raises `NoChat` when there is no such channel, or no chat on its stream.
        """
        self._open()
        try:
            video = await self._find(self._target())
            if video:
                await self._opening(video)
            return video or ""
        finally:
            await self.stop()

    # --- the loop -----------------------------------------------------------

    async def _loop(self) -> None:
        delay = RETRY_SECONDS
        while True:
            target = self._target()
            try:
                video = await self._find(target)
                if video:
                    await self._follow(video, target)
                    # it was read to its end: the next failure is a new one
                    delay = RETRY_SECONDS
                    await asyncio.sleep(RETRY_SECONDS)
                else:
                    self._say(f"nothing is live on {target or 'an empty channel'}; "
                              "looking again every minute.")
                    await self._wait(OFFLINE_SECONDS, target)
            except asyncio.CancelledError:
                raise
            except NoChat as e:
                self._say(str(e))
                await self._wait(OFFLINE_SECONDS, target)
            except Exception as e:
                if self.video:
                    # it had been working: start counting again
                    delay = RETRY_SECONDS
                logger.warning(f"YouTube chat lost ({type(e).__name__}: {e}); "
                               f"trying again in {delay:.0f}s.")
                await self._wait(delay, target)
                delay = min(delay * 2, RETRY_CEILING)
            finally:
                self.video = ""

    async def _wait(self, seconds: float, target: str) -> None:
        """Sleeps, unless the owner points her somewhere else meanwhile."""
        until = time.monotonic() + seconds
        while time.monotonic() < until and self._target() == target:
            await asyncio.sleep(min(1.0, max(0.0, until - time.monotonic())))

    def _say(self, line: str) -> None:
        """One log line per state: an offline channel is asked about all day."""
        if line != self._said:
            self._said = line
            logger.info(f"YouTube: {line}")

    async def _find(self, target: str) -> Optional[str]:
        kind, where = parse.locate(target)
        if kind == "video":
            return where
        if not kind:
            return None
        status, page = await self._get(f"/{where}/live")
        if status == 404:
            raise NoChat(f"there is no channel {target}.")
        return parse.live_video(page)

    async def _opening(self, video: str) -> Tuple[str, Dict[str, Any]]:
        _, page = await self._get(f"/live_chat?is_popout=1&v={video}")
        chat = parse.opening(page)
        if chat is None:
            raise NoChat(f"the stream {video} has no chat to read (it is over, or its chat is off).")
        return page, chat

    async def _follow(self, video: str, target: str) -> None:
        """Reads one stream's chat until it is over, or the channel moves on."""
        page, chat = await self._opening(video)
        self._version = parse.client_version(page) or self._version
        token = parse.every_message(chat)
        if not token:
            raise NoChat(f"the chat of {video} cannot be followed.")

        # what was said before she came in is not said to her. After a dropped
        # connection it is, from where she left off
        joining = video != self._followed
        if joining:
            self._followed, self._since = video, 0
            self._seen.clear()
            self._skip(chat.get("actions"))
        last_news = time.monotonic()

        while self._target() == target:
            chat = await self._next(token)
            fresh = [] if joining else self._fresh(chat.get("actions"))
            if joining:
                self._skip(chat.get("actions"))
                joining = False
                self.video = video
                self._say(f"reading the chat of {video}.")
            self.video = video
            for item in fresh:
                last_news = time.monotonic()
                try:
                    await self._on_item(item)
                except Exception as e:
                    logger.error(f"YouTube handler failed: {e}", exc_info=True)

            token, wait = parse.following(chat)
            if not token:
                self._say(f"the chat of {video} is over.")
                return
            if time.monotonic() - last_news > QUIET_SECONDS:
                last_news = time.monotonic()
                now = await self._find(target)
                if now and now != video:
                    self._say(f"the channel moved on to {now}.")
                    return
            await asyncio.sleep(min(wait, POLL_SECONDS) if wait else POLL_SECONDS)

    # --- what is new --------------------------------------------------------

    def _skip(self, actions: Optional[List[Dict[str, Any]]]) -> None:
        for item, _ in parse.items(actions):
            self._since = max(self._since, item.usec)
            self._remember(item.id)

    def _fresh(self, actions: Optional[List[Dict[str, Any]]]) -> List[parse.Item]:
        out = []
        for item, was_held in parse.items(actions):
            if item.id in self._seen:
                continue
            self._remember(item.id)
            # a line held for review keeps the time it was written, which may be
            # before she came in: it is read when it is let through
            if item.usec and item.usec <= self._since and not was_held:
                continue
            out.append(item)
        return out

    def _remember(self, item_id: str) -> None:
        self._seen[item_id] = None
        while len(self._seen) > SEEN_LIMIT:
            self._seen.popitem(last=False)

    # --- the network --------------------------------------------------------

    async def _get(self, path: str) -> "tuple[int, str]":
        assert self._session is not None
        async with self._session.get(f"{self._site}{path}") as response:
            page = await response.text()
            if response.status != 404 and response.status >= 400:
                raise ConnectionError(f"HTTP {response.status}")
            return response.status, page

    async def _next(self, token: str) -> Dict[str, Any]:
        assert self._session is not None
        body = {"context": {"client": {"clientName": "WEB", "hl": "en",
                                       "clientVersion": self._version or "2.20250101.00.00"}},
                "continuation": token}
        url = f"{self._site}/youtubei/v1/live_chat/get_live_chat?prettyPrint=false"
        async with self._session.post(url, json=body) as response:
            if response.status >= 400:
                raise ConnectionError(f"HTTP {response.status}")
            data = await response.json(content_type=None)
        chat = ((data or {}).get("continuationContents") or {}).get("liveChatContinuation")
        # no contents at all is how a chat says it has ended
        return chat if isinstance(chat, dict) else {}
