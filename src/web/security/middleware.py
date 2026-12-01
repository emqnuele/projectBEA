"""Deny by default, for every HTTP request and every websocket.

Pure ASGI on purpose: it sees websockets, never buffers an event stream, and
decides before a byte of the body is read. The order is: is this a host we
answer to, who may call this route, did the request come from where it should,
and does the caller prove being one of those.
"""

import asyncio
import hmac
import os
from typing import Optional
from urllib.parse import parse_qs

from fastapi.middleware.cors import CORSMiddleware
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.routing import Router
from starlette.types import ASGIApp, Receive, Scope, Send

from src.utils.logger import get_logger
from src.web import deps
from src.web.security.gate import Gate, current
from src.web.security.grants import (
    OWNER_ONLY,
    SIDE_EFFECT_READS,
    WEBSOCKET_GRANTS,
    Grant,
    Principal,
    grant_for,
)
from src.web.security.limits import limited
from src.web.security.policy import FORWARDING_HEADERS
from src.web.security.throttle import Locked

logger = get_logger("bea.web.security")

# the header a foreign page cannot send without asking first
REQUEST_HEADER = "x-bea-request"
SECRET_HEADER = "x-bea-secret"
# scope key holding "is the credential that let this in still good", for long streams
RECHECK = "bea.recheck"
RECHECK_EVERY_S = 15.0

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def session_cookie(gate: Gate) -> str:
    # cookies ignore the port, so two engines on one host need a name each
    return "__Host-bea_session" if gate.policy.https else f"bea_session_{gate.policy.port}"


def stage_cookie(gate: Gate) -> str:
    # scoped to /stage, which the __Host- prefix does not allow
    return "__Secure-bea_stage" if gate.policy.https else f"bea_stage_{gate.policy.port}"


def client_address(connection: HTTPConnection, gate: Optional[Gate] = None) -> str:
    gate = gate or current()
    peer = connection.client.host if connection.client else "unknown"
    return gate.policy.client_address(peer, connection.headers.getlist("x-forwarded-for"))


def still_authorized(request) -> bool:
    """False once the session or stage key that opened this stream is gone."""
    check = getattr(request, "scope", {}).get(RECHECK)
    return True if check is None else check()


