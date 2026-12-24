"""Signing in, the owner's account, and the key the OBS source draws her with.

Sync handlers on purpose: argon2 takes tens of milliseconds and must stay off
the loop that is speaking. Who may reach each of these is not decided here but
in `src/web/security/grants.py`.
"""

from contextlib import contextmanager
from typing import Any, Dict, Iterator

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from src.utils.logger import get_logger
from src.web.security.credential import (
    Busy,
    WeakPassword,
    WeakUsername,
    check_strength,
    check_username,
)
from src.web.security.gate import Gate, current
from src.web.security.middleware import client_address, session_cookie, stage_cookie
from src.web.security.throttle import Attempt, Locked, Throttle

logger = get_logger("bea.web.auth")

router = APIRouter(tags=["auth"])

# one message for every failure: which part was wrong is not the caller's business
FAILED = "Sign-in failed."
_FIELD = 1024


class Login(BaseModel):
    username: str = Field(..., max_length=_FIELD)
    password: str = Field(..., max_length=_FIELD)


class Setup(BaseModel):
    # asked only of an exposed server
    code: str = Field("", max_length=_FIELD)
    username: str = Field(..., max_length=_FIELD)
    password: str = Field(..., max_length=_FIELD)


class PasswordChange(BaseModel):
    current: str = Field(..., max_length=_FIELD)
    new: str = Field(..., max_length=_FIELD)


class Ticket(BaseModel):
    ticket: str = Field(..., max_length=_FIELD)


class StageLogin(BaseModel):
    key: str = Field(..., max_length=_FIELD)


def _signing_in() -> Gate:
    gate = current()
    if not gate.policy.auth_required:
        raise HTTPException(status_code=409, detail="Sign-in is off on this server.")
    return gate


@contextmanager
def _guess(throttle: Throttle, request: Request) -> Iterator[Attempt]:
    try:
        with throttle.attempt(client_address(request)) as attempt:
            yield attempt
    except Locked as locked:
        raise HTTPException(
            status_code=429, detail=FAILED, headers={"Retry-After": str(locked.retry_after)}
        ) from locked
    except Busy as busy:
        raise HTTPException(status_code=429, detail=FAILED, headers={"Retry-After": "1"}) from busy


def _refuse(request: Request, attempt: Attempt, status: int = 401) -> HTTPException:
    attempt.failed()
    logger.warning(f"Failed sign-in from {client_address(request)}")
    return HTTPException(status_code=status, detail=FAILED)


def _set_cookie(gate: Gate, response: Response, name: str, value: str, path: str = "/") -> None:
    response.set_cookie(name, value, max_age=gate.sessions.lifetime_s, path=path, httponly=True,
                        samesite="strict", secure=gate.policy.https)


def _drop_cookie(gate: Gate, response: Response) -> None:
    response.delete_cookie(session_cookie(gate), path="/", httponly=True,
                           samesite="strict", secure=gate.policy.https)


def _sign_in(gate: Gate, request: Request, response: Response) -> None:
    # a fresh id every time, and whatever the browser held stops working
    gate.sessions.revoke(request.cookies.get(session_cookie(gate), ""))
    _set_cookie(gate, response, session_cookie(gate), gate.sessions.create())


@router.get("/auth/session")
def session_state(request: Request) -> Dict[str, Any]:
    """What the dashboard needs to choose between the app, the login and the first run."""
    gate = current()
    required = gate.policy.auth_required
    signed_in = required and gate.sessions.peek(request.cookies.get(session_cookie(gate), ""))
    # once she has been opened from her icon she is somebody's: a password is
    # then theirs to add, not the next visitor's to choose
    setup = (required and not gate.owner.exists()
             and (gate.policy.exposed or not gate.tickets.claimed))
    return {
        "auth_required": required,
        "exposed": gate.policy.exposed,
        "session": {"idle_s": gate.sessions.idle_s, "lifetime_s": gate.sessions.lifetime_s},
        "authenticated": not required or signed_in,
        "setup_required": setup,
        "setup_code_required": setup and gate.policy.exposed,
        # no password to ask for: she is entered from her icon
        "ticket_required": gate.opens_with_a_ticket() and not signed_in and not setup,
        "has_password": gate.owner.exists(),
        # a name is half of a sign-in: only whoever is already in is told it
        "username": gate.owner.username() if signed_in else "",
        "managed_by_environment": signed_in and gate.env_password,
    }


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response) -> Dict[str, str]:
    gate = _signing_in()
    with _guess(gate.logins, request) as attempt:
        if not gate.owner.verify(body.password, body.username):
            raise _refuse(request, attempt)
        attempt.succeeded()
    _sign_in(gate, request, response)
    return {"status": "success"}


