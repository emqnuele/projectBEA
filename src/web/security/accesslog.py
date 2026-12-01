"""Keeps the donation secret out of uvicorn's access log, for providers that only take a URL."""

import logging
from urllib.parse import unquote_plus

REDACTED_PARAMS = frozenset({"secret"})


def redact_query(target: str) -> str:
    path, question, query = target.partition("?")
    if not question:
        return target
    shown = []
    for pair in query.split("&"):
        name, equals, _ = pair.partition("=")
        hidden = equals and unquote_plus(name) in REDACTED_PARAMS
        shown.append(f"{name}=***" if hidden else pair)
    return f"{path}?{'&'.join(shown)}"


class RedactSecrets(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # uvicorn's access record: client, method, path with query, version, status
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            record.args = (args[0], args[1], redact_query(args[2]), args[3], args[4])
        return True


def install() -> None:
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactSecrets) for f in access.filters):
        access.addFilter(RedactSecrets())
