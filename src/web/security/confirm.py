"""A second yes for the one thing a stolen session must not be enough for: running new code."""

from typing import Tuple

from fastapi import HTTPException, Request

from src.web.security.credential import Busy
from src.web.security.gate import current
from src.web.security.middleware import client_address
from src.web.security.throttle import Locked


def remote_update_state() -> Tuple[bool, bool]:
    """Whether the dashboard may update this machine, and whether it asks for the password."""
    policy = current().policy
    if not policy.auth_required:
        return True, False
    return policy.remote_update, policy.remote_update


def may_change_code(request: Request, password: str) -> None:
    """Raises unless updating from the dashboard is allowed and, if exposed, confirmed."""
    gate = current()
    if not gate.policy.auth_required:
        return
    if not gate.policy.remote_update:
        raise HTTPException(
            status_code=403,
            detail="Updating from the dashboard is off while she is exposed. "
                   "Run `uv run bea --update` on the machine.")
    try:
        with gate.logins.attempt(client_address(request)) as attempt:
            if gate.owner.verify(password):
                attempt.succeeded()
                return
            attempt.failed()
    except (Locked, Busy) as e:
        wait = e.retry_after if isinstance(e, Locked) else 1
        raise HTTPException(status_code=429, detail="Too many attempts.",
                            headers={"Retry-After": str(wait)}) from e
    # 403 and not 401: the session is fine, the page must not sign itself out
    raise HTTPException(status_code=403, detail="Type your password to update her.")
