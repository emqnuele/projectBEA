"""The one password: argon2id, set from the environment or claimed at first run."""

import json
import threading
from pathlib import Path
from typing import Iterable, MutableMapping, Optional

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError

from src.web.security.policy import StartupRefused
from src.web.security.storage import read_json, write_private

MIN_LENGTH = 12
MAX_LENGTH = 128

# only entries long enough to pass the length rule are worth listing
COMMON = frozenset({
    "123456789012", "1234567890123", "000000000000", "qwertyuiop123", "qwerty123456",
    "password1234", "password12345", "password123456", "passwordpassword", "iloveyou1234",
    "adminadmin123", "administrator", "welcome12345", "letmein123456", "changeme1234",
    "correcthorsebatterystaple", "abcdefghijkl", "abc123456789", "1q2w3e4r5t6y",
    "qazwsxedcrfv", "trustno1trustno1",
})

_HASHER = PasswordHasher()
# each verification holds 64 MiB: a flood of logins must not take the machine
_SLOTS = threading.BoundedSemaphore(2)
_SLOT_WAIT_S = 5.0


class WeakPassword(ValueError):
    """A password that will not be stored, with the reason."""


class Busy(Exception):
    """Too many verifications at once."""


def check_strength(password: str, names: Iterable[str] = ()) -> None:
    if len(password) < MIN_LENGTH:
        raise WeakPassword(f"Use at least {MIN_LENGTH} characters.")
    if len(password) > MAX_LENGTH:
        raise WeakPassword(f"Use at most {MAX_LENGTH} characters.")
    lowered = password.lower()
    if len(set(lowered)) == 1:
        raise WeakPassword("One repeated character is not a password.")
    if lowered in COMMON:
        raise WeakPassword("That is one of the most common passwords.")
    letters = "".join(c for c in lowered if c.isalpha())
    if letters in {name.lower() for name in (*names, "projectbea") if name}:
        raise WeakPassword("Do not build it from her name.")


def take_env_password(env: MutableMapping[str, str]) -> Optional[str]:
    """The password given by the environment, removed from it so no child inherits it."""
    path = env.pop("BEA_OWNER_PASSWORD_FILE", "")
    value = env.pop("BEA_OWNER_PASSWORD", "")
    if path:
        try:
            return Path(path).read_text(encoding="utf-8").rstrip("\r\n") or None
        except (OSError, UnicodeDecodeError) as e:
            raise StartupRefused(f"BEA_OWNER_PASSWORD_FILE could not be read: {e}") from e
    return value or None


class OwnerCredential:
    def __init__(self, directory: Path):
        self.path = Path(directory) / "owner.json"

    def exists(self) -> bool:
        return self.path.exists()

    def set(self, password: str) -> None:
        write_private(self.path, json.dumps({"hash": _HASHER.hash(password)}))

    def verify(self, password: str) -> bool:
        stored = (read_json(self.path) or {}).get("hash")
        if not stored:
            return False
        if not _SLOTS.acquire(timeout=_SLOT_WAIT_S):
            raise Busy
        try:
            _HASHER.verify(stored, password)
            if _HASHER.check_needs_rehash(stored):
                self.set(password)
            return True
        except (Argon2Error, InvalidHashError):
            return False
        finally:
            _SLOTS.release()

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)
