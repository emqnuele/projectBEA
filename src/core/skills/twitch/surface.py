"""Twitch chat: high volume, so most of it is texture rather than input.

Every message updates the roster and feeds the attention gate, but only what
passes the gate reaches the mind. The rest becomes a live "chat is doing N
messages a minute and keeps saying X" line that costs nothing.

Cheers carry `bits`, which makes them a donation, which always deserves an
answer.
"""

import os
from typing import List, Optional

from src.core.agent.tools import Tool
from src.core.persona import persona_of
from src.core.skills.stream_chat import StreamChatSkill
from src.core.skills.twitch.irc import ChatEvent, ChatLine, TwitchIRC
from src.utils.logger import get_logger
from src.utils.rate_limit import SlidingWindow

logger = get_logger("bea.skills.twitch")

# twitch throttles an ordinary account at 20 messages per 30 seconds, and
# punishes the overflow with a 30 minute timeout. Stay a message under it.
SAY_LIMIT = 19
SAY_WINDOW = 30.0

# bits are worth a hundredth of a dollar each; the number is what matters, not
# the currency — a cheer is money and money always earns a reaction
BITS_TO_UNITS = 0.01


class TwitchSkill(StreamChatSkill):
    """Reads a twitch channel; writes back only if a token was configured."""

    name = "chat:twitch"
    skill_name = "twitch"
    platform = "twitch"
    # chat is the audience in the room with her: she answers it out loud
    message_limit = 500
    # whispers are a separate, heavily rate-limited api she does not speak
    supports_dm = False

    def initialize(self) -> None:
        super().initialize()
        self.irc: Optional[TwitchIRC] = None
        self.limiter = SlidingWindow(
            limit=int(self.skill_config.get("say_rate_limit", SAY_LIMIT)),
            per_seconds=SAY_WINDOW,
        )

    @property
    def skill_config(self) -> dict:
        return self.config.skills.get("twitch", {})

    def _token(self) -> str:
        return os.getenv("TWITCH_OAUTH_TOKEN", "") or self.skill_config.get("oauth_token", "")

    @property
    def can_write(self) -> bool:
        """Anonymous irc only reads."""
        return bool(self._token())

    def _trigger_words(self) -> List[str]:
        return persona_of(self.config).trigger_words

    # --- lifecycle ----------------------------------------------------------

    async def start(self) -> None:
        if not self.enabled:
            logger.info("TwitchSkill stays inactive (twitch toggle off).")
            return
        channel = str(self.skill_config.get("channel", "") or "")
        if not channel:
            logger.error("Twitch channel not configured.")
            return

        self.irc = TwitchIRC(
            channel,
            nick=str(self.skill_config.get("nick", "") or ""),
            token=self._token(),
            on_message=self._on_message,
            on_event=self._on_event,
        )
        await self.irc.start()
        self.active = True
        logger.info(f"TwitchSkill started on #{channel}.")

    async def stop(self) -> None:
        self.active = False
        if self.irc:
            await self.irc.stop()
            self.irc = None
        logger.info("TwitchSkill stopped.")

    # --- senses -------------------------------------------------------------

    async def _on_message(self, line: ChatLine) -> None:
        if not self.active:
            return

        author = self.build_author(
            line.user_id or line.nick, line.name,
            subscriber=line.is_subscriber, moderator=line.is_moderator,
            **({"amount": line.bits * BITS_TO_UNITS, "currency": "bits"} if line.bits else {}),
        )

        self._seen(author, line.text)

        self.perceive_text(
            line.text,
            author=author,
            channel_id=line.channel,
            # chat is a room, not a conversation: low by default so only the
            # gate's presence score (or her name) pulls her in
            salience=0.9 if line.bits else float(self.skill_config.get("chatter_salience", 0.4)),
            meta={"tallied": True, "bits": line.bits},
        )

    async def _on_event(self, event: ChatEvent) -> None:
        """A sub, a gift or a raid. Not chatter — these always deserve an answer."""
        if event is None or not self.active or not self._wants(event.kind):
            return

        author = self.build_author(
            event.user_id or event.nick, event.name,
            **({"amount": event.units, "currency": "sub"} if event.units else {}),
        )
        self._happened(event.kind, event.render(), author=author, channel=event.channel,
                       meta={"viewers": event.viewers})

    def _wants(self, kind: str) -> bool:
        if kind == "raid":
            return bool(self.skill_config.get("announce_raids", True))
        return bool(self.skill_config.get("announce_subs", True))

    # --- transport ----------------------------------------------------------

    async def send_text(self, channel_id: str, text: str,
                        reply_to: Optional[str] = None) -> bool:
        if self.irc is None:
            return False
        # going over the limit costs a 30 minute timeout for the whole account:
        # dropping the line is always cheaper than losing the chat
        if not self.limiter.allow():
            logger.warning(
                f"Twitch rate limit reached; dropping a line "
                f"(room again in {self.limiter.retry_after():.0f}s)."
            )
            return False
        return await self.irc.say(text)

    # --- prompt context -----------------------------------------------------

    @property
    def context_section(self) -> Optional[str]:
        if not self.active:
            return None
        section = (
            "## TWITCH CHAT\n"
            "Your stream chat is scrolling past. You read it the way a streamer does: "
            "you take in the mood, and you pick out the lines that are actually for "
            "you. You are not expected to answer messages one by one — nobody could, "
            "and trying looks broken.\n"
            "- Someone cheering bits gave you money. Notice it."
        )
        # named only while it is armed: without a token she can only read
        return f"{section}\n- `twitch_say` writes one line in chat." if self.can_write else section

    def tools(self) -> List[Tool]:
        if not self.active or not self.can_write:
            return []
        return [Tool(
            "twitch_say",
            "Say one line in your twitch chat.",
            {"type": "object", "properties": {"text": {"type": "string"}},
             "required": ["text"]},
            self._tool_say,
            surface=self.name,
            reaches=True,
        )]

    async def _tool_say(self, text: str) -> str:
        sent = await self.deliver(self.skill_config.get("channel", ""), text)
        return f"Said it ({len(sent)} line(s))." if sent else "FAILED: nothing was sent."

