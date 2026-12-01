"""The one live object behind sign-in: the policy, the stores and the throttles.

Configured once by `prepare` before the server starts. An app nobody configured
(someone running `uvicorn src.web.app:app`) gets the closed default.
"""

import hmac
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, MutableMapping, Optional, Tuple

from src.web.security.credential import (
    DEFAULT_USERNAME,
    OwnerCredential,
    check_strength,
    check_username,
    take_env_password,
    take_env_username,
)
from src.web.security.policy import ServerPolicy, StartupRefused, resolve
from src.web.security.sessions import IDLE_S, LIFETIME_S, LOCAL_S, SessionStore, StageKey
from src.web.security.storage import AUTH_DIR
from src.web.security.throttle import Throttle


def _say(text: str) -> None:
    # flushed: a container's stdout is a pipe, and the setup code must show now
    print(text, flush=True)


class Gate:
    def __init__(self, policy: ServerPolicy, directory: Path = AUTH_DIR,
                 names: Iterable[str] = (), clock: Callable[[], float] = time.time,
                 monotonic: Callable[[], float] = time.monotonic):
        self.policy = policy
        # words a password may not be built from
        self.names: Tuple[str, ...] = tuple(names)
        self.owner = OwnerCredential(directory)
        idle, lifetime = (IDLE_S, LIFETIME_S) if policy.exposed else (LOCAL_S, LOCAL_S)
        self.sessions = SessionStore(directory, clock, idle, lifetime)
        self.stage_key = StageKey(directory)
        # sign-in, first-run setup and password change share one budget
        self.logins = Throttle(clock=monotonic)
        # these two are long random secrets: no shared lock a stranger could trip for everyone
        self.stage_attempts = Throttle(global_limit=None, clock=monotonic)
        self.webhook_attempts = Throttle(global_limit=None, clock=monotonic)
        self.setup_code: Optional[str] = None
        # the environment owns the password: changing it here would be undone at the next start
        self.env_password = False
        self.setup_lock = threading.Lock()

    # --- first run -----------------------------------------------------------

    def open_setup(self) -> None:
        # on this machine alone whoever opens the dashboard first is the owner
        if self.policy.exposed and not self.owner.exists():
            self.setup_code = secrets.token_urlsafe(16)

    def setup_code_matches(self, code: str) -> bool:
        return self.setup_code is not None and hmac.compare_digest(
            self.setup_code.encode(), code.encode())

    def set_password(self, password: str, username: str = "") -> None:
        """A new password signs everyone out, the stage source included."""
        username = username or self.owner.username() or DEFAULT_USERNAME
        check_username(username)
        check_strength(password, (*self.names, username))
        self.owner.set(username, password)
        self.sessions.revoke_all()
        self.stage_key.rotate()

    def adopt_account(self, password: str, username: str = "") -> None:
        """The environment's account is the truth; the same one again changes nothing."""
        username = username or DEFAULT_USERNAME
        if not self.owner.verify(password, username):
            self.set_password(password, username)

    # --- what gets said at start ---------------------------------------------

    def announce(self, logger, out: Callable[[str], None] = _say) -> None:
        for warning in self.policy.warnings:
            logger.warning(warning)
        if not self.policy.auth_required:
            return
        logger.info("Sign-in is required for the dashboard and the API.")
        if self.setup_code:
            # the console only: never a log file, an event or a response
            out(f"\n  No account yet. Setup code: {self.setup_code}\n"
                "  Open the dashboard and use it to create one.\n")
        elif not self.owner.exists():
            out("\n  No account yet: open the dashboard to create one.\n")


def prepare(config: Any, host: str, port: int, env: Optional[MutableMapping[str, str]] = None,
            directory: Path = AUTH_DIR) -> Gate:
    """The gate for serving `config` on `host`. Raises StartupRefused or WeakPassword."""
    env = os.environ if env is None else env
    # taken out of the environment first, so a refusal cannot leave it behind either
    password = take_env_password(env)
    username = take_env_username(env)
    block = getattr(config, "server", None)
    if block is not None and not isinstance(block, dict):
        raise StartupRefused("server in config.json must be an object.")
    policy = resolve(block or {}, env, host, port,
                     config_unreadable=getattr(config, "load_error", None) is not None)
    persona = getattr(config, "persona", None)
    name = persona.get("name") if isinstance(persona, dict) else None
    gate = Gate(policy, directory, names=[name] if isinstance(name, str) else [])
    if policy.auth_required:
        if password is not None:
            gate.adopt_account(password, username)
            gate.env_password = True
        else:
            gate.open_setup()
    if policy.exposed and config is not None:
        # the discord transport reads it: the bot may only call back into this machine
        config.guarded_bind = policy.bind
    return gate


def reset_owner(directory: Path = AUTH_DIR) -> bool:
    """Forgets the account, every session and the stage key. True if there was an account."""
    gate = Gate(ServerPolicy(), directory)
    existed = gate.owner.exists()
    gate.owner.clear()
    gate.sessions.revoke_all()
    gate.stage_key.clear()
    return existed


_gate: Optional[Gate] = None


def configure(gate: Optional[Gate]) -> None:
    global _gate
    _gate = gate


def current() -> Gate:
    global _gate
    if _gate is None:
        _gate = Gate(ServerPolicy())
    return _gate