def _same(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def _route_path(scope: Scope) -> str:
    """The path the router will match, which is without the prefix it is mounted under."""
    path, root = scope["path"], scope.get("root_path", "")
    if root and path.startswith(f"{root}/"):
        return path[len(root):]
    return path


def _bot_token() -> Optional[str]:
    registry = getattr(deps.current_brain(), "skill_registry", None)
    voice = registry.get("voice:discord") if registry is not None else None
    token = getattr(getattr(voice, "transport", None), "api_token", None)
    return token if isinstance(token, str) and token else None


def _is_bot(connection: HTTPConnection) -> bool:
    scheme, _, token = connection.headers.get("authorization", "").partition(" ")
    expected = _bot_token()
    return expected is not None and scheme.lower() == "bearer" and _same(token.strip(), expected)


class Enforcement:
    def __init__(self, app: ASGIApp, router: Router):
        self.app = app
        self.router = router

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        gate = current()
        connection = HTTPConnection(scope)

        refusal = self._wrong_address(gate, connection)
        if refusal is None:
            if scope["type"] == "websocket":
                refusal = self._websocket(gate, connection)
            else:
                refusal = await self._http(gate, connection)
        if refusal is None:
            if scope["type"] == "http":
                # only now that the caller may call: nothing was read before this
                await limited(self.app, scope, receive, send, _route_path(scope))
            elif RECHECK in scope:
                await self._while_signed_in(scope, receive, send)
            else:
                await self.app(scope, receive, send)
            return

        status, detail, headers = refusal
        logger.debug(f"Refused {scope.get('method', 'websocket')} {scope['path']}: {detail}")
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        await JSONResponse({"detail": detail}, status, headers=headers)(scope, receive, send)

    async def _while_signed_in(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Runs a socket until the session that opened it ends, whatever the handler does."""
        handler = asyncio.ensure_future(self.app(scope, receive, send))
        try:
            while True:
                done, _ = await asyncio.wait({handler}, timeout=RECHECK_EVERY_S)
                if done:
                    return handler.result()
                if not scope[RECHECK]():
                    break
        finally:
            if not handler.done():
                handler.cancel()
                await asyncio.wait({handler})
        try:
            await send({"type": "websocket.close", "code": 1008})
        except RuntimeError as e:
            logger.debug(f"The socket was already closed: {e}")

    def _wrong_address(self, gate: Gate, connection: HTTPConnection):
        hosts = connection.headers.getlist("host")
        if len(hosts) != 1 or not gate.policy.host_allowed(hosts[0]):
            return 400, "Unknown Host. Set the public URL or the allowed hosts.", None
        if not gate.policy.exposed and any(h in connection.headers for h in FORWARDING_HEADERS):
            # she is meant to be local only; a proxy says otherwise
            return 403, "Behind a proxy she needs her public address: set BEA_PUBLIC_URL.", None
        return None

    def _foreign_origin(self, gate: Gate, connection: HTTPConnection) -> bool:
        origin = connection.headers.get("origin")
        return origin is not None and not gate.policy.origin_allowed(origin, connection.headers["host"])

    # --- websockets ------------------------------------------------------------

    def _websocket(self, gate: Gate, connection: HTTPConnection):
        grant = WEBSOCKET_GRANTS.get(_route_path(connection.scope), OWNER_ONLY)
        if Principal.BOT in grant and _is_bot(connection):
            return None
        if Principal.OWNER not in grant:
            return 401, "Not allowed", None
        if self._foreign_origin(gate, connection):
            return 403, "Foreign origin", None
        if not gate.policy.auth_required:
            return None
        # a browser always names the page opening a socket, and no header can be added
        if "origin" in connection.headers and self._signed_in(gate, connection):
            return None
        return 401, "Sign in first", None

    # --- http --------------------------------------------------------------------

    async def _http(self, gate: Gate, connection: HTTPConnection):
        method, path = connection.scope["method"], _route_path(connection.scope)
        grant = grant_for(self.router.routes, method, path)

        # credentials no browser attaches by itself, so there is nothing to forge
        if Principal.BOT in grant and _is_bot(connection):
            return None
        if Principal.WEBHOOK in grant:
            return self._webhook(gate, connection)

        if method not in _SAFE_METHODS:
            refusal = self._forged(gate, connection)
            if refusal is not None:
                return refusal
        elif path in SIDE_EFFECT_READS and self._foreign_read(gate, connection):
            return 403, "Foreign origin", None

        if Principal.PUBLIC in grant:
            return None
        if Principal.OWNER in grant:
            if not gate.policy.auth_required:
                return None
            if self._signed_in(gate, connection):
                if gate.sessions.dirty:
                    await asyncio.to_thread(gate.sessions.flush)
                return None
        # on this machine alone the browser source needs no key: it can look and nothing else
        if Principal.STAGE in grant and (not gate.policy.exposed or self._stage(gate, connection)):
            return None
        return self._denied(gate, connection, grant)

    def _forged(self, gate: Gate, connection: HTTPConnection):
        if self._foreign_origin(gate, connection):
            return 403, "Foreign origin", None
        if connection.headers.get(REQUEST_HEADER) != "1":
            return 403, "Missing the X-Bea-Request: 1 header", None
        return None

    def _foreign_read(self, gate: Gate, connection: HTTPConnection) -> bool:
        if connection.headers.get("sec-fetch-site") not in ("cross-site", "same-site"):
            return False
        origin = connection.headers.get("origin")
        return origin is None or self._foreign_origin(gate, connection)

    def _signed_in(self, gate: Gate, connection: HTTPConnection) -> bool:
        token = connection.cookies.get(session_cookie(gate), "")
        if not gate.sessions.use(token):
            return False
        connection.scope[RECHECK] = lambda: gate.sessions.peek(token)
        return True

    def _stage(self, gate: Gate, connection: HTTPConnection) -> bool:
        value = connection.cookies.get(stage_cookie(gate), "")

        def check() -> bool:
            return gate.stage_key.cookie_matches(value)

        if not check():
            return False
        connection.scope[RECHECK] = check
        return True

    def _denied(self, gate: Gate, connection: HTTPConnection, grant: Grant):
        """401 for nobody, 403 for somebody who is the wrong somebody."""
        somebody = (
            _is_bot(connection)
            or gate.sessions.peek(connection.cookies.get(session_cookie(gate), ""))
            or gate.stage_key.cookie_matches(connection.cookies.get(stage_cookie(gate), ""))
        )
        if somebody:
            return 403, "Not allowed for this caller", None
        wanted = "the bot's token" if Principal.OWNER not in grant else "sign-in"
        return 401, f"This needs {wanted}", None

    def _webhook(self, gate: Gate, connection: HTTPConnection):
        """None to let it in, otherwise the refusal."""
        skill = getattr(deps.current_brain(), "donation_skill", None)
        secret = skill.secret() if skill is not None else os.getenv("DONATION_SECRET", "")
        if not secret:
            if gate.policy.exposed:
                return 403, "Set DONATION_SECRET to accept donations.", None
            # open on loopback as before, but a web page must still not reach it
            return self._forged(gate, connection)
        query = parse_qs(connection.scope.get("query_string", b"").decode("latin-1"))
        provided = connection.headers.get(SECRET_HEADER) or query.get("secret", [""])[0]
        # the skill compares in constant time; without one only the environment is left
        check = skill.authorized if skill is not None else lambda given: _same(given, secret)
        try:
            with gate.webhook_attempts.attempt(client_address(connection, gate)) as attempt:
                if check(provided):
                    attempt.succeeded()
                    return None
                attempt.failed()
        except Locked as locked:
            return 429, "Too many attempts", {"Retry-After": str(locked.retry_after)}
        return 401, "Bad secret", None


class PolicyCORS(CORSMiddleware):
    """CORS whose closed list is whatever the live policy says, not what import time said."""

    def __init__(self, app: ASGIApp):
        super().__init__(app, allow_methods=["*"], allow_headers=["*"], allow_credentials=True)

    def is_allowed_origin(self, origin: str) -> bool:
        return origin in current().policy.origins()
