"""Reading and writing the persona: one file and two config fields.

The soul stays a markdown file so it can be opened, diffed and edited by hand.
This is the other way in — the dashboard — which means a web request ends up
writing to disk, so most of what is here is about refusing to.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from src.core.persona import DEFAULT_PRONOUNS, SHIPPED_SOUL_SHA256, persona_of
from src.utils.files import atomic_write_text, read_text
from src.utils.logger import get_logger

logger = get_logger("bea.persona.store")

# a persona is prose, not a novel. Well past anything reasonable, and small
# enough that a runaway paste cannot fill the disk
MAX_SOUL_CHARS = 100_000

# every path the api may write to lives under here
WRITABLE_ROOT = "data"

# a sentence or two: it goes out with every turn
MAX_ROLE_CHARS = 600

WRITABLE_FIELDS = {"name", "pronouns", "role", "owner", "soul", "trigger_words"}

MAX_OWNER_CHARS = 60


class PersonaRefused(Exception):
    """A write that will not happen, with an HTTP status the API can use."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


@dataclass(frozen=True)
class SoulFile:
    path: Path

    @property
    def backup(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".bak")

    def read(self) -> str:
        try:
            return read_text(self.path) if self.path.exists() else ""
        except OSError as e:
            logger.error(f"Could not read the soul at {self.path}: {e}")
            return ""

    def write(self, text: str) -> None:
        # the previous version survives a bad edit from a text box
        if self.path.exists():
            try:
                self.backup.write_text(self.read(), encoding="utf-8")
            except OSError as e:
                logger.warning(f"Could not back up the soul: {e}")
        # atomically: the engine reads this file on every turn and the updater
        # reads it to decide what to merge, so a truncate-then-write would give
        # one of them half a persona
        atomic_write_text(self.path, text)


def soul_file(config) -> SoulFile:
    """The soul file for this config, refusing anything outside `data/`."""
    raw = Path(str(getattr(config, "soul_path", "") or ""))
    if raw.is_absolute():
        raise PersonaRefused(403, "The soul must live inside the data directory.")
    resolved = (Path.cwd() / raw).resolve()
    root = (Path.cwd() / WRITABLE_ROOT).resolve()
    if not resolved.is_relative_to(root):
        raise PersonaRefused(403, "The soul must live inside the data directory.")
    return SoulFile(resolved)


def is_customised(soul: str) -> bool:
    """Whether somebody has made her theirs, or she is still the one we ship.

    Compared by hash against `SHIPPED_SOUL_SHA256`, and deliberately not
    against the file on disk: that is the same file, so the comparison could
    only ever say "unchanged" and the banners asking people to set her up never
    went away.

    Whitespace is normalised the same way the text is read, so re-saving a soul
    from the dashboard — which strips nothing but may end it with a newline —
    does not count as writing one.
    """
    text = soul.strip()
    return bool(text) and soul_digest(text) != SHIPPED_SOUL_SHA256


def soul_digest(soul: str) -> str:
    """The one definition of the hash, so the constant and its test cannot drift."""
    return hashlib.sha256(soul.strip().encode("utf-8")).hexdigest()


ONBOARDING_KEY = "onboarding.completed"


def onboarding_completed(memory) -> bool:
    """Whether someone has been through it, or said no. Never fails loudly."""
    if memory is None:
        return False
    try:
        return bool(memory.db.get_setting(ONBOARDING_KEY, default=None))
    except Exception as e:
        logger.warning(f"Could not read the onboarding flag: {e}")
        return False


def mark_onboarding_completed(memory) -> None:
    if memory is None:
        return
    try:
        memory.db.put_setting(ONBOARDING_KEY, "1")
    except Exception as e:
        logger.warning(f"Could not record the onboarding flag: {e}")


def describe(config) -> Dict[str, Any]:
    """Everything the persona screen needs, safe to hand to a browser."""
    persona = persona_of(config)
    try:
        soul = soul_file(config).read()
    except PersonaRefused:
        soul = ""
    return {
        **persona.as_dict(),
        "soul": soul,
        # "the file exists" is not the question: it always does, we ship it
        "customised": is_customised(soul),
    }


def apply(config, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validates the whole payload, then writes it. Raises PersonaRefused."""
    unknown = sorted(set(payload) - WRITABLE_FIELDS)
    if unknown:
        raise PersonaRefused(422, f"Unknown field(s): {', '.join(unknown)}")

    soul: Optional[str] = None
    if "soul" in payload:
        soul = str(payload["soul"] or "")
        if len(soul) > MAX_SOUL_CHARS:
            raise PersonaRefused(413, f"A persona over {MAX_SOUL_CHARS} characters is not one.")

    if "name" in payload and not str(payload["name"] or "").strip():
        raise PersonaRefused(422, "She needs a name.")

    if len(str(payload.get("role") or "")) > MAX_ROLE_CHARS:
        raise PersonaRefused(422, f"What she is for has to fit in {MAX_ROLE_CHARS} characters.")

    if len(str(payload.get("owner") or "")) > MAX_OWNER_CHARS:
        raise PersonaRefused(422, f"Your name has to fit in {MAX_OWNER_CHARS} characters.")

    # resolve the path before writing anything, so a refusal changes nothing
    target = soul_file(config) if soul is not None else None

    block = dict(getattr(config, "persona", None) or {})
    if "name" in payload:
        block["name"] = str(payload["name"]).strip()
    if "pronouns" in payload:
        block["pronouns"] = str(payload["pronouns"] or "").strip() or DEFAULT_PRONOUNS
    if "role" in payload:
        block["role"] = str(payload["role"] or "").strip()
    if "owner" in payload:
        block["owner"] = " ".join(str(payload["owner"] or "").split())
    config.persona = block

    if "trigger_words" in payload:
        raw = payload["trigger_words"]
        words = raw if isinstance(raw, list) else str(raw).split(",")
        attention = dict(getattr(config, "attention", None) or {})
        attention["trigger_words"] = [str(w).strip().lower() for w in words if str(w).strip()]
        config.attention = attention

    if target is not None and soul is not None:
        target.write(soul)

    return describe(config)
