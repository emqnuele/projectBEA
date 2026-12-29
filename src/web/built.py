"""The built dashboard on its way to a browser: small, and only once.

The build names a file after what is in it, so one that arrived is never asked for
again, and leaves a compressed twin beside it (`compress.js`), so nothing is
compressed while she is busy.
"""

import mimetypes
from typing import Optional

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

FOREVER = "public, max-age=31536000, immutable"
# the icon and the theme script keep their name when they change
A_WHILE = "public, max-age=3600"

# the smallest first. Browsers take brotli on https and on this machine only
_TWINS = (("br", ".br"), ("gzip", ".gz"))


def accepts(header: str, encoding: str) -> bool:
    """Whether an `Accept-Encoding` header takes `encoding`."""
    for part in header.lower().split(","):
        name, _, parameters = part.partition(";")
        if name.strip() == encoding:
            weight = parameters.replace(" ", "")
            return not (weight.startswith("q=") and weight[2:].strip("0.") == "")
    return False


class BuiltFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await self._twin(path, scope) or await super().get_response(path, scope)
        if response.status_code in (200, 206, 304):
            response.headers["Cache-Control"] = FOREVER
            response.headers["Vary"] = "Accept-Encoding"
        return response

    async def _twin(self, path: str, scope: Scope) -> Optional[Response]:
        headers = Headers(scope=scope)
        # a range is counted in the bytes of the plain file
        if "range" in headers:
            return None
        for encoding, suffix in _TWINS:
            if not accepts(headers.get("accept-encoding", ""), encoding):
                continue
            try:
                response = await super().get_response(path + suffix, scope)
            except HTTPException:
                continue
            if response.status_code != 200:
                return response
            response.headers["Content-Encoding"] = encoding
            kind = mimetypes.guess_type(path)[0]
            if kind:
                response.headers["Content-Type"] = kind
            return response
        return None
