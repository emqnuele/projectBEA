"""How much a request may send, counted while it streams in, not on its word."""

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MIB = 1024 * 1024
DEFAULT_LIMIT = MIB
AUDIO_LIMIT = 25 * MIB
UPLOAD_LIMIT = 200 * MIB

_BY_PATH = {
    "/audio": AUDIO_LIMIT,
    "/discord/audio": AUDIO_LIMIT,
    "/voice/transcript": AUDIO_LIMIT,
    "/stage/library/models/upload": UPLOAD_LIMIT,
    "/stage/library/clips/upload": UPLOAD_LIMIT,
}


class TooLarge(Exception):
    """The body passed its limit part way through."""


def limit_for(path: str) -> int:
    return _BY_PATH.get(path, DEFAULT_LIMIT)


async def limited(app: ASGIApp, scope: Scope, receive: Receive, send: Send, path: str) -> None:
    """Runs `app` with a body no longer than `path` allows, answering 413 past it."""
    limit = limit_for(path)
    refusal = JSONResponse({"detail": "That is more than this route takes."}, 413)
    declared = Headers(scope=scope).get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        await refusal(scope, receive, send)
        return

    taken = 0
    over = False
    answered = False

    async def counted() -> Message:
        nonlocal taken, over
        message = await receive()
        if message["type"] == "http.request":
            taken += len(message.get("body", b""))
            if taken > limit:
                over = True
                raise TooLarge
        return message

    async def guarded(message: Message) -> None:
        nonlocal answered
        if over:
            # the framework turns a failed read into its own error: say what happened instead
            if not answered:
                answered = True
                await refusal(scope, receive, send)
            return
        if message["type"] == "http.response.start":
            answered = True
        await send(message)

    try:
        await app(scope, counted, guarded)
    except Exception:
        if not over:
            raise
    if over and not answered:
        await refusal(scope, receive, send)
