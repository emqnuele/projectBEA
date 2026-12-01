"""Which web pages may talk to the brain.

CORS covers requests and says nothing about websockets: a browser opens one to
any address from any page, so a socket that gives something away has to look at
the `Origin` itself, against the same list. It sits below `app.py` and the
routers, which both need it.
"""

import ipaddress
import os
from typing import Optional
from urllib.parse import urlsplit

# the dashboard is served from this same origin; a wildcard would let any page
# the browser has open read the brain's state and drive it
DEFAULT_ORIGINS = [
    "http://localhost:8000", "http://127.0.0.1:8000",
    "http://localhost:5173", "http://127.0.0.1:5173",  # vite dev server
]


def allowed_origins() -> list:
    extra = os.getenv("BEA_ALLOWED_ORIGINS", "")
    return DEFAULT_ORIGINS + [o.strip() for o in extra.split(",") if o.strip()]


def socket_origin_allowed(origin: Optional[str], host: Optional[str]) -> bool:
    """Whether a websocket with these headers may be opened.

    Only a browser sends `Origin`, so none at all is a local program. A page
    served by this very server on a bare address is let in too, so a dashboard
    opened over the lan works. A name is not, however well it matches `Host`:
    whoever owns a name can point it here (dns rebinding), and both headers
    then agree. A named dashboard goes in the allowed list.
    """
    if origin is None or origin in allowed_origins():
        return True
    page = urlsplit(origin)
    return page.netloc == host and _is_address(page.hostname or "")


def _is_address(hostname: str) -> bool:
    """Whether this names a machine by itself, with no lookup anyone else controls."""
    if hostname == "localhost":
        return True
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        return False
    return True
