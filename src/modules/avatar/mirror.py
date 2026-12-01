"""A second body for the dashboard when the first one is drawn somewhere else.

A png swapped in OBS and a VTube Studio model never tell the browser stage
anything, so the companion screen would have nobody to show. This wraps such a
backend and says everything to a stage backend as well, picked from what is
configured: the 3D model if there is one, else the pictures. The OBS browser
source draws no body for those setups, so nothing changes on stream.

The primary is never rebuilt when the mirror changes: taking an OBS avatar down
to add a dashboard body would blank it on air.
"""

from typing import Optional, Tuple

from src.core.expression.pcm import ENVELOPE_FPS
from src.core.mind.moods import DEFAULT_MOOD
from src.core.stage import StageChannel
from src.interfaces.base_interfaces import AvatarInterface, MouthFrames
from src.modules.avatar.body import mirrored_body


class MirroredAvatar(AvatarInterface):
    """Her configured avatar, and the same moves on the stage channel."""

    def __init__(self, primary: AvatarInterface, config, channel: StageChannel):
        self.primary = primary
        self.channel = channel
        self._face: Tuple[str, str] = (DEFAULT_MOOD, "idle")
        self._kind = mirrored_body(config)
        self.mirror = self._build(config, self._kind)

    def _build(self, config, kind: Optional[str]) -> Optional[AvatarInterface]:
        if kind == "model":
            from src.modules.avatar.model3d import Model3DAvatar
            return Model3DAvatar(config, self.channel)
        if kind == "png":
            from src.modules.avatar.png_stage import PngStageAvatar
            return PngStageAvatar(config, self.channel)
        return None

    @property
    def supports_timeline(self) -> bool:  # pyright: ignore[reportIncompatibleVariableOverride]
        return any(body.supports_timeline for body in self._bodies())

    def _bodies(self):
        return [body for body in (self.primary, self.mirror) if body is not None]

    def reload_config(self, config) -> None:
        self.primary.reload_config(config)
        kind = mirrored_body(config)
        if kind != self._kind:
            self._kind = kind
            self.mirror = self._build(config, kind)
            if self.mirror is not None:
                # a body added mid-sitting must not wait for her next change of face
                self.mirror.show(*self._face)
        elif self.mirror is not None:
            self.mirror.reload_config(config)

    def show(self, mood: str, state: str) -> None:
        self._face = (mood, state)
        for body in self._bodies():
            body.show(mood, state)

    def perform(self, clip: str) -> None:
        for body in self._bodies():
            body.perform(clip)

    def mouth(self, envelope: MouthFrames, fps: int = ENVELOPE_FPS) -> None:
        for body in self._bodies():
            body.mouth(envelope, fps)

    def mouth_at(self, envelope: MouthFrames, fps: int, utterance_id: str, offset_ms: int) -> None:
        for body in self._bodies():
            body.mouth_at(envelope, fps, utterance_id, offset_ms)

    def mouth_sync(self, utterance_id: str, played_ms: int) -> None:
        for body in self._bodies():
            body.mouth_sync(utterance_id, played_ms)

    def close(self) -> None:
        for body in self._bodies():
            body.close()
