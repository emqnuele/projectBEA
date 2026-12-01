"""The one account: a name and an argon2id hash, from the environment or made at first run."""

import hmac
import json
import re
import threading
from pathlib import Path
from typing import Iterable, MutableMapping, Optional, Tuple

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError

from src.web.security.policy import StartupRefused
from src.web.security.storage import read_json, write_private

MIN_LENGTH = 12
MAX_LENGTH = 128
DEFAULT_USERNAME = "owner"
_USERNAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{2,31}")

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


class WeakUsername(ValueError):
    """A username that will not be stored, with the reason."""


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


def check_username(username: str) -> None:
    if not _USERNAME.fullmatch(username):
        raise WeakUsername(
            "Use 3 to 32 letters, numbers, dots, dashes or underscores, "
            "starting with a letter or a number.")


def take_env_username(env: MutableMapping[str, str]) -> str:
    return env.pop("BEA_OWNER_USERNAME", "").strip()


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

    def _stored(self) -> Tuple[str, str]:
        record = read_json(self.path)
        if not isinstance(record, dict):
            return "", ""
        return str(record.get("username") or ""), str(record.get("hash") or "")

    def exists(self) -> bool:
        return self.path.exists()

    def username(self) -> str:
        return self._stored()[0]

    def set(self, username: str, password: str) -> None:
        record = {"username": username, "hash": _HASHER.hash(password)}
        write_private(self.path, json.dumps(record))

    def verify(self, password: str, username: Optional[str] = None) -> bool:
        """Without a username only the password is asked, of somebody already signed in."""
        name, stored = self._stored()
        if not stored:
            return False
        if not _SLOTS.acquire(timeout=_SLOT_WAIT_S):
            raise Busy
        try:
            # always hashed, so a wrong name takes as long as a wrong password
            _HASHER.verify(stored, password)
            if username is not None and not hmac.compare_digest(
                    username.strip().casefold().encode(), name.casefold().encode()):
                return False
            if _HASHER.check_needs_rehash(stored):
                self.set(name, password)
            return True
        except (Argon2Error, InvalidHashError):
            return False
        finally:
            _SLOTS.release()

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)
