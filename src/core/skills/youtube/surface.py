"""YouTube live chat, read like a viewer and written like an account.

Reading needs nothing but the channel. Super chats, stickers, gifts, new
members and raids are events that always reach her; the rest is a room she is
standing in (see `stream_chat.py`).
"""

from __future__ import annotations

import os
import time
from collections import OrderedDict, deque
from typing import TYPE_CHECKING, Deque, Optional, Tuple

from src.core.skills.stream_chat import StreamChatSkill
from src.core.skills.youtube import parse
from src.utils.logger import get_logger
from src.utils.rate_limit import SlidingWindow

if TYPE_CHECKING:
    from src.core.skills.youtube.api import ChatWriter
    from src.core.skills.youtube.live import LiveChat

logger = get_logger("bea.skills.youtube")

# youtube does not publish its limit; an ordinary viewer is slowed down past about this
SAY_LIMIT = 10
SAY_WINDOW = 30.0

# how long a line of hers may take to come back to her through the chat
ECHO_SECONDS = 60.0

# whose message is whose, kept to answer them by name
NAMES_LIMIT = 500


class YouTubeSkill(StreamChatSkill):
    """Reads the chat of a channel's live stream; writes only with an account."""

    name = "chat:youtube"
    skill_name = "youtube"
    platform = "youtube"
    message_limit = 200
    # youtube has no private messages
    supports_dm = False

    def initialize(self) -> None:
        super().initialize()
        self.live: Optional[LiveChat] = None
        self.writer: Optional[ChatWriter] = None
        self.limiter = SlidingWindow(
            limit=int(self.skill_config.get("say_rate_limit", SAY_LIMIT)), per_seconds=SAY_WINDOW)
        # the chat shows her own lines as well: (when, text) of what is on its way back
        self._echoes: Deque[Tuple[float, str]] = deque(maxlen=50)
        # message id -> handle, and handle -> account
        self._wrote: "OrderedDict[str, str]" = OrderedDict()
        self._accounts: "OrderedDict[str, str]" = OrderedDict()

    @property
    def skill_config(self) -> dict:
        return self.config.skills.get("youtube", {})

    def _credentials(self) -> Tuple[str, str, str]:
        cfg = self.skill_config
        return (str(cfg.get("client_id", "") or "").strip(),
                os.getenv("YOUTUBE_CLIENT_SECRET", "") or cfg.get("client_secret", "") or "",
                os.getenv("YOUTUBE_REFRESH_TOKEN", "") or cfg.get("refresh_token", "") or "")

    @property
    def can_write(self) -> bool:
        """Reading needs no account; writing needs one, and quota left for the day."""
        if self.writer is None:
            return all(self._credentials())
        return self.writer.ready

    # --- lifecycle ----------------------------------------------------------

    async def start(self) -> None:
        if not self.enabled:
            logger.info("YouTubeSkill stays inactive (youtube toggle off).")
            return
        channel = self._channel()
        if not parse.locate(channel)[0]:
            logger.error(f"YouTube: '{channel}' is not a channel or a link to a stream."
                         if channel else "YouTube channel not configured.")
            return
        # with the skill, not with the file: they bring a web client nobody needs while it is off
        from src.core.skills.youtube.api import ChatWriter
        from src.core.skills.youtube.live import LiveChat

        self.writer = ChatWriter(*self._credentials())
        self.live = LiveChat(self._channel, self._on_item)
        await self.live.start()
        self.active = True
        logger.info(f"YouTubeSkill started on {channel}.")

    async def stop(self) -> None:
        self.active = False
        if self.live:
            await self.live.stop()
            self.live = None
        if self.writer:
            await self.writer.close()
            self.writer = None
        logger.info("YouTubeSkill stopped.")

    def _channel(self) -> str:
        return str(self.skill_config.get("channel", "") or "").strip()

    # --- senses -------------------------------------------------------------

    async def _on_item(self, item: parse.Item) -> None:
        if not self.active or self.live is None:
            return
        if item.kind == parse.TEXT and self._is_echo(item.text):
            return
        channel = self.live.video
        handle = item.name.lower()
        if item.author_id:
            self._keep(self._accounts, handle, item.author_id)
        self._keep(self._wrote, item.id, item.name)
        author = self.build_author(
            # the few things youtube does not sign are put down to whoever has that handle
            item.author_id or self._accounts.get(handle) or f"@{handle}", item.name,
            subscriber=item.member, moderator=item.moderator, broadcaster=item.broadcaster,
            **({"amount": item.units, "currency": item.paid or "membership"} if item.units else {}),
        )
        if item.kind != parse.TEXT:
            if self._wants(item.kind):
                self._happened(item.kind, item.render(), author=author, channel=channel,
                               meta={"message_id": item.id})
            return
        self._seen(author, item.text)
        self.perceive_text(
            item.text, author=author, channel_id=channel, message_id=item.id,
            salience=float(self.skill_config.get("chatter_salience", 0.4)),
            meta={"tallied": True},
        )

    def _wants(self, kind: str) -> bool:
        if kind == parse.RAID:
            return bool(self.skill_config.get("announce_raids", True))
        if kind in (parse.MEMBER, parse.MILESTONE, parse.GIFTED):
            return bool(self.skill_config.get("announce_members", True))
        return True  # money is never turned down

    @staticmethod
    def _keep(book: "OrderedDict[str, str]", key: str, value: str) -> None:
        book[key] = value
        book.move_to_end(key)
        while len(book) > NAMES_LIMIT:
            book.popitem(last=False)

    def _is_echo(self, text: str) -> bool:
        """Whether this is a line of hers, shown to her with everybody else's."""
        now = time.monotonic()
        while self._echoes and now - self._echoes[0][0] > ECHO_SECONDS:
            self._echoes.popleft()
        flat = _flat(text)
        for echo in self._echoes:
            if echo[1] == flat:
                self._echoes.remove(echo)
                return True
        return False

    # --- writing ------------------------------------------------------------

    def message_count(self, text: str) -> int:
        return super().message_count(_one_line(text))

    async def deliver(self, channel_id: str, text: str, reply_to: Optional[str] = None):
        # every message is paid for out of a daily allowance: one line is one message
        return await super().deliver(channel_id, _one_line(text), reply_to=reply_to)

    async def send_text(self, channel_id: str, text: str,
                        reply_to: Optional[str] = None) -> bool:
        if self.live is None or self.writer is None or not self.live.video:
            return False
        if not self.limiter.allow():
            logger.warning("YouTube rate limit reached; dropping a line "
                           f"(room again in {self.limiter.retry_after():.0f}s).")
            return False
        # youtube has no replies: naming them is what makes it one
        to = self._wrote.get(str(reply_to or ""))
        if to and f"@{to}".lower() not in text.lower() and len(text) + len(to) + 2 <= self.message_limit:
            text = f"@{to} {text}"
        # before it goes: the chat may show it before the answer to the request comes back
        echo = (time.monotonic(), _flat(text))
        self._echoes.append(echo)
        sent = await self.writer.say(self.live.video, text)
        if not sent and echo in self._echoes:
            self._echoes.remove(echo)
        return sent

    # --- prompt context -----------------------------------------------------

    @property
    def context_section(self) -> Optional[str]:
        if not self.active:
            return None
        section = (
            "## YOUTUBE CHAT\n"
            "The chat of your YouTube stream is scrolling past. You read it the way a streamer "
            "does: you take in the mood, and you pick out the lines that are actually for you. "
            "You are not expected to answer messages one by one — nobody could, and trying "
            "looks broken.\n"
            "- A super chat, a sticker or a gift is money. A new member pays every month. "
            "Notice them, by name."
        )
        if not self.can_write:
            return section
        return (f"{section}\n- What you write there is one short line, under "
                f"{self.message_limit} characters.")

    def live_state(self) -> Optional[str]:
        state = super().live_state()
        if not self.active or self.live is None or not self.live.video:
            return state
        # where a line she starts herself would go
        where = f"(channel={self.live.video})"
        return f"{state} {where}" if state else f"[YOUTUBE CHAT]\nyou are live, chat is quiet {where}"


def _one_line(text: str) -> str:
    return " ".join((text or "").split())


def _flat(text: str) -> str:
    return _one_line(text).casefold()
