"""Reading and writing `.env` in place.

Secrets belong here and nowhere else: `BrainConfig.save_to_file` strips them on
the way out, so a key written to config.json is lost the first time the
dashboard saves. The wizard rewrites keys where they already sit rather than
regenerating the file, so a hand-edited `.env` stays hand-edited.
"""

import re
from pathlib import Path
from typing import Dict, Union

from src.utils.files import atomic_write_text, read_text

# KEY=value, tolerating `export`, surrounding spaces and quotes
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")

HEADER = "# --- written by `bea --setup` ---"

_ESCAPED = re.compile(r"""\\([\\"'])""")


class UnwritableValue(ValueError):
    """A value `.env` could not hand back exactly as it was given."""


def _check(key: str, value: str) -> None:
    # a line break would add a variable of the writer's choosing
    if not isinstance(value, str) or not value.isprintable():
        raise UnwritableValue(f"{key} must be one line of printable characters")
    # the loader expands these, quoted or not, into another variable's value
    if "${" in value:
        raise UnwritableValue(f"{key} cannot contain '${{'")


def _unquote(raw: str) -> str:
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        return _ESCAPED.sub(r"\1", raw[1:-1])
    return raw


def _quote(value: str) -> str:
    # anything a shell-style parse would mangle gets quoted; keys are left bare
    if re.search(r"[\s#\"']", value):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return value


def parse_env(text: str) -> Dict[str, str]:
    """Every KEY=value in `text`, with surrounding quotes stripped."""
    values: Dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _LINE.match(line)
        if match:
            values[match.group(1)] = _unquote(match.group(2))
    return values


def merge_env(text: str, updates: Dict[str, str], *, empty_clears: bool = False) -> str:
    """`text` with `updates` applied: comments, order and untouched keys survive.

    Empty values are dropped rather than written as blank keys, so declining a
    wizard question never overwrites a key that is already set. `empty_clears`
    is the dashboard's case instead: a field the user emptied is an instruction
    to forget the value, so the key is blanked where it sits — and a key that
    was never in the file is not added just to say it is empty.
    """
    pending = dict(updates) if empty_clears else {k: v for k, v in updates.items() if v}
    for key, value in pending.items():
        _check(key, value)
    lines = text.splitlines()
    rewritten = set()

    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _LINE.match(line)
        if not match or match.group(1) not in pending:
            continue
        key = match.group(1)
        lines[i] = f"{key}={_quote(pending[key])}"
        rewritten.add(key)

    added = [key for key in pending if key not in rewritten and pending[key]]
    if added:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(HEADER)
        lines.extend(f"{key}={_quote(pending[key])}" for key in added)

    return "\n".join(lines).rstrip("\n") + "\n"


def update_env(path: Union[str, Path], updates: Dict[str, str], *,
               empty_clears: bool = False) -> None:
    path = Path(path)
    existing = read_text(path) if path.exists() else ""
    # atomic: the engine reads this file at start, and a torn write loses every key
    atomic_write_text(path, merge_env(existing, updates, empty_clears=empty_clears))
