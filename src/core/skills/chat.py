from typing import Any, Dict, Optional

from src.core import talk
from src.core.perception.types import Author, Perception, PerceptionKind
from src.core.persona import persona_of
from src.core.skills.base import Skill


class ChatSurface(Skill):
    """Chat from the web UI, typed or spoken (and a template for twitch/telegram).

    Input only: pushes CHAT and VOICE perceptions. Output is rendered locally by
    Expression (VOICE), so there is no per-surface text sink here.
    """

    name = "chat:ui"

    def _author(self, user: str) -> Author:
        # the local UI is single-user: this is the owner talking
        return Author(platform="ui", native_id=user, display_name=self._called(user), is_owner=True)

    def _called(self, user: str) -> str:
        """The name she knows them by, where the page only says `user`."""
        return persona_of(self.config).owner or user

    def perceive(self, text: str, user: str = "user", meta: Optional[Dict[str, Any]] = None) -> Perception:
        p = Perception(
            kind=PerceptionKind.CHAT,
            surface=self.name,
            content=f"[{self._called(user)}] {text}",
            salience=0.8,  # someone is talking to you directly
            meta={**(meta or {}), "user": user, "text": text},
            author=self._author(user),
        )
        self._show(p, text, spoken=False)
        self.bus.put(p)
        return p

    def perceive_voice(self, transcript: str, user: str = "user",
                       meta: Optional[Dict[str, Any]] = None) -> Perception:
        """The dashboard microphone: the owner, out loud, in the same room.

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
            meta={**(meta or {}), "user": user, "text": transcript, "listeners": 1,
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
