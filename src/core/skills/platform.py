"""What every text platform has in common, so it is written once.

Discord, Telegram, Twitch and YouTube differ in their transport and little else: each
turns an incoming message into a `Perception` with a correct `Author`, and
sends text back out through the humanizer.

A subclass owes three things: `platform`, a way to build an `Author`, and a way
to send text.
"""

import asyncio
from typing import Any, Dict, Iterable, List, Optional

from src.core.expression.humanizer import TextHumanizer
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.skills import pictures
from src.core.skills.base import Picture, Skill
from src.utils.logger import get_logger

logger = get_logger("bea.skills.platform")

# enough of a quoted message to know which one it was
QUOTE_CHARS = 160


def quote_note(name: str, text: str, *, hers: bool = False) -> str:
    """What somebody is replying to, as a note in front of their own words."""
    flat = " ".join((text or "").split())
    if len(flat) > QUOTE_CHARS:
        flat = flat[:QUOTE_CHARS - 1].rstrip() + "…"
    who = "you" if hers else " ".join((name or "").split())
    if not who:
        return ""
    return f'replying to {who}: "{flat}"' if flat else f"replying to {who}"


class Sent(list):
    """The lines that went out, and what became of the rest."""

    # she stopped because somebody wrote to her meanwhile
    interrupted: bool = False

    def __init__(self, lines: Iterable[str] = (), lost: Iterable[str] = ()) -> None:
        super().__init__(lines)
        # the lines the platform did not take: nobody will ever read these
        self.lost: List[str] = list(lost)

    def report(self, done: str) -> str:
        """What a tool that waited for the delivery answers her."""
        if not self:
            return "FAILED: nothing was sent."
        if self.lost:
            return (f"{done}, but only the first {len(self)} message(s): then sending failed. "
                    f"They never got: {' / '.join(self.lost)}")
        return f"{done} ({len(self)} message(s))."


class _Typing:
    """One answer on its way into a channel, line by line."""

    __slots__ = ("lines", "done", "stopped")

    def __init__(self, lines: List[str]) -> None:
        self.lines = lines
        self.done = 0
        self.stopped = False

    @property
    def left(self) -> List[str]:
        return [] if self.stopped else self.lines[self.done:]


