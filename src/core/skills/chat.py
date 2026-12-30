from typing import Any, Dict, Optional

from src.core import talk
from src.core.mind.routing import DASHBOARD, DASHBOARD_CHANNEL, DASHBOARD_PLATFORM
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.persona import persona_of
from src.core.skills.base import Skill
from src.core.skills.platform import Sent


class ChatSurface(Skill):
    """The owner's own chat with her, on the dashboard: typed, or into its microphone.

    A conversation like a telegram DM and not a view of everything she does.
    What the owner writes arrives with a channel of its own, and what is in it
    of hers is what she sent there: a thought out loud, an answer to somebody
    on discord or a remark about the game never is.

    The mind writes here through `send_message` like anywhere else, but itself:
    a line may have to be read out loud as it is written, and a page shows it
    at once instead of waiting out a pause meant to look like typing.
    """

    name = "chat:ui"
    platform = DASHBOARD_PLATFORM
    supports_reactions = False
    # nobody is looked for here: it is one chat, with one person in it
    supports_dm = False

    def _author(self, user: str) -> Author:
        # the local UI is single-user: this is the owner talking
        return Author(platform="ui", native_id=user, display_name=self._called(user), is_owner=True)

    def _called(self, user: str) -> str:
        """The name she knows them by, where the page only says `user`."""
        return persona_of(self.config).owner or user

    def _meta(self, meta: Optional[Dict[str, Any]], user: str, text: str) -> Dict[str, Any]:
        return {**(meta or {}), "user": user, "text": text, "is_dm": True,
                "channel_id": DASHBOARD_CHANNEL, "conversation_key": DASHBOARD}

    def perceive(self, text: str, user: str = "user", meta: Optional[Dict[str, Any]] = None) -> Perception:
        p = Perception(
            kind=PerceptionKind.CHAT,
            surface=self.name,
            content=f"[{self._called(user)}] {text}",
            salience=0.8,  # someone is talking to you directly
            meta=self._meta(meta, user, text),
            author=self._author(user),
        )
        self._show(p, text, spoken=False)
        self.bus.put(p)
        return p

    def perceive_voice(self, transcript: str, user: str = "user",
                       meta: Optional[Dict[str, Any]] = None) -> Perception:
        """The dashboard microphone: the owner, out loud, in the same chat.

        This used to be handed to the discord surface, for no better reason than
        that being where voice had been implemented first. It arrived as an
        unknown person speaking in a call — so the attention gate was entitled
        to let it go by, and did: the mic worked, the transcript came back, and
        she said nothing at all.
        """
        p = Perception(
            kind=PerceptionKind.VOICE,
            surface=self.name,
            content=f"[{self._called(user)}] (spoken): {transcript}",
            # she is being spoken to directly, with nobody else in the room
            salience=0.9,
            meta={**self._meta(meta, user, transcript), "listeners": 1,
                  "alone_with_speaker": True},
            author=self._author(user),
        )
        self._show(p, transcript, spoken=True)
        self.bus.put(p)
        return p

    def _show(self, p: Perception, text: str, *, spoken: bool) -> None:
        """The owner's own line, on screen before she has read it."""
        extra = {"client_id": p.meta["client_id"]} if p.meta.get("client_id") else {}
        talk.publish_talk(getattr(self.context, "event_manager", None), "heard",
                          id=p.id, text=text, spoken=spoken, ts=p.ts, **extra)

    # --- writing here -------------------------------------------------------

    def message_count(self, text: str) -> int:
        return 1 if (text or "").strip() else 0

    async def deliver(self, channel_id: str, text: str, reply_to: Optional[str] = None) -> Sent:
        """The mind's own way in, for anything that reaches a platform by its name."""
        consciousness = getattr(self.context, "consciousness", None)
        if consciousness is None or not self.message_count(text):
            return Sent()
        consciousness.show_on_page(text)
        return Sent([text])
