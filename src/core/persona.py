"""Who she is called, in one place.

Her name used to be the literal string "Bea" in the soul, in the body prompt,
in the trigger words the attention gate listens for, in the display name her
own messages are filed under, and in the dashboard chrome. Renaming her in one
of those broke the others — most visibly the gate, which kept listening for
"bea" while the persona had become someone else.

The product is still called Bea: `uv run bea`, `bea.db`, the loggers. That is
the software's name. This is hers.
"""

import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List

DEFAULT_NAME = "Bea"
DEFAULT_PRONOUNS = "she/her"

# sha256 of `data/prompts/soul.md` as this version ships it, used to tell "still
# the character we ship" from "someone wrote their own".
#
# A constant rather than a lookup, because every other way of answering that
# question is wrong somewhere. Reading the live file and comparing it to itself
# — which is what this replaced — can only ever answer "unchanged". Recording a
# hash in the database goes stale the first time an update changes the file
# underneath it. Reading the shipped version out of git assumes a `.git`, which
# an install unzipped from a tarball does not have.
#
# This travels with the code: a release that changes the soul changes the hash
# in the same commit. `test_the_shipped_soul_hash_matches_the_file_we_ship`
# fails the build if it does not.
SHIPPED_SOUL_SHA256 = "4e4aafd0a395f394a3cdf7e73026f37f9a74931bf0b664e6cfe411fc23073556"

# what a prompt file may write. Anything else is left alone: these files are
# hand-edited, and a typo must not eat the line it is on
_PLACEHOLDER = re.compile(r"\{(name|pronouns|subject|object|possessive)\}")


@dataclass(frozen=True)
class Persona:
    """Her name and how she is referred to."""

    name: str = DEFAULT_NAME
    pronouns: str = DEFAULT_PRONOUNS
    # empty means "work them out from the name"
    configured_triggers: tuple = ()
    # what she is there to do, in the owner's words; who she is lives in the soul
    role: str = ""
    # what she calls the person who runs her; empty until they say
    owner: str = ""

    # --- pronouns -----------------------------------------------------------

    @property
    def _parts(self) -> List[str]:
        parts = [p.strip() for p in (self.pronouns or "").split("/") if p.strip()]
        return parts or [p.strip() for p in DEFAULT_PRONOUNS.split("/")]

    @property
    def subject(self) -> str:
        return self._parts[0]

    @property
    def object(self) -> str:
        parts = self._parts
        return parts[1] if len(parts) > 1 else parts[0]

    @property
    def possessive(self) -> str:
        """The third form when given, otherwise the object form.

        "she/her" makes both "her", which is right. "they/them" gives "them"
        where "their" would be better — so write "they/them/their" if it
        matters to you.
        """
        parts = self._parts
        return parts[2] if len(parts) > 2 else self.object

    # --- what the gate listens for -------------------------------------------

    @property
    def _derived(self) -> List[str]:
        full = self.name.strip().lower()
        if not full:
            return []
        # people call you by your first name, not your full name
        first = full.split()[0]
        return [full] if first == full else [full, first]

    @property
    def trigger_words(self) -> List[str]:
        """What counts as calling her: whatever was chosen, plus her own name.

        The name is always in there. Anyone renaming her from the dashboard has
        an older trigger list sitting in their config, and without this she
        would not answer to the name they had just given her.
        """
        chosen = [str(w).strip().lower() for w in self.configured_triggers if str(w).strip()]
        words = chosen + [w for w in self._derived if w not in chosen]
        # dict.fromkeys keeps the order the words were chosen in
        return list(dict.fromkeys(words))

    # --- filling a prompt ----------------------------------------------------

    def fill(self, text: str) -> str:
        """Substitutes `{name}` and the pronoun placeholders. Leaves the rest."""
        if not text:
            return text
        values = {
            "name": self.name,
            "pronouns": self.pronouns,
            "subject": self.subject,
            "object": self.object,
            "possessive": self.possessive,
        }
        return _PLACEHOLDER.sub(lambda m: values[m.group(1)], text)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "pronouns": self.pronouns,
            "role": self.role,
            "owner": self.owner,
            "trigger_words": self.trigger_words,
            "derived_triggers": not self.configured_triggers,
        }


def persona_of(config) -> Persona:
    """The persona a config describes, with every default filled in."""
    block = getattr(config, "persona", None) or {}
    attention = getattr(config, "attention", None) or {}

    name = str(block.get("name") or "").strip() or DEFAULT_NAME
    pronouns = str(block.get("pronouns") or "").strip() or DEFAULT_PRONOUNS
    triggers = tuple(attention.get("trigger_words") or ())

    return Persona(name=name, pronouns=pronouns, configured_triggers=triggers,
                   role=str(block.get("role") or "").strip(),
                   owner=str(block.get("owner") or "").strip())


def owner_identities(config) -> List[str]:
    """The accounts that are the person who runs her, as platform:native_id."""
    skills = getattr(config, "skills", None) or {}
    discord = str((skills.get("discord") or {}).get("admin_id") or os.getenv("DISCORD_ADMIN_ID", ""))
    telegram = str((skills.get("telegram") or {}).get("owner_id") or "")
    return [f"{platform}:{account.strip()}" for platform, account in
            (("discord", discord), ("telegram", telegram)) if account.strip()]


# the heading a soul may use to say what must never slip, in its own words
_ANCHOR = re.compile(r"^#+\s*(?:always|in short|anchor|never forget)\b.*$", re.IGNORECASE)
_HEADING = re.compile(r"^#+\s")
ANCHOR_CHARS = 700


def anchor(soul: str) -> str:
    """The few lines of who she is worth reading again right before she answers.

    The soul opens the prompt and a long evening sits between it and the line
    she is about to say; what is near wins. A section called `Always` is taken
    when the soul has one, otherwise the first lines it says about her.
    """
    lines = [line.strip() for line in (soul or "").splitlines()]
    start = next((i + 1 for i, line in enumerate(lines) if _ANCHOR.match(line)), None)
    if start is None:
        picked = [line for line in lines if line and not _HEADING.match(line)]
    else:
        picked = []
        for line in lines[start:]:
            if _HEADING.match(line):
                break
            if line:
                picked.append(line)
    out: List[str] = []
    for line in picked:
        if sum(len(x) + 1 for x in out) + len(line) > ANCHOR_CHARS:
            break
        out.append(line)
    if not out and picked:
        out = [picked[0][:ANCHOR_CHARS]]
    return "\n".join(out)


def role_section(config) -> str:
    """What she is there for, as a block of her prompt, or nothing."""
    persona = persona_of(config)
    if not persona.role:
        return ""
    return f"## WHAT YOU ARE HERE FOR\n{persona.fill(persona.role)}"
