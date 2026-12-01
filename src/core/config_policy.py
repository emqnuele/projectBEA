"""What a write arriving over http may not do, whatever its types say.

A save from the dashboard is trusted to change her, not to read files off the
machine, not to send a stored key somewhere new, and not to change how this
process updates itself. A value left as it is always passes, so a config.json
edited by hand keeps working.
"""

import re
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple
from urllib.parse import urlsplit

from src.core import secrets as secret_store
from src.core.redact import redact

PROMPTS = "data/prompts"
IMAGES = "data/pngs"
MODELS = "data/models"
CLIPS = "data/clips"
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".webm", ".mp4", ".mov")

_PROMPT_KEYS = frozenset({"soul_path", "operating_prompt_path", "system_prompt_path", "prompt_path"})
_FOLDERS = {"png_dir": IMAGES, "models_dir": MODELS, "clips_dir": CLIPS}
# anything else that names a place on this machine is set in config.json, by hand
_PATH_LIKE = re.compile(r"(_path|_dir|_file|_root)$")
_MACHINE_ONLY = frozenset({"kokoro_model", "updates"})

# an endpoint, and the stored key that is sent to it
KEY_FOR_ENDPOINT: Tuple[Tuple[str, str], ...] = (
    ("openai_compat_base_url", "openai_compat_key"),
    ("anthropic_compat_base_url", "anthropic_compat_key"),
    ("local_base_url", "local_key"),
    ("tts_compat_base_url", "tts_compat_key"),
    ("stt_compat_base_url", "stt_compat_key"),
    ("orpheus_endpoint", "orpheus_key"),
    ("obs_host", "obs_password"),
)


def as_current(incoming: Any, current: Any) -> Any:
    """`incoming`, with whatever was posted back exactly as it was shown put back.

    What the api shows has its secrets masked; saving the screen again must not
    store the mask.
    """
    if isinstance(incoming, dict):
        held = current if isinstance(current, dict) else {}
        return {key: as_current(value, held.get(key)) for key, value in incoming.items()}
    if isinstance(incoming, str) and isinstance(current, str) and incoming != current:
        return current if incoming == redact(current) else incoming
    return incoming


def _inside(raw: str, root: str) -> bool:
    base = (Path.cwd() / root).resolve()
    return (Path.cwd() / raw).resolve().is_relative_to(base)


def _path_error(key: str, value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return "expected a path"
    if not value:
        return None
    if "\x00" in value:
        return "not a path"
    if key in _PROMPT_KEYS:
        if not (_inside(value, PROMPTS) and value.endswith(".md")):
            return f"must be a .md file inside {PROMPTS}"
    elif key in _FOLDERS:
        if not _inside(value, _FOLDERS[key]):
            return f"must be inside {_FOLDERS[key]}"
    elif key == "model_path":
        if not (_inside(value, MODELS) and value.lower().endswith(".vrm")):
            return f"must be a .vrm file inside {MODELS}"
    elif key == "avatar_image":
        if not (_inside(value, IMAGES) and value.lower().endswith(IMAGE_SUFFIXES)):
            return f"must be an image or a clip inside {IMAGES}"
    return None


def _has_credentials(value: str) -> bool:
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return False
    return bool(parts.netloc) and "@" in parts.netloc


def check_values(incoming: Mapping[str, Any], current: Any, errors: Dict[str, str],
                 prefix: str = "") -> None:
    """Walks a staged write and names every value that may not be stored."""
    held = current if isinstance(current, dict) else {}
    for key, value in incoming.items():
        before = held.get(key) if isinstance(current, dict) else getattr(current, key, None)
        name = f"{prefix}{key}"
        if value == before:
            continue
        if key in _MACHINE_ONLY:
            errors[name] = "set this in config.json on the machine"
        elif key == "avatar_map":
            _check_avatar_map(value, before, errors, name)
        elif key in _PROMPT_KEYS or key in _FOLDERS or key == "model_path":
            problem = _path_error(key, value)
            if problem:
                errors[name] = problem
        elif _PATH_LIKE.search(key):
            errors[name] = "set this in config.json on the machine"
        elif isinstance(value, dict):
            check_values(value, before if isinstance(before, dict) else {}, errors, f"{name}.")
        elif isinstance(value, str) and _has_credentials(value):
            errors[name] = "an address may not carry a user or a password"


def _check_avatar_map(value: Any, before: Any, errors: Dict[str, str], name: str) -> None:
    if not isinstance(value, dict):
        errors[name] = "expected an object"
        return
    held = before if isinstance(before, dict) else {}
    for mood, slots in value.items():
        if not isinstance(slots, dict):
            errors[f"{name}.{mood}"] = "expected an object"
            continue
        stored = held.get(mood)
        was = stored if isinstance(stored, dict) else {}
        for state, raw in slots.items():
            if raw != was.get(state):
                problem = _path_error("avatar_image", raw)
                if problem:
                    errors[f"{name}.{mood}.{state}"] = problem


def forget_orphaned_keys(config: Any, staged: Dict[str, Any],
                         errors: Dict[str, str]) -> Tuple[str, ...]:
    """A key goes only where it was entered for.

    When an endpoint changes and the same write brings no key for it, the
    stored one is dropped. Returns the keys that were.
    """
    dropped = []
    for endpoint, key in KEY_FOR_ENDPOINT:
        if endpoint not in staged or staged[endpoint] == getattr(config, endpoint, None):
            continue
        if not getattr(config, key, None):
            continue
        if secret_store.set_outside(key):
            # the next start would read it back from the environment and send it there
            errors[endpoint] = (f"the {key} comes from the environment: change the address "
                                "there, next to it")
        elif key not in staged:
            staged[key] = ""
            dropped.append(key)
    return tuple(dropped)