@router.post("/auth/open")
def open_with_ticket(body: Ticket, request: Request, response: Response) -> Dict[str, str]:
    """Trades the ticket her own launcher wrote for a session. Once, and only without an account."""
    gate = _signing_in()
    if not gate.opens_with_a_ticket():
        raise HTTPException(status_code=409, detail="She asks for a password.")
    with _guess(gate.ticket_attempts, request) as attempt:
        if not gate.tickets.redeem(body.ticket):
            raise _refuse(request, attempt)
        attempt.succeeded()
    _sign_in(gate, request, response)
    return {"status": "success"}


@router.post("/auth/setup")
def setup(body: Setup, request: Request, response: Response) -> Dict[str, str]:
    """Creates the account. Exposed, it takes the code only whoever reads the console has."""
    gate = _signing_in()
    with gate.setup_lock:
        if gate.owner.exists():
            raise HTTPException(status_code=409, detail="She already has an owner.")
        if not gate.policy.exposed and gate.tickets.claimed and not gate.sessions.peek(
                request.cookies.get(session_cookie(gate), "")):
            raise HTTPException(status_code=403, detail="She is already somebody's: open her from "
                                                        "her icon, or run `bea open`.")
        if gate.policy.exposed:
            with _guess(gate.logins, request) as attempt:
                if not gate.setup_code_matches(body.code):
                    raise _refuse(request, attempt)
                attempt.succeeded()
        username = body.username.strip()
        try:
            check_username(username)
            gate.set_password(body.password, username)
        except (WeakUsername, WeakPassword) as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        gate.setup_code = None
    logger.info("The owner account has been created.")
    _sign_in(gate, request, response)
    return {"status": "success"}


@router.post("/auth/logout")
def logout(request: Request, response: Response) -> Dict[str, str]:
    gate = _signing_in()
    gate.sessions.revoke(request.cookies.get(session_cookie(gate), ""))
    _drop_cookie(gate, response)
    return {"status": "success"}


@router.post("/auth/password")
def change_password(body: PasswordChange, request: Request, response: Response) -> Dict[str, str]:
    """Ends every session, this one included, and replaces the stage key."""
    gate = _signing_in()
    if gate.env_password:
        raise HTTPException(
            status_code=409,
            detail="The password comes from BEA_OWNER_PASSWORD: change it there and restart.")
    try:
        check_strength(body.new, (*gate.names, gate.owner.username()))
    except WeakPassword as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    with _guess(gate.logins, request) as attempt:
        if not gate.owner.verify(body.current):
            # 403 and not 401: the session is fine, the page must not sign itself out
            raise _refuse(request, attempt, status=403)
        attempt.succeeded()
    gate.set_password(body.new)
    logger.info("The owner password has been changed; every session has ended.")
    _drop_cookie(gate, response)
    return {"status": "success"}


def _stage_key_payload(gate: Gate, request: Request, key: str) -> Dict[str, str]:
    base = gate.policy.public_origin or str(request.base_url).rstrip("/")
    # a fragment is never sent to a server, so the key stays out of every log
    return {"key": key, "url": f"{base}/stage#key={key}"}


@router.get("/auth/stage-key")
def stage_key(request: Request) -> Dict[str, str]:
    gate = current()
    return _stage_key_payload(gate, request, gate.stage_key.get())


@router.post("/auth/stage-key")
def rotate_stage_key(request: Request) -> Dict[str, str]:
    gate = current()
    return _stage_key_payload(gate, request, gate.stage_key.rotate())


@router.post("/stage/session")
def stage_session(body: StageLogin, request: Request, response: Response) -> Dict[str, str]:
    """Trades the stage key for a cookie that reaches the stage's reads and nothing else."""
    gate = current()
    if not gate.policy.exposed:
        return {"status": "success"}
    with _guess(gate.stage_attempts, request) as attempt:
        if not gate.stage_key.matches(body.key):
            raise _refuse(request, attempt)
        attempt.succeeded()
    _set_cookie(gate, response, stage_cookie(gate), gate.stage_key.cookie_value(), path="/stage")
    return {"status": "success"}
