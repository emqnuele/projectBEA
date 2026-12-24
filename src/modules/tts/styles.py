"""The Supertonic voices somebody brought themselves.

A style exported as json by Supertone's voice builder goes in `data/voices`,
and is then a voice like the ten that come with the model: `data/voices/me.json`
is the voice `me`, and mixes with the others.
"""

import os
from typing import Tuple

STYLES_DIR = "data/voices"


def own_styles(folder: str = STYLES_DIR) -> Tuple[str, ...]:
    """The voices in the folder, by name."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return ()
    return tuple(name[:-5] for name in names if name.endswith(".json"))
