"""Keeps secret values out of anything that leaves the process over http.

The routes that show settings already leave secrets out. This is the second
line, and the only one for free text: a provider that quotes a key back in its
error, a tool result, a log line copied into an event.
"""

import json
import os
import re
import threading
import weakref
from typing import Any, Callable, Iterable, List, Set

MASK = "********"
# shorter than this and a value is a placeholder, which would shred ordinary text
MIN_LENGTH = 8
# what local runners accept as a key: not secrets, and some are provider names
_PLACEHOLDERS = frozenset({"lm-studio", "not-needed", "sk-no-key-required", "password"})

_SECRET_NAME = re.compile(r"(_API_KEY|_KEY|_TOKEN|_SECRET|_PASSWORD)$")
# the user and password inside an address
_URL_USERINFO = re.compile(r"(?<=://)[^/\s\"'<>?#@\\]+(?=@)")
# keys recognisable by shape, so a partly starred echo of one goes too
_KEY_SHAPE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_\-*.]{12,}|gsk_[A-Za-z0-9*]{12,}|AIza[A-Za-z0-9_\-*]{20,}"
    r"|tvly-[A-Za-z0-9_\-*]{12,}|hf_[A-Za-z0-9*]{20,})")
# how each shape above begins: one added there is added here
_KEY_STARTS = ("sk-", "gsk_", "AIza", "tvly-", "hf_")

_lock = threading.Lock()
_sources: List["weakref.WeakMethod[Callable[[], Iterable[str]]]"] = []


def watch(source: Callable[[], Iterable[str]]) -> None:
    """Adds a bound method that lists secrets held in memory, for as long as its owner lives."""
    with _lock:
        _sources[:] = [ref for ref in _sources if ref() is not None]
        _sources.append(weakref.WeakMethod(source))


def secret_values() -> List[str]:
    """Every secret this process knows, longest first so none hides inside another."""
    found: Set[str] = {value for name, value in list(os.environ.items())
                       if _SECRET_NAME.search(name) or name == "ORPHEUS_ENDPOINT"}
    with _lock:
        sources = [ref() for ref in _sources]
    for source in sources:
        if source is not None:
            found.update(source())
    return sorted((v for v in found
                   if isinstance(v, str) and len(v) >= MIN_LENGTH and v not in _PLACEHOLDERS),
                  key=len, reverse=True)


def redact(text: str) -> str:
    """`text` without any secret in it, written plainly or escaped as json."""
    for value in secret_values():
        for form in (value, json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]):
            if form in text:
                text = text.replace(form, MASK)
    # looking for the fixed part first is a hundred times quicker than the expression, and
    # nearly every answer has none
    if "://" in text and "@" in text:
        text = _URL_USERINFO.sub(MASK, text)
    if any(start in text for start in _KEY_STARTS):
        text = _KEY_SHAPE.sub(MASK, text)
    return text


def _walk(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {redact(str(key)): _walk(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_walk(item) for item in value]
    return value


def redact_json(text: str) -> str:
    """`redact` over a json document that stays valid: only its strings change."""
    if redact(text) == text:
        return text
    try:
        document = json.loads(text)
    except ValueError:
        return redact(text)
    return json.dumps(_walk(document), ensure_ascii=False, separators=(",", ":"))


def redact_events(chunk: str) -> str:
    """One piece of an event stream, each `data:` line kept as the json it was."""
    if redact(chunk) == chunk:
        return chunk
    return "\n".join(
        f"data: {redact_json(line[6:])}" if line.startswith("data: ") else redact(line)
        for line in chunk.split("\n"))
