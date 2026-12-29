"""What every answer carries, and what none of them may.

The outermost layer, so a refusal, a preflight and a crash get the same
treatment as a page: the security headers, no secret in any text body, and no
detail of a failure beyond a number to look up in the log.

A json answer is also compressed here, after it was scrubbed, and carries a tag of
what it says: a page that already has it gets a 304 and nothing else.
"""

import asyncio
import gzip
import hashlib
import uuid
from typing import Callable, Dict, List, Tuple

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.core.redact import redact, redact_events, redact_json
from src.utils.logger import get_logger
from src.web.built import accepts
from src.web.security.gate import Gate, current

logger = get_logger("bea.web.security")

# built assets and the shells have no secrets and may be cached
_CACHEABLE = ("/assets/",)
_SCRUBBED: Dict[str, Callable[[str], str]] = {"application/json": redact_json,
                                              "text/plain": redact}
_STREAMED = "text/event-stream"
# below this the headers weigh more than what is saved
_WORTH_COMPRESSING = 1024
# above this it takes long enough to be felt by whoever shares the loop
_OFF_THE_LOOP = 32 * 1024
# a key next to something typed is what a compressed length can give away
_NEVER_COMPRESSED = ("/auth/",)


CONTENT_SECURITY_POLICY = "; ".join((
    "default-src 'self'",
    "script-src 'self'",
    # the libraries that style at runtime
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self'",
    "media-src 'self' blob:",
    "connect-src 'self' blob: data:",
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    # the dashboard frames the stage page
    "frame-ancestors 'self'",
))


def security_headers(gate: Gate) -> List[Tuple[str, str]]:
    headers = [
        ("Content-Security-Policy", CONTENT_SECURITY_POLICY),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
        ("Permissions-Policy",
         "microphone=(self), camera=(), geolocation=(), payment=(), usb=()"),
        ("Cross-Origin-Opener-Policy", "same-origin"),
    ]
    if gate.policy.https:
        headers.append(("Strict-Transport-Security", "max-age=31536000"))
    return headers


class Outbound:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await self.app(scope, receive, self._scrubbed_socket(send))
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response = _Response(scope, send)
        try:
            await self.app(scope, receive, response.send)
        except Exception:
            if response.started:
                raise
            reference = uuid.uuid4().hex[:12]
            logger.error(f"Unhandled error {reference} on {scope['method']} {scope['path']}",
                         exc_info=True)
            failure = JSONResponse({"detail": "Internal error", "id": reference}, 500)
            await failure(scope, receive, response.send)

    @staticmethod
    def _scrubbed_socket(send: Send) -> Send:
        async def scrubbed(message: Message) -> None:
            text = message.get("text")
            if message["type"] == "websocket.send" and text:
                message = {**message, "text": redact(text)}
            await send(message)

        return scrubbed


class _Response:
    """One answer on its way out. A whole text body is held until it can be scrubbed."""

    def __init__(self, scope: Scope, send: Send):
        self.scope = scope
        self._send = send
        self.started = False
        self._held: Message = {}
        self._body = bytearray()
        self._streamed = False
        self._scrubber: Callable[[str], str] = redact

    async def send(self, message: Message) -> None:
        if message["type"] == "http.response.start":
            headers = MutableHeaders(scope=message)
            for name, value in security_headers(current()):
                headers[name] = value
            if "cache-control" not in headers and not self.scope["path"].startswith(_CACHEABLE):
                headers["Cache-Control"] = "no-store"
            kind = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            self._streamed = kind == _STREAMED
            if kind in _SCRUBBED:
                self._scrubber = _SCRUBBED[kind]
                self._held = message
                return
            self.started = True
        elif message["type"] == "http.response.body":
            if self._held:
                self._body += message.get("body", b"")
                if not message.get("more_body", False):
                    await self._release()
                return
            if self._streamed and message.get("body"):
                # an event is written whole, so a secret is never split across two
                message = {**message, "body": _scrub(message["body"], redact_events)}
        await self._send(message)

    async def _release(self) -> None:
        held, self._held = self._held, {}
        body = _scrub(bytes(self._body), self._scrubber)
        if self.scope["method"] != "HEAD":
            held, body = await self._light(held, body)
        self.started = True
        await self._send(held)
        await self._send({"type": "http.response.body", "body": body})

    async def _light(self, held: Message, body: bytes) -> Tuple[Message, bytes]:
        """The same answer in as few bytes as this browser needs."""
        headers = MutableHeaders(scope=held)
        asked = Headers(scope=self.scope)
        private = self.scope["path"].startswith(_NEVER_COMPRESSED)
        if self.scope["method"] == "GET" and held["status"] == 200 and not private:
            # weak: the same words, however they were compressed
            tag = f'W/"{hashlib.blake2b(body, digest_size=12).hexdigest()}"'
            headers["ETag"] = tag
            if asked.get("if-none-match") == tag:
                del headers["content-length"]
                del headers["content-type"]
                return {**held, "status": 304}, b""
        if len(body) >= _WORTH_COMPRESSING and not private and "content-encoding" not in headers:
            headers.add_vary_header("Accept-Encoding")
            if accepts(asked.get("accept-encoding", ""), "gzip"):
                body = (await asyncio.to_thread(gzip.compress, body, 6) if len(body) > _OFF_THE_LOOP
                        else gzip.compress(body, 6))
                headers["Content-Encoding"] = "gzip"
        headers["Content-Length"] = str(len(body))
        return held, body


def _scrub(body: bytes, scrubber: Callable[[str], str]) -> bytes:
    return scrubber(body.decode("utf-8", errors="replace")).encode("utf-8")