class PlatformSkill(Skill):
    """Base for a text platform Bea can read and write."""

    platform: str = "platform"

    # per-message ceiling of this platform, in characters
    message_limit: int = 2000

    # can she open a private conversation with someone here?
    supports_dm: bool = True

    # are the people here watching her stream? Then what she says out loud is
    # an answer to them as much as a written line is
    audience: bool = False

    @property
    def can_write(self) -> bool:
        """Whether she can write here at all, as opposed to only reading it."""
        return True

    @property
    def supports_reactions(self) -> bool:
        """Whether she may answer a message with an emoji here."""
        return True

    def initialize(self) -> None:
        self.humanizer = TextHumanizer(hard_limit=self.message_limit)
        # one answer at a time per channel: two typed out at once arrive shuffled together
        self._lanes: Dict[str, asyncio.Lock] = {}
        # what is still being typed in each channel, oldest first. The mind
        # writes in seconds what takes half a minute to type out, and a reply
        # to a message that arrived meanwhile queued up behind lines written
        # before she had read it
        self._typing: Dict[str, List[_Typing]] = {}
        # set once the model refuses a picture: she reads "[photo]" from then on
        self._blind = False

    # --- pictures -----------------------------------------------------------

    @property
    def sees(self) -> bool:
        """Whether pictures people send here go to the model."""
        return not getattr(self, "_blind", False)

    def attachments(self, batch) -> List[Picture]:
        if not self.sees:
            return []
        return [Picture(caption=seen["caption"], url=seen["url"])
                for p in batch or [] if getattr(p, "surface", "") == self.name
                for seen in pictures.of(p)]

    def went_blind(self) -> None:
        if self.sees:
            self._blind = True
            logger.warning(f"{self.platform}: the model does not take images, "
                           "so pictures sent here are only named from now on.")

    # --- identity -----------------------------------------------------------

    def build_author(self, native_id: Any, display_name: str, *,
                     is_owner: bool = False, **extra) -> Author:
        """The stable identity behind a message.

        `native_id` is the account id, never the display name: names change, and
        a roster keyed on them would merge two people or split one.
        """
        return Author(
            platform=self.platform,
            native_id=str(native_id),
            display_name=display_name or str(native_id),
            is_owner=is_owner,
            extra=extra,
        )

    def conversation_key(self, channel_id: Any) -> str:
        return f"{self.platform}:{channel_id}"

    # --- perceiving ---------------------------------------------------------

    def perceive_text(self, text: str, *, author: Author, channel_id: Any,
                      message_id: Optional[str] = None, is_dm: bool = False,
                      mentions_self: bool = False, reply_to_self: bool = False,
                      salience: Optional[float] = None,
                      meta: Optional[Dict[str, Any]] = None) -> Perception:
        """Puts one incoming message on the bus.

        `is_dm`, `mentions_self` and `reply_to_self` are what `is_addressed`
        reads to decide this message is for her, which bypasses the cooldown.
        """
        stopped = self.interrupted_by(
            channel_id, addressed=is_dm or mentions_self or reply_to_self)
        perception = Perception(
            kind=PerceptionKind.CHAT,
            surface=self.name,
            content=f"[{author.display_name}] {text}",
            # a one-to-one message pulls harder than a line in a busy room
            salience=(0.9 if is_dm else 0.8) if salience is None else salience,
            meta={
                **(meta or {}),
                **stopped,
                "channel_id": str(channel_id),
                "message_id": str(message_id) if message_id else None,
                "is_dm": is_dm,
                "mentions_self": mentions_self,
                "reply_to_self": reply_to_self,
                "conversation_key": self.conversation_key(channel_id),
            },
            author=author,
        )
        self.bus.put(perception)
        return perception

    def interrupted_by(self, channel_id: Any, *, addressed: bool) -> Dict[str, Any]:
        """Somebody wrote to her while she was still typing here: she stops.

        Returns what to add to the perception's meta — the lines that will now
        never go out — so the mind is told, in the same turn, what they did
        not read. Only a message meant for her stops her: in a busy group the
        room talking among itself would cut every answer short.
        """
        if not addressed:
            return {}
        unsent = self.stop_typing(channel_id)
        return {"unsent": unsent} if unsent else {}

    def stop_typing(self, channel_id: Any) -> List[str]:
        """Drops whatever is still waiting to be typed in this channel.

        A line already handed to the transport is on its way and counts as
        sent; everything after it is dropped, including answers still waiting
        their turn behind it.
        """
        unsent: List[str] = []
        for job in self._typing.get(str(channel_id), []):
            unsent.extend(job.left)
            job.stopped = True
        if unsent:
            logger.info(f"{self.platform}:{channel_id} wrote while she was typing: "
                        f"{len(unsent)} line(s) of hers dropped.")
        return unsent

    def backlog(self, channel_id: Any) -> int:
        """Lines of hers handed over here and not yet sent."""
        return sum(len(job.left) for job in self._typing.get(str(channel_id), []))

    # --- sending ------------------------------------------------------------

    async def send_text(self, channel_id: str, text: str,
                        reply_to: Optional[str] = None) -> bool:
        """Sends ONE message. Subclasses implement the transport. Returns success."""
        raise NotImplementedError

    def not_a_channel(self, channel_id: str) -> str:
        """Why this cannot be a channel here, or nothing when it could be one.

        Asked before a message is handed over: a made-up destination is told to
        her on the spot instead of failing after she has moved on.
        """
        return ""

    async def send_typing(self, channel_id: str) -> None:
        """Shows "is typing". Cosmetic: a failure here must never lose a message."""

    async def send_dm(self, native_id: str, text: str) -> Optional[str]:
        """Opens a private conversation and writes in it.

        Returns the channel id the reply will arrive on, so the thread she
        started and the thread she is answered in are the same one. On most
        platforms a private channel *is* the account id; discord is the
        exception and overrides this.
        """
        return native_id if await self.deliver(str(native_id), text) else None

    def message_count(self, text: str) -> int:
        """How many messages this answer becomes here, before any of it is sent.

        The mind reports it back to the model without waiting for the delivery,
        which takes as long as it takes to look like somebody typing.
        """
        return len(self.humanizer.split(text))

    async def deliver(self, channel_id: str, text: str,
                      reply_to: Optional[str] = None) -> Sent:
        """Writes line by line, with typing in between. Returns what went out.

        A second answer for the same channel waits for the first to finish.
        Somebody writing to her meanwhile stops both (`stop_typing`).
        """
        channel = str(channel_id)
        job = _Typing([c.value for c in self.humanizer.split(text)])
        queue = self._typing.setdefault(channel, [])
        queue.append(job)
        first = {"done": False}

        async def send(chunk: str) -> None:
            target = reply_to if reply_to and not first["done"] else None
            first["done"] = True
            # counted before the await: once handed over it is on its way, and
            # stopping now can no longer take it back
            job.done += 1
            if not await self.send_text(channel_id, chunk, reply_to=target):
                job.done -= 1
                raise RuntimeError("send failed")

        async def typing() -> None:
            await self.send_typing(channel_id)

        try:
            async with self._lanes.setdefault(channel, asyncio.Lock()):
                result = Sent(await self.humanizer.deliver(
                    text, send_text=send, send_typing=typing,
                    stopped=lambda: job.stopped))
        finally:
            if job in queue:
                queue.remove(job)
            if not queue:
                self._typing.pop(channel, None)
        result.interrupted = job.stopped
        result.lost = job.left
        return result

    async def react(self, channel_id: str, message_id: str, emoji: str) -> bool:
        return False
