"""The newest look at something, and whether it is still worth looking at.

Shared by whatever lets her see: give it a source and it keeps one picture,
says how much changed since another one, and hands it over for a single turn.
Nothing is ever written to disk or kept in the window: a picture is paid for
every time it is read, and yesterday's screen is nobody's business.
"""

from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, Optional

from src.core.skills.base import Picture
from src.core.vision.sources import NoPicture, Source
from src.utils.late import late
from src.utils.logger import get_logger

if TYPE_CHECKING:
    from PIL import Image, ImageChops
else:
    Image, ImageChops = late("PIL.Image"), late("PIL.ImageChops")

logger = get_logger("bea.vision")

# what two looks are compared on: small enough to ignore a cursor and a clock,
# fine enough that one page of dark code is not every page of dark code
SKETCH = (96, 54)
# how far a point has to move, out of 255, to count as different
MOVED = 10

JPEG_QUALITY = 80


@dataclass(frozen=True)
class Look:
    """One picture, when it was taken, and a sketch of it to compare with."""

    at: float
    jpeg: bytes
    sketch: Image.Image

    @classmethod
    def of(cls, image: Image.Image, at: float) -> "Look":
        out = io.BytesIO()
        image.save(out, "JPEG", quality=JPEG_QUALITY)
        # averaged down, not sampled: a point stands for everything around it
        return cls(at, out.getvalue(), image.convert("L").resize(SKETCH, Image.Resampling.BOX))

    def differs_from(self, other: Optional["Look"]) -> float:
        """How much of the picture is not what it was, from 0 to 1."""
        if other is None:
            return 1.0
        counts = ImageChops.difference(self.sketch, other.sketch).histogram()
        return sum(counts[MOVED:]) / (SKETCH[0] * SKETCH[1])


class Eyes:
    """Keeps the newest look at one source."""

    def __init__(self, source: Source, clock: Callable[[], float] = time.time) -> None:
        self.source = source
        self.last: Optional[Look] = None
        self.blind = False
        self._clock = clock
        self._said = ""

    async def look(self) -> Optional[Look]:
        """Takes a look. None, said once in the log, when there is nothing to see."""
        try:
            image = await self.source.grab()
        except NoPicture as e:
            self.last = None
            self._say(f"She cannot see: {e}.", warn=True)
            return None
        self.last = Look.of(image, self._clock())
        self._say(f"She is looking at {self.source.name}.")
        return self.last

    def close(self) -> None:
        self.last = None

    def picture(self, caption: str, max_age: float) -> Optional[Picture]:
        """The newest look for one turn, unless it is of a moment long gone.

        `{age}` in the caption becomes how many seconds old it is.
        """
        if self.blind or self.last is None:
            return None
        age = self._clock() - self.last.at
        if age > max_age:
            return None
        return Picture(caption=caption.replace("{age}", f"{max(0.0, age):.0f}"),
                       url="data:image/jpeg;base64,"
                           + base64.b64encode(self.last.jpeg).decode("ascii"))

    def went_blind(self) -> bool:
        """The model does not take pictures. True the first time it is said."""
        first, self.blind = not self.blind, True
        self.last = None
        return first

    def _say(self, line: str, warn: bool = False) -> None:
        if line != self._said:
            self._said = line
            (logger.warning if warn else logger.info)(line)
