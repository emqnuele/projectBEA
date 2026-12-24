"""Where a picture comes from: the desktop, or OBS.

A source only knows how to take one. Whether it is worth taking, how old it may
get and who is shown it belong to `eyes.py` and to the skill that asked.
"""

from __future__ import annotations

import asyncio
import base64
import io
from typing import TYPE_CHECKING, Any, List, Optional

from src.interfaces.base_interfaces import OBSUnavailable
from src.utils.late import late

if TYPE_CHECKING:
    from PIL import Image
else:
    Image = late("PIL.Image")

AUTO, SCREEN, OBS = "auto", "screen", "obs"

# the long side of what is taken: enough to read a game's interface or a
# heading, and about as much as a model looks at before it scales it down itself
LONG_SIDE = 1280

# a picture whose brightest point is under this shows nothing at all
BLACK = 12


class NoPicture(Exception):
    """There is nothing to see, and why."""


class Source:
    """Something a picture can be taken of."""

    name = "source"
    # is this what the people watching the stream see too?
    on_stream = False

    async def grab(self) -> Image.Image:
        raise NotImplementedError


class Desktop(Source):
    """The screen of the computer she runs on."""

    name = "the screen"

    def __init__(self, monitor: int = 1) -> None:
        self.monitor = monitor

    async def grab(self) -> Image.Image:
        # a screen handle belongs to the thread that opened it, so each look
        # opens and closes its own
        return await asyncio.to_thread(self._grab)

    def _grab(self) -> Image.Image:
        try:
            import mss
            with mss.MSS() as screens:
                monitors = screens.monitors
                if not 0 <= self.monitor < len(monitors):
                    raise NoPicture(f"there is no monitor {self.monitor} "
                                    f"(it has {len(monitors) - 1})")
                shot = screens.grab(monitors[self.monitor])
                image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        except NoPicture:
            raise
        except Exception as e:
            raise NoPicture(f"the screen cannot be read here ({e})") from e
        image.thumbnail((LONG_SIDE, LONG_SIDE))
        # wayland answers an ordinary screenshot with a black one
        if not any(image.convert("L").histogram()[BLACK:]):
            raise NoPicture("the screen comes out black: on Wayland use OBS as the source")
        return image


class ObsScreen(Source):
    """What OBS shows: one source by name, or the scene that is on air."""

    name = "OBS"

    def __init__(self, obs: Any, source: str = "") -> None:
        self.obs = obs
        self.source = source.strip()
        # one source may be in no scene at all; the scene on air is the stream
        self.on_stream = not self.source

    async def grab(self) -> Image.Image:
        if self.obs is None:
            raise NoPicture("there is no OBS here")
        try:
            data = await self.obs.ask(self._ask)
        except OBSUnavailable as e:
            raise NoPicture(str(e)) from e
        encoded = str((data or {}).get("imageData") or "").partition(",")[2]
        if not encoded:
            raise NoPicture("OBS sent an empty picture")
        try:
            image = Image.open(io.BytesIO(base64.b64decode(encoded)))
            return image.convert("RGB")
        except (ValueError, OSError) as e:
            raise NoPicture(f"OBS sent something that is not a picture ({e})") from e

    def _ask(self, client: Any) -> Any:
        name = self.source
        if not name:
            scene = client.send("GetCurrentProgramScene", raw=True) or {}
            name = scene.get("sceneName") or scene.get("currentProgramSceneName")
        # with only the width given, obs keeps the shape
        return client.send("GetSourceScreenshot", {
            "sourceName": name, "imageFormat": "jpg", "imageWidth": LONG_SIDE,
            "imageCompressionQuality": 85}, raw=True)


class FirstThatWorks(Source):
    """The desktop where it can be read, OBS where it cannot: a container, Wayland."""

    def __init__(self, sources: List[Source]) -> None:
        self.sources = sources
        self._last: Optional[Source] = None

    @property
    def name(self) -> str:  # type: ignore[override]
        return self._last.name if self._last else "the screen"

    @property
    def on_stream(self) -> bool:  # type: ignore[override]
        return bool(self._last and self._last.on_stream)

    async def grab(self) -> Image.Image:
        why = []
        for source in self.sources:
            try:
                image = await source.grab()
            except NoPicture as e:
                why.append(str(e))
                continue
            self._last = source
            return image
        raise NoPicture("; ".join(why))


def source_for(kind: str, *, obs: Any = None, monitor: int = 1, obs_source: str = "") -> Source:
    """The source a setting names."""
    desktop, stream = Desktop(monitor), ObsScreen(obs, obs_source)
    if kind == SCREEN:
        return desktop
    if kind == OBS:
        return stream
    return FirstThatWorks([desktop, stream])
