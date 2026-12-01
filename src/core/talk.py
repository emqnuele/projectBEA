"""Her conversation as it happens, for whoever is watching the dashboard.

History says what was said once it has been. A chat screen also needs the words
while she is still writing them, and what became of a line afterwards. These go
out as live `talk` messages: sent to whoever is connected, kept nowhere, so a
reconnecting page reads history rather than hearing old speech again.

Phases: `heard` (the owner said something), `writing` (her line so far),
`said` (the line she settled on), `voiced` (whether any sound came of it),
`cut` (how far she got), `dropped` (a line she never said).
"""

from typing import Any

from src.core.expression import tags
from src.utils.logger import get_logger
from src.utils.sanitize import clean_model_output

logger = get_logger("bea.talk")


def live_text(written: str) -> str:
    """A half-written line as it can be shown: no direction, no scaffolding, no half of either."""
    out = tags.strip(clean_model_output(written))
    start = out.rfind("<")
    # `<|` and `</` open scaffolding that is as unreadable half-written as a tag
    if start != -1 and (tags.open_tag(out) or out[start + 1:start + 2] in ("|", "/")) \
            and ">" not in out[start:]:
        out = out[:start].rstrip()
    return out


def publish_talk(events: Any, phase: str, **data: Any) -> None:
    """Tells the dashboard. Best-effort: a page watching must never cost her the line."""
    try:
        events.publish_live("talk", {"phase": phase, **data})
    except Exception as e:
        logger.debug(f"could not tell the dashboard about '{phase}': {e}")
